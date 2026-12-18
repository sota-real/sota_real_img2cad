# jpg-dwg 结果

原始指标见 [`metrics.json`](metrics.json)（由 `sota_real_img2cad report` 归档）。

| style | body F1 | annotation F1 |
|---|---:|---:|
| `white` | 0.737 | 0.503 |
| `white_blur` | 0.638 | 0.567 |
| `white_bold` | 0.756 | 0.510 |
| `white_soft` | 0.745 | 0.517 |
| `white_alt` | 0.730 | 0.538 |
| `white_alt2` | 0.739 | 0.497 |
| **全部** | **0.7242** | **0.5220** |

- 12/12 条都产出两张 SVG，无失败。
- 最低：`white_blur` body 0.638（模糊让骨架化线更碎）。
- 平均推理 0.290 s/张（CPU）。
