"""方案发现与加载：扫描 ``methods/*/method.json``，校验契约，按路径加载 adapter。

新增方案 = 在 ``methods/<name>/`` 建 ``method.json`` + ``adapter.py``；
删除方案 = 删掉 ``methods/<name>/``。不需要维护中央注册表。
"""

from __future__ import annotations

import importlib.util
import json
import re
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from .base import MethodSpec
from .paths import METHOD_NAME_PATTERN, methods_dir

VALID_STATUS = ("leaderboard", "candidate", "appendix")
REQUIRED_FIELDS = ("name", "display_name", "status", "license")
_NAME_RE = re.compile(METHOD_NAME_PATTERN)


@dataclass(frozen=True)
class MethodInfo:
    """一个方案目录的元数据（来自 ``methods/<name>/method.json``）。"""

    name: str
    display_name: str
    stage: str
    status: str
    license: str
    paper: str
    adapter: str
    path: Path


def validate_method_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"方案名必须是 snake_case（{METHOD_NAME_PATTERN}），收到: {name!r}")
    return name


def load_manifest(method_path: Path) -> MethodInfo:
    """读取并校验单个方案目录的 ``method.json``。"""
    manifest = method_path / "method.json"
    if not manifest.is_file():
        raise ValueError(f"缺少 method.json: {manifest}")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED_FIELDS if not meta.get(key)]
    if missing:
        raise ValueError(f"{manifest} 缺少必填字段: {', '.join(missing)}")
    name = validate_method_name(meta["name"])
    if name != method_path.name:
        raise ValueError(f"{manifest} 的 name={name!r} 与目录名 {method_path.name!r} 不一致")
    status = meta["status"]
    if status not in VALID_STATUS:
        raise ValueError(f"{manifest} 的 status={status!r}，可选: {', '.join(VALID_STATUS)}")
    adapter = meta.get("adapter", "adapter.py")
    if not (method_path / adapter).is_file():
        raise ValueError(f"{manifest} 声明的 adapter 不存在: {method_path / adapter}")
    return MethodInfo(
        name=name,
        display_name=meta["display_name"],
        stage=meta.get("stage", "main"),
        status=status,
        license=meta["license"],
        paper=meta.get("paper", ""),
        adapter=adapter,
        path=method_path,
    )


def iter_method_paths(root: Path | None = None) -> list[Path]:
    """列出 ``root`` 下的方案目录（跳过 ``_template`` 等以下划线开头的目录）。"""
    base = root or methods_dir()
    if not base.is_dir():
        return []
    return [
        path
        for path in sorted(base.iterdir())
        if path.is_dir() and not path.name.startswith("_") and (path / "method.json").is_file()
    ]


def list_methods(root: Path | None = None) -> list[MethodInfo]:
    """列出全部合法方案；非法的 manifest 会抛 ValueError（尽早暴露契约问题）。"""
    return [load_manifest(path) for path in iter_method_paths(root)]


def get_method(name: str, root: Path | None = None) -> MethodInfo:
    for info in list_methods(root):
        if info.name == name:
            return info
    raise KeyError(f"未知方案 {name!r}；可选: {', '.join(m.name for m in list_methods(root)) or '（无）'}")


def load_adapter(name: str, root: Path | None = None) -> ModuleType:
    """按文件路径加载 ``methods/<name>/adapter.py``（不要求 methods/ 是 Python 包）。"""
    info = get_method(name, root)
    adapter_path = info.path / info.adapter
    module_name = f"sota_real_methods_{info.name}"
    spec = importlib.util.spec_from_file_location(module_name, adapter_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载适配器: {adapter_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_spec(name: str, root: Path | None = None) -> MethodSpec:
    """加载方案 adapter 并返回其 ``METHOD``（MethodSpec）。"""
    module = load_adapter(name, root)
    spec = getattr(module, "METHOD", None)
    if not isinstance(spec, MethodSpec):
        raise TypeError(f"methods/{name}/adapter.py 缺少 MethodSpec 类型的 METHOD")
    return spec


def list_specs(root: Path | None = None) -> list[MethodSpec]:
    return [get_spec(info.name, root) for info in list_methods(root)]


def collect_metrics(root: Path | None = None) -> dict[str, Any]:
    """汇总各方案 ``methods/<name>/results/metrics.json``（缺失则跳过）。"""
    methods: dict[str, Any] = {}
    for path in iter_method_paths(root):
        try:
            info = load_manifest(path)
        except ValueError:
            continue
        metrics_file = path / "results" / "metrics.json"
        if metrics_file.is_file():
            methods[info.name] = json.loads(metrics_file.read_text(encoding="utf-8"))
    return methods
