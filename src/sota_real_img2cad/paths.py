"""统一路径约定（所有脚本、适配器、测试都从这里取路径）。

目录契约（详见 AGENTS.md §4）：
- 共享数据 ``data/``、共享文档 ``docs/``、公共代码 ``src/``；
- 每个方案一个自包含目录 ``methods/<name>/``（输出、权重、文档、代码都在里面）。

环境变量前缀 ``SOTA_REAL_IMG2CAD``：
- ``SOTA_REAL_IMG2CAD_DATA``    覆盖共享数据根目录（默认 ``<repo>/data``）；
- ``SOTA_REAL_IMG2CAD_OUTPUTS`` 覆盖各方案运行产物根目录（默认 ``methods/<name>/outputs``）；
- ``SOTA_REAL_IMG2CAD_WEIGHTS`` 覆盖各方案权重根目录（默认 ``methods/<name>/weights``）。

兼容旧代码：仍在模块级提供 ``PROJECT_ROOT`` / ``DATA_DIR`` / ``RAW_DIR`` /
``SCREENSHOT_DIR`` / ``DOCS_DIR`` / ``DOCS_METRICS_RAW`` / ``DOCS_FIGURES`` 等常量。
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_PREFIX = "SOTA_REAL_IMG2CAD"
# 方案目录 / method.json.name 必须匹配的命名规范（snake_case，可作 Python 标识符）
METHOD_NAME_PATTERN = r"^[a-z][a-z0-9_]*$"


def repo_root() -> Path:
    """仓库根目录（src/<pkg>/paths.py 往上两级）。"""
    return Path(__file__).resolve().parents[2]


def _override(name: str, default: Path) -> Path:
    value = os.environ.get(f"{ENV_PREFIX}_{name}")
    return Path(value).expanduser() if value else default


def data_dir() -> Path:
    return _override("DATA", repo_root() / "data")


def raw_dir() -> Path:
    return data_dir() / "raw"


def screenshots_dir() -> Path:
    return data_dir() / "screenshots"


def docs_dir() -> Path:
    return repo_root() / "docs"


def figures_dir() -> Path:
    return docs_dir() / "figures"


def metrics_dir() -> Path:
    return docs_dir() / "metrics" / "raw"


def methods_dir() -> Path:
    """所有方案目录的根：``methods/<name>/``。"""
    return repo_root() / "methods"


def method_dir(name: str) -> Path:
    return methods_dir() / name


def method_outputs_dir(name: str) -> Path:
    """方案运行产物目录（默认 ``methods/<name>/outputs``，已 gitignore）。"""
    return _override("OUTPUTS", methods_dir()) / name / "outputs"


def method_weights_dir(name: str) -> Path:
    """方案权重目录（默认 ``methods/<name>/weights``，已 gitignore）。"""
    return _override("WEIGHTS", methods_dir()) / name / "weights"


def method_results_dir(name: str) -> Path:
    """方案指标归档目录（默认 ``methods/<name>/results``，入库，report 的唯一输入）。"""
    return method_dir(name) / "results"


def shared_outputs_dir() -> Path:
    """跨方案共享缓存 / 中间产物目录（默认 ``<repo>/outputs``，已 gitignore）。"""
    return repo_root() / "outputs"


def weights_dir() -> Path:
    """共享权重根目录，可用环境变量覆盖（默认 ``<repo>/weights``）。"""
    return _override("WEIGHTS", repo_root() / "weights")


# 兼容旧代码的模块级常量
PROJECT_ROOT = repo_root()
DATA_DIR = data_dir()
RAW_DIR = raw_dir()
SCREENSHOT_DIR = screenshots_dir()
DOCS_DIR = docs_dir()
DOCS_METRICS_RAW = metrics_dir()
DOCS_FIGURES = figures_dir()
WEIGHTS_DIR = weights_dir()
# Unlimited-SVG 本地 vLLM 服务（OpenAI 兼容）
SVG_SERVICE_URL = os.environ.get("SOTA_REAL_IMG2CAD_SVG_SERVICE", "http://127.0.0.1:10000/v1")
