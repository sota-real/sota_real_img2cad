"""VFig-4B 已从主榜移除，仅保留历史结论与原因（详见同目录 README.md）。

本文件只保留方案契约所需的占位定义，不参与评测；调用 ``run`` 会直接报错。
"""

from __future__ import annotations

from sota_real_img2cad.base import MethodSpec

NAME = "vfig"


def run(*args, **kwargs):
    raise RuntimeError("VFig-4B 已移除，仅保留历史记录，见 methods/vfig/README.md")


METHOD = MethodSpec(
    name=NAME,
    title="VFig-4B（已移除）",
    kind="removed",
    run=run,
    notes="12 条中 9 条截断 / 语义重绘；2026-12-08 从测试与主榜移除",
)
