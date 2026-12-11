"""SVG 工具：解析 / 重定位到原图像素坐标 / 结构统计 / 路径采样 / 渲染。

约定：所有方案的最终 SVG 都以**原图像素**为坐标系（``viewBox="0 0 W H"``，W/H 为输入 PNG 的尺寸），
这样指标、渲染、对比都不需要再关心各方案内部的缩放。
"""

from __future__ import annotations

import io
import re
from copy import deepcopy

import cairosvg
import numpy as np
from lxml import etree, html
from PIL import Image
from svgelements import SVG, Path, Shape

from .data.render import normalize

SHAPE_TAGS = ("line", "path", "rect", "circle", "ellipse", "polyline", "polygon")
TEXT_TAGS = ("text", "tspan", "textPath")


def _sanitize(svg: str) -> str:
    """修复模型输出里的重复属性 / 非法嵌套；必要时退回 HTML 解析。

    生成式模型常写 ``marker-end="url(#arrow)"`` 却没有定义 marker，cairosvg 会直接
    抛异常。箭头对像素指标影响极小，这里统一去掉 marker 引用，保证可渲染。
    """
    import xml.etree.ElementTree as ET

    svg = re.sub(r'\smarker(?:-start|-mid|-end)?="[^"]*"', "", svg)
    svg = re.sub(r"(?:^|;)\s*marker(?:-start|-mid|-end)?\s*:[^;\"']+", "", svg)
    try:
        ET.fromstring(svg)
        return svg
    except Exception:
        pass
    try:
        doc = html.fromstring(svg)
        out = html.tostring(doc, encoding="unicode")
        # HTML 解析会把 SVG 大小写敏感属性转小写，恢复关键属性
        return re.sub(r"\bviewbox=", "viewBox=", out)
    except Exception:
        return svg


def _tag(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def extract_svg(raw: str) -> str | None:
    """从模型原始输出中切出第一段完整 <svg>…</svg>。"""
    m = re.search(r"<svg\b.*?</svg>", raw, re.DOTALL | re.IGNORECASE)
    return m.group() if m else None


def parse(svg: bytes | str):
    root, vb = normalize(svg.encode() if isinstance(svg, str) else svg)
    return root, vb


def to_string(root) -> str:
    return etree.tostring(root, xml_declaration=True, encoding="unicode")


def rebase(inner_svg: str, x: float, y: float, w: float, h: float, out_w: int, out_h: int) -> str:
    """把 inner <svg>（按其 viewBox）放到外层像素坐标系的 (x, y, w, h) 位置。

    外层 ``viewBox="0 0 out_w out_h"``；inner 保留 viewBox、去掉自身宽高。
    """
    inner = inner_svg.strip()
    inner = re.sub(r"<\?xml[^>]*\?>\s*", "", inner)
    # 去掉 xml 声明 / doctype / 注释之外的内容，保留 <svg ...>
    m = re.search(r"<svg\b", inner)
    if not m:
        raise ValueError("输出中没有 <svg>")
    inner = inner[m.start():]
    vb = re.search(r'viewBox="([^"]+)"', inner[:600])
    if vb:
        vx, vy, vw, vh = (float(t) for t in re.split(r"[ ,]+", vb.group(1).strip())[:4])
    else:
        wm, hm = re.search(r'width="([\d.]+)', inner[:600]), re.search(r'height="([\d.]+)', inner[:600])
        vx = vy = 0.0
        vw, vh = (float(wm.group(1)) if wm else w), (float(hm.group(1)) if hm else h)
    scale = min(w / vw, h / vh) if vw and vh else 1.0
    # 关键：拆掉内层 <svg>，只保留子元素。否则嵌套 <svg> 会自建视口，
    # 外层 transform 与内层 viewBox 叠加，坐标无法按预期落位。
    inner = _sanitize(inner)
    root = etree.fromstring(inner.encode(), etree.XMLParser(recover=True, huge_tree=True))
    body = "\n".join(etree.tostring(child, encoding="unicode") for child in root)
    outer = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {out_w} {out_h}" width="{out_w}" height="{out_h}">\n'
        f'<g transform="translate({x:.4f} {y:.4f}) scale({scale:.6f}) translate({-vx:.4f} {-vy:.4f})">\n'
        f'{body}\n</g>\n</svg>\n'
    )
    return outer


def structure(svg: str) -> dict:
    """结构 / 可编辑性统计。"""
    try:
        root, vb = parse(svg)
    except Exception as e:  # noqa: BLE001
        return {"parse_error": str(e)[:120]}
    counts: dict[str, int] = {}
    colors: set[str] = set()
    dashes: set[str] = set()
    widths = []
    text_chars = 0
    ids = 0
    for el in root.iter():
        tag = _tag(el)
        if not tag:
            continue
        counts[tag] = counts.get(tag, 0) + 1
        style = el.get("style") or ""
        for k in ("fill", "stroke"):
            v = el.get(k) or re.search(rf"(?:^|;)\s*{k}\s*:\s*([^;]+)", style)
            if v:
                c = (v.group(1) if hasattr(v, "group") else v).strip().lower()
                if c not in ("none", "transparent", "currentcolor", "inherit") and re.match(r"#|rgb|hsl|url", c):
                    colors.add(c)
        d = el.get("stroke-dasharray") or re.search(r"stroke-dasharray\s*:\s*([^;]+)", style)
        if d:
            dashes.add((d.group(1) if hasattr(d, "group") else d).strip())
        sw = el.get("stroke-width") or re.search(r"stroke-width\s*:\s*([\d.]+)", style)
        if sw:
            try:
                widths.append(float(sw.group(1) if hasattr(sw, "group") else sw))
            except ValueError:
                pass
        if tag in TEXT_TAGS and el.text:
            text_chars += len(el.text.strip())
        if el.get("id"):
            ids += 1
    shapes = sum(counts.get(t, 0) for t in SHAPE_TAGS)
    texts = counts.get("text", 0)
    return {
        "file_kb": round(len(svg.encode()) / 1024, 1),
        "elements": sum(v for k, v in counts.items() if k not in ("svg", "defs", "title", "desc", "g", "marker", "style")),
        "shapes": shapes,
        "by_tag": {k: v for k, v in sorted(counts.items(), key=lambda kv: -kv[1])},
        "lines": counts.get("line", 0),
        "paths": counts.get("path", 0),
        "circles": counts.get("circle", 0) + counts.get("ellipse", 0),
        "rects": counts.get("rect", 0),
        "text_elements": texts,
        "text_chars": text_chars,
        "has_image": counts.get("image", 0) > 0,
        "groups": counts.get("g", 0),
        "ids": ids,
        "colors": len(colors),
        "dash_styles": len(dashes),
        "stroke_width_min": round(min(widths), 3) if widths else None,
        "viewbox": [round(v, 2) for v in vb] if vb else None,
    }


def sample_strokes(svg: str, width: int, height: int, step_px: float = 3.0, max_points: int = 200_000) -> np.ndarray:
    """把所有线条类元素（不含文字）按弧长采样为**像素坐标**点 (N, 2)。

    svgelements 会把 <g transform> 与 viewBox 映射一起烘进几何；指定 width/height 即得像素坐标。
    """
    text = svg if isinstance(svg, str) else svg.decode()
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL)
    text = re.sub(r"url\(#[^)]*\)", "none", text)
    pts = []
    try:
        parsed = SVG.parse(io.StringIO(text), width=width, height=height)
        elements = list(parsed.elements())
    except Exception:  # noqa: BLE001
        return np.zeros((0, 2), dtype=np.float32)
    for sh in elements:
        if not isinstance(sh, Shape):
            continue
        try:
            p = Path(sh)
            for seg in p.segments():
                length = float(seg.length()) if hasattr(seg, "length") else 0.0
                n = int(max(2, min(400, np.ceil(length / step_px) + 1)))
                for i in range(n):
                    pt = seg.point(i / (n - 1))
                    pts.append((float(pt.x), float(pt.y)))
        except Exception:  # noqa: BLE001,PERF203
            continue
    arr = np.asarray(pts, dtype=np.float32)
    if len(arr) > max_points:
        arr = arr[np.linspace(0, len(arr) - 1, max_points).astype(int)]
    return arr


def texts(svg: str) -> list[str]:
    """所有 <text> 的字符串（tspan 合并）。"""
    try:
        root, _ = parse(svg)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for el in root.iter():
        if _tag(el) == "text":
            s = "".join(el.itertext()).strip()
            if s:
                out.append(s)
    return out


def render(svg: str, width: int, height: int) -> np.ndarray:
    """渲染为 RGB uint8 (H, W, 3)。先修复模型输出的重复属性等瑕疵。"""
    svg = _sanitize(svg if isinstance(svg, str) else svg.decode())
    buf = io.BytesIO()
    cairosvg.svg2png(bytestring=svg.encode() if isinstance(svg, str) else svg, write_to=buf,
                     output_width=width, output_height=height, background_color="white")
    return np.asarray(Image.open(buf).convert("RGB"))


# ---------------------------------------------------------------- 图层拆分

# SVG 常用命名色（含模型输出里常见的拼写）；用于把颜色还原成 RGB。
_NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0), "green": (0, 128, 0),
    "blue": (0, 0, 255), "yellow": (255, 255, 0), "cyan": (0, 255, 255), "aqua": (0, 255, 255),
    "magenta": (255, 0, 255), "fuchsia": (255, 0, 255), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "silver": (192, 192, 192), "maroon": (128, 0, 0),
    "olive": (128, 128, 0), "lime": (0, 255, 0), "teal": (0, 128, 128), "navy": (0, 0, 128),
    "purple": (128, 0, 128), "orange": (255, 165, 0), "brown": (165, 42, 42),
    "pink": (255, 192, 203), "gold": (255, 215, 0), "violet": (238, 130, 238),
    "indigo": (75, 0, 130), "crimson": (220, 20, 60), "salmon": (250, 128, 114),
    "beige": (245, 245, 220), "ivory": (255, 255, 240), "khaki": (240, 230, 140),
    "darkgray": (169, 169, 169), "lightgray": (211, 211, 211), "darkgrey": (169, 169, 169),
    "lightgrey": (211, 211, 211), "dimgray": (105, 105, 105), "dimgrey": (105, 105, 105),
    "whitesmoke": (245, 245, 245), "gainsboro": (220, 220, 220),
}
_STYLE_PROPS = ("fill", "stroke", "stroke-width", "color", "opacity", "fill-opacity",
                "stroke-opacity", "display", "visibility", "stroke-dasharray")
_INHERITED = ("fill", "stroke", "stroke-width", "color", "visibility")
_RESOURCE_TAGS = {"defs", "style", "symbol", "marker", "pattern", "linearGradient",
                  "radialGradient", "filter", "clipPath", "mask", "metadata", "title",
                  "desc", "font", "font-face"}
_DEFAULT_STYLE = {"fill": "#000000", "stroke": "none", "color": "#000000",
                  "stroke-width": "1", "visibility": "visible"}


def _parse_color(value: str | None) -> tuple[int, int, int] | None:
    """SVG 颜色字符串 → RGB；none / url(...) / 无法解析时返回 None。"""
    if not value:
        return None
    v = value.strip().lower()
    if v in ("none", "transparent", "inherit", "currentcolor") or v.startswith("url("):
        return None
    if v.startswith("#"):
        h = v[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h[:3])
        elif len(h) in (6, 8):
            h = h[:6]
        else:
            return None
        try:
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            return None
    m = re.match(r"rgba?\(([^)]+)\)", v)
    if m:
        parts = [p for p in re.split(r"[,\s/]+", m.group(1).strip()) if p]
        if len(parts) >= 3:
            try:
                return tuple(int(float(p.rstrip("%")) * (2.55 if p.endswith("%") else 1))
                             for p in parts[:3])  # type: ignore[return-value]
            except ValueError:
                return None
    return _NAMED_COLORS.get(v)


def _chromatic(rgb: tuple[int, int, int]) -> bool:
    """颜色是否「有彩」：只看色度 / 饱和度，换成任何配色都成立。"""
    mx, mn = max(rgb), min(rgb)
    return mx > 0 and (mx - mn) >= 18 and (mx - mn) / mx >= 0.22


def _colored_style(style: dict) -> bool:
    """元素可见的 fill / stroke 里只要有一个是彩色，就算标注层。"""
    for key in ("stroke", "fill"):
        rgb = _parse_color(style.get(key))
        if rgb and _chromatic(rgb):
            return True
    return False


def _parse_decls(text: str) -> dict:
    out: dict = {}
    for part in text.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        if k in _STYLE_PROPS and v:
            out[k] = v
    return out


def _css_rules(root) -> list[tuple[tuple[int, int, int], str, dict]]:
    """收集 ``<style>`` 里的简单选择器规则；后代选择器取最后一段。"""
    rules: list[tuple[tuple[int, int, int], str, dict]] = []
    for el in root.iter():
        if _tag(el) != "style" or not el.text:
            continue
        css = re.sub(r"/\*.*?\*/", "", el.text, flags=re.DOTALL)
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            decl = _parse_decls(body)
            if not decl:
                continue
            for one in selector.split(","):
                one = re.sub(r"::?[\w-]+(\([^)]*\))?", "", one.strip())
                one = re.split(r"[\s>+~]+", one)[-1].strip()
                if not one or one.startswith("@"):
                    continue
                spec = (one.count("#"), one.count("."), 0 if one == "*" else 1)
                rules.append((spec, one, decl))
    return rules


def _selector_match(tag: str, classes: set[str], el_id: str, sel: str) -> bool:
    if sel == "*":
        return True
    tag_part = sel.split("#")[0].split(".")[0]
    if tag_part and tag_part != tag:
        return False
    if any(c not in classes for c in re.findall(r"\.([\w-]+)", sel)):
        return False
    return all(i == el_id for i in re.findall(r"#([\w-]+)", sel))


def _element_decls(el, rules) -> dict:
    tag = _tag(el)
    classes = set((el.get("class") or "").split())
    el_id = el.get("id") or ""
    out = {p: el.get(p) for p in _STYLE_PROPS if el.get(p)}
    matched = [(spec, decl) for spec, sel, decl in rules
               if _selector_match(tag, classes, el_id, sel)]
    for _, decl in sorted(matched, key=lambda x: x[0]):
        out.update(decl)
    out.update(_parse_decls(el.get("style") or ""))
    return out


def _resolve(el, parent: dict, rules) -> dict:
    own = _element_decls(el, rules)
    style = dict(parent)
    for k in _INHERITED:
        v = own.get(k)
        if v and v.strip().lower() != "inherit":
            style[k] = v
    for k in ("fill", "stroke"):
        if str(style.get(k, "")).strip().lower() == "currentcolor":
            style[k] = style.get("color", "#000000")
    return style


def _subtree_colored(el, style: dict, rules, depth: int = 0) -> bool:
    if depth > 8:
        return _colored_style(style)
    st = _resolve(el, style, rules)
    if _tag(el) in SHAPE_TAGS or _tag(el) in TEXT_TAGS:
        return _colored_style(st)
    return any(_subtree_colored(c, st, rules, depth + 1)
               for c in el if isinstance(c.tag, str))


def _use_colored(el, style: dict, rules, idmap: dict) -> bool:
    href = el.get("{http://www.w3.org/1999/xlink}href") or el.get("href") or ""
    target = idmap.get(href[1:]) if href.startswith("#") else None
    return _subtree_colored(target, style, rules) if target is not None else _colored_style(style)


def _dashed(own: dict) -> bool:
    v = str(own.get("stroke-dasharray") or "").strip().lower()
    return bool(v) and v not in ("none", "0", "0 0")


def _expand_use(el, idmap: dict):
    """把 ``<use>`` 展开成 ``<g>``（保留 x/y/transform 与目标样式），便于按颜色拆层。

    返回 None 表示引用缺失，退回按 ``<use>`` 自身颜色归类。
    """
    href = el.get("{http://www.w3.org/1999/xlink}href") or el.get("href") or ""
    if not href.startswith("#"):
        return None
    target = idmap.get(href[1:])
    if target is None or _tag(target) in ("symbol",):
        return None
    try:
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
    except (TypeError, ValueError):
        x = y = 0.0
    holder = deepcopy(target)
    for node in holder.iter():
        if isinstance(node.tag, str):
            node.attrib.pop("id", None)
    t = holder.get("transform")
    holder.set("transform", f"translate({x} {y}) {t or ''}".strip())
    outer = etree.Element(f"{{{SVG_NS}}}g")
    for key in ("fill", "stroke", "stroke-width", "stroke-dasharray", "opacity",
                "fill-opacity", "stroke-opacity", "color", "class", "style"):
        val = el.get(key)
        if val:
            outer.set(key, val)
    if el.get("transform"):
        outer.set("transform", el.get("transform"))
    outer.append(holder)
    return outer


def _filter_node(el, layer: str, parent: dict, rules, idmap: dict, depth: int = 0):
    """按图层过滤元素；容器保留原属性（transform / class / style）与命中子节点。"""
    if depth > 200 or not isinstance(el.tag, str):
        return None
    tag = _tag(el)
    if tag in _RESOURCE_TAGS:
        return None
    own = _element_decls(el, rules)
    if str(own.get("display", "")).strip().lower() == "none":
        return None
    style = _resolve(el, parent, rules)
    if tag == "use":
        # 展开后再按被引用内容的实际颜色拆层：同一符号里可能同时有本体和标注。
        expanded = _expand_use(el, idmap)
        if expanded is not None:
            return _filter_node(expanded, layer, parent, rules, idmap, depth + 1)
        colored = _use_colored(el, style, rules, idmap)
        return deepcopy(el) if colored == (layer == "annotation") else None
    if tag in SHAPE_TAGS or tag in TEXT_TAGS or tag in ("image", "foreignObject"):
        # 文字、虚线（中心线 / 辅助线）一律算标注；其余按是否有彩判定。
        is_ann = _colored_style(style) or tag in TEXT_TAGS or _dashed(own)
        return deepcopy(el) if is_ann == (layer == "annotation") else None
    kept = [node for node in (_filter_node(c, layer, style, rules, idmap, depth + 1)
                              for c in el) if node is not None]
    if not kept:
        return None
    new = deepcopy(el)
    for child in list(new):
        new.remove(child)
    for node in kept:
        new.append(node)
    return new


def split_svg_layers(svg: str) -> tuple[str | None, str | None, dict]:
    """把一张完整 SVG 拆成「本体（中性色）/ 标注（彩色）」两张 SVG。

    以每个叶节点的**有效 fill / stroke 颜色**判定图层：低饱和 → 本体，有彩 → 标注；
    颜色可来自表现属性、``<style>`` 里的 class / 标签选择器或祖先继承，
    ``<use>`` 按被引用元素的实际颜色归类。祖先 ``<g>`` 的 transform / style
    原样保留，``<defs>`` / ``<style>`` / marker 等资源两边都复制，保证渲染结果一致。
    """
    try:
        root = etree.fromstring(_sanitize(svg).encode(),
                                etree.XMLParser(recover=True, huge_tree=True))
    except Exception as ex:  # noqa: BLE001
        return None, None, {"error": f"parse failed: {type(ex).__name__}: {ex}"[:200]}
    if root is None:
        return None, None, {"error": "parse failed"}

    rules = _css_rules(root)
    idmap = {el.get("id"): el for el in root.iter() if el.get("id")}
    # 资源可能在根级，也可能被 rebase 包进 <g>；收集所有未被嵌套的 defs / style。
    resources = [el for el in root.iter()
                 if _tag(el) in ("defs", "style") and _tag(el.getparent()) not in ("defs", "style")]
    outputs: dict[str, str | None] = {}
    counts: dict[str, int] = {}
    for layer in ("body", "annotation"):
        new = deepcopy(root)
        for child in list(new):
            new.remove(child)
        for res in resources:
            new.append(deepcopy(res))
        n = 0
        for child in root:
            node = _filter_node(child, layer, _DEFAULT_STYLE, rules, idmap)
            if node is not None:
                new.append(node)
                n += 1
        outputs[layer] = etree.tostring(new, encoding="unicode") if n else None
        counts[f"{layer}_nodes"] = n
    counts["css_rules"] = len(rules)
    return outputs["body"], outputs["annotation"], counts


# ---------------------------------------------------------------- 结果规范化

SVG_NS = "http://www.w3.org/2000/svg"
CANON_BODY = "#000000"
CANON_DIM = "#d62728"   # 标注线 / 尺寸线 / 文字
CANON_AUX = "#2ca02c"   # 中心线 / 其他辅助线


def _style_set(el, props: dict) -> None:
    """把属性写进 inline style（优先级高于 <style> 选择器），同时保留未知声明。"""
    out: dict[str, str] = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    out.update(props)
    el.set("style", ";".join(f"{k}:{v}" for k, v in out.items()))
    for k, v in props.items():
        el.set(k, v)


def _viewbox(root) -> tuple[float, float, float, float] | None:
    vb = root.get("viewBox")
    if vb:
        try:
            x, y, w, h = (float(t) for t in re.split(r"[ ,]+", vb.strip())[:4])
            return x, y, w, h
        except ValueError:
            return None
    try:
        return 0.0, 0.0, float(root.get("width")), float(root.get("height"))
    except (TypeError, ValueError):
        return None


def _hue_is_aux(rgb: tuple[int, int, int]) -> bool:
    """绿 / 青系 → 辅助线；其余（红 / 橙 / 品红 / 蓝）→ 标注线。"""
    import colorsys

    h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return s >= 0.15 and 60.0 <= h * 360.0 <= 200.0


def _mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2,
            b1 * c2 + d1 * d2, a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _parse_transform(text: str | None):
    """SVG transform 串 → 仿射矩阵 (a,b,c,d,e,f)。只用于背景块判定，精度足够。"""
    import math

    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", text or ""):
        vals = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", args)]
        if name == "translate" and vals:
            t = (1.0, 0.0, 0.0, 1.0, vals[0], vals[1] if len(vals) > 1 else 0.0)
        elif name == "scale" and vals:
            t = (vals[0], 0.0, 0.0, vals[1] if len(vals) > 1 else vals[0], 0.0, 0.0)
        elif name == "matrix" and len(vals) >= 6:
            t = tuple(vals[:6])
        elif name == "rotate" and vals:
            ang = math.radians(vals[0])
            c, s = math.cos(ang), math.sin(ang)
            t = (c, s, -s, c, 0.0, 0.0)
            if len(vals) >= 3:
                t = _mat_mul(_mat_mul((1.0, 0.0, 0.0, 1.0, vals[1], vals[2]), t),
                             (1.0, 0.0, 0.0, 1.0, -vals[1], -vals[2]))
        else:
            continue
        m = _mat_mul(m, t)
    return m


def _apply_mat(m, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _shape_bbox(el) -> tuple[float, float, float, float] | None:
    """元素自身几何的包围盒（局部坐标；用于识别整幅背景块）。"""
    tag = _tag(el)
    try:
        if tag == "rect":
            x, y = float(el.get("x", 0)), float(el.get("y", 0))
            return x, y, x + float(el.get("width", 0)), y + float(el.get("height", 0))
        if tag == "circle":
            cx, cy, r = float(el.get("cx", 0)), float(el.get("cy", 0)), float(el.get("r", 0))
            return cx - r, cy - r, cx + r, cy + r
        if tag == "ellipse":
            cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
            rx, ry = float(el.get("rx", 0)), float(el.get("ry", 0))
            return cx - rx, cy - ry, cx + rx, cy + ry
        if tag == "line":
            xs = [float(el.get("x1", 0)), float(el.get("x2", 0))]
            ys = [float(el.get("y1", 0)), float(el.get("y2", 0))]
            return min(xs), min(ys), max(xs), max(ys)
        if tag == "path":
            bb = Path(el.get("d") or "").bbox()
            return tuple(float(v) for v in bb) if bb else None
        if tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", el.get("points") or "")]
            if len(nums) >= 4:
                xs, ys = nums[0::2], nums[1::2]
                return min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError, AttributeError):
        return None
    return None


def _iter_with_matrix(el, m):
    """深度遍历，带上累计 transform。"""
    m2 = _mat_mul(m, _parse_transform(el.get("transform")))
    yield el, m2
    for child in el:
        if isinstance(child.tag, str):
            yield from _iter_with_matrix(child, m2)


def _white_background(root, vb, rules) -> set:
    """识别覆盖整幅画布的填充块（白底 / 暗底 / VTracer 背景路径）并强制成白色。"""
    if vb is None:
        return set()
    x, y, w, h = vb
    bgs: set = set()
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
        if max(xs) - min(xs) >= 0.95 * w and max(ys) - min(ys) >= 0.95 * h:
            _style_set(el, {"fill": "#ffffff", "fill-opacity": "1", "opacity": "1", "stroke": "none"})
            bgs.add(el)
            if el.getparent() is root:
                root.remove(el)
                root.insert(0, el)
    if not bgs:
        rect = etree.Element(f"{{{SVG_NS}}}rect", x=str(x), y=str(y),
                             width=str(w), height=str(h), fill="#ffffff")
        root.insert(0, rect)
        bgs.add(rect)
    return bgs


def canonicalize_svg(svg: str | None, layer: str) -> str | None:
    """把任意方案的输出统一成「白底 + 黑工件 / 红标注 / 绿辅助线」的规范配色。

    ``layer="body"``：所有可见描边 / 填充 → 黑色；
    ``layer="annotation"``：文字 → 红，其余按原始色相判断（绿青 → 绿，其余 → 红）。
    只改颜色与背景，不动几何与坐标，指标与渲染结果不受影响。
    """
    if not svg:
        return svg
    try:
        root = etree.fromstring(_sanitize(svg).encode(),
                                etree.XMLParser(recover=True, huge_tree=True))
    except Exception:  # noqa: BLE001
        return svg
    if root is None:
        return svg
    rules = _css_rules(root)
    bgs = _white_background(root, _viewbox(root), rules)

    def paint(el, st) -> None:
        tag = _tag(el)
        stroke = _parse_color(st.get("stroke"))
        fill = _parse_color(st.get("fill"))
        if layer == "body":
            if tag in TEXT_TAGS:
                _style_set(el, {"fill": CANON_BODY, "stroke": "none"})
            else:
                props = {}
                if stroke is not None:
                    props["stroke"] = CANON_BODY
                if fill is not None:
                    props["fill"] = CANON_BODY
                if props:
                    _style_set(el, props)
        elif tag in TEXT_TAGS:
            _style_set(el, {"fill": CANON_DIM, "stroke": "none"})
        else:
            color = CANON_DIM
            rgb = stroke or fill
            if rgb is not None and _hue_is_aux(rgb):
                color = CANON_AUX
            props = {}
            if stroke is not None:
                props["stroke"] = color
            if fill is not None:
                props["fill"] = color
            if props:
                _style_set(el, props)

    def walk(el, parent: dict, depth: int = 0) -> None:
        if depth > 200 or not isinstance(el.tag, str) or el in bgs:
            return
        tag = _tag(el)
        if tag in _RESOURCE_TAGS:
            return
        st = _resolve(el, parent, rules)
        if tag in SHAPE_TAGS or tag in TEXT_TAGS:
            paint(el, st)
        for child in el:
            walk(child, st, depth + 1)

    def walk_defs(el, parent: dict, depth: int = 0) -> None:
        """defs 里的图案 / 箭头 / 符号不直接绘制，但会被 fill=url(#..) / marker 引用。"""
        if depth > 40 or not isinstance(el.tag, str):
            return
        tag = _tag(el)
        if tag in ("clipPath", "mask", "filter"):
            return
        st = _resolve(el, parent, rules)
        if tag in SHAPE_TAGS or tag in TEXT_TAGS:
            paint(el, st)
        for child in el:
            walk_defs(child, st, depth + 1)

    for child in root:
        walk(child, _DEFAULT_STYLE)
    for el in root.iter():
        if _tag(el) == "defs":
            for child in el:
                walk_defs(child, _DEFAULT_STYLE)
    return etree.tostring(root, encoding="unicode")
