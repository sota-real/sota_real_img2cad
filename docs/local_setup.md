# 本机环境与复现

## 1 Python

- 项目解释器：`.venv/bin/python`（Python 3.12.15）
- 依赖：`uv sync --extra service --extra dev`（`ml` 为可选 transformers 依赖，主榜不需要）
- 关键包：`ezdxf 1.4.5`、`vtracer 1.0.0`、`cairosvg 2.9.1`、`svgelements 1.9.6`、
  `shapely 2.2.0`、`opencv-python-headless`、`scikit-image`、`lxml`

## 2 ODA File Converter（DWG → DXF）

DWG 为闭源格式，`ezdxf` 不能直接读。本机使用 ODA File Converter：

```bash
ODA="${ODA_FILE_CONVERTER:-/path/to/ODAFileConverter}"
xvfb-run -a "$ODA" data/raw/dwg data/raw/dxf ACAD2018 DXF 0 1
```

- 无 X11 时必须 `xvfb-run -a`；否则 ODA 会尝试打开 GUI 并挂住。
- 也可用环境变量 `ODA_FILE_CONVERTER` 指向其他安装位置。
- `scripts/fetch_public_dwg.py` 已封装下载 + 转换 + 构建。

## 3 Unlimited-SVG 本地服务

部署目录（可用 `SOTA_REAL_IMG2CAD_DEPLOY_DIR` 覆盖）：`/home/hrzn/D/a_apps/docker_models_local/unlimited-svg`

```bash
UNLIMITED_SVG_DIR="${SOTA_REAL_IMG2CAD_DEPLOY_DIR:-/home/hrzn/D/a_apps/docker_models_local/unlimited-svg}"
cd "$UNLIMITED_SVG_DIR"
cp .env.example .env        # 首次
./ctl.sh up                 # 起容器（vllm/vllm-openai:v0.33.0）
./ctl.sh wait               # 等 healthy
./ctl.sh test               # 冒烟
./ctl.sh status
./ctl.sh logs
./ctl.sh stop               # 释放显存（给其它 GPU 任务）
```

- 容器名：`unlimited-svg-server`；端口 `10000`；OpenAI 兼容 `/v1`。
- 权重：Unlimited-SVG 官方权重（约 6.7 GB，MoE 0.5B 激活），按部署目录 `.env` 挂载到容器。
- 显存：RTX 3090 24 GB，`GPU_MEM_UTIL=0.8` 时整卡约 20.6 GB。
- **沙箱限制**：宿主机 Shell 访问 `127.0.0.1:10000` 会被沙箱拦截；
  推理统一走 `docker exec -i unlimited-svg-server python3 - <jobs.json>`，
  客户端脚本为 `methods/unlimited_svg/scripts/unlimited_svg_client.py`。
- 输入写到部署目录 `inputs/sota_real_img2cad/`；输出到容器 `/outputs/sota_real_img2cad/<batch>/`，
  映射到宿主机输出目录（可用 `SOTA_REAL_IMG2CAD_SVG_OUTPUT` 覆盖）。

## 4 常用命令

```bash
# 在仓库根目录

# 构建数据
.venv/bin/python scripts/fetch_public_dwg.py --build

# 跑方案
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run vtracer
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run local_clean
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run unlimited_svg

# 汇总
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main report

# 测试
.venv/bin/python -m pytest tests -q
```

## 5 显存 / 并发

- Unlimited-SVG 常驻约 20.6 GB；跑其他 GPU 方案前先 `./ctl.sh stop`。
- 服务方案逐张推理会排队；`methods/unlimited_svg/scripts/unlimited_svg_client.py` 已支持 batch + repeats。
- `eval/vram.py` 用 `nvidia-smi` 采整卡占用，不区分进程。

## 6 字体

- 系统中文字体：Noto Sans CJK、文泉驿。SVG `<text>` 指定
  `font-family="Noto Sans CJK SC, WenQuanYi Zen Hei, sans-serif"`。
- `cairosvg` 渲染中文正常；若换机器缺字体，文字会退化为方框，需在 `docs/figures` 注明。
