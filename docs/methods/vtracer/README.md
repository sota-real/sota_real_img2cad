# VTracer — 饱和度分层 + 两图层矢量化

> **一句话**：传统矢量化的参照。按「本体中性 / 标注彩色」把输入拆成两层，
> 标注层再按色相拆成红（尺寸 / 引文）与绿（中心线），分别用 VTracer 矢量化。

| | |
|---|---|
| 方案 | VTracer 1.0（Rust 库，MIT/Apache） |
| 类型 | 传统位图 → 矢量（非学习） |
| 输入 | 白底截图 PNG（深灰本体 + 红 / 绿标注） |
| 输出 | `svg_body` + `svg_annotation` |
| 适配器 | `src/sota_real_img2cad/methods/vtracer.py` |
| 分层 | `src/sota_real_img2cad/methods/_layers.py` |

## 方法

1. **分层**：估计背景色，取油墨；亮度用 Otsu，中性 / 彩色用**饱和度**一维三均值聚类
   （下限 40，吸收 JPEG 在浅色本体上的偏色）。中性 → `body`，彩色 → `annotation`。
2. **标注内部再分色**：彩色掩膜按色相拆成红（尺寸 / 引文）与绿青（中心线），
   渲染成红 / 绿两色 PNG 后一次追踪，保留两类的颜色区分。
3. **矢量化**：`spline`，`filter_speckle=4`；`viewBox` 改成输入像素尺寸。
4. **规范化**：交给 `runner` 统一成白底 / 黑本体 / 红标注 / 绿辅助线。
5. **计时**：分层 + 两次矢量化，CPU，3 次取最小值。

## 实测（2 套 × 6 变体 = 12 张）

| style | body F1 | annotation F1 |
|---|---:|---:|
| `white` | 0.873 | 0.993 |
| `white_blur` | 0.764 | 0.994 |
| `white_bold` | 0.875 | 0.982 |
| `white_soft` | 0.863 | 0.993 |
| `white_alt` | 0.853 | 0.993 |
| `white_alt2` | 0.858 | 0.989 |
| **全部** | **0.8479** | **0.9908** |

- 平均推理：**0.320 s / 张**（CPU）。
- 分图纸：`drive_shaft` 0.901 / 0.997；`gripper_assembly_new` 0.795 / 0.985。
- 原始指标：[`results/metrics.json`](results/metrics.json)。

![四种成果对比](../../figures/result_grid.png)

*图：四方案对比矩阵（VTracer 行）。*

## 优点 / 局限

**优点**

- 除模糊变体外，5 种白底主题都稳（body 0.853~0.875）；
- CPU 可跑，无权重、无服务依赖。

**局限**

- 细线被追踪成填充块，复杂装配图上会加粗 / 粘连，body 0.795（Local 0.973）；
- 模糊图本体掉到 0.764（细线被糊开后追踪成断续色块）；
- 依赖「本体中性 / 标注彩色」先验；文字被描成轮廓，不输出 `<text>`。

## 复现

```bash
PYTHONPATH=src .venv/bin/python -m sota_real_img2cad.cli.main run vtracer
```
