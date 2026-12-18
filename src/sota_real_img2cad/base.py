"""方案适配器公共接口与图像工具。

每个方案目录 ``methods/<name>/adapter.py`` 暴露：
- ``NAME``：方案名（与目录名一致，snake_case）；
- ``METHOD``：``MethodSpec``（title / kind / run / needs_gpu / notes）；
- ``run(image_png: bytes, width, height, ...) -> ExtractionResult``。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .types import ExtractionResult

RunFn = Callable[..., ExtractionResult]


@dataclass
class MethodSpec:
    name: str
    title: str
    kind: str  # classical / local / cad-native / service
    run: RunFn
    needs_gpu: bool = False
    notes: str = ""


def load_image(path: str | Path) -> tuple[bytes, int, int]:
    import io

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return buf.getvalue(), w, h
