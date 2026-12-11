# 上游资料与链接

只放链接与要点，不复制大段受版权保护的原文；需要离线查阅时把官方 README 摘录放本目录。

| 组件 | 用途 | 链接 |
|---|---|---|
| AutoCAD Mechanical 示例文件 | 4 套公开 DWG 图纸（本报告用其中 2 套） | <https://www.autodesk.com/support/technical/article/caas/tsarticles/ts/5FT67coP41xn6vjfEgyGQo.html> |
| VTracer | 传统 SOTA 矢量化基线 | <https://github.com/visioncortex/vtracer> |
| Unlimited-SVG | 生成式图 → SVG 模型 | <https://www.modelscope.cn/models/baidu/Unlimited-SVG> |
| ODA File Converter | DWG → DXF | <https://www.opendesign.com/guestfiles/oda_file_converter> |
| ezdxf | DXF 解析 / 图元展开 | <https://ezdxf.mozman.at/> |
| cairosvg | SVG → PNG 渲染 | <https://cairosvg.org/> |
| svgelements | SVG 几何采样 | <https://github.com/meerk40t/svgelements> |

## 本地参考工程

`sota_real_img2cad参考传统流程`（内部，不公开）：

- 工件本体清洗：`src/module_cad/utils/clean.py`
- 图纸解析 / 转换：`src/module_cad/service/convert.py`
- 本仓库移植版本：`src/sota_real_img2cad/methods/local_clean.py`

## 数据许可

- Autodesk 示例文件：可从官网公开下载，但再分发需遵守 Autodesk 条款；本仓库不提交 DWG/DXF 文件。
- VTracer：MIT/Apache（以仓库为准）。
- Unlimited-SVG：以 ModelScope 模型卡为准；本仓库不提交权重。
