"""方案适配器：统一接口 ``run(image_png: bytes, width, height) -> ExtractionResult``。

每个方案一个模块，提供 ``METHOD``（MethodSpec）并在 ``REGISTRY`` 注册；新增方案只需写适配器 + 注册。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..types import ExtractionResult

RunFn = Callable[..., ExtractionResult]


@dataclass
class MethodSpec:
    name: str
    title: str
    kind: str  # classical / local / cad-native / service
    run: RunFn
    needs_gpu: bool = False
    notes: str = ""


REGISTRY: dict[str, MethodSpec] = {}


def register(spec: MethodSpec) -> MethodSpec:
    REGISTRY[spec.name] = spec
    return spec


def get_method(name: str) -> MethodSpec:
    if name not in REGISTRY:
        _load_all()
    if name not in REGISTRY:
        raise KeyError(f"未知方案 {name!r}，可用：{sorted(REGISTRY)}")
    return REGISTRY[name]


def _load_all() -> None:
    from . import jpg_dwg, local_clean, unlimited_svg, vtracer  # noqa: F401


def load_image(path: str | Path) -> tuple[bytes, int, int]:
    import io

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return buf.getvalue(), w, h
