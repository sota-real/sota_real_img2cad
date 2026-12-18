# jpg-dwg — 图片 → DXF（CAD-native 基线）

> **一句话**：2026 年开源的「图片转 CAD」路线，把截图二值化、自适应阈值、去噪、骨架化后
> 追踪成 DXF `LINE`，再回读 DXF 按原图颜色回填「工件 / 标注」两层。
> 它不是为机械线图设计的，精度明显低于像素域方案，作为 CAD-native 对照进主榜。

| | |
|---|---|
| 方案 | `jpg-dwg` 0.1.2（PyPI 包名 jpg-dwg，源码 `Nisanth-sr/image-dwg`） |
| 类型 | 传统图像处理 + DXF 输出（CPU） |
| 输入 | 截图 PNG |
| 输出 | DXF `LINE` → `body` / `annotation` 两张 SVG |
| 安装 | `uv pip install --python .venv/bin/python "git+https://github.com/Nisanth-sr/image-dwg"` |
| 适配器 | `methods/jpg_dwg/adapter.py` |
| 许可 | 仓库未声明 license（以 GitHub 为准） |

## 方法

1. 用 `jpg-dwg <png> -o out.dxf --no-deskew --no-invert --adaptive` 转 DXF
   （`--no-invert` 保留白底线图极性；`--adaptive` 对细线更稳：同一张图 27 → 116 条线）；
2. 用 ezdxf 读回 `LINE`，坐标是像素、y 向上，转换到截图坐标系；
3. 每条线回到原截图采样 12 个点，取离背景最远的像素判色：
   中性 → 工件本体，绿青 → 辅助线，其余彩色 → 标注；
4. 拼出两张 SVG，交给 `runner` 统一规范化成白底 / 黑本体 / 红标注 / 绿辅助线。

## 实测（2 套 × 6 变体 = 12 张）

| style | body F1 | annotation F1 |
|---|---:|---:|
| `white` | 0.737 | 0.503 |
| `white_blur` | 0.638 | 0.567 |
| `white_bold` | 0.756 | 0.510 |
| `white_soft` | 0.745 | 0.517 |
| `white_alt` | 0.730 | 0.538 |
| `white_alt2` | 0.739 | 0.497 |
| **全部** | **0.7242** | **0.5220** |

- 平均推理：**0.290 s / 张**（CPU，含 subprocess 启动）。
- 分图纸：`drive_shaft` 0.665 / 0.516；`gripper_assembly_new` 0.783 / 0.528。
- 原始指标：[`results/metrics.json`](results/metrics.json)。

## 为什么低

1. **面向 P&ID 扫描件**：算法假定粗线、符号块，机械图的细线 / 中心线会被骨架化成抖动短线；
2. **DXF 只有 `LINE`**：圆、弧、文字都会被拆成短折线，标注层尤其碎；
3. **颜色信息丢失**：DXF 本身不带原图颜色，只能靠回采样猜，交叠处容易误判。

## 适用 / 不适用

- 适用：P&ID / 流程图的 DXF 化，后续在 CAD 里手工修；
- 不适用：需要像素级对齐的机械图纸两图层提取。

上游：`https://github.com/Nisanth-sr/image-dwg`。
