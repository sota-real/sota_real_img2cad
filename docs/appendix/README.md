# 附录 — 未进主榜 / 未实测方案

主榜只保留按用途的前两名；以下方案保留完整记录，不进主榜。

| 方案 | 状态 | 原因 | 记录 |
|---|---|---|---|
| **VFig-4B** | 已移除 | 12 条中 9 条截断，成功样本 body 0.2408 / ann 0.1987，且是语义重绘；2026-12-08 从测试与主榜移除 | [methods/vfig/](../../methods/vfig/) |
| **Potrace** | 未实测 | 传统二值矢量化经典基线；需先二值化，无彩色/文字 | 候选；若接入，作为 VTracer 的传统对照 |
| **autotrace** | 未实测 | 维护弱、依赖重 | 候选 |
| **Scan2CAD / AutoCAD Raster Design** | 未实测 | 商业闭源，许可/价格不适合本实验台 | 仅作工业界参照 |
| **Wikimedia SVG 数据集** | 已归档 | 13 张公开矢量图纸 × 4 风格 = 52 张；原计划主数据，后改用真实 DWG/DXF | 已移出仓库，不随仓库分发 |

## VFig-4B 补充说明（已移除）

- 权重：`XunmeiLiu/VFIG-4B`（CC-BY-4.0），约 17 GB（bf16）
- 代码：`https://github.com/RAIVNLab/VFig`
- 提示词：`Convert this figure into valid SVG code.`；贪心；`max_new_tokens=8192`
- 结论：像素级 F1 远低于传统方案，且大量截断；已从代码、产物与主榜移除，
  只保留 [methods/vfig/README.md](../../methods/vfig/README.md) 的历史数字与原因。
