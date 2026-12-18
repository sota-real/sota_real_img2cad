# sota_real_img2cad — 图纸「工件本体 / 标注」两图层提取（2026-12-08 重构）

> `sota_real` 系列 · **CAD 图像提取** 方向。
>
> 项目概况（任务定义 / 数据生成 / 评测口径 / 复现 / 目录结构）见 [docs/overview.md](docs/overview.md)；
> 维护流程与评测契约见 [AGENTS.md](AGENTS.md)。
>
> **一句话**：输入一张**白底 CAD 截图**（深灰工件 + 红色标注 + 绿色辅助线），输出**两张图**——
> `工件本体`（白底黑线）与 `提取的标注`（红色尺寸 / 标注线 + 绿色中心线 / 辅助线）。

本机实测（2 套公开图纸 × 6 种白底主题 / 模糊变体 = 12 张）：

| method | 类型 | body F1 | annotation F1 | 推理 s/张 |
|---|---|---:|---:|---:|
| **Local 清洗** | 像素域分层 + 轮廓矢量化 | **0.9978** | **0.9995** | **0.108** |
| VTracer | 颜色聚类 + 矢量化 | 0.8479 | 0.9908 | 0.320 |
| Unlimited-SVG | 生成式 VLM（按密度拆图 → 拆层） | 0.9137 | 0.8948 | 18.152（12/12） |
| jpg-dwg | 图片 → DXF（CAD-native） | 0.7242 | 0.5220 | 0.290 |

> 只统计本机同一套 12 张数据；各层按「有该层输出」的样本求均值。
> Unlimited-SVG 12 条全部完整：按「内容包围盒 + 轮廓密度 + 分辨率」自适应拆图（稀疏宽图 2 块、密集装配图 4 块），
> 空白区域不送模型，再按核心区外扩裁剪拼回。

## 0 任务与结论

### 0.1 任务定义

| | 内容 |
|---|---|
| 输入 | 1 张 **白底 CAD 截图**（PNG）：工件本体用中性深灰，标注 / 中心线用两种彩色 |
| 输出 | **2 张图**：`body`（工件本体）+ `annotation`（标注），统一白底 / 黑本体 / 红标注 / 绿辅助线 |
| 真值 | 同一图纸的 2 张图层 PNG + 2 张二值掩膜（原生几何 + 合成标注，见 §1.2） |
| 不要求 | 不要求输出完整图纸；不要求识别尺寸数值；不要求 CAD 语义结构 |

> 每个初始图纸图像的处理后最终产物就是「工件本体」和「提取的标注」两个图层，最终成果展示为两张图片。

### 0.2 当前最优（本机实测，12 张平均）

| 产物 | 最优 | body / annotation | 次优 | 说明 |
|---|---|---|---|---|
| 工件本体 | **Local 清洗** | body F1 **0.9978** | VTracer 0.8479 | 白底深灰本体按背景相对色度分层，even-odd 填充矢量化几乎逐像素贴合 |
| 标注 | **Local 清洗** | ann F1 **0.9995** | VTracer 0.9908 | 红 / 绿两色分别取掩膜，不依赖模型是否保留颜色 |
| 生成式 | **Unlimited-SVG** | body **0.9137** / ann **0.8948**（12/12） | jpg-dwg 0.7242 / 0.5220 | 按内容框 + 轮廓密度 + 分辨率自适应拆 2 / 4 块，去空白、核心区外扩拼回、线宽归一化 |
| 图片→CAD 库 | **jpg-dwg** | body 0.7242 / ann 0.5220 | — | 2026 开源路线输出 DXF `LINE`，断线 / 抖动明显，作为 CAD-native 基线 |
| 速度（CPU） | **Local** | **0.108 s** | VTracer 0.320 s | 两者都 CPU，可离线批量 |

## 1 数据

### 1.1 来源

从 4 套 **Autodesk Mechanical 公开示例图纸** 中选 2 套进入报告；仓库内置最小评测集（源文件 + 12 张输入 + 8 张真值）：

| id | 原文件 | 内容 | DXF 图层数 |
|---|---|---|---|
| `drive_shaft` | `drive_shaft.dwg` | 传动轴多视图（宽幅、线条清晰） | 8 |
| `gripper_assembly_new` | `gripper_assembly_new.dwg` | 夹爪装配（复杂、工件与标注线大量重合） | 14 |

两套图都**没有图框 / 标题栏 / 明细表**（实际业务里本来就会先去掉），
所以评测只关注「工件本体 / 标注」本身。过滤在 `data/sources.py::KEEP_IDS`，
渲染与评测代码不含数据集专用分支。

### 1.2 两图层真值（原生几何 + 合成标注）

- **body（工件本体）**：`AM_0 / AM_0N / AM_3 / AM_3N / AM_8 / AM_8N / AM_9 / 0 / 3 / 3A` 等几何层；
- **annotation（标注）**：原生中心线 `AM_2 / AM_7 / AM_7N / 7 / 7A`（绿）
  + 合成尺寸（红）：总体 `W / H`、4 个圆孔 `Ø` 引线、全幅 / 孔中心线（绿）；
- 名称含 `border / frame / title / table / bom / 图框 / 标题 / 表格` 的版式层直接跳过；
- `AM_4 / AM_5 / 5` 是剖切 / 细节边界等**非尺寸线**（示例图里没有可用的 DIMENSION / TEXT），
  既不算本体也不算标注，直接忽略。

> 这两套公开示例 DWG 实测 **0 个 TEXT、0 个 DIMENSION**；如果只取原生实体，标注层只剩零星中心线，
> 任务不成立。因此按真实几何合成一套**正常可读的尺寸 + 中心线**（`annotation_source =
> synthetic+native_centerline`），并保证输入截图与真值使用同一套标注。合成标注不做尺寸数值识别。
> 每个样本仍有 **body / annotation 两张 GT PNG + SVG + mask**。

### 1.3 六种「原始数据」变体（统一白底主题）

| style | 背景 | 本体（中性） | 标注线 | 中心线 / 辅助线 |
|---|---|---|---|---|
| `white` | `#ffffff` | `#1f1f1f` | 红 `#d62728` | 绿 `#2ca02c` |
| `white_blur` | `#ffffff` | `#1f1f1f` | 红 | 绿（高斯模糊 1.2 px） |
| `white_bold` | `#ffffff` | `#000000` | 红 `#e03131` | 绿 `#2f9e44` |
| `white_soft` | `#ffffff` | `#2b2b2b` | 暗红 `#c92a2a` | 绿 `#37b24d` |
| `white_alt` | `#ffffff` | `#262626` | 橙红 `#e8590c` | 青绿 `#0ca678` |
| `white_alt2` | `#ffffff` | `#1a1a1a` | 红 `#ff4d4f` | 绿 `#51cf66` |

> 关键约束：**输入是白底深线**，本体始终接近纯灰（饱和度≈0），标注与辅助线用两种不同色相；
> 这样最接近实际 CAD 截图，也避免细线在 JPEG 压缩后被打断。
> 标注层以 0.9 不透明度叠在本体上，标注线 / 中心线会与工件线**重合**；
> 渲染后再做 JPEG（quality 90，4:4:4 保留色度）往返，模拟截图压缩与混色。

### 1.4 基础数据预览

原始数据只保留两套，一行排开。

![原始数据一行](docs/figures/data_row.png)

*图 1　2 套白底主题原始截图：深灰工件 + 红 / 绿两色标注，标注线与工件线有重叠。*

![两图层真值](docs/figures/gt_grid.png)

*图 2　两图层真值：上排工件本体（黑），下排标注（红尺寸线 + 绿中心线）。*

## 2 指标口径

所有指标在**原图像素坐标**下，先把方案输出的两张 SVG 渲染成 PNG，再与两张 GT mask 逐像素比较（容差 2 px）：

| 指标 | 定义 | 看什么 |
|---|---|---|
| `body.recall` | GT 本体墨迹被预测本体覆盖的比例 | 本体漏画多少 |
| `body.precision` | 预测本体墨迹落在 GT 本体容差内的比例 | 是否把标注误当本体 |
| `body.f1` | 上述两者 F1 | **工件本体主指标** |
| `annotation.recall` | GT 标注墨迹被预测标注覆盖的比例 | 标注漏提多少 |
| `annotation.precision` | 预测标注落在 GT 标注容差内的比例 | 是否把本体误当标注 |
| `annotation.f1` | 上述两者 F1 | **标注主指标** |
| `combined.f1` | 两图层并集对全部墨迹的 F1 | 完整图纸保真（参考） |
| `inference_s` | CPU 纯推理（分层 + 矢量化）3 次最小值 | 不含加载 / 截图生成 |

**判定规则**：新方案要「更好」，需在 `body.f1` 或 `annotation.f1` 上相对提升 ≥ 10%，
或速度快 ≥ 2×，且另一项不回退 > 10%。完整定义见 [docs/io_contract.md](docs/io_contract.md)。

## 3 结果

### 3.1 总体（12 张平均）

| method | body R | body P | body F1 | ann R | ann P | ann F1 | 推理 s/张 |
|---|---:|---:|---:|---:|---:|---:|---:|
| VTracer | 0.9114 | 0.8155 | 0.8479 | 0.9985 | 0.9832 | 0.9908 | 0.320 |
| **Local 清洗** | 0.9962 | 0.9993 | **0.9978** | 0.9990 | 1.0000 | **0.9995** | **0.108** |
| jpg-dwg | 0.7083 | 0.7446 | 0.7242 | 0.3866 | 0.8546 | 0.5220 | 0.290 |
| Unlimited-SVG | 0.9370 | 0.8929 | 0.9137 | 0.8947 | 0.8959 | 0.8948 | 18.152 |

> Unlimited-SVG 12 条全部完整。`drive_shaft`（宽幅稀疏图）按核心 ≤900 px 拆 2 块（7.1 s/张）；
> `gripper_assembly_new` 按轮廓密度拆 2×2 共 4 块（24–32 s/张）；空白瓦片不送模型。
> 每块按核心区外扩（核心宽×18%/3）裁剪合并，线宽归一化到 2.0 / 2.4 px。

### 3.2 分风格（body F1 / annotation F1）

| style | VTracer | Local | jpg-dwg | Unlimited-SVG |
|---|---|---|---|---|
| `white` | 0.873 / 0.993 | 0.998 / 1.000 | 0.737 / 0.503 | 0.925 / 0.907 |
| `white_blur` | 0.764 / 0.994 | 0.997 / 0.997 | 0.638 / 0.567 | 0.895 / 0.825 |
| `white_bold` | 0.875 / 0.982 | 0.998 / 1.000 | 0.756 / 0.510 | 0.888 / 0.914 |
| `white_soft` | 0.863 / 0.993 | 0.998 / 1.000 | 0.745 / 0.517 | 0.917 / 0.910 |
| `white_alt` | 0.853 / 0.993 | 0.998 / 1.000 | 0.730 / 0.538 | 0.930 / 0.911 |
| `white_alt2` | 0.858 / 0.989 | 0.998 / 1.000 | 0.739 / 0.497 | 0.927 / 0.902 |

**解读**

1. **Local 几乎逐像素贴合**：白底深灰线按「背景相对色度」分成「中性本体 / 彩色标注」，
   再用 even-odd 填充矢量化，没有模型误差；它在合成数据上接近上限，是「像素域先验」的强度基准。
2. **VTracer 标注很稳**（0.98~0.99），因为合成尺寸线更粗更连续；本体在模糊图上会
   被追踪成粘连色块，body 掉到 0.76，在复杂装配图上约 0.80。
3. **Unlimited-SVG 拆图层 + 自适应拆图 + 拼接/线宽归一化后大幅提升**
   （body 0.7764→0.9137 / ann 0.8488→0.8948，12/12，且更快 27.59→18.15 s）：恢复 `<defs>` 图案、
   展开 `<use>` 后，剖面线、直线执行器等不再丢失；原先 2 条失败是模型在密集装配图的 hatch 图元上
   自回归死循环。现在先按油墨包围盒裁掉四周空白，再按「轮廓密度 + 核心区 ≤900 px」决定拆 2 块
   （`drive_shaft` 宽图）或 2×2（`gripper_assembly_new`），空白瓦片不送模型；每块按核心区外扩
   （核心宽×18%/3）裁剪拼回，线宽归一化到 2.0 / 2.4 px（模型 1 单位线宽实际只渲染约 0.9 px）。
   瓦片变小后每块输出更短，总时延反而比单次生成低。3×3 实测更差（gripper body 0.870 / ann 0.833，
   且复现截断），已否决；「线吸附 / 坐标量化」在四方案现有输出上也实测无收益（量化会让 VTracer
   路径崩到 0.17），说明剩余误差是结构性重绘误差，不是亚像素抖动。
4. **jpg-dwg 明显不适合线图**：它面向 P&ID 扫描件，追踪出的 `LINE` 断裂、抖动，
   标注层尤其差（0.52），只作为 2026 年「图片转 CAD」库的 CAD-native 对照。
5. **模糊变体**：VTracer 本体 0.873→0.764 明显退化；Local 改用与 alpha 无关的相对色度后
   body 0.998→0.997、ann 1.000→0.997，基本不受模糊影响；Unlimited 的 body 也稳（0.925→0.895），
   但标注在模糊图上掉到 0.825（尺寸线重绘遗漏），是当前最弱的一项。

### 3.3 四种成果对比（`white_blur`）

每套图纸单独一块：行是 GT + 四种方案，列是本体 / 标注；同列共享裁剪与缩放。
两块上下拼接，宽幅图与复杂装配图各用各的行高，避免大块留白。
所有方案输出都已规范化成**白底 / 黑工件 / 红标注 / 绿辅助线**；失败单元格标「失败」。

![四种成果对比](docs/figures/result_grid.png)

*图 3　两块对比矩阵：`drive_shaft`（上）与 `gripper_assembly_new`（下），各 5 行 × 2 列。*
*选 `white_blur` 是因为四种方案在该变体上都有完整输出，便于同列比较。*

### 3.4 时间性能

| method | 硬件 | 单张均值 | 单张范围 | 计时口径 |
|---|---|---:|---|---|
| **Local 清洗** | CPU（单线程） | **0.108 s** | — | 纯推理（分层 + 矢量化），3 次最小值 |
| VTracer | CPU（单线程） | 0.320 s | — | 纯推理，3 次最小值 |
| jpg-dwg | CPU（单线程） | 0.290 s | — | 纯推理，3 次最小值 |
| Unlimited-SVG | RTX 3090 24 GB（vLLM 0.33.0） | 18.152 s | 6.0–31.9 s | 容器内请求墙钟求和：稀疏宽图 2 次请求（6.0–7.8 s），密集装配图 4 次请求（23.6–31.9 s）；含预处理，不含服务冷启动 |

> Unlimited-SVG 12 张共 36 次请求，整批墙钟 226 s（串行）。拆图后单块输入更小、输出更短
> （每块 1–3k token），2 块 / 4 块的总时延（18.15 s）反而低于单次生成整图（27.59 s）；
> 空白瓦片不送模型，可再省请求。3×3（9 块）单块更小但请求更多、且复现过 1 块截断，已否决。
> 显存峰值 20.5 GB / 24 GB，批量跑时 GPU 基本占满，暂不适合与其它任务并行。

## 4 方法

| method | 类型 | 输入 | 输出 | 关键点 |
|---|---|---|---|---|
| `vtracer` | 传统矢量化（Rust） | 截图 PNG | body SVG + annotation SVG | 饱和度分中性 / 彩色；标注按红 / 绿两色追踪，保留标注与辅助线区分 |
| `local_clean` | 传统图像处理（OpenCV） | 截图 PNG | body SVG + annotation SVG | 背景相对色度分层（模糊 / 半透明不变）→ 图框剔除 + 相对面积去噪；暖 / 冷通道差拆尺寸 / 辅助线；even-odd 填充矢量化 |
| `jpg_dwg` | 图片 → DXF（CAD-native） | 截图 PNG | DXF `LINE` → 两张 SVG | 二值化 + 自适应阈值 + 骨架化追踪；回读 DXF 后按原图颜色回填图层 |
| `unlimited_svg` | 生成式 VLM（本地 vLLM） | 原始截图 | 完整 SVG → 拆层 | 按油墨包围盒去空白；拆块数由「轮廓密度 + 核心 ≤900 px」决定（宽图 2 块 / 密图 2×2），空白瓦片跳过；核心区外扩（核心宽×18%/3）裁剪拼回，线宽归一化到 2.0 / 2.4 px；再按颜色 / 文字 / 虚线拆本体与标注 |

> 关于「2026 图片转 CAD 库」：`img2cad` 系列输出 STEP / 3D 实体，不能产出 2D 两图层；
> `pdf2dwg` / `atlisp-pdf2dwg` 实测把线图追踪成实心块；`jpg-dwg` 是当前能安装、能输出
> 2D DXF `LINE` 的开源方案，因此作为 CAD-native 代表（预期精度低，不当作最优）。

**像素域分层**：油墨判定都用 Otsu。VTracer 仍用**饱和度**一维三均值聚类
（`layers.saturation_threshold`）；Local 用**背景相对色度** `‖d−mean(d)‖/‖d‖`
（`d = bg − p`），混色 / 模糊只等比缩放 `d`、不改变比值，因此阈值与清晰度、标注不透明度无关。
标注内部再按暖 / 冷通道差分（`d_B+d_G−2·d_R`）分成尺寸线（红 / 橙）与中心线（绿 / 青），
不写死色相区间。两种方案都不使用固定 RGB 常量，换主题只需保持「本体中性、标注两色」先验。

**矢量域分层**（Unlimited-SVG）：`svgtools.split_svg_layers` 解析完整 SVG，
按每个叶节点的有效 `fill / stroke` 颜色判定中性（本体）/ 有彩（标注）；
**所有 `<text>` 与虚线一律归标注**；支持 `<style>` 选择器、祖先继承与 `<use>`。

**结果规范化**：`svgtools.canonicalize_svg` 统一输出为白底 + 黑本体 + 红标注 + 绿辅助线；
它会把覆盖整幅画布的填充块（包括 VTracer 的背景路径、生成模型自带的底色画布）识别为背景并强制白色，
因此不同底色的生成结果也能在白底评测中正确显形。

单方案细节（每个文件夹 `README.md` + `paper/` + `results/` + `data/`）：

- [VTracer](methods/vtracer/)
- [Local 清洗管线](methods/local_clean/)
- [jpg-dwg（图片→DXF）](methods/jpg_dwg/)
- [Unlimited-SVG](methods/unlimited_svg/)
- [VFig-4B（已移除，仅保留结论）](methods/vfig/)

## 5 复现

```bash
# 在仓库根目录

# 1) 环境
uv sync --extra service --extra dev
uv pip install --python .venv/bin/python "git+https://github.com/Nisanth-sr/image-dwg"

# 2) 公开 DWG → DXF → 两图层数据集（2 套 × 6 种白底主题 = 12 张）
.venv/bin/python scripts/fetch_public_dwg.py --build

# 3) CPU 方案
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run vtracer
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run local_clean
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run jpg_dwg

# 4) 生成式（需要 unlimited-svg-server 容器 healthy）
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run unlimited_svg

# 5) 汇总 + 报告图 + 测试
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main report
.venv/bin/python scripts/make_report_figures.py
.venv/bin/python -m pytest tests -q
```

## 6 代码与目录

| 路径 | 职责 |
|---|---|
| `src/sota_real_img2cad/data/dxf.py` | DXF 解析、原生图层语义归类、两图层拆分、6 种白底主题渲染 |
| `src/sota_real_img2cad/data/sources.py` | 公开图纸清单、`SCHEMES` 白底配色、`KEEP_IDS` |
| `src/sota_real_img2cad/base.py` | 公共 `MethodSpec` 与 `load_image` |
| `src/sota_real_img2cad/registry.py` | 方案发现 / `method.json` 校验 / 适配器按路径加载 |
| `src/sota_real_img2cad/paths.py` | 统一路径解析（环境变量覆盖） |
| `src/sota_real_img2cad/layers.py` | 像素域自适应分层（Otsu 油墨 + 饱和度三均值 + 红/绿色相） |
| `src/sota_real_img2cad/svgtools.py` | SVG 解析 / 渲染 / `split_svg_layers` / `canonicalize_svg` |
| `methods/<name>/` | 方案自包含目录：`method.json` + `adapter.py` + `README.md` + `paper/` + `results/` + `data/`（`outputs/`、`weights/` 不入库） |
| `methods/vtracer/adapter.py` | VTracer 两图层方案 |
| `methods/local_clean/adapter.py` | Local 清洗两图层方案 |
| `methods/jpg_dwg/adapter.py` | jpg-dwg：截图 → DXF → 两图层 SVG |
| `methods/unlimited_svg/adapter.py` | Unlimited-SVG：自适应拆图（密度 + 分辨率）/ 去空白 / 拼图 / 线宽归一化 / 拆层（vLLM 服务）；客户端脚本在 `methods/unlimited_svg/scripts/` |
| `methods/vfig/` | VFig-4B 已移除，仅留历史记录（appendix） |
| `src/sota_real_img2cad/eval/runner.py` | 两图层指标（body / annotation）+ 输出规范化 |
| `src/sota_real_img2cad/cli/main.py` | `build / run / report / info` |
| `data/screenshots/` | `inputs/<style>/` + `gt/{body,annotation,masks}/` + `manifest.json` |
| `docs/figures/` | 2 张原图 + 真值矩阵 + GT/四方案对比矩阵 |
| `docs/metrics/raw/summary.json` | 跨方案汇总指标 |

## 7 变更记录

| 日期 | 变更 |
|---|---|
| 2026-12-18 | **目录重构为方案自包含布局**：各方案迁到根级 `methods/<name>/`（`method.json` + `adapter.py` + `README.md` + `paper/` + `results/` + `data/`），`layers.py` / `base.py` / `registry.py` 归公共层，产物改写到 `methods/<name>/outputs/`；仅移动文件与适配路径，指标数字不变。遗留 `temp/`、`todo/`、`.workbuddy/` 待后续清理 |
| 2026-12-11 | **Unlimited-SVG 自适应拆图**：按内容框去空白 + 轮廓密度/分辨率自适应拆 2 / 4 块生成，核心区外扩拼回并归一化线宽。body **0.7764→0.9137**、ann **0.8488→0.8948**，平均 **27.59→18.15 s/张**，12/12 完整 |
| 2026-12-10 | **Local 矢量与分层鲁棒性修复**：矢量化从「逐轮廓描边」改为「even-odd 填充 + 细描边」，消除细线被描成内外两条平行线的双线问题，文字 / 箭头恢复实心；分层从 HSV 饱和度硬阈值改为与 alpha 无关的**背景相对色度**，暖 / 冷标注拆分改用归一化通道差；本体与标注由同一次 `ink_split` 互补产生。12 张重跑：Local body **0.9718→0.9978**、ann **0.9928→0.9995**，模糊变体 body 0.862→0.997 |
| 2026-12-08 | **任务与数据重构**：任务定为「1 张 CAD 截图 → 本体 / 标注 2 张图」；数据收敛为 2 套公开图纸 × 6 种白底变体 = 12 张；标注改为原生中心线 + 合成尺寸；新增 `jpg-dwg` 基线，移除 VFig-4B；修复 Unlimited-SVG 拆层与 16384 token 解码 |

## 8 许可与限制

1. **数据**：Autodesk 示例文件可公开下载，但不随本仓库再分发；商用请确认条款。
2. **标注 = 原生中心线 + 合成尺寸**：两套公开图纸本身 0 个 TEXT / DIMENSION，标注层由真实几何
   合成 W/H 尺寸、孔引线与中心线，评的是「两图层分离」，不是「尺寸识别」。
3. **交叠处不可完全分离**：标注以 0.9 不透明度叠在本体上，重合像素是混合色，真值也同时落在两层；
   因此 body / annotation recall 在交叠处天然有损失，指标看整体趋势。
4. **颜色先验**：所有方案都假定「本体中性、标注彩色」；阈值自适应，但先验本身仍需成立。
5. **Local 的高分**：它直接利用「中性 / 彩色」先验做像素域分层，接近该数据的上限；
   它不代表「从任意截图理解 CAD」的能力，跨到无颜色编码的图纸会退化。
6. **生成式拆层**：`split_svg_layers` 依赖模型在完整 SVG 中保留颜色 / 文字 / 虚线；
   若模型输出全黑，标注层会为空。Unlimited-SVG 的标注只还原部分元素，是模型能力瓶颈。
7. **Unlimited-SVG**：密集装配图上单次生成会在 `<defs>` hatch 图元里自回归死循环
   （60k 字符仍不闭合，8192 / 16384 / 32768 token 均复现）；现在按「内容框 + 轮廓密度 + 分辨率」
   自适应拆 2 / 4 块分别生成后拼回，12 条全部完整。代价是密集图单张 4 次请求（23.6–31.9 s）；
   拼接按「核心区外扩（核心宽×18%/3）」裁剪，跨接缝线条由两侧各延伸一段，仍可能有少量断线。
   模糊图（`white_blur`）标注只有 0.825，是当前最弱一项；线宽归一化是对重绘抖动的补偿，不改变几何。
8. **jpg-dwg**：为 P&ID 扫描件设计，DXF 输出是短线集合，断裂 / 抖动明显；仓库未声明 license。
9. **计时**：CPU 方案为纯推理；Unlimited-SVG 为容器内请求墙钟（宽图 2 次、密图 4 次求和），
   不含服务冷启动与截图生成；显存峰值 20.5 GB。

本项目代码 MIT（[LICENSE](LICENSE)）。VTracer 为 MIT/Apache 双许可；Autodesk 示例文件再分发需遵守其条款。
