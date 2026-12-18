# AGENTS.md — 维护手册（给下一次接手这个项目的 AI）

> **系列**：`sota_real` 系列中的 **CAD 图像提取**方向。
>
> **这个项目是什么**：`sota_real_img2cad` 是「**带彩色标注的 CAD 截图 → 工件本体 / 标注两图层**」的长期实验台。
> 它不绑定任何模型，目标是持续维护「当前时间点两图层分离 + 矢量化最优」的方案。
>
> **你的任务**：找到比现有基线更好的方案 → 在同一套 12 张数据与口径下实测 → 更新根 README 榜单与单方案报告。
> 不做「论文数字搬运」，不写「未验证的更好」。

---

## 1 铁律

1. **产物必须是两张图**：`svg_body`（工件本体）+ `svg_annotation`（标注），坐标与输入一致。
   只输出一张完整 SVG 的方案不算完成任务。
2. **所有数字必须来自本机同数据运行**：2 套公开 DXF × 6 种变体 = 12 张，不引用论文指标。
3. **跑不通就写「未实测」**，并写清卡在哪（权重 / 服务 / 依赖 / 许可 / 网络）。不允许编造。
4. **计时口径写清楚**：CPU 纯推理（分层 + 矢量化，3 次最小值）还是端到端（含 HTTP / 加载）。
5. **比较前必须先对齐**：两个 SVG 都 `viewBox="0 0 W H"`，渲染后与 GT mask 逐像素比；容差 2 px。
6. **数据合规**：只用公开可下载图纸；`data/raw/SOURCES.json` 记录 URL / SHA256 / 许可。
7. **不破坏已验证结论**：改代码后跑 `pytest tests -q`、`run vtracer`、`report`，确认数字没漂。
8. **不擅自改历史证据**：`methods/*/results/metrics.json` 与根 README 的数字要一致；
   重跑后在 README §变更记录写一行。

---

## 2 项目地图

| 路径 | 职责 |
|---|---|
| `README.md` | **汇总报告（主文档）**：两图层榜单、分风格指标、带图对比 |
| `docs/overview.md` | **项目概况**：任务定义 / 数据生成 / 6 种变体 / 评测口径 / 复现 |
| `docs/io_contract.md` | **契约**：输入 / 两张输出 / 坐标 / manifest / 指标字段 |
| `methods/<name>/` | 每个方案一个自包含文件夹：`method.json` + `adapter.py` + `README.md` + `paper/` + `results/` + `data/`（`outputs/`、`weights/` 不入库） |
| `docs/appendix/` | 未进主榜 / 未实测方案 |
| `docs/upstream/` | 上游链接 / 本地参考工程 |
| `docs/figures/` | 原始数据一行 + 真值矩阵 + 四种成果矩阵 |
| `docs/metrics/raw/` | 跨方案汇总指标 `summary.json` |
| `src/.../data/dxf.py` | DXF 解析、原生图层语义归类、两图层拆分、6 种白底主题渲染 |
| `src/.../data/sources.py` | 公开图纸清单、`SCHEMES` 白底配色 |
| `src/.../layers.py` | 中性 / 彩色分层（饱和度）+ 标注红 / 绿色相拆分 |
| `src/.../base.py` | 公共 `MethodSpec` 与 `load_image` |
| `src/.../registry.py` | 方案发现 / `method.json` 校验 / 适配器按路径加载 |
| `src/.../paths.py` | 统一路径解析（环境变量覆盖） |
| `methods/vtracer/adapter.py` | VTracer 两图层方案 |
| `methods/local_clean/adapter.py` | Local 清洗两图层方案 |
| `methods/jpg_dwg/adapter.py` | jpg-dwg：图片 → DXF → 两图层 SVG |
| `methods/unlimited_svg/adapter.py` | Unlimited-SVG 两图层方案（vLLM）；客户端脚本在 `methods/unlimited_svg/scripts/` |
| `methods/vfig/` | VFig-4B（已移除，appendix，仅留历史记录） |
| `src/.../eval/runner.py` | 两图层指标（body / annotation） |
| `src/.../cli/main.py` | `build / run / report / info` |
| `scripts/fetch_public_dwg.py` | 公开 DWG → DXF → 12 张两图层数据（`KEEP_IDS` 过滤 2 套） |
| `scripts/make_report_figures.py` | 生成 `docs/figures/` 紧凑矩阵图 |
| `data/screenshots/` | `inputs/<style>/` + `gt/{body,annotation,masks}/` + `manifest.json` |
| `methods/<name>/outputs/` `methods/<name>/weights/` `weights/` `third_party/` | 运行产物 / 权重 / 第三方源码（不入库，`weights/` 为共享权重） |

---

## 3 标准流程（接入一个新方案）

```bash
# 0) 看现状
cat README.md; cat docs/overview.md; cat docs/io_contract.md

# 1) 确认数据存在（2 套 × 6 变体 = 12 条）
python - <<'PY'
import json; m=json.load(open('data/screenshots/manifest.json')); print(len(m))
PY

# 2) 建方案文件夹 methods/<name>/：
#    - method.json（name / display_name / stage / status / license / paper / adapter）
#    - adapter.py：导出 NAME / METHOD（MethodSpec）/ run
#      · 输入 png bytes / width / height
#      · 返回 ExtractionResult(svg_body=..., svg_annotation=...)
#      · 像素域分层复用 sota_real_img2cad.layers::split_layers
#      · 生成式完整 SVG 拆层用 svgtools.split_svg_layers
#    - adapter.py 用绝对 import（按路径加载）

# 3) 跑全 12 条
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run <name>

# 4) 汇总（写 methods/<name>/results/metrics.json 与 docs/metrics/raw/summary.json）
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main report

# 5) 写 methods/<name>/README.md（并建 paper/ results/ data/），更新根 README 榜单
#    进前二 → 主榜（status=leaderboard）；否则 → status=appendix 保留记录

# 6) 重生成报告图 + 测试
.venv/bin/python scripts/make_report_figures.py
.venv/bin/python -m pytest tests -q
```

**最小验证**：`pytest tests` 全绿、`run vtracer` 复现 body F1 ≈ 0.848 / annotation F1 ≈ 0.991、
`report` 能生成 `summary.json`、`make_report_figures.py` 能出紧凑矩阵图。

### 新增一种数据变体

1. 在 `data/sources.py::SCHEMES` 加配色（本体必须中性、标注必须彩色，或至少可区分）；
2. `build` 重跑，确认 `manifest.json` 多出 2 条；
3. 用 `vtracer` 快速跑一遍，确认两图层 F1 没有异常；
4. 更新 README 数据表与分风格表。

---

## 4 目录与命名契约

### 4.1 方案文件夹（强制）

```
methods/<name>/
├── method.json   # name / display_name / stage / status / license / paper / adapter
├── adapter.py    # 导出 NAME / METHOD（MethodSpec）/ run
├── README.md     # 方法 / 实测 / 优缺点 / 适用 / 复现 / 已知问题
├── paper/        # 论文 PDF + README（出处 / 链接 / 许可）
├── results/      # metrics.json + README（分风格数字 / 失败样本）
├── data/         # README（输入 + outputs 产物路径）
├── outputs/      # 运行产物（不入库）
└── weights/      # 方案权重（不入库）
```

新增方案只需建一个目录；`registry.py` 会按 `method.json` 自动发现（`_` 开头的目录跳过）。

### 4.2 图表命名

| 文件 | 含义 |
|---|---|
| `docs/figures/data_row.png` | 原始数据一行：2 套输入截图 |
| `docs/figures/gt_grid.png` | 两图层真值矩阵：GT 本体 / GT 标注 |
| `docs/figures/result_grid.png` | 四种成果矩阵：VTracer / Local 的本体 + 标注 |
| `data/screenshots/inputs/<style>/<id>.png` | 6 种变体输入 |
| `methods/<method>/outputs/svg/<style>/<id>_{body,annotation}.{svg,png}` | 方案两张输出 |

### 4.3 指标命名

- `body.recall / precision / f1`、`annotation.recall / precision / f1`、`combined.f1`、`inference_s`；
- 方向：F1 / recall / precision 越大越好，`inference_s` 越小越好。

---

## 5 评测契约（判定「更好」的唯一标准）

每次实验必须报全：

| 维度 | 指标 | 备注 |
|---|---|---|
| 本体精度 | `body.recall / precision / f1` | 主指标之一 |
| 标注精度 | `annotation.recall / precision / f1` | 主指标之一 |
| 完整度 | `combined.f1` | 参考，不单独用于排名 |
| 速度 | `inference_s`（CPU，3 次最小值） | 服务方案标端到端 |
| 分风格 | 6 种 style 各自 body/annotation F1 | 必须给，不能只给平均 |
| 失败模式 | 哪种 style / 样本崩溃或退化 | 写具体 id 与现象 |
| 许可 | 代码 + 权重 + 数据 | 商用限制必须写 |

**判定规则**：新方案要「更好」，必须满足

1. `body.f1` 或 `annotation.f1` 相对提升 ≥ 10%，或速度快 ≥ 2×；
2. 另一项不回退 > 10%；
3. 在全部 12 条上成立（至少不能在模糊图上崩）。

只在一个配色上更好、或只输出一张完整 SVG 的方案，不能进主榜。

---

## 6 当前基线（2026-12-11）

| 维度 | 当前最优 | 数值 |
|---|---|---|
| 两图层整体 | Local | body **0.9978** / ann **0.9995** |
| 传统矢量化 | VTracer | body 0.8479 / ann 0.9908 |
| 生成式最好 | Unlimited-SVG | body 0.9137 / ann 0.8948（12/12，18.15 s；内容框去空白 + 密度/分辨率自适应拆 2/4 块 + 线宽归一化） |
| 图片→CAD 库 | jpg-dwg | body 0.7242 / ann 0.5220（CAD-native 对照） |
| 速度 | Local | 0.108 s（VTracer 0.320 s） |

已移除：VFig-4B（12 条 9 条截断 / 语义重绘，见 `methods/vfig/README.md`）。

不要覆盖这张表的历史结论，只在有新证据时修改，并在根 `README.md §7 变更记录` 写一行。

---

## 7 常见坑

| 坑 | 说明 |
|---|---|
| 输出一张完整 SVG | 新任务要求两张图；生成式先出完整 SVG，再用 `split_svg_layers` 拆 `svg_body` / `svg_annotation` |
| 拿 GT 颜色当输入 | 分层只能用像素信息（饱和度 / 色相 / 亮度），不能读 manifest 的 `colors` |
| 分层把压缩噪声当标注 | 用饱和度而不是原始色度；浅色 / 深灰本体在 JPEG 压缩后都会有微弱偏色，阈值有下限 |
| 本体彩色 | 当前数据本体中性；若改数据，先确认「中性 = 本体」先验还成立 |
| 生成模型自带底色画布 | 生成式输出可能自带整幅底色 rect / path；`canonicalize_svg` 会按累计 transform 识别并强制白底 |
| 只报平均 | 必须报 6 种 style；模糊图与复杂装配图是分水岭 |
| 坐标没对齐 | 两张 SVG 都必须 `viewBox="0 0 W H"` |
| 图断链 | 移动文档后跑链接检查 |
| 擅自改历史 | 旧结论只修链接，不改数字 |

---

## 8 交付 checklist（一轮实验结束）

- [ ] `README.md`：两图层结论、总体 / 分风格表、数据预览、输出对比图、复现
- [ ] `docs/overview.md`：任务 / 数据生成 / 6 种变体 / 评测口径 / 目录
- [ ] `docs/io_contract.md`：两张输出 / manifest / 指标字段
- [ ] `methods/<name>/`：四件套齐全，`results/metrics.json` 已归档
- [ ] `docs/metrics/raw/summary.json` 与 README 数字一致
- [ ] `docs/figures/`：`data_row.png` + `gt_grid.png` + `result_grid.png`，README 已引用
- [ ] `pytest tests -q` 全绿
- [ ] 没有保密数据 / 未公开权重进入仓库
