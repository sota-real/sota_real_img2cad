"""VTracer（经典彩色位图矢量化库，CPU）：颜色聚类分层 → 两图层矢量化。

流程：
1. 按颜色把输入截图分成「工件本体 / 标注」两张黑白图（见 ``sota_real_img2cad.layers.split_layers``）；
2. 分别用 VTracer 矢量化，得到 ``svg_body`` / ``svg_annotation`` 两张输出。

不识别语义（文字被描成轮廓），但像素级贴合度是参照上限。
"""

from __future__ import annotations

import re
import time

from sota_real_img2cad.base import MethodSpec
from sota_real_img2cad.layers import annotation_hue_masks, split_layers
from sota_real_img2cad.types import ExtractionResult

NAME = "vtracer"
# 标注内部两色：尺寸线红、辅助线绿（与数据集约定一致，矢量化时保留颜色）。
DIM_BGR = (38, 38, 220)
AUX_BGR = (81, 207, 81)


def convert(png: bytes, mode: str = "spline", filter_speckle: int = 4) -> str:
    import vtracer

    cfg = vtracer.Config(mode=mode, hierarchical="stacked", filter_speckle=filter_speckle)
    return vtracer.convert_bytes(png, config=cfg)


def _colored_annotation_png(dim, aux) -> bytes:
    import cv2
    import numpy as np

    out = np.full((*dim.shape, 3), 255, np.uint8)
    out[dim] = DIM_BGR
    out[aux] = AUX_BGR
    ok, buf = cv2.imencode(".png", out)
    if not ok:
        raise ValueError("PNG 编码失败")
    return buf.tobytes()


def _fix_viewbox(svg: str, width: int, height: int) -> str:
    return re.sub(r"<svg\b", '<svg viewBox="0 0 %d %d"' % (width, height), svg, count=1)


def run(png: bytes, width: int, height: int, image_id: str = "", style: str = "",
        device: str = "cpu", repeats: int = 3, **kw) -> ExtractionResult:
    times = []
    body_svg = ann_svg = ""
    info: dict = {}
    for _ in range(max(1, repeats)):
        t0 = time.perf_counter()
        body_png, _ann_png, info = split_layers(png)
        dim, aux, ainfo = annotation_hue_masks(png)
        info.update(ainfo)
        ann_color = _colored_annotation_png(dim, aux)
        body_svg = convert(body_png, **kw)
        ann_svg = convert(ann_color, **kw)
        times.append(time.perf_counter() - t0)
    body_svg = _fix_viewbox(body_svg, width, height)
    ann_svg = _fix_viewbox(ann_svg, width, height)
    best = min(times)
    return ExtractionResult(method="vtracer", image_id=image_id, style=style, width=width, height=height,
                            svg_body=body_svg, svg_annotation=ann_svg, svg=body_svg,
                            preprocess_s=0.0, inference_s=best, end_to_end_s=best,
                            extra={"repeats": len(times), "params_b": 0.0, "hardware": "CPU",
                                   "layer_split": info})


METHOD = MethodSpec(name=NAME, title="VTracer 1.0（传统 SOTA）", kind="classical", run=run,
                    notes="颜色分层 + 两层分别矢量化；标注按红 / 绿两色追踪，保留标注与辅助线区分")
