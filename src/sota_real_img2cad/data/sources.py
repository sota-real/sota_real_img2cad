"""数据集定义。

主数据集：**公开的 AutoCAD Mechanical 示例机械图纸**（DWG，带多图层），
下载后由 ODA File Converter 转成 DXF，再用 ``dxf.py`` 渲染成 4 种风格截图。
来源、许可见 ``PUBLIC_DWG`` 与 ``data/raw/SOURCES.json``。

附录数据集：Wikimedia Commons 公开矢量技术图纸（SVG），原始脚本保留在
``data/appendix_svg/``，不作为主表数据。
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

# 公开 DWG 示例图纸（Autodesk 官方支持页提供的 AutoCAD Mechanical 示例文件）。
# 仅用于本地评测；文件本身不随仓库分发。
PUBLIC_DWG: dict[str, dict] = {
    "bottom_plate": {
        "file": "bottom_plate.dwg",
        "title": "Bottom plate（底板）",
        "url": "https://download.autodesk.com/us/support/autocad-mechanical-2020-sample-files/bottom_plate.dwg",
    },
    "drive_shaft": {
        "file": "drive_shaft.dwg",
        "title": "Drive shaft（传动轴）",
        "url": "https://download.autodesk.com/us/support/autocad-mechanical-2020-sample-files/drive_shaft.dwg",
    },
    "gear_pump_subassy": {
        "file": "gear_pump_subassy.dwg",
        "title": "Gear pump subassembly（齿轮泵子装配）",
        "url": "https://download.autodesk.com/us/support/autocad-mechanical-2020-sample-files/gear_pump_subassy.dwg",
    },
    "gripper_assembly_new": {
        "file": "gripper_assembly_new.dwg",
        "title": "Gripper assembly（夹爪装配）",
        "url": "https://download.autodesk.com/us/support/autocad-mechanical-2020-sample-files/gripper_assembly_new.dwg",
    },
}

DWG_LICENSE = "Autodesk 公开示例图纸（仅本地评测，不随仓库分发）"

# 报告只保留两套图纸：一套宽幅零件图 + 一套复杂装配图（无图框 / 标题栏，本体与
# 标注线重合多），便于阅读「工件 / 标注」两图层的差异。其余公开图纸不纳入截图数据集。
KEEP_IDS: tuple[str, ...] = ("drive_shaft", "gripper_assembly_new")


# Commons 文件名（不含 "File:"）。全部为矢量技术图纸；许可以 SOURCES.json 为准。
COMMONS_FILES: list[str] = [
    # 机械零件图（含尺寸 / 文字 / 标题栏）
    "Compas levage ST lohr industrie BTS CPI E51 2011 DR1.svg",  # 起重夹钳，A4，黑白
    "Compas levage ST lohr industrie BTS CPI E51 2011 DR1 cor.svg",  # 同上，彩色图层版
    "Geometria wiertla krętego 16x120.svg",  # 麻花钻几何（彩色标注）
    "Twist Drill - Flutes2v task1b.svg",  # 麻花钻容屑槽
    "Kaiten type 2 engine speed control-1.svg",  # 发动机调速器
    "Kaiten type 2 fuel injection details-1-mr.svg",  # 燃油喷射细节
    "Pliage plan dessins industriel.svg",  # 钣金折弯
    "Konstruktionszeichnung ISO-Pfeil.svg",  # 构造图（ISO 箭头）
    "寸法の描き方 1.svg",  # 尺寸标注画法
    "Schriftfeld DIN 6771-1 Linienstärken.svg",  # 标题栏（DIN 6771）
    "Technical Drawing Template (ISO 5457 1999 Size A3).svg",  # A3 图框模板
    "AcotacionTecnico.svg",  # 尺寸标注示例
    "19 inch vs 10 inch correct rack dimensions.svg",  # 机架尺寸
]


# 非 ASCII 文件名无法自动生成 id，显式指定
EXPLICIT_IDS = {"寸法の描き方 1.svg": "dimensioning_jp_1"}


def slugify(name: str) -> str:
    """文件名 → 数据 id：小写、ASCII、下划线。"""
    if name in EXPLICIT_IDS:
        return EXPLICIT_IDS[name]
    table = str.maketrans({"ą": "a", "ę": "e", "ó": "o", "ś": "s", "ł": "l", "ż": "z", "ź": "z", "ć": "c", "ń": "n"})
    stem = Path(name).stem.lower().translate(table)
    out = []
    for ch in stem:
        if ch.isascii() and (ch.isalnum()):
            out.append(ch)
        elif ch in " -_":
            out.append("_")
    slug = "".join(out)
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_")


class DrawingSource(BaseModel):
    id: str
    commons_title: str
    file: str  # data/raw/<file>
    page: str
    license: str
    artist: str
    width: int
    height: int


# 截图风格：背景 / 线色策略
STYLES: dict[str, dict] = {
    # 白底，保留图纸原始配色
    "white": {"bg": "#ffffff", "mode": "original"},
    # 黑底（暗色主题）：白底渲染后按 RGB 取反
    "dark": {"bg": "#000000", "mode": "invert"},
    # 白底 + 语义图层配色：几何黑 / 尺寸红 / 文字蓝 / 虚线(中心线)绿
    "color": {"bg": "#ffffff", "mode": "semantic"},
    # 黑底 + 语义图层配色取反：几何白 / 尺寸青 / 文字黄 / 中心线品红（接近 AutoCAD 暗色主题）
    "dark_color": {"bg": "#000000", "mode": "semantic_invert"},
}

# 语义配色（color 风格）
SEMANTIC_COLORS = {"geometry": "#000000", "dimension": "#ff0000", "text": "#0000ff", "centerline": "#008000"}

# 两图层数据集配色：输入统一为 **CAD 白底主题**，本体为中性深灰（饱和度≈0），
# 标注 / 尺寸线与中心线 / 辅助线用两种不同彩色。白底更接近实际 CAD 截图，
# 也避免暗底细线被 JPEG 抽稀。输出统一规范化为白底 / 黑本体 / 红标注 / 绿辅助线
# （见 svgtools.canonicalize_svg）。
# 注意：本体必须接近纯灰（如 #1f1f1f / #2b2b2b），带明显色相会被饱和度分层误判成标注。
SCHEMES: dict[str, dict] = {
    "white": {"bg": "#ffffff", "body": "#1f1f1f", "annotation": "#d62728",
              "centerline": "#2ca02c"},
    "white_blur": {"bg": "#ffffff", "body": "#1f1f1f", "annotation": "#d62728",
                   "centerline": "#2ca02c", "blur": 1.2},
    "white_bold": {"bg": "#ffffff", "body": "#000000", "annotation": "#e03131",
                   "centerline": "#2f9e44"},
    "white_soft": {"bg": "#ffffff", "body": "#2b2b2b", "annotation": "#c92a2a",
                   "centerline": "#37b24d"},
    "white_alt": {"bg": "#ffffff", "body": "#262626", "annotation": "#e8590c",
                  "centerline": "#0ca678"},
    "white_alt2": {"bg": "#ffffff", "body": "#1a1a1a", "annotation": "#ff4d4f",
                   "centerline": "#51cf66"},
}

# 渲染分辨率：长边像素
RENDER_LONG_SIDE = 1600
