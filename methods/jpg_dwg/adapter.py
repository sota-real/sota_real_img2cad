"""jpg-dwg（图片 → DXF，CAD-native 基线）。

2026 年开源的「图片转 CAD」路线大多直接输出 DXF/DWG。这里选 ``jpg-dwg``
（GitHub: Nisanth-sr/image-dwg；``pip install "git+https://github.com/Nisanth-sr/image-dwg"``）：
它把扫描图二值化、去噪、骨架化后追踪成 DXF ``LINE`` 实体，坐标即像素。

流程：
1. 调 ``jpg-dwg`` 把截图转成 DXF（暗底用 ``--no-invert``，关闭去斜）；
2. 用 ezdxf 读回 ``LINE``；
3. 每条线回到原截图采样颜色：中性 → 工件本体，绿青 → 辅助线，其余彩色 → 标注；
4. 拼出 body / annotation 两张像素坐标 SVG（配色由 runner 统一规范化）。

预期精度低于像素域方案：它是为 P&ID 扫描件设计的通用追踪器，会断线、丢小结构，
这里作为「2026 年图片转 CAD 库」的真实对照，而不是候选最优。
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import ezdxf
import numpy as np

from sota_real_img2cad.base import MethodSpec
from sota_real_img2cad.layers import AUX_HUE_RANGE
from sota_real_img2cad.types import ExtractionResult

NAME = "jpg_dwg"
NEUTRAL_CHROMA = 22
DIM_COLOR = "#d62728"
AUX_COLOR = "#2ca02c"
BODY_COLOR = "#000000"


def _bg_color(img: np.ndarray) -> np.ndarray:
    band = max(2, int(min(img.shape[:2]) * 0.02))
    border = np.concatenate([
        img[:band].reshape(-1, 3), img[-band:].reshape(-1, 3),
        img[:, :band].reshape(-1, 3), img[:, -band:].reshape(-1, 3),
    ])
    return np.median(border, axis=0)


def _classify(img: np.ndarray, bg: np.ndarray, p1, p2) -> str | None:
    """沿线段采样，取离背景最远的像素判色：body / dim / aux / None。"""
    h, w = img.shape[:2]
    best, best_d = None, -1.0
    for i in range(12):
        t = i / 11
        x = int(round(p1[0] + (p2[0] - p1[0]) * t))
        y = int(round(p1[1] + (p2[1] - p1[1]) * t))
        if not (0 <= x < w and 0 <= y < h):
            continue
        patch = img[max(0, y - 1):y + 2, max(0, x - 1):x + 2].reshape(-1, 3).astype(np.int32)
        d = np.abs(patch - bg).sum(axis=1)
        j = int(d.argmax())
        if d[j] > best_d:
            best_d, best = float(d[j]), patch[j]
    if best is None or best_d < 18:
        return None
    b, g, r = (int(v) for v in best)
    chroma = max(b, g, r) - min(b, g, r)
    if chroma <= NEUTRAL_CHROMA:
        return "body"
    hue = int(cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0, 0])
    return "aux" if AUX_HUE_RANGE[0] <= hue <= AUX_HUE_RANGE[1] else "dim"


def _cmd() -> list[str]:
    """优先用当前解释器执行 jpg_dwg 模块（避免 venv 脚本 shebang 失效）；否则回退 PATH / venv 脚本。"""
    if importlib.util.find_spec("jpg_dwg") is not None:
        return [sys.executable, "-m", "jpg_dwg"]
    return [shutil.which("jpg-dwg") or str(Path(sys.executable).with_name("jpg-dwg"))]


def _svg(width: int, height: int, groups: dict[str, list[str]]) -> str:
    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>']
    for color, lines in (("body", groups["body"]), ("dim", groups["dim"]), ("aux", groups["aux"])):
        if not lines:
            continue
        stroke = {"body": BODY_COLOR, "dim": DIM_COLOR, "aux": AUX_COLOR}[color]
        parts.append(f'<g stroke="{stroke}" stroke-width="1.2" fill="none">')
        parts.extend(lines)
        parts.append("</g>")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}">' + "".join(parts) + "</svg>")


def run(png: bytes, width: int, height: int, image_id: str = "", style: str = "", **_: object):
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码 PNG")
    bg = _bg_color(img)
    groups: dict[str, list[str]] = {"body": [], "dim": [], "aux": []}
    n_lines = 0
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "input.png", Path(tmp) / "out.dxf"
        src.write_bytes(png)
        t0 = time.perf_counter()
        proc = subprocess.run(
            [*_cmd(), str(src), "-o", str(out), "--no-deskew", "--no-invert", "--adaptive"],
            capture_output=True, text=True)
        inference = time.perf_counter() - t0
        if proc.returncode != 0 or not out.is_file():
            raise RuntimeError(f"jpg-dwg 失败：{proc.stderr[-400:] or proc.stdout[-400:]}")
        doc = ezdxf.readfile(out)
        for e in doc.modelspace():
            if e.dxftype() != "LINE":
                continue
            x1, y1 = float(e.dxf.start.x), float(e.dxf.start.y)
            x2, y2 = float(e.dxf.end.x), float(e.dxf.end.y)
            # DXF 为 y-up，截图坐标 y-down
            p1 = (x1, height - y1)
            p2 = (x2, height - y2)
            kind = _classify(img, bg, p1, p2)
            if kind is None:
                continue
            groups[kind].append(
                f'<line x1="{p1[0]:.1f}" y1="{p1[1]:.1f}" x2="{p2[0]:.1f}" y2="{p2[1]:.1f}"/>')
            n_lines += 1
    if n_lines == 0:
        raise RuntimeError("jpg-dwg 未输出可用 LINE")
    body_svg = _svg(width, height, {"body": groups["body"], "dim": [], "aux": []})
    ann_svg = _svg(width, height, {"body": [], "dim": groups["dim"], "aux": groups["aux"]})
    return ExtractionResult(
        method="jpg_dwg", image_id=image_id, style=style, width=width, height=height,
        svg_body=body_svg, svg_annotation=ann_svg, svg=body_svg,
        preprocess_s=0.0, inference_s=inference, end_to_end_s=inference,
        extra={"lines": n_lines, "body_lines": len(groups["body"]),
               "dim_lines": len(groups["dim"]), "aux_lines": len(groups["aux"]),
               "params_b": 0.0, "hardware": "CPU", "license": "见 GitHub 仓库（未声明）"},
    )


METHOD = MethodSpec(name=NAME, title="jpg-dwg（图片→DXF）", kind="cad-native", run=run,
                    notes="2026 开源图片转 CAD：二值化 + 骨架化追踪成 DXF LINE，按原图颜色回填两图层")
