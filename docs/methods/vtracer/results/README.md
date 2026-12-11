# VTracer 结果

原始指标见 [`metrics.json`](metrics.json)。

| style | body F1 | annotation F1 |
|---|---:|---:|
| `white` | 0.873 | 0.993 |
| `white_blur` | 0.764 | 0.994 |
| `white_bold` | 0.875 | 0.982 |
| `white_soft` | 0.863 | 0.993 |
| `white_alt` | 0.853 | 0.993 |
| `white_alt2` | 0.858 | 0.989 |
| **全部** | **0.8479** | **0.9908** |

- 分图纸：`drive_shaft` 0.901 / 0.997；`gripper_assembly_new` 0.795 / 0.985。
- 12/12 条无失败；平均 0.320 s/张。
- 最低 body：`white_blur` 0.764（模糊把细线糊成断续色块）。
