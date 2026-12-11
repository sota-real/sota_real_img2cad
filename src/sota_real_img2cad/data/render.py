"""把公开矢量图纸渲染成多风格截图（``data/screenshots/<style>/<id>.png`` + 同名 .svg 作为 GT）。

风格见 ``sources.STYLES``：
- white / dark：保留图纸原配色；dark 为白底渲染后 RGB 取反（黑底浅线）。
- color / dark_color：按元素语义重新着色（几何黑 / 尺寸红 / 文字蓝 / 虚线绿），dark_color 再取反。

每张截图对应一份同尺寸、同坐标系的 SVG（GT），用于向量级指标；manifest.json 记录映射关系。
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import cairosvg
import numpy as np
from lxml import etree
from PIL import Image

from .sources import RENDER_LONG_SIDE, SEMANTIC_COLORS, STYLES, slugify

SVG_NS = "http://www.w3.org/2000/svg"
TEXT_TAGS = {"text", "tspan", "textPath", "flowRoot", "flowPara", "flowDiv"}


def _tag(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _style_dict(el) -> dict[str, str]:
    out = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def _set_style(el, **kv) -> None:
    st = _style_dict(el)
    st.update(kv)
    el.set("style", ";".join(f"{k}:{v}" for k, v in st.items()))


def _parse_len(v: str | None) -> float | None:
    if not v:
        return None
    m = re.match(r"^\s*([-\d.]+)\s*(px|pt|mm|cm|in|%)?", v)
    if not m:
        return None
    x = float(m.group(1))
    unit = m.group(2) or "px"
    factor = {"px": 1, "pt": 96 / 72, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96, "%": None}.get(unit)
    return None if factor is None else x * factor


def normalize(raw: bytes) -> tuple[etree._Element, tuple[float, float, float, float]]:
    """解析 SVG，保证有 viewBox；返回 root 与 (x, y, w, h)。"""
    parser = etree.XMLParser(huge_tree=True, recover=True)
    root = etree.fromstring(raw, parser)
    if _tag(root) != "svg":
        raise ValueError("不是 SVG 文件")
    vb = root.get("viewBox")
    if vb:
        x, y, w, h = (float(t) for t in re.split(r"[ ,]+", vb.strip())[:4])
    else:
        x, y = _parse_len(root.get("x")) or 0.0, _parse_len(root.get("y")) or 0.0
        w, h = _parse_len(root.get("width")) or 0.0, _parse_len(root.get("height")) or 0.0
        if w <= 0 or h <= 0:
            raise ValueError("SVG 缺少 viewBox 与尺寸")
    root.set("viewBox", f"{x} {y} {w} {h}")
    for k in ("width", "height", "x", "y"):
        root.attrib.pop(k, None)
    for el in root.xpath("//*[local-name()='script']"):
        el.getparent().remove(el)
    return root, (x, y, w, h)


def classify(el) -> str:
    """元素语义（启发式）：text / centerline / dimension / geometry。"""
    tag = _tag(el)
    if tag in TEXT_TAGS:
        return "text"
    st = _style_dict(el)
    dashed = el.get("stroke-dasharray") or st.get("stroke-dasharray")
    if dashed and dashed not in ("none", "0"):
        return "centerline"
    markers = [el.get(k) or st.get(k) for k in ("marker-start", "marker-mid", "marker-end")]
    if any(m and m != "none" for m in markers):
        return "dimension"
    if tag == "polygon" and (el.get("fill") or st.get("fill")) not in (None, "none"):
        return "dimension"  # 小实心多边形通常是箭头
    parent = el.getparent()
    while parent is not None:
        if _tag(parent) == "marker":
            return "dimension"
        parent = parent.getparent()
    return "geometry"


def apply_semantic(root) -> None:
    """按语义重着色：文字蓝、尺寸红、虚线绿、其余黑；去掉 <style> 中的颜色规则以免覆盖。"""
    for st in root.xpath("//*[local-name()='style']"):
        st.getparent().remove(st)
    for el in root.iter():
        tag = _tag(el)
        if not tag or tag in ("svg", "defs", "title", "desc", "metadata", "mask", "clipPath", "pattern", "image"):
            continue
        kind = classify(el)
        color = SEMANTIC_COLORS[kind]
        st = _style_dict(el)
        had_fill = (el.get("fill") or st.get("fill") or "") not in ("", "none")
        is_shape = tag not in TEXT_TAGS
        for k in ("fill", "stroke", "fill-opacity", "stroke-opacity"):
            el.attrib.pop(k, None)
            st.pop(k, None)
        if tag in TEXT_TAGS:
            st["fill"] = color
            st["stroke"] = "none"
        elif is_shape:
            # 线条元素：描边上色；实心箭头（尺寸类）保留填充并同色，其余填充去掉
            st["stroke"] = color
            st["fill"] = color if (had_fill and kind == "dimension") else "none"
        el.set("style", ";".join(f"{k}:{v}" for k, v in st.items()))
    # 去掉 class，防止外部/残留 CSS 影响
    for el in root.iter():
        el.attrib.pop("class", None)


def to_bytes(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def pixel_size(vb: tuple[float, float, float, float], long_side: int = RENDER_LONG_SIDE) -> tuple[int, int]:
    _, _, w, h = vb
    if w >= h:
        return long_side, max(1, round(long_side * h / w))
    return max(1, round(long_side * w / h)), long_side


def render_png(svg: bytes, width: int, height: int) -> np.ndarray:
    buf = io.BytesIO()
    cairosvg.svg2png(bytestring=svg, write_to=buf, output_width=width, output_height=height)
    return np.asarray(Image.open(buf).convert("RGB"))


def _with_background(root, vb, bg: str) -> bytes:
    x, y, w, h = vb
    rect = etree.Element(f"{{{SVG_NS}}}rect", x=str(x), y=str(y), width=str(w), height=str(h), fill=bg)
    root.insert(0, rect)
    data = to_bytes(root)
    root.remove(rect)
    return data


def build_all(raw_dir: Path, out_dir: Path, ids: list[str] | None = None) -> list[dict]:
    sources = json.loads((raw_dir / "SOURCES.json").read_text())
    entries = []
    for name, rec in sources.items():
        sid = slugify(name)
        if ids and sid not in ids:
            continue
        raw_path = raw_dir / name
        if not raw_path.is_file():
            continue
        base_root, vb = normalize(raw_path.read_bytes())
        width, height = pixel_size(vb)
        rendered: dict[str, np.ndarray] = {}
        for style, cfg in STYLES.items():
            root = normalize(raw_path.read_bytes())[0]
            if cfg["mode"].startswith("semantic"):
                apply_semantic(root)
            # 取反类风格先在白底上渲染再取反，保证背景为黑
            bg_for_render = "#ffffff" if cfg["mode"].endswith("invert") else cfg["bg"]
            svg = _with_background(root, vb, bg_for_render)
            img = render_png(svg, width, height)
            if cfg["mode"].endswith("invert"):
                img = 255 - img
            sdir = out_dir / style
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / f"{sid}.svg").write_bytes(svg)
            Image.fromarray(img).save(sdir / f"{sid}.png")
            rendered[style] = img
            bg_rgb = np.array([int(cfg["bg"][i:i + 2], 16) for i in (1, 3, 5)], dtype=np.int32)
            entries.append({
                "id": sid, "style": style, "png": str(Path(style) / f"{sid}.png"),
                "svg": str(Path(style) / f"{sid}.svg"), "width": width, "height": height,
                "viewbox": [round(v, 4) for v in vb], "scale": round(width / vb[2], 6),
                "source": name, "license": rec["license"],
                "ink_ratio": round(float((np.abs(img.astype(np.int32) - bg_rgb).sum(-1) > 150).mean()), 5),
            })
        print(f"[ok] {sid}: {width}x{height}")
    manifest = out_dir / "manifest.json"
    old = json.loads(manifest.read_text()) if manifest.is_file() else []
    keep = [e for e in old if not (ids is None or e["id"] in ids)]
    manifest.write_text(json.dumps(keep + entries, indent=1, ensure_ascii=False))
    return entries
