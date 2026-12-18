# Local 清洗结果

原始指标见 [`metrics.json`](metrics.json)。

| style | body F1 | annotation F1 |
|---|---:|---:|
| `white` | 0.998 | 1.000 |
| `white_blur` | 0.997 | 0.997 |
| `white_bold` | 0.998 | 1.000 |
| `white_soft` | 0.998 | 1.000 |
| `white_alt` | 0.998 | 1.000 |
| `white_alt2` | 0.998 | 1.000 |
| **全部** | **0.9978** | **0.9995** |

- 分图纸：`drive_shaft` 1.000 / 1.000；`gripper_assembly_new` 0.996 / 0.999。
- 12/12 条无失败；平均 0.108 s/张（完整分层计时，不含矢量化）。
- 最低：`white_blur` body 0.997（模糊使边缘变宽，2 px 容差吸收）。
