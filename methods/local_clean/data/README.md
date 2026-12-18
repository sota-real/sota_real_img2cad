# 数据与产物

本方案不单独复制数据；输入与产物统一由仓库的 `data/` 与 `methods/local_clean/outputs/` 管理。

| 类型 | 路径 |
|---|---|
| 输入 | `data/screenshots/inputs/<style>/<id>.png`（6 种 style） |
| 本体真值 | `data/screenshots/gt/body/<id>.{png,svg}` + `gt/masks/<id>_body.png` |
| 标注真值 | `data/screenshots/gt/annotation/<id>.{png,svg}` + `gt/masks/<id>_annotation.png` |
| 运行产物 | `methods/local_clean/outputs/svg/<style>/<id>_{body,annotation}.{svg,png}` |
| 归档指标 | `methods/local_clean/results/metrics.json` |

数据生成与评测口径见 [docs/overview.md](../../../docs/overview.md)；
坐标 / manifest 字段见 [docs/io_contract.md](../../../docs/io_contract.md)。
