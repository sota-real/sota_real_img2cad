"""Local 传统清洗管线（源自参考工程 ``module_cad/utils/clean.py``）。

作用：先按「中性色 = 工件本体 / 彩色 = 标注」把截图拆成两张干净图层，再分别
矢量化成 SVG。它不生成完整图纸 SVG，也不识别文字，是「非转 SVG 的图纸图像识别」
代表：先得到可用于匹配的干净图层，再按需转矢量。

通用化 / 鲁棒性处理（2026-12 优化）：
- 分层只依赖与背景的**相对色度**：``(bg − p)`` 在混色时按 alpha 等比缩放，
  方向不变，所以模糊 / 低透明度 / JPEG 压缩下仍能稳定区分中性本体与彩色标注，
  不再依赖「HSV 饱和度 > 40」这类会被模糊拉低的硬阈值；
- 标注暖 / 冷拆分用归一化通道差，不写死色相区间，换配色仍成立；
- 本体与标注由同一次 ``ink_split`` **互补**产生，两层阈值一致；
- 矢量化是「even-odd 填充 + 细描边」：线宽由掩膜本身决定，细线不会再被描成
  内外两条平行线，文字 / 箭头 / 阴影线也是实心；
- 尺寸类参数一律按图像长边 / 面积相对给出，换分辨率不需要重新调参。
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from sota_real_img2cad.base import MethodSpec
from sota_real_img2cad.types import ExtractionResult

NAME = "local_clean"
# 相对面积去噪：面积小于图像面积该比例的孤立连通域视为压缩 / 混色噪点。
DENOISE_AREA_RATIO = 2e-6
# 轮廓简化：按周长相对取，越小越贴原线（0.0004 约为原实现的 1/2）。
CONTOUR_EPS_RATIO = 4e-4
# 相对色度下限：吸收 JPEG 色度噪声；中性本体该值近似 0，彩色标注远高于它。
CHROMA_RATIO_FLOOR = 0.10
# 油墨阈值下限：吸收白底压缩噪声。
INK_FLOOR = 25
# 矢量描边宽度：填充负责粗体，细描边负责 1~2 px 细线，二者同色叠加成实心单线。
VECTOR_STROKE_WIDTH = 0.8


def _otsu(values: np.ndarray, floor: int) -> int:
    """Otsu 自适应阈值；不绑定某套配色。"""
    if values.size == 0:
        return floor
    v = np.clip(values, 0, 255).astype(np.uint8).reshape(-1, 1)
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return max(int(t), floor)


def _otsu_unit(values: np.ndarray, floor: float) -> float:
    """对 0~1 的连续量做 Otsu；返回带下限的浮点阈值。"""
    if values.size == 0:
        return float(floor)
    v = np.clip(values * 255.0, 0, 255).astype(np.uint8).reshape(-1, 1)
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return max(float(t) / 255.0, float(floor))


def _background(img: np.ndarray) -> np.ndarray:
    """边框像素逐通道中位数作为背景色（假设截图四周是背景）。"""
    h, w = img.shape[:2]
    band = max(2, int(min(h, w) * 0.02))
    border = np.concatenate([
        img[:band].reshape(-1, 3), img[-band:].reshape(-1, 3),
        img[:, :band].reshape(-1, 3), img[:, -band:].reshape(-1, 3),
    ])
    return np.median(border, axis=0)


def strip_drawing_frame(img_bin, min_frame_ratio: float = 0.5):
    """剔除贴边 ≥3 条边的细线图框，以及框内右下角的表格/标题栏网格簇。"""
    h, w = img_bin.shape[:2]
    total = float(h * w)
    margin = max(3, int(min(h, w) * 0.07))
    page = float(max(h, w))
    contours, _ = cv2.findContours(img_bin, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    frame_contours = []
    frame_boxes: list[tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if float(bw * bh) < min_frame_ratio * total:
            continue
        if bw < 0.5 * page or bh < 0.5 * page:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) > 8:
            continue
        roi_ink = float(np.count_nonzero(img_bin[y:y + bh, x:x + bw]))
        if roi_ink > 0.35 * bw * bh:
            continue
        touches = (x <= margin, y <= margin, x + bw >= w - margin, y + bh >= h - margin)
        if sum(touches) >= 3:
            frame_contours.append(contour)
            frame_boxes.append((x, y, bw, bh))
    if not frame_contours:
        return img_bin
    out = img_bin.copy()
    cv2.drawContours(out, frame_contours, -1, 0, thickness=9)
    for x, y, bw, bh in frame_boxes:
        _erase_table_clusters(out, x, y, bw, bh)
    return out


def _erase_table_clusters(img_bin, fx: int, fy: int, fw: int, fh: int) -> None:
    """擦除图框内右下区域的表格/标题栏网格簇。"""
    contours, _ = cv2.findContours(img_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    comps = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if y < fy + fh * 0.5 or y + bh > fy + fh or x < fx or x + bw > fx + fw:
            continue
        if bh > max(6, fh * 0.06):
            continue
        comps.append((x, y, bw, bh))
    if not comps:
        return
    comps.sort(key=lambda c: c[1])
    clusters: list[list[tuple[int, int, int, int]]] = [[comps[0]]]
    for comp in comps[1:]:
        ref = clusters[-1][-1]
        if abs(comp[1] - ref[1]) <= max(12, fh * 0.02):
            clusters[-1].append(comp)
        else:
            clusters.append([comp])
    erase_boxes = []
    for cluster in clusters:
        cx = min(c[0] for c in cluster)
        cy = min(c[1] for c in cluster)
        cr = max(c[0] + c[2] for c in cluster)
        cb = max(c[1] + c[3] for c in cluster)
        cw, chh = cr - cx, cb - cy
        if cw < 0.25 * fw or chh > 0.3 * fh:
            continue
        ys = sorted({c[1] for c in cluster})
        layers = 1
        for i in range(1, len(ys)):
            if ys[i] - ys[i - 1] > max(8, fh * 0.015):
                layers += 1
        if layers >= 2:
            erase_boxes.append((cx, cy, cw, chh))
    for cx, cy, cw, chh in erase_boxes:
        x0, y0 = max(cx - 4, 0), max(cy - 4, 0)
        x1 = min(cx + cw + 4, img_bin.shape[1])
        y1 = min(cy + chh + 4, img_bin.shape[0])
        img_bin[y0:y1, x0:x1] = 0


def _denoise(mask: np.ndarray, img_area: float) -> np.ndarray:
    """按**相对面积**去掉孤立噪点（JPEG 混色 / 压缩残渣），阈值与分辨率无关。"""
    num, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8)
    out = mask.copy()
    min_px = max(3, int(img_area * DENOISE_AREA_RATIO))
    for i in range(1, num):
        if stats[i, 4] < min_px:
            out[labels == i] = False
    return out


def ink_split(img_bgr) -> dict:
    """油墨二分：彩色 → 标注；中性 → 本体。阈值全部自适应。

    颜色判据用**背景相对色度**：设 ``d = bg − p``，混色 / 模糊相当于
    ``p = α·ink + (1−α)·bg``，于是 ``d = α·(bg − ink)`` 只是整体缩放，
    ``‖d − mean(d)‖ / ‖d‖`` 与 α 无关。因此同一阈值对清晰图、模糊图、
    半透明标注都成立，不需要按主题调参。

    标注内部的「暖色尺寸线 / 冷色中心线」再用归一化通道差分：
    暖色（红 / 橙 / 品红）在 ``bg − ink`` 里 R 通道差值最小，
    ``(d_B + d_G − 2·d_R)`` 为正，同样与 α 无关。
    """
    img = img_bgr.astype(np.float32)
    bg = _background(img)
    dist8 = np.clip(np.abs(img - bg).sum(axis=2) / 3.0, 0, 255)
    t_ink = _otsu(dist8, floor=INK_FLOOR)
    ink = dist8 > t_ink
    empty = np.zeros(ink.shape, bool)
    if int(ink.sum()) < 32:
        return {"ink": ink, "colored": empty, "neutral": ink,
                "dim": empty, "aux": empty,
                "ink_threshold": t_ink, "chroma_threshold": CHROMA_RATIO_FLOOR}

    d = bg[None, None, :] - img
    d_mag = np.sqrt((d * d).sum(axis=2))
    chroma = np.sqrt(((d - d.mean(axis=2, keepdims=True)) ** 2).sum(axis=2))
    rel_chroma = chroma / (d_mag + 1e-6)
    t_chroma = _otsu_unit(rel_chroma[ink], CHROMA_RATIO_FLOOR)
    colored = ink & (rel_chroma > t_chroma)
    warm = (d[:, :, 0] + d[:, :, 1] - 2.0 * d[:, :, 2]) / (np.abs(d).sum(axis=2) + 1e-6)
    return {"ink": ink, "colored": colored, "neutral": ink & ~colored,
            "dim": colored & (warm >= 0.0), "aux": colored & (warm < 0.0),
            "ink_threshold": t_ink, "chroma_threshold": float(t_chroma)}


def body_contour_extract(img_bgr) -> dict:
    """两图层拆分 + 轻量清洗，返回 body / annotation / dim / aux / orig 掩膜。

    本体 = 中性墨迹 − 图框 / 标题栏 − 相对面积噪点；标注 = 彩色墨迹，再按暖 / 冷
    拆成尺寸线与辅助线。两层来自同一次 ``ink_split``，严格互补。
    """
    h, w = img_bgr.shape[:2]
    area = float(h * w)
    split = ink_split(img_bgr)
    # 图框 / 表格 / 标题栏是中性线，属于图纸版式而非工件，先按几何规则剔除。
    stripped = strip_drawing_frame(split["neutral"].astype(np.uint8) * 255) > 0
    body = _denoise(stripped, area)
    dim = _denoise(split["dim"], area)
    aux = _denoise(split["aux"], area)
    return {"body": body.astype(np.uint8) * 255,
            "dim": dim.astype(np.uint8) * 255,
            "aux": aux.astype(np.uint8) * 255,
            "annotation": (dim | aux).astype(np.uint8) * 255,
            "orig": split["ink"].astype(np.uint8) * 255}


def _vectorize_paths(mask: np.ndarray) -> tuple[str, int]:
    """二值掩膜 → 单条 even-odd 填充路径。

    所有轮廓放进同一个 ``d``，用 ``fill-rule="evenodd"`` 处理孔洞（文字内腔、
    粗线中空）。这样粗线是实心、细线由描边补足，不会出现「沿轮廓两侧各描一条线」
    造成的双线；文字 / 箭头也保持实心。
    """
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    parts = []
    for contour in contours:
        peri = cv2.arcLength(contour, True)
        if peri < 4:
            continue
        approx = cv2.approxPolyDP(contour, max(0.5, CONTOUR_EPS_RATIO * peri), True).reshape(-1, 2)
        if len(approx) < 2:
            continue
        parts.append("M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in approx) + " Z")
    return " ".join(parts), len(parts)


def _svg(width: int, height: int, groups: list[tuple[str, str]]) -> str:
    body = "".join(
        f'<path d="{d}" fill="{color}" fill-rule="evenodd" stroke="{color}" '
        f'stroke-width="{VECTOR_STROKE_WIDTH}" stroke-linejoin="round"/>'
        for color, d in groups if d)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}">'
            f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>{body}</svg>')


def run(png: bytes, width: int, height: int, image_id: str = "", style: str = "",
        repeats: int = 3, **kw) -> ExtractionResult:
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码 PNG")
    best_t, best_layers = float("inf"), None
    for _ in range(max(1, repeats)):
        t0 = time.perf_counter()
        layers = body_contour_extract(img)
        dt = time.perf_counter() - t0
        if dt < best_t:
            best_t, best_layers = dt, layers
    body_d, body_n = _vectorize_paths(best_layers["body"])
    dim_d, dim_n = _vectorize_paths(best_layers["dim"])
    aux_d, aux_n = _vectorize_paths(best_layers["aux"])
    body_svg = _svg(width, height, [("#000000", body_d)])
    ann_svg = _svg(width, height, [("#d62728", dim_d), ("#2ca02c", aux_d)])
    body_px = int((best_layers["body"] > 0).sum())
    dim_px = int((best_layers["dim"] > 0).sum())
    aux_px = int((best_layers["aux"] > 0).sum())
    return ExtractionResult(
        method="local_clean", image_id=image_id, style=style, width=width, height=height,
        svg_body=body_svg, svg_annotation=ann_svg, svg=body_svg,
        preprocess_s=0.0, inference_s=best_t, end_to_end_s=best_t,
        extra={"body_contours": body_n, "annotation_contours": dim_n + aux_n,
               "body_px": body_px, "annotation_px": dim_px + aux_px,
               "dim_px": dim_px, "aux_px": aux_px,
               "repeats": repeats, "params_b": 0.0, "hardware": "CPU"},
    )


METHOD = MethodSpec(name=NAME, title="Local 清洗管线", kind="local",
                    run=run, notes="背景相对色度分层 + 图框剔除 + even-odd 填充矢量化")
