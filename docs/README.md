# 文档索引

根目录 [README.md](../README.md) 是**汇总报告**（两图层结论 + 分风格指标 + 带图对比）。
本目录放项目概况与跨方案文档；每个方案的文件夹在根级 `methods/`。

| 文档 | 内容 |
|---|---|
| [../README.md](../README.md) | **汇总报告**：工件本体 / 标注两图层榜单、分风格结果、原始数据与四种成果对比图 |
| [overview.md](overview.md) | **项目概况**：任务定义、数据生成（原生几何 + 合成标注）、6 种白底主题、评测口径、复现、目录结构 |
| [io_contract.md](io_contract.md) | 输入 / 输出 / 坐标系 / manifest / 指标字段 / 产物路径 |
| [../methods/vtracer/](../methods/vtracer/) | 饱和度分层 + 两图层矢量化 |
| [../methods/local_clean/](../methods/local_clean/) | 中性 / 彩色直接分层 + 轻量清洗（本体 / 标注最优、最快） |
| [../methods/jpg_dwg/](../methods/jpg_dwg/) | 图片 → DXF（CAD-native 基线） |
| [../methods/unlimited_svg/](../methods/unlimited_svg/) | 生成式 VLM：轮廓密度门控（密集拆图 / 稀疏单次）→ SVG 拆层 |
| [../methods/vfig/](../methods/vfig/) | 已移除，仅保留历史结论与原 因 |
| [appendix/README.md](appendix/README.md) | 未进主榜 / 未实测方案 |
| [upstream/README.md](upstream/README.md) | 上游链接与本地参考工程 |
| [references.md](references.md) / [references.bib](references.bib) | 引用 |
| [metrics/raw/](metrics/raw/) | 跨方案汇总指标（`summary.json`） |
| [figures/](figures/) | 原始数据一行 + 两图层真值矩阵 + 四种成果矩阵 |

维护规则与评测契约见根目录 [AGENTS.md](../AGENTS.md)。
