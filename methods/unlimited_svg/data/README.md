# 数据与产物

本方案不单独复制数据；输入与产物统一由仓库的 `data/` 与 `methods/unlimited_svg/outputs/` 管理。

| 类型 | 路径 |
|---|---|
| 输入 | `data/screenshots/inputs/<style>/<id>.png`（6 种 style） |
| 本体真值 | `data/screenshots/gt/body/<id>.{png,svg}` |
| 标注真值 | `data/screenshots/gt/annotation/<id>.{png,svg}` |
| 运行产物 | `methods/unlimited_svg/outputs/svg/<style>/<id>_{body,annotation}.{svg,png}` |
| 归档指标 | `methods/unlimited_svg/results/metrics.json` |

两图层掩膜来自同一套自适应分层（`src/sota_real_img2cad/layers.py`），与 VTracer / Local 的输入完全一致。
