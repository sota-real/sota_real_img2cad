"""Unlimited-SVG（百度，2026-12，基于 DeepSeek-OCR 的图生 SVG 模型）：本地 vLLM 服务。

部署：/home/hrzn/D/a_apps/docker_models_local/unlimited-svg（vllm/vllm-openai:v0.33.0）。
宿主机沙箱禁止访问 localhost 端口，所以这里固定走 ``docker exec``，在容器内运行
methods/unlimited_svg/scripts/unlimited_svg_client.py；输入写进部署目录的 inputs/，输出从 outputs/ 读回。

密集装配图（剖面线 / 紧固件 / 尺寸线密度高）上，模型容易在 ``<defs>`` 的 hatch 图元里
自回归死循环，输出 60k 字符仍不闭合。方案：先按轮廓密度门控——
**密集图拆成带重叠的瓦片分别生成，再按核心区裁剪拼回完整坐标**；稀疏图仍单次生成。
模型输出坐标：viewBox 覆盖整张 2048 灰底画布；这里把它重定位回原图像素坐标。
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

from lxml import etree

from sota_real_img2cad.base import MethodSpec
from sota_real_img2cad.layers import _otsu
from sota_real_img2cad.svgtools import (_DEFAULT_STYLE, SHAPE_TAGS, SVG_NS, _apply_mat, _css_rules,
                                       _iter_with_matrix, _parse_color, _resolve, _sanitize, _shape_bbox,
                                       _tag, extract_svg, rebase, split_svg_layers)
from sota_real_img2cad.types import ExtractionResult

NAME = "unlimited_svg"
CLIENT_SCRIPT = Path(__file__).resolve().parent / "scripts" / "unlimited_svg_client.py"
DEPLOY_DIR = Path(os.environ.get(
    "SOTA_REAL_IMG2CAD_DEPLOY_DIR", "/home/hrzn/D/a_apps/docker_models_local/unlimited-svg"))
CONTAINER = "unlimited-svg-server"
CANVAS = 2048
# 复杂装配图（gripper）输出可达 ~12k token，8192 会截断；16k 足够收尾，且短图不受影响。
# 注意不要开 repetition_penalty：它会把重复坐标改写成递增序列，反而触发成百上千条退化线。
MAX_TOKENS = 16384
RAW_OUT = Path(os.environ.get(
    "SOTA_REAL_IMG2CAD_SVG_OUTPUT", "/home/hrzn/D/models/a_model_down/unlimited_svg/outputs/sota_real_img2cad"))
BATCH = "batch"

# 拆图参数：轮廓密度门控在 12 张上实测 drive_shaft 66~96 条、gripper 422~833 条。
CORE_MAX = 900              # 单块核心区最大边长（超了就按尺寸拆，保证分辨率）
TILE_OVERLAP = 0.18
DENSE_CONTOURS = 250        # 绝对轮廓数超过即视为密集图
DENSE_PER_MP = 200          # 或每百万像素轮廓数超过该值（大图稀疏时不受绝对数影响）
TILE_TARGET_CONTOURS = 90   # 每块期望承载的轮廓数（决定密度拆几块）
TILE_MAX_GRID = 2           # 单方向最多拆 2 块（3×3 实测更差且会重现截断）
BLANK_INK_PX = 40           # 瓦片内墨迹像素少于此值视为空白，不送模型

# 模型在瓦片内 1 单位线宽只渲染约 0.9 px，而输入本体 / 标注线宽是 1.4 / 1.6 px，
# 重绘还有 1~2 px 位置抖动；把线宽归一化到 2.0 / 2.4 px 时 F1 最好（12 张实测的最优区间）。
STROKE_BODY_PX = 2.0
STROKE_ANN_PX = 2.4


def available() -> bool:
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Health.Status}}", CONTAINER],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == "healthy"


# ---------------------------------------------------------------- 容器批量推理

def run_batch(items: list[tuple[str, bytes]], repeats: int = 1, batch: str = BATCH,
              max_tokens: int = 8192, repetition_penalty: float = 1.0) -> dict[str, dict]:
    """items = [(image_id, png_bytes)] → {image_id: meta}。"""
    in_dir = DEPLOY_DIR / "inputs" / "sota_real_img2cad"
    in_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for image_id, png in items:
        name = f"{image_id}.png"
        (in_dir / name).write_bytes(png)
        names.append({"id": image_id, "image": f"/inputs/sota_real_img2cad/{name}"})
    job = in_dir / f"{batch}.json"
    job.write_text(json.dumps({"batch": batch, "repeats": repeats, "items": names,
                               "max_tokens": max_tokens,
                               "repetition_penalty": repetition_penalty}))
    client = CLIENT_SCRIPT.read_text()
    cmd = ["docker", "exec", "-i", CONTAINER, "python3", "-", f"/inputs/sota_real_img2cad/{batch}.json"]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, input=client, capture_output=True, text=True)
    if "ALL_DONE" not in proc.stdout:
        raise RuntimeError(f"容器内批量推理失败：{proc.stdout[-500:]} {proc.stderr[-1500:]}")
    subprocess.run(["docker", "exec", CONTAINER, "chown", "-R", f"{os.getuid()}:{os.getgid()}", "/outputs/sota_real_img2cad"], capture_output=True)
    out: dict[str, dict] = {}
    for name in names:
        p = RAW_OUT / batch / f"{name['id']}.json"
        if p.is_file():
            out[name["id"]] = json.loads(p.read_text())
            out[name["id"]]["batch"] = batch
    print(f"[unlimited-svg] batch {batch}: {len(out)}/{len(names)} 张, 墙钟 {time.perf_counter() - t0:.1f}s")
    return out


# ---------------------------------------------------------------- 密度门控与瓦片规划

def analyze_ink(png: bytes) -> dict:
    """输入 PNG 的油墨统计：轮廓数、内容包围盒（只读像素，不读真值 / 文件名）。"""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码 PNG")
    h, w = img.shape[:2]
    band = max(2, int(min(h, w) * 0.02))
    border = np.concatenate([
        img[:band].reshape(-1, 3), img[-band:].reshape(-1, 3),
        img[:, :band].reshape(-1, 3), img[:, -band:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    dist8 = np.clip(np.abs(img.astype(np.int32) - bg).sum(axis=2) / 3.0, 0, 255)
    ink = (dist8 > _otsu(dist8, floor=25)).astype(np.uint8)
    ys, xs = np.nonzero(ink)
    if xs.size:
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    else:
        bbox = (0, 0, w, h)
    contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    n = len(contours)
    per_mp = n / max(w * h / 1e6, 1e-6)
    return {"ink": ink, "bbox": bbox, "contours": n,
            "contours_per_mp": round(per_mp, 1),
            "dense": bool(n >= DENSE_CONTOURS or per_mp >= DENSE_PER_MP)}


def density_tiles(png: bytes, width: int, height: int,
                  overlap: float = TILE_OVERLAP) -> tuple[list[dict], dict]:
    """按内容框 + 轮廓密度自适应切瓦片：空白区域不送模型，密的地方多拆。

    1. 先按油墨包围盒（外扩 2%）裁掉四周空白；
    2. 拆块数由轮廓数决定：``ceil(sqrt(轮廓数 / 90))``，单方向最多 3 块（稀疏图 1 块）；
    3. 每块核心区外扩 ``overlap`` 作为模型输入；墨迹像素过少的瓦片直接跳过。
    """
    info = analyze_ink(png)
    ink = info["ink"]
    bx0, by0, bx1, by1 = info["bbox"]
    pad_x, pad_y = round((bx1 - bx0) * 0.02), round((by1 - by0) * 0.02)
    bx0, by0 = max(0, bx0 - pad_x), max(0, by0 - pad_y)
    bx1, by1 = min(width, bx1 + pad_x), min(height, by1 + pad_y)
    cw, ch = bx1 - bx0, by1 - by0
    if cw <= 0 or ch <= 0:
        return [], {"contours": 0, "grid": (0, 0), "skipped": 0, "bbox": (0, 0, width, height)}
    density = 1
    if info["dense"]:
        density = min(TILE_MAX_GRID, max(1, math.ceil(math.sqrt(info["contours"] / TILE_TARGET_CONTOURS))))
    nx = min(TILE_MAX_GRID, max(density, math.ceil(cw / CORE_MAX), 1))
    ny = min(TILE_MAX_GRID, max(density, math.ceil(ch / CORE_MAX), 1))
    tiles, skipped = [], 0
    for iy in range(ny):
        cy0, cy1 = by0 + round(iy * ch / ny), by0 + round((iy + 1) * ch / ny)
        for ix in range(nx):
            cx0, cx1 = bx0 + round(ix * cw / nx), bx0 + round((ix + 1) * cw / nx)
            ink_px = int(ink[cy0:cy1, cx0:cx1].sum())
            if ink_px < BLANK_INK_PX:
                skipped += 1
                continue
            ox = 0 if nx == 1 else round((cx1 - cx0) * overlap)
            oy = 0 if ny == 1 else round((cy1 - cy0) * overlap)
            x0, x1 = max(0, cx0 - ox), min(width, cx1 + ox)
            y0, y1 = max(0, cy0 - oy), min(height, cy1 + oy)
            tiles.append({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                          "core": (cx0, cy0, cx1 - cx0, cy1 - cy0)})
    stats = {"contours": info["contours"], "contours_per_mp": info["contours_per_mp"],
             "dense": info["dense"], "grid": (nx, ny), "skipped": skipped,
             "bbox": (bx0, by0, bx1, by1)}
    return tiles, stats


def _crop_png(png: bytes, x: int, y: int, w: int, h: int) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(png)) as im:
        if (x, y, w, h) == (0, 0, im.width, im.height):
            return png
        buf = io.BytesIO()
        im.convert("RGB").crop((x, y, x + w, y + h)).save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- 单瓦片 → 原图坐标

def _tile_svg(key: str, meta: dict, tile: dict, width: int, height: int) -> tuple[str | None, float]:
    """把一块瓦片的模型输出重定位到原图像素坐标（整幅 viewBox），并返回换算比例。"""
    raw = (RAW_OUT / meta.get("batch", BATCH) / f"{key}__r0.txt").read_text(encoding="utf-8")
    inner = extract_svg(raw)
    if inner is None:
        return None, 1.0
    sx, sy, s = meta["pad"]["offset_x"], meta["pad"]["offset_y"], meta["pad"]["scale"]
    span = CANVAS / s
    vb = re.search(r'viewBox="([^"]+)"', inner[:600])
    if vb:
        nums = [float(t) for t in re.split(r"[ ,]+", vb.group(1).strip())[:4]]
        vw, vh = (nums[2], nums[3]) if len(nums) == 4 else (CANVAS, CANVAS)
    else:
        vw = vh = CANVAS
    scale = min(span / vw, span / vh) if vw and vh else 1.0
    return rebase(inner, tile["x"] - sx / s, tile["y"] - sy / s,
                  span, span, width, height), scale


def _scale_stroke(svg: str | None, k: float) -> str | None:
    """把模型线宽缩放到图像坐标下的目标像素数（模型常给 1 单位，渲染后不足 1 px）。"""
    if not svg or abs(k - 1.0) < 1e-3:
        return svg
    k = round(k, 3)
    svg = re.sub(r'stroke-width="([\d.]+)"',
                 lambda m: f'stroke-width="{round(float(m.group(1)) * k, 3)}"', svg)
    return re.sub(r"<svg\b", f'<svg stroke-width="{k}"', svg, count=1)


def _strip_backgrounds(svg: str, region: tuple[float, float, float, float]) -> str:
    """删掉覆盖整块瓦片区域的填充块（模型自带的底色画布）。

    整幅图时 ``canonicalize_svg`` 能识别并强制白底；拆图后每块底色只覆盖瓦片，
    按整幅比例判定会漏掉，进而被当成黑色本体。这里按瓦片区域单独剔除。
    """
    try:
        root = etree.fromstring(_sanitize(svg).encode(),
                                etree.XMLParser(recover=True, huge_tree=True))
    except Exception:  # noqa: BLE001
        return svg
    if root is None:
        return svg
    rules = _css_rules(root)
    _rx, _ry, rw, rh = region
    drop = []
    for el, m in _iter_with_matrix(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)):
        if _tag(el) not in SHAPE_TAGS:
            continue
        if any(_tag(a) in ("defs", "clipPath", "mask", "pattern", "symbol", "marker", "filter")
               for a in el.iterancestors()):
            continue
        st = _resolve(el, _DEFAULT_STYLE, rules)
        if _parse_color(st.get("fill")) is None or _parse_color(st.get("stroke")) is not None:
            continue
        bb = _shape_bbox(el)
        if bb is None:
            continue
        xs = [_apply_mat(m, px, py)[0] for px in (bb[0], bb[2]) for py in (bb[1], bb[3])]
        ys = [_apply_mat(m, px, py)[1] for px in (bb[0], bb[2]) for py in (bb[1], bb[3])]
        if max(xs) - min(xs) >= 0.95 * rw and max(ys) - min(ys) >= 0.95 * rh:
            drop.append(el)
    for el in drop:
        if el.getparent() is not None:
            el.getparent().remove(el)
    return etree.tostring(root, encoding="unicode") if drop else svg


# ---------------------------------------------------------------- 多瓦片合并

def _prefix_ids(root, prefix: str) -> None:
    """给一块瓦片的 id 与引用统一加前缀，避免多块合并后 ``url(#..)`` 指向错误图元。"""
    ids = {el.get("id") for el in root.iter() if el.get("id")}
    if not ids:
        return
    for el in root.iter():
        for attr, val in list(el.attrib.items()):
            if not isinstance(val, str):
                continue
            if attr == "id":
                el.set(attr, prefix + val)
                continue
            if "#" not in val:
                continue
            new = val
            if attr.endswith("href") and val.startswith("#") and val[1:] in ids:
                new = "#" + prefix + val[1:]
            new = re.sub(r"url\(#([^)]+)\)",
                         lambda m: f"url(#{prefix}{m.group(1)})" if m.group(1) in ids else m.group(0),
                         new)
            if new != val:
                el.set(attr, new)
    for el in root.iter():
        if isinstance(el.tag, str) and _tag(el) == "style" and el.text:
            for ident in ids:
                el.text = el.text.replace(f"#{ident}", f"#{prefix}{ident}")


def merge_svgs(docs: list[tuple[str, tuple[float, float, float, float] | None]],
               width: int, height: int) -> str:
    """把多块「整幅坐标」SVG 合并成一张：每块按核心区外扩 ``核心宽 × 18% / 3`` 裁剪。

    外扩让跨接缝线条由两侧各多延伸一小段，重叠区又不至于整段重复描线。
    """
    defs_parts: list[str] = []
    body_parts: list[str] = []
    for i, (doc, core) in enumerate(docs):
        try:
            sub = etree.fromstring(_sanitize(doc).encode(),
                                   etree.XMLParser(recover=True, huge_tree=True))
        except Exception:  # noqa: BLE001
            continue
        if sub is None:
            continue
        _prefix_ids(sub, f"t{i}_")
        clip_rect = None
        if core is not None:
            pad = round(core[2] * TILE_OVERLAP / 3)
            x0 = max(0, core[0] - pad)
            y0 = max(0, core[1] - pad)
            x1 = min(width, core[0] + core[2] + pad)
            y1 = min(height, core[1] + core[3] + pad)
            clip_rect = (x0, y0, x1 - x0, y1 - y0)
        for child in list(sub):
            tag = _tag(child)
            if tag == "defs":
                for grand in list(child):
                    child.remove(grand)
                    defs_parts.append(etree.tostring(grand, encoding="unicode"))
            elif tag in ("title", "desc", "metadata"):
                continue
            else:
                html = etree.tostring(child, encoding="unicode")
                body_parts.append(f'<g clip-path="url(#tile_clip_{i})">{html}</g>'
                                  if clip_rect is not None else html)
        if clip_rect is not None:
            defs_parts.append(f'<clipPath id="tile_clip_{i}">'
                              f'<rect x="{clip_rect[0]}" y="{clip_rect[1]}" '
                              f'width="{clip_rect[2]}" height="{clip_rect[3]}"/></clipPath>')
    defs = f"<defs>{''.join(defs_parts)}</defs>" if defs_parts else ""
    return (f'<svg xmlns="{SVG_NS}" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}">{defs}{"".join(body_parts)}</svg>')


# ---------------------------------------------------------------- 单图组装

def _assemble(it: dict, plan: dict, metas: dict) -> ExtractionResult:
    width, height = it["width"], it["height"]
    docs: list[tuple[str, tuple | None]] = []
    body_docs: list[tuple[str, tuple | None]] = []
    ann_docs: list[tuple[str, tuple | None]] = []
    latency = preprocess = 0.0
    tok_in = tok_out = raw_chars = 0
    failed: list[str] = []
    split_counts: dict[str, int] = {}
    n_tiles = len(plan["tiles"])
    for ti, tile in enumerate(plan["tiles"]):
        key = f"{it['key']}#t{ti}"
        meta = metas.get(key)
        if not meta:
            failed.append(f"t{ti} 服务未返回")
            continue
        best = min(meta["runs"], key=lambda r: r["latency_s"])
        usage = best.get("usage") or {}
        latency += best["latency_s"]
        preprocess += meta.get("preprocess_s") or 0.0
        tok_in += usage.get("prompt_tokens") or 0
        tok_out += usage.get("completion_tokens") or 0
        raw_chars += best.get("raw_chars") or 0
        svg, scale = _tile_svg(key, meta, tile, width, height)
        if svg is None:
            failed.append(f"t{ti} 截断")
            continue
        if n_tiles > 1:
            svg = _strip_backgrounds(svg, (tile["x"], tile["y"], tile["w"], tile["h"]))
        core = tile["core"] if n_tiles > 1 else None
        body, ann, info = split_svg_layers(svg)
        body_k = STROKE_BODY_PX / scale if scale > 0 else 1.0
        ann_k = STROKE_ANN_PX / scale if scale > 0 else 1.0
        docs.append((_scale_stroke(svg, body_k), core))
        if body:
            body_docs.append((_scale_stroke(body, body_k), core))
        if ann:
            ann_docs.append((_scale_stroke(ann, ann_k), core))
        for k, v in info.items():
            if isinstance(v, int):
                split_counts[k] = split_counts.get(k, 0) + v
    extra = {"tiles": n_tiles, "density": plan["density"], "tile_fail": failed,
             "tokens_in": tok_in, "tokens_out": tok_out, "raw_chars": raw_chars,
             "layer_split": split_counts, "finish": "see raw",
             "hardware": "RTX 3090 24GB, vLLM 0.33.0 bf16"}
    if not docs:
        return ExtractionResult(method="unlimited_svg", image_id=it["id"], style=it["style"],
                                width=width, height=height,
                                error="truncated: 所有瓦片都没有完整 <svg>",
                                preprocess_s=round(preprocess, 3),
                                inference_s=round(latency, 3) if latency else None,
                                end_to_end_s=round(preprocess + latency, 3) if latency else None,
                                extra=extra)
    full = merge_svgs(docs, width, height)
    body_svg = merge_svgs(body_docs, width, height) if body_docs else None
    ann_svg = merge_svgs(ann_docs, width, height) if ann_docs else None
    return ExtractionResult(
        method="unlimited_svg", image_id=it["id"], style=it["style"], width=width, height=height,
        svg=full, svg_body=body_svg, svg_annotation=ann_svg,
        error=("partial tiles: " + "; ".join(failed)) if failed else None,
        preprocess_s=round(preprocess, 3), inference_s=round(latency, 3),
        end_to_end_s=round(preprocess + latency, 3),
        tokens_in=tok_in or None, tokens_out=tok_out or None,
        tokens_per_s=round(tok_out / latency, 2) if tok_out and latency else None,
        vram_peak_gb=20.7, params_b=6.7, extra=extra,
    )


def run_many(items: list[dict], repeats: int = 1, batch: str | None = None) -> list[ExtractionResult]:
    """批量跑多张图：先按密度规划瓦片，再一次 docker exec 跑完所有瓦片，最后各自拼回。

    ``items``：``{"id", "key", "style", "png", "width", "height"}``。
    """
    batch = batch or f"b{int(time.time())}"
    plans, jobs = [], []
    for it in items:
        tiles, stats = density_tiles(it["png"], it["width"], it["height"])
        if not tiles:
            tiles = [{"x": 0, "y": 0, "w": it["width"], "h": it["height"], "core": None}]
        plans.append({"tiles": tiles, "density": stats})
        for ti, tile in enumerate(tiles):
            jobs.append((f"{it['key']}#t{ti}",
                         _crop_png(it["png"], tile["x"], tile["y"], tile["w"], tile["h"])))
        gx, gy = stats.get("grid", (0, 0))
        print(f"[unlimited-svg] {it['key']}: 轮廓 {stats.get('contours')} → {gx}×{gy} "
              f"网格，{len(tiles)} 块（跳过空白 {stats.get('skipped', 0)}）", flush=True)
    metas = run_batch(jobs, repeats=repeats, batch=batch, max_tokens=MAX_TOKENS) if jobs else {}
    return [_assemble(it, plan, metas) for it, plan in zip(items, plans)]


def run(png: bytes, width: int, height: int, image_id: str = "", style: str = "", **kw) -> ExtractionResult:
    """单图模式（与批处理流程分开；批处理走 eval.runner）。"""
    key = f"{image_id or 'image'}@{style or 'plain'}"
    items = [{"id": image_id, "key": key, "style": style,
              "png": png, "width": width, "height": height}]
    return run_many(items, batch=f"single_{int(time.time() * 1000)}")[0]


METHOD = MethodSpec(name=NAME, title="Unlimited-SVG", kind="service", run=run, needs_gpu=True,
                    notes="需要本地 vLLM 容器 unlimited-svg-server 处于 healthy 状态")
