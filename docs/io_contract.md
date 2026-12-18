# IO 契约 — 两图层（工件本体 / 标注）

新增方案必须遵守本文件，否则指标不可比。

## 1 任务

- 输入：1 张**白底** PNG 截图，**同时**包含本体（中性深灰）与标注（红尺寸 / 绿中心线两种彩色）；
  截图为半透明标注叠加 + JPEG 压缩，交叠像素是混合色，按 2 px 容差评测。
- 输出：**2 张 SVG**（像素坐标与输入一致），并由 `canonicalize_svg` 统一成
  白底 / 黑本体 / 红标注 / 绿辅助线：
  - `svg_body`：工件本体；
  - `svg_annotation`：标注（尺寸 / 文字 / 引线 / 中心线）。
- 不要求：完整图纸、CAD 语义结构、尺寸数值。

## 2 坐标系与尺寸

- 输出 `viewBox="0 0 W H"`，`W/H` 与输入 PNG 完全一致；
- 所有路径坐标是**原图像素**；内部若用别的坐标，适配器里必须反变换；
- 禁止把缩放过的输出直接交给评测。

## 3 真值与数据目录

```
data/screenshots/
├── inputs/<style>/<id>.png                 # 输入
├── gt/body/<id>.svg / .png                 # 本体真值
├── gt/annotation/<id>.svg / .png           # 标注真值
├── gt/masks/<id>_body.png                  # 本体二值掩膜（0/255）
├── gt/masks/<id>_annotation.png            # 标注二值掩膜
└── manifest.json
```

`manifest.json` 每条（一个 id × style）：

| 字段 | 说明 |
|---|---|
| `id` / `style` | 样本与变体（6 种） |
| `input` / `png` | 输入截图，相对 `data/screenshots/` |
| `body_png` / `body_svg` / `body_mask` | 本体真值 |
| `annotation_png` / `annotation_svg` / `annotation_mask` | 标注真值 |
| `body_px` / `annotation_px` | 两层墨迹像素数 |
| `annotation_source` | `synthetic+native_centerline`（公开图纸无 TEXT / DIMENSION，尺寸为合成） |
| `colors` | `bg / body / annotation / centerline` |
| `blur` | 高斯模糊半径（0 表示清晰） |
| `width` / `height` | 像素尺寸 |

## 4 产物路径

```
methods/<method>/
├── method.json                        # name / display_name / status / license / ...
├── adapter.py                         # 导出 NAME / METHOD / run
├── README.md                          # 方法报告
├── paper/                             # 论文 / 上游链接
├── results/metrics.json               # 指标归档（入库）
├── data/README.md                     # 输入与产物说明
└── outputs/                           # 运行产物（不入库）
    ├── metrics.json                   # 本方案 12 条的逐条指标
    └── svg/<style>/<id>_body.{svg,png}   # 工件本体输出
                     <id>_annotation.{svg,png}  # 标注输出
docs/metrics/raw/summary.json         # 跨方案汇总
docs/figures/                         # 原始数据一行 / 真值矩阵 / 四种成果矩阵
```

## 5 指标字段

| 字段 | 方向 | 说明 |
|---|---|---|
| `body.recall` | ↑ | GT 本体被预测本体覆盖的比例 |
| `body.precision` | ↑ | 预测本体落在 GT 本体容差内的比例 |
| `body.f1` | ↑ | **本体主指标** |
| `annotation.recall` | ↑ | GT 标注被预测标注覆盖的比例 |
| `annotation.precision` | ↑ | 预测标注落在 GT 标注容差内的比例 |
| `annotation.f1` | ↑ | **标注主指标** |
| `combined.f1` | ↑ | 两图层并集对全部墨迹的 F1 |
| `inference_s` | ↓ | CPU 纯推理 3 次最小值 |

容差 2 px；阈值与实现见 `src/sota_real_img2cad/metrics/raster.py::mask_metrics`。

## 6 新增方案的最小要求

1. 建方案文件夹 `methods/<name>/`：`method.json` + `adapter.py`（导出 `NAME` / `METHOD` / `run`，按路径加载需用绝对 import），`run` 返回 `ExtractionResult(svg_body=..., svg_annotation=...)`；
2. 两张 SVG 都满足 §2 的像素坐标；
3. 像素域分层用 `sota_real_img2cad.layers::split_layers`；生成式先出完整 SVG，再用
   `svgtools.split_svg_layers` 按元素有效 `fill / stroke` 颜色拆层（文字 / 虚线归标注）；
4. 两张 SVG 保存前经过 `svgtools.canonicalize_svg`（白底 + 黑本体 + 红标注 + 绿辅助线）；
5. 补齐 `README.md` + `paper/` + `results/` + `data/README.md` 四件套，写清分层先验 / 输入输出 / 计时口径 / 失败模式 / 许可；
6. 跑全 12 条，`methods/<name>/outputs/metrics.json` 经 `report` 归档到 `methods/<name>/results/metrics.json`；
7. 更新根 `README.md` 榜单与 `docs/metrics/raw/summary.json`。
