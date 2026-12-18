# 项目概况 — sota_real_img2cad

> 本页说明**这个项目是什么、数据怎么生成、怎么评测与复现、目录怎么组织**。
> 当前结论、两图层榜单与图像证据在根目录汇总报告：[../README.md](../README.md)。

## 1 定位

`sota_real` 系列中的 **CAD 图像提取**方向。要回答的工程问题是：

> **给一张带彩色标注的机械图纸截图，能否稳定地把它拆成「工件本体」和「标注」两个图层，并分别输出两张图？**

不要求输出完整图纸、不要求识别尺寸数值，只评**两图层分离 + 矢量化**。

## 2 任务定义

- 输入：一张 **白底 CAD** 截图（PNG），**同时**包含：
  - `body` 工件本体：中性深灰（`#1f1f1f` 一类，饱和度≈0）的零件轮廓、孔、实体边；
  - `annotation` 标注：两种彩色 —— 红（尺寸线 / 引线 / 文字）与绿（中心线 / 辅助线）。
- 输出：**两张图**（SVG，像素坐标与输入一致）：
  - `body`（工件本体，规范化后白底黑线）；
  - `annotation`（提取的标注，规范化后红 / 绿）。
- 真值：同一图纸的 `body` / `annotation` 两张图层 PNG + SVG + 二值 mask。
- 不要求：完整图纸、CAD 语义结构、尺寸数值识别。

> 2026-12-08 起输入统一为白底主题；两套公开图纸本身没有 TEXT / DIMENSION，
> 标注层 = **原生中心线 + 按真实几何合成的尺寸**（`annotation_source = synthetic+native_centerline`）。

## 3 数据

### 3.1 来源（公开）

从 4 套 **AutoCAD Mechanical 官方示例图纸** 中选 2 套用于报告（另 2 套不进入截图数据集）：

| id | 原文件 | 内容 | 图层数 |
|---|---|---|---|
| `drive_shaft` | `drive_shaft.dwg` | 传动轴多视图（宽幅、线条清晰） | 8 |
| `gripper_assembly_new` | `gripper_assembly_new.dwg` | 夹爪装配（复杂、工件与标注线大量重合） | 14 |

`data/raw/SOURCES.json` 记录 URL、SHA256、许可；源文件与最小评测集随仓库分发。
两套图都**没有图框 / 标题栏 / 明细表**（实际业务里本来就会先去掉），
过滤在 `data/sources.py::KEEP_IDS`，换图纸不需要改渲染代码。

### 3.2 两图层真值怎么来（原生几何 + 合成标注）

1. 解析 DXF，按图层把实体分成 `geometry` 与 `annotation`：
   - `AM_2 / AM_7 / AM_7N / 7 / 7A` → 中心线（绿，原生保留）；
   - 所有 `TEXT / MTEXT / ATTRIB / ATTDEF` → 标注；
   - 名称含 `border / frame / title / table / bom / 图框 / 标题 / 表格` 的版式层直接跳过；
   - `AM_4 / AM_5 / 5` 是剖切 / 细节边界等**非尺寸线**，既不算本体也不算标注，直接忽略；
   - 其余图层（`AM_0 / AM_0N / AM_3 / AM_3N / AM_8 / AM_8N / AM_9 / 0 / 3 / 3A`）→ 工件本体。
2. 两套公开示例 DWG 实测 **0 个 TEXT、0 个 DIMENSION**；如果只取原生实体，标注层只剩零星中心线。
   因此按真实几何合成一套可读标注：总体 `W / H` 尺寸、最多 4 个圆孔 `Ø` 引线、全幅 / 孔中心线，
   与原生中心线合并；`annotation_source = synthetic+native_centerline`。
3. 渲染两层：`gt/body/<id>.{svg,png}`、`gt/annotation/<id>.{svg,png}`、`gt/masks/<id>_{body,annotation}.png`。

> 真值评的是「两图层分离」，不是「尺寸数值识别」；合成标注不引入任何模型生成内容。

### 3.3 六种原始数据变体（统一白底主题）

| style | 背景 | 本体（中性） | 标注线 | 中心线 / 辅助线 |
|---|---|---|---|---|
| `white` | `#ffffff` | `#1f1f1f` | 红 `#d62728` | 绿 `#2ca02c` |
| `white_blur` | `#ffffff` | 同上 | 同上 | 同上（高斯模糊 1.2 px） |
| `white_bold` | `#ffffff` | `#000000` | 红 `#e03131` | 绿 `#2f9e44` |
| `white_soft` | `#ffffff` | `#2b2b2b` | 暗红 `#c92a2a` | 绿 `#37b24d` |
| `white_alt` | `#ffffff` | `#262626` | 橙红 `#e8590c` | 青绿 `#0ca678` |
| `white_alt2` | `#ffffff` | `#1a1a1a` | 红 `#ff4d4f` | 绿 `#51cf66` |

关键约束：**输入是白底深线**，本体始终接近纯灰、标注与辅助线用两种不同色相；
白底最接近实际 CAD 截图，也避免暗底细线在 JPEG 压缩后被打断。基础数据预览见根 [README.md §1.4](../README.md)。

真实感处理：标注层以 0.9 不透明度叠在本体上（标注线 / 中心线会与工件线重合），
再做 JPEG quality=90（4:4:4 保留色度）往返模拟截图压缩与混色；重合像素本身就是混合色，
两图层无法完全分离。结果统一由 `canonicalize_svg` 规范化成白底 / 黑本体 / 红标注 / 绿辅助线。

### 3.4 数据目录

```
data/
├── raw/                       # 公开 DWG / DXF + SOURCES.json
└── screenshots/
    ├── inputs/<style>/<id>.png          # 输入截图（本体 + 彩色标注）
    ├── gt/body/<id>.svg / .png          # 工件本体真值
    ├── gt/annotation/<id>.svg / .png    # 标注真值
    ├── gt/masks/<id>_{body,annotation}.png
    └── manifest.json
```

## 4 评测口径

所有指标在**原图像素坐标**下，先把方案输出的两张 SVG 渲染成 PNG，再与两张 GT mask 逐像素比较（容差 2 px）：

| 指标 | 定义 | 方向 |
|---|---|---|
| `body.recall` / `precision` / `f1` | 本体图层的覆盖 / 准确 / F1 | ↑ |
| `annotation.recall` / `precision` / `f1` | 标注图层的覆盖 / 准确 / F1 | ↑ |
| `combined.f1` | 两图层并集对全部墨迹的 F1 | ↑ |
| `inference_s` | CPU 纯推理（分层 + 矢量化）3 次最小值 | ↓ |

**判定规则**：新方案要在 `body.f1` 或 `annotation.f1` 上相对提升 ≥ 10%，或速度快 ≥ 2×，
且另一项不回退 > 10%，并在全部 12 张上成立。只在一个配色上更好不算。完整定义见 [io_contract.md](io_contract.md)。

## 5 流水线

```
data/screenshots/inputs/<style>/<id>.png
   │
   ├─► 方案 A：VTracer  —— 饱和度分层 → 红 / 绿标注分别矢量化
   ├─► 方案 B：Local    —— 相对色度分层（中性 / 彩色）→ 轻量清洗 → 填充矢量化
   ├─► 方案 C：jpg-dwg  —— 截图 → DXF LINE → 按原图颜色回填两图层
   ├─► 方案 D：Unlimited-SVG —— 内容框去空白 + 密度/分辨率自适应拆 2/4 块生成 → 核心区外扩拼回 + 线宽归一化 → 完整 SVG → split_svg_layers 拆层
   └─► 评估：canonicalize → render → body / annotation mask → 指标 → 两张输出图
```

- 传统方案在**像素域**用自适应分层（Otsu 油墨；中性 = 本体，彩色 = 标注）。VTracer 用
  饱和度三均值，Local 用与模糊 / 透明度无关的**背景相对色度**；Local 再按暖 / 冷通道差分
  拆尺寸线与中心线；
- jpg-dwg 走 **CAD-native**：先出 DXF，再回读 `LINE`，按原图颜色归层；
- 生成式方案先得到完整 SVG，再用 `svgtools.split_svg_layers` 在**矢量域**按元素有效
  `fill / stroke` 颜色拆层，文字 / 虚线一律归标注；
- 所有方案统一输出 `svg_body` + `svg_annotation`，并由 `canonicalize_svg` 规范成
  白底 / 黑本体 / 红标注 / 绿辅助线后再评测。

## 6 目录结构

```
sota_real_img2cad/
├── README.md                 # 汇总报告（两图层榜单 + 带图对比）
├── AGENTS.md                 # 维护手册 / 评测契约 / checklist
├── docs/
│   ├── overview.md           # 本页
│   ├── io_contract.md        # 输入 / 输出 / 坐标系 / manifest / 指标字段
│   ├── appendix/             # 未进主榜 / 未实测
│   ├── upstream/             # 上游链接 / 本地参考工程
│   ├── figures/              # 原始数据一行 + 真值矩阵 + 四种成果矩阵
│   └── metrics/raw/          # summary.json
├── methods/<name>/           # 方案自包含：method.json + adapter.py + README.md + paper/ + results/ + data/
├── data/raw/  data/screenshots/
├── src/sota_real_img2cad/
├── tests/
├── scripts/
└── weights/  third_party/    # 不入库（方案产物在各 methods/<name>/outputs/）
```

每个方案文件夹固定 `method.json + adapter.py + README.md + paper/ + results/ + data/`；
`outputs/`、`weights/` 为运行产物 / 权重目录（不入库）。

## 7 复现

```bash
uv sync --extra service --extra dev
uv pip install --python .venv/bin/python "git+https://github.com/Nisanth-sr/image-dwg"
.venv/bin/python scripts/fetch_public_dwg.py --build        # DWG → DXF → 12 张两图层数据（2 套 × 6 白底主题）
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run vtracer
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run local_clean
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run jpg_dwg
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run unlimited_svg
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main report
.venv/bin/python scripts/make_report_figures.py
.venv/bin/python -m pytest tests -q
```

## 8 相关文档

| 想了解 | 读这份 |
|---|---|
| 当前哪个方案最好、分风格指标 | [../README.md](../README.md) |
| 输入 / 输出 / manifest / 指标字段 | [io_contract.md](io_contract.md) |
| 某个方案的做法、实测、局限 | [../methods/](../methods/) |
| 未进主榜 / 未实测方案 | [appendix/](appendix/) |
| 上游链接与参考工程 | [upstream/](upstream/) |

## 9 已知限制与许可

1. **标注 = 原生中心线 + 合成尺寸**：两套图本身没有 TEXT / DIMENSION，标注层由真实几何合成；
   评的是两图层分离，不是尺寸识别。
2. **颜色先验**：所有方案都假定「本体中性、标注彩色」；阈值自适应，但先验本身仍需成立。
3. **混色与重合**：标注 0.9 透明度叠加 + JPEG 压缩使交叠处成为混合色，两图层在重合像素上天然不可完全分离。
4. **模糊变体**：高斯模糊 + JPEG 往返，未模拟透视 / 局部失焦。
5. **Unlimited-SVG**：单次生成在密集装配图（`gripper_assembly_new`）上会在 `<defs>` hatch 图元里
   自回归死循环；现按「内容框去空白 + 轮廓密度 + 核心 ≤900 px」自适应拆 2 / 4 块分别生成、
   核心区外扩拼回并归一化线宽，12/12 完整；宽图 6.0–7.8 s、密图 23.6–31.9 s，平均 18.15 s/张。
6. **VFig-4B**：已从测试与主榜移除，只保留历史结论与原因（`methods/vfig/`）。
7. **jpg-dwg**：为 P&ID 扫描件设计，DXF 输出断裂 / 抖动明显，仓库未声明 license。
8. **DWG 许可**：Autodesk 示例文件可公开下载；仓库仅内置用于报告的最小评测集，商用请确认条款。

本项目代码 MIT（[../LICENSE](../LICENSE)）。VTracer 为 MIT/Apache 双许可。
