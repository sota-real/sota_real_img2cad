"""公开 DXF 机械图纸 → 「工件本体 / 标注」两图层数据集。

任务定义（2026-12 重构）：
- 输入：一张 CAD 截图，**同时**包含工件本体（深色中性线）与标注（彩色尺寸 / 文字 / 中心线）。
- 真值：两张独立图层 —— ``body``（工件本体）与 ``annotation``（标注）。
- 产物：每个方案都要输出两张图（body / annotation），而不是一张完整 SVG。

为什么需要合成标注：Autodesk 公开示例 DWG 里没有 DIMENSION/TEXT 实体，
因此本模块按**真实几何尺寸**生成标注层（总体宽高、圆孔直径、中心线、标题），
再叠加原生标注（若有）。标注层与本体层使用不同颜色，模拟真实 CAD 图纸的
「深灰工件 + 红色标注 + 绿色辅助线」；同时提供 6 套白底配色（含 1 套模糊变体）。

输出结构::

    data/screenshots/
      inputs/<scheme>/<id>.png          # 输入截图（body + annotation）
      gt/body/<id>.svg / .png           # 工件本体真值（白底黑线）
      gt/annotation/<id>.svg / .png     # 标注真值（白底黑线）
      gt/masks/<id>_{body,annotation}.png
      manifest.json
"""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from io import BytesIO
from pathlib import Path

import ezdxf
import numpy as np
from ezdxf.disassemble import recursive_decompose
from ezdxf.path import make_path
from lxml import etree
from PIL import Image, ImageFilter

from .render import render_png
from .sources import KEEP_IDS, RENDER_LONG_SIDE, SCHEMES, slugify

SVG_NS = "http://www.w3.org/2000/svg"
TEXT_TYPES = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}
SKIP_LAYERS = {"defpoints", "不打印线", "am_bor"}
# 图纸版式（图框 / 标题栏 / 明细表）属于实际业务里会先删掉的内容，不进数据集。
FURNITURE_TOKENS = ("border", "frame", "title", "table", "bom", "图框", "标题", "表格")
DIM_TOKENS = ("标注", "尺寸", "公差", "dimension", "dim", "tolerance")
TEXT_TOKENS = ("文字", "文本", "text")
CENTER_TOKENS = ("中心", "轴线", "点划", "center", "dash", "phantom", "作图线", "辅助线")
# AutoCAD Mechanical 的默认图层语义：AM_2 / AM_7 是中心线；
# AM_4 / AM_5 / 5 在这两套示例图里是剖切 / 细节边界等「非尺寸」线，既不是工件本体，
# 也不是正常标注，评测里直接忽略（否则会被误当成尺寸线或本体）。
_DETAIL_LAYERS = {"AM_4", "AM_4N", "AM_5", "AM_5N", "5", "5A", "5N"}
_CENTER_LAYERS = {"AM_2", "AM_2N", "AM_7", "AM_7N", "7", "7A", "7N"}
ANNOTATION_KINDS = {"dimension", "text", "centerline"}


def _layer_kind(name: str) -> str:
    low = name.lower()
    upper = name.upper()
    if any(t in low for t in DIM_TOKENS):
        return "dimension"
    if any(t in low for t in TEXT_TOKENS):
        return "text"
    if any(t in low for t in CENTER_TOKENS):
        return "centerline"
    if upper in _DETAIL_LAYERS:
        return "detail"
    if upper in _CENTER_LAYERS:
        return "centerline"
    return "geometry"


def _skip_layer(name: str) -> bool:
    low = name.lower()
    if low in SKIP_LAYERS or name.startswith("$TD_AUDIT_GENERATED_") or name.startswith("*"):
        return True
    return any(t in low for t in FURNITURE_TOKENS)


def _flatten(entity, tol: float) -> list[list[tuple[float, float]]]:
    t = entity.dxftype()
    if t == "LINE":
        s, e = entity.dxf.start, entity.dxf.end
        return [[(s.x, s.y), (e.x, e.y)]]
    if t in ("SOLID", "TRACE"):
        pts = [(entity.dxf.vtx0.x, entity.dxf.vtx0.y), (entity.dxf.vtx1.x, entity.dxf.vtx1.y),
               (entity.dxf.vtx2.x, entity.dxf.vtx2.y)]
        vtx3 = getattr(entity.dxf, "vtx3", None)
        if vtx3 is not None and (vtx3.x, vtx3.y) != pts[2]:
            pts.append((vtx3.x, vtx3.y))
        return [pts + [pts[0]]]
    try:
        path = make_path(entity)
    except Exception:
        return []
    out: list[list[tuple[float, float]]] = []
    for sub in path.sub_paths():
        pts = [(v.x, v.y) for v in sub.flattening(tol)]
        if len(pts) >= 2:
            out.append(pts)
    return out


def _text_of(entity) -> tuple[str, object, float, float] | None:
    t = entity.dxftype()
    try:
        if t == "MTEXT":
            s = entity.plain_text()
            ins, h = entity.dxf.insert, entity.dxf.char_height
        elif t in ("TEXT", "ATTRIB", "ATTDEF"):
            s = entity.dxf.text
            ins, h = entity.dxf.insert, entity.dxf.height
        else:
            return None
        rot = float(getattr(entity.dxf, "rotation", 0.0) or 0.0)
    except Exception:
        return None
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if not s or h <= 0:
        return None
    return s, ins, float(h), rot


def read_drawing(path: Path) -> dict:
    """解析 DXF：折线 / 文本 / 圆按原始图层归类。"""
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    polylines: list[tuple[str, str, list[tuple[float, float]]]] = []
    texts: list[dict] = []
    circles: list[dict] = []
    stats = Counter()
    skipped = Counter()
    stack = list(recursive_decompose(msp))
    guard = 0
    while stack and guard < 200_000:
        guard += 1
        entity = stack.pop()
        t = entity.dxftype()
        layer = str(getattr(entity.dxf, "layer", "") or "")
        if _skip_layer(layer):
            skipped[layer] += 1
            continue
        kind = _layer_kind(layer)
        if "DIMENSION" in t or t in ("LEADER", "MLEADER", "TOLERANCE"):
            kind = "dimension"
            try:
                stack.extend(entity.virtual_entities())
                continue
            except Exception:
                pass
        if t in TEXT_TYPES:
            item = _text_of(entity)
            if item:
                s, ins, h, rot = item
                # 无论在哪一层，文字都属于标注层（实际业务里文字不会算工件本体）。
                texts.append({"layer": layer, "kind": "text",
                              "text": s, "x": float(ins.x), "y": float(ins.y), "h": h, "rot": rot})
                stats[t] += 1
            continue
        flattened = _flatten(entity, tol=0.2)
        if t == "CIRCLE" and flattened:
            # 块内圆可能带镜像 / 旋转：dxf.center 是局部坐标，必须用展平后的点算真实圆心。
            ring = max(flattened, key=len)
            xs = [p[0] for p in ring]
            ys = [p[1] for p in ring]
            circles.append({"layer": layer, "kind": kind,
                            "cx": (min(xs) + max(xs)) / 2, "cy": (min(ys) + max(ys)) / 2,
                            "r": max(max(xs) - min(xs), max(ys) - min(ys)) / 2})
            stats[t] += 1
        if t in ("POINT", "HATCH", "VIEWPORT", "IMAGE", "WIPEOUT", "XLINE", "RAY"):
            continue
        for pts in flattened:
            polylines.append((layer, kind, pts))
            stats[t] += 1
    if not polylines and not texts and not circles:
        raise ValueError("DXF 中没有可用几何/文本")
    return {"polylines": polylines, "texts": texts, "circles": circles,
            "stats": dict(stats), "skipped": dict(skipped),
            "layers": [lay.dxf.name for lay in doc.layers]}


# ---------------------------------------------------------------- 标注合成


def _arrow(tip, direction, size, kind="dimension"):
    """两条短线组成的箭头（direction 为单位向量）。"""
    dx, dy = direction
    px, py = -dy, dx
    tip = np.asarray(tip, dtype=float)
    back = tip - np.asarray([dx, dy]) * size
    pts = [tuple(back + np.asarray([px, py]) * size * 0.35),
           tuple(tip),
           tuple(back - np.asarray([px, py]) * size * 0.35)]
    return ["synth", kind, pts]


def synthesize_annotations(body: dict, sid: str, circles: list[dict]) -> tuple[list, list]:
    """按真实几何尺寸生成标注（尺寸线 / 直径 / 中心线 / 标题）。

    返回 ``(polylines, texts)``；坐标与 DXF 世界坐标一致，后续统一映射到像素。
    """
    pts_all = [p for _, _, pts in body["polylines"] for p in pts]
    if not pts_all:
        return [], []
    arr = np.asarray(pts_all, dtype=float)
    x0, y0 = arr.min(axis=0)
    x1, y1 = arr.max(axis=0)
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    span = max(w, h)
    off = span * 0.07
    tick = span * 0.012
    fs = span * 0.035
    polylines: list[list] = []
    texts: list[dict] = []

    # 全幅中心线：故意穿过工件本体，模拟真实 CAD 多图层截图里的「标注线与工件线重合」
    mid_x, mid_y = (x0 + x1) / 2, (y0 + y1) / 2
    polylines.append(["synth", "centerline", [(x0 - off * 0.4, mid_y), (x1 + off * 0.4, mid_y)]])
    polylines.append(["synth", "centerline", [(mid_x, y0 - off * 0.4), (mid_x, y1 + off * 0.4)]])

    def add_dim_h(xa, xb, y, label):
        polylines.append(["synth", "dimension", [(xa, y), (xb, y)]])
        polylines.append(["synth", "dimension", [(xa, y - tick), (xa, y + tick)]])
        polylines.append(["synth", "dimension", [(xb, y - tick), (xb, y + tick)]])
        polylines.append(["synth", "dimension", [(xa, y0), (xa, y)]])
        polylines.append(["synth", "dimension", [(xb, y0), (xb, y)]])
        polylines.append(_arrow((xa, y), (1, 0), tick * 1.6))
        polylines.append(_arrow((xb, y), (-1, 0), tick * 1.6))
        texts.append({"layer": "synth", "kind": "dimension", "text": label,
                      "x": (xa + xb) / 2, "y": y + tick * 1.2, "h": fs, "rot": 0.0})

    def add_dim_v(ya, yb, x, label):
        polylines.append(["synth", "dimension", [(x, ya), (x, yb)]])
        polylines.append(["synth", "dimension", [(x - tick, ya), (x + tick, ya)]])
        polylines.append(["synth", "dimension", [(x - tick, yb), (x + tick, yb)]])
        polylines.append(["synth", "dimension", [(x0, ya), (x, ya)]])
        polylines.append(["synth", "dimension", [(x0, yb), (x, yb)]])
        polylines.append(_arrow((x, ya), (0, 1), tick * 1.6))
        polylines.append(_arrow((x, yb), (0, -1), tick * 1.6))
        texts.append({"layer": "synth", "kind": "dimension", "text": label,
                      "x": x - tick * 1.2, "y": (ya + yb) / 2, "h": fs, "rot": 90.0})

    add_dim_h(x0, x1, y0 - off, f"W={w:.1f}")
    add_dim_v(y0, y1, x0 - off, f"H={h:.1f}")

    # 圆孔：中心线 + 直径引线（引线终点尽量落在本体内，制造线条重合）
    body_circles = [c for c in circles if c["kind"] == "geometry" and c["r"] >= 0.006 * span]
    body_circles.sort(key=lambda c: -c["r"])
    picked: list[tuple[float, float]] = []
    min_gap = 0.15 * span
    for c in body_circles:
        if any((c["cx"] - px) ** 2 + (c["cy"] - py) ** 2 < min_gap ** 2 for px, py in picked):
            continue
        picked.append((c["cx"], c["cy"]))
        cx, cy, r = c["cx"], c["cy"], c["r"]
        ext = r * 1.25
        polylines.append(["synth", "centerline", [(cx - ext, cy), (cx + ext, cy)]])
        polylines.append(["synth", "centerline", [(cx, cy - ext), (cx, cy + ext)]])
        ex = min(max(cx + r * 3.0 + fs, x0 + 0.08 * w), x1 - 0.08 * w)
        ey = min(max(cy + r * 3.0, y0 + 0.08 * h), y1 - 0.08 * h)
        polylines.append(["synth", "dimension", [(cx + r * 0.6, cy + r * 0.6), (ex, ey)]])
        polylines.append(_arrow((cx + r * 0.6, cy + r * 0.6), (1, 1), tick * 1.2))
        texts.append({"layer": "synth", "kind": "dimension", "text": f"Ø{2 * r:.1f}",
                      "x": ex, "y": ey + fs * 0.5, "h": fs, "rot": 0.0})
        if len(picked) >= 4:
            break

    return polylines, texts


def _filter_near(polys, texts, body_polys, ratio: float = 0.15):
    """丢掉远离主视图的标注实体（示例图里存在坐标在 -600 的游离中心线）。"""
    if not body_polys:
        return polys, texts
    pts = _points(body_polys, [])
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    m = ratio * max(float(x1 - x0), float(y1 - y0), 1e-6)
    bx0, by0, bx1, by1 = x0 - m, y0 - m, x1 + m, y1 + m

    def inside(x: float, y: float) -> bool:
        return bx0 <= x <= bx1 and by0 <= y <= by1

    keep_p = []
    for layer, kind, pts in polys:
        if not any(inside(x, y) for x, y in pts):
            continue
        # 游离中心线可能一端在 -600：保留线本身，但把端点夹回主视图附近，避免撑大画布。
        clamped = [(min(max(x, bx0), bx1), min(max(y, by0), by1)) for x, y in pts]
        keep_p.append((layer, kind, clamped))
    keep_t = [t for t in texts if inside(t["x"], t["y"])]
    return keep_p, keep_t


def _split_layers(geometry: dict, sid: str) -> dict:
    body_polys = [p for p in geometry["polylines"] if p[1] == "geometry"]
    body_texts = [t for t in geometry["texts"] if t["kind"] == "geometry"]
    ann_polys = [p for p in geometry["polylines"] if p[1] in ANNOTATION_KINDS]
    ann_texts = [t for t in geometry["texts"] if t["kind"] in ANNOTATION_KINDS]
    ann_polys, ann_texts = _filter_near(ann_polys, ann_texts, body_polys)
    native = len(ann_polys) + len(ann_texts)
    # 这两套公开示例 DWG 没有任何 DIMENSION / TEXT 实体；AM_4 / AM_5 也不是正常尺寸线，
    # 因此按真实几何补一套可读的标注（总体宽高、孔径引线、中心线），
    # 否则标注层只剩零星中心线，任务不成立。原生中心线保留并与合成标注合并。
    real_dims = sum(1 for p in ann_polys if p[1] in ("dimension", "text")) + \
        sum(1 for t in ann_texts if t["kind"] in ("dimension", "text"))
    if real_dims == 0:
        syn_polys, syn_texts = synthesize_annotations(
            {"polylines": body_polys, "texts": body_texts}, sid, geometry["circles"])
        ann_polys += syn_polys
        ann_texts += syn_texts
    source = "synthetic+native_centerline" if native else "synthetic"
    return {
        "body": {"polylines": body_polys, "texts": body_texts},
        "annotation": {"polylines": ann_polys, "texts": ann_texts},
        "annotation_source": source,
        "native_annotation_entities": native,
    }


# ---------------------------------------------------------------- 渲染


def _points(polylines, texts) -> np.ndarray:
    out: list[tuple[float, float]] = []
    for _, _, pts in polylines:
        out.extend(pts)
    for t in texts:
        tw = len(t["text"]) * t["h"] * 0.62
        th = t["h"]
        x, y = t["x"], t["y"]
        out.extend([(x, y), (x + tw, y), (x, y + th), (x + tw, y + th)])
    return np.asarray(out, dtype=np.float32)


def _extent(polylines, texts) -> tuple[float, float, float, float]:
    import cv2

    pts = _points(polylines, texts)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    span = max(x1 - x0, y1 - y0, 1e-6)
    if len(pts) < 8 or span <= 1e-6:
        return float(x0), float(y0), float(x1), float(y1)
    n = 512
    gx = ((pts[:, 0] - x0) / span * (n - 1)).astype(np.int32)
    gy = ((pts[:, 1] - y0) / span * (n - 1)).astype(np.int32)
    grid = np.zeros((n, n), np.uint8)
    grid[gy, gx] = 1
    grid = cv2.dilate(grid, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    num, labels = cv2.connectedComponents(grid)
    counts: Counter = Counter(labels[gy, gx].tolist())
    counts.pop(0, None)
    if not counts:
        return float(x0), float(y0), float(x1), float(y1)
    keep = {lab for lab, c in counts.items() if c >= 0.002 * max(counts.values())}
    sel = pts[np.isin(labels[gy, gx], list(keep))]
    x0, y0 = sel.min(axis=0)
    x1, y1 = sel.max(axis=0)
    pad = max(x1 - x0, y1 - y0) * 0.04 + 1e-6
    return float(x0 - pad), float(y0 - pad), float(x1 + pad), float(y1 + pad)


def _svg_layer(geometry: dict, width: int, height: int, scale: float, x0: float, y1: float,
               bg: str, body_color: str, dim_color: str, center_color: str,
               text_color: str | None = None, mono: str | None = None,
               annotation_opacity: float = 1.0) -> bytes:
    """把单层（或多层）渲染成像素坐标 SVG。

    ``mono`` 非空时所有元素用同一颜色（GT 黑线 / 掩膜白线）。
    """
    root = etree.Element(f"{{{SVG_NS}}}svg", nsmap={None: SVG_NS},
                         viewBox=f"0 0 {width} {height}", width=str(width), height=str(height))
    etree.SubElement(root, f"{{{SVG_NS}}}rect", x="0", y="0",
                     width=str(width), height=str(height), fill=bg)

    def color_for(kind: str) -> str:
        if mono:
            return mono
        if kind == "geometry":
            return body_color
        if kind == "centerline":
            return center_color
        return dim_color

    groups: dict[str, etree._Element] = {}
    for kind in ("geometry", "dimension", "text", "centerline"):
        g = etree.SubElement(root, f"{{{SVG_NS}}}g", id=kind)
        g.set("stroke", color_for(kind))
        g.set("fill", "none")
        g.set("stroke-width", "1.6" if kind != "geometry" else "1.4")
        g.set("stroke-linecap", "round")
        g.set("stroke-linejoin", "round")
        if kind != "geometry" and annotation_opacity < 1.0:
            g.set("opacity", f"{annotation_opacity:.2f}")
        groups[kind] = g
    for _layer, kind, pts in geometry["polylines"]:
        if len(pts) < 2:
            continue
        s = " ".join(f"{(x - x0) * scale:.2f},{(y1 - y) * scale:.2f}" for x, y in pts)
        etree.SubElement(groups.get(kind, groups["geometry"]), f"{{{SVG_NS}}}polyline", points=s)
    for t in geometry["texts"]:
        kind = t["kind"] if t["kind"] in groups else "text"
        x = (t["x"] - x0) * scale
        y = (y1 - t["y"]) * scale
        fs = max(6.0, t["h"] * scale * 0.9)
        attrs = {"x": f"{x:.2f}", "y": f"{y:.2f}", "font-size": f"{fs:.2f}",
                 "font-family": "DejaVu Sans, Noto Sans CJK SC, sans-serif",
                 "fill": mono or (text_color or color_for("text"))}
        el = etree.SubElement(groups[kind], f"{{{SVG_NS}}}text", **attrs)
        if abs(t["rot"]) > 1e-3:
            el.set("transform", f"rotate({-t['rot']:.3f} {x:.2f} {y:.2f})")
        el.text = t["text"]
    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def _mask(img: np.ndarray) -> np.ndarray:
    """GT 图层是白底黑线：取暗像素为墨迹。"""
    return (img.mean(axis=2) < 200).astype(np.uint8) * 255


def build_one(path: Path, out_dir: Path, license_text: str) -> list[dict]:
    sid = slugify(path.stem)
    geometry = read_drawing(path)
    layers = _split_layers(geometry, sid)
    body, ann = layers["body"], layers["annotation"]

    # 统一 extent：把标注也纳入，避免尺寸线 / 标题被裁掉
    all_polys = body["polylines"] + ann["polylines"]
    all_texts = body["texts"] + ann["texts"]
    x0, y0, x1, y1 = _extent(all_polys, all_texts)
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    scale = RENDER_LONG_SIDE / max(w, h)
    width, height = (RENDER_LONG_SIDE, max(1, round(h * scale))) if w >= h else (max(1, round(w * scale)), RENDER_LONG_SIDE)

    # GT 图层：白底；本体全黑，标注按语义上色（尺寸 / 文字红，中心线绿）
    body_svg = _svg_layer(body, width, height, scale, x0, y1, "#ffffff", "#000000", "#000000",
                          "#000000", mono="#000000")
    ann_svg = _svg_layer(ann, width, height, scale, x0, y1, "#ffffff", "#000000",
                         "#d62728", "#2ca02c", text_color="#d62728")
    body_img = render_png(body_svg, width, height)
    ann_img = render_png(ann_svg, width, height)

    gt_dir = out_dir / "gt"
    (gt_dir / "body").mkdir(parents=True, exist_ok=True)
    (gt_dir / "annotation").mkdir(parents=True, exist_ok=True)
    (gt_dir / "masks").mkdir(parents=True, exist_ok=True)
    (gt_dir / "body" / f"{sid}.svg").write_bytes(body_svg)
    (gt_dir / "annotation" / f"{sid}.svg").write_bytes(ann_svg)
    Image.fromarray(body_img).save(gt_dir / "body" / f"{sid}.png")
    Image.fromarray(ann_img).save(gt_dir / "annotation" / f"{sid}.png")
    body_mask = _mask(body_img)
    ann_mask = _mask(ann_img)
    Image.fromarray(body_mask, mode="L").save(gt_dir / "masks" / f"{sid}_body.png")
    Image.fromarray(ann_mask, mode="L").save(gt_dir / "masks" / f"{sid}_annotation.png")

    entries = []
    for scheme, cfg in SCHEMES.items():
        combined = {
            "polylines": body["polylines"] + ann["polylines"],
            "texts": body["texts"] + ann["texts"],
        }
        input_svg = _svg_layer(combined, width, height, scale, x0, y1, cfg["bg"], cfg["body"],
                               cfg["annotation"], cfg["centerline"], annotation_opacity=0.9)
        img = render_png(input_svg, width, height)
        # 真实截图会有压缩 / 混色：做一次 JPEG 往返，让交叠处的颜色互相渗透。
        # subsampling=0 保留色度，避免 1px 彩色标注线被 4:2:0 抽稀成虚线。
        buf = BytesIO()
        Image.fromarray(img).save(buf, format="JPEG", quality=90, subsampling=0)
        img = np.asarray(Image.open(buf).convert("RGB"))
        if cfg.get("blur"):
            img = np.asarray(Image.fromarray(img).filter(ImageFilter.GaussianBlur(cfg["blur"])))
        idir = out_dir / "inputs" / scheme
        idir.mkdir(parents=True, exist_ok=True)
        Image.fromarray(img).save(idir / f"{sid}.png")
        bg = np.array([int(cfg["bg"][i:i + 2], 16) for i in (1, 3, 5)], dtype=np.int32)
        entries.append({
            "id": sid, "style": scheme, "variant": scheme,
            "input": str(Path("inputs") / scheme / f"{sid}.png"),
            "png": str(Path("inputs") / scheme / f"{sid}.png"),
            "body_png": str(Path("gt") / "body" / f"{sid}.png"),
            "body_svg": str(Path("gt") / "body" / f"{sid}.svg"),
            "body_mask": str(Path("gt") / "masks" / f"{sid}_body.png"),
            "annotation_png": str(Path("gt") / "annotation" / f"{sid}.png"),
            "annotation_svg": str(Path("gt") / "annotation" / f"{sid}.svg"),
            "annotation_mask": str(Path("gt") / "masks" / f"{sid}_annotation.png"),
            "layers": {"body": str(Path("gt") / "masks" / f"{sid}_body.png"),
                       "annotation": str(Path("gt") / "masks" / f"{sid}_annotation.png")},
            "body_px": int((body_mask > 0).sum()),
            "annotation_px": int((ann_mask > 0).sum()),
            "annotation_source": layers["annotation_source"],
            "native_annotation_entities": layers["native_annotation_entities"],
            "colors": {k: cfg[k] for k in ("bg", "body", "annotation", "centerline")},
            "blur": float(cfg.get("blur", 0.0)),
            "width": width, "height": height,
            "viewbox": [0, 0, width, height], "scale": round(scale, 6),
            "source": path.name, "format": "dxf", "license": license_text,
            "ink_ratio": round(float((np.abs(img.astype(np.int32) - bg).sum(-1) > 150).mean()), 5),
            "dxf_layers": len(geometry["layers"]),
            "entities": geometry["stats"],
        })
    print(f"[dxf] {sid}: {width}x{height}, body_px={int((body_mask > 0).sum())}, "
          f"annotation_px={int((ann_mask > 0).sum())}, src={layers['annotation_source']}")
    return entries


def build_all(dxf_paths: list[Path], raw_dir: Path, out_dir: Path,
              license_text: str = "Autodesk 公开示例图纸（仅本地评测，不随仓库分发）") -> list[dict]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 重建前清掉旧的两图层产物，避免旧数据混入
    for sub in ("inputs", "gt"):
        if (out_dir / sub).is_dir():
            shutil.rmtree(out_dir / sub)
    entries = []
    for src in dxf_paths:
        if KEEP_IDS and slugify(src.name) not in KEEP_IDS:
            continue
        dst = raw_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        entries.extend(build_one(dst, out_dir, license_text))
    (out_dir / "manifest.json").write_text(json.dumps(entries, indent=1, ensure_ascii=False))
    return entries
