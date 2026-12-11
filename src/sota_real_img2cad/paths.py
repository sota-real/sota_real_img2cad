"""路径约定（环境变量可覆盖；默认都在项目目录下）。

- ``data/``            数据（公开矢量图纸 raw + 多风格截图 screenshots）
- ``outputs/``         运行产物（各方案 SVG、渲染 PNG、指标 JSON、对比图）
- ``weights/``         本地权重（软链 / 下载）
- ``docs/``            报告；原始指标 JSON 在 docs/metrics/raw，图在 docs/figures
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _p(env: str, default: Path) -> Path:
    return Path(os.environ.get(env, default)).expanduser()


DATA_DIR = _p("SOTA_REAL_IMG2CAD_DATA", PROJECT_ROOT / "data")
RAW_DIR = DATA_DIR / "raw"
SCREENSHOT_DIR = DATA_DIR / "screenshots"
OUTPUT_DIR = _p("SOTA_REAL_IMG2CAD_OUTPUT", PROJECT_ROOT / "outputs")
WEIGHTS_DIR = _p("SOTA_REAL_IMG2CAD_WEIGHTS", PROJECT_ROOT / "weights")
# Unlimited-SVG 本地 vLLM 服务（OpenAI 兼容）
SVG_SERVICE_URL = os.environ.get("SOTA_REAL_IMG2CAD_SVG_SERVICE", "http://127.0.0.1:10000/v1")

DOCS_DIR = PROJECT_ROOT / "docs"
DOCS_METRICS_RAW = DOCS_DIR / "metrics" / "raw"
DOCS_FIGURES = DOCS_DIR / "figures"
