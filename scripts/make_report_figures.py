"""生成报告图：两张原始截图 + 四种方案 / GT 的「工件 · 标注」对比矩阵。

- ``docs/figures/data_row.png``   ：2 张原始截图，一行排开；
- ``docs/figures/gt_grid.png``    ：GT 工件本体 / GT 标注，2 行 × 2 列；
- ``docs/figures/result_grid.png``：GT + 4 个方案 × 2 图层；每套图纸一块（5 行 × 2 列），上下拼接，
  同列共享裁剪与缩放，便于逐层比较；宽幅图纸与复杂装配图各用各的行高，避免大块留白。

每张子图先按内容裁剪（去掉四周空白），同列再统一裁剪框与缩放，避免大块留白。
用法：``.venv/bin/python scripts/make_report_figures.py``
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "data" / "screenshots"
OUT = ROOT / "docs" / "figures"
OUT.mkdir(parents=True, exist_ok=True)

STYLE = "white_blur"
H_CAP = 300          # 每列图像最大高度
W_CAP = 640          # 每列图像最大宽度（宽幅图纸给更大空间）
PAD = 6              # 图像内边距
COL_GAP = 10         # 同组列间距
GROUP_GAP = 26       # 图纸组间距
MARGIN = 16
LABEL_W = 148
GROUP_H = 28
SUB_H = 24
ROW_GAP = 8
WHITE = (255, 255, 255)
INK = (35, 35, 35)
MUTED = (90, 90, 90)
RULE = (220, 220, 220)


def _font(size: int = 18):
    for path in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _content_bbox(path: Path) -> tuple[int, int, int, int] | None:
    """返回图像内容（非背景）的 bbox；背景色取四周边框的中位数。"""
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img).astype(np.int16)
    h, w = arr.shape[:2]
    band = max(2, int(min(h, w) * 0.02))
    border = np.concatenate([
        arr[:band].reshape(-1, 3), arr[-band:].reshape(-1, 3),
        arr[:, :band].reshape(-1, 3), arr[:, -band:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    mask = np.abs(arr - bg).sum(axis=2) > 24
    ys, xs = np.where(mask)
    if ys.size == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _union_bbox(paths: list[Path]) -> tuple[int, int, int, int] | None:
    boxes = [b for b in (_content_bbox(p) for p in paths if p.is_file()) if b]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _fit(path: Path, bbox, scale: float) -> Image.Image:
    img = Image.open(path).convert("RGB").crop(bbox)
    w = max(1, round(img.width * scale))
    h = max(1, round(img.height * scale))
    return img.resize((w, h), Image.LANCZOS)


def compose(out: Path, columns: list[dict], rows: list[dict]) -> None:
    """columns: {key, group, label}；rows: {label, paths:{key: Path}}。"""
    boxes, scales, widths = {}, {}, {}
    for col in columns:
        key = col["key"]
        paths = [row["paths"].get(key) for row in rows if row["paths"].get(key)]
        box = _union_bbox([p for p in paths if p])
        boxes[key] = box
        if box is None:
            scales[key], widths[key] = 1.0, W_CAP // 2
            continue
        bw, bh = box[2] - box[0], box[3] - box[1]
        scales[key] = min(H_CAP / max(bh, 1), W_CAP / max(bw, 1))
        widths[key] = round(bw * scales[key]) + 2 * PAD

    groups: list[tuple[str | None, list[dict]]] = []
    for col in columns:
        if groups and groups[-1][0] == col["group"]:
            groups[-1][1].append(col)
        else:
            groups.append((col["group"], [col]))
    group_w = [sum(widths[c["key"]] for c in cols) + COL_GAP * (len(cols) - 1)
               for _, cols in groups]

    left = MARGIN + LABEL_W
    width = left + sum(group_w) + GROUP_GAP * max(len(groups) - 1, 0) + MARGIN
    heights = []
    for row in rows:
        hh = 0
        for col in columns:
            b = boxes[col["key"]]
            if b is not None:
                hh = max(hh, round((b[3] - b[1]) * scales[col["key"]]) + 2 * PAD)
        heights.append(hh or H_CAP // 2)

    height = MARGIN + GROUP_H + SUB_H + sum(heights) + ROW_GAP * len(rows) + MARGIN
    canvas = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(canvas)
    head_font, row_font, cell_font = _font(16), _font(17), _font(14)

    # 表头：图纸组 + 图层
    x = left
    for (group, cols), gw in zip(groups, group_w):
        if group:
            draw.text((x + gw / 2, MARGIN + GROUP_H / 2), group, fill=INK,
                      font=head_font, anchor="mm")
        cx = x
        for col in cols:
            draw.text((cx + widths[col["key"]] / 2, MARGIN + GROUP_H + SUB_H / 2),
                      col["label"], fill=MUTED, font=head_font, anchor="mm")
            cx += widths[col["key"]] + COL_GAP
        x += gw + GROUP_GAP
    top = MARGIN + GROUP_H + SUB_H

    # 组间竖向分隔线
    x = left
    for (_, cols), gw in zip(groups[:-1], group_w[:-1]):
        x += gw + GROUP_GAP / 2
        draw.line([(x, top - 6), (x, height - MARGIN)], fill=RULE, width=1)
        x += GROUP_GAP / 2

    y = top
    for row, row_h in zip(rows, heights):
        draw.text((MARGIN, y + row_h / 2), row["label"], fill=INK, font=row_font, anchor="lm")
        x = left
        for (_, cols), gw in zip(groups, group_w):
            for col in cols:
                key = col["key"]
                path = row["paths"].get(key)
                if path and path.is_file() and boxes[key] is not None:
                    im = _fit(path, boxes[key], scales[key])
                    canvas.paste(im, (x + (widths[key] - im.width) // 2,
                                      y + (row_h - im.height) // 2))
                else:
                    draw.text((x + widths[key] / 2, y + row_h / 2), "失败",
                              fill=MUTED, font=cell_font, anchor="mm")
                x += widths[key] + COL_GAP
            x += GROUP_GAP
        draw.line([(MARGIN, y + row_h + ROW_GAP / 2),
                   (width - MARGIN, y + row_h + ROW_GAP / 2)], fill=RULE, width=1)
        y += row_h + ROW_GAP
    canvas.save(out)
    print(f"[fig] {out.relative_to(ROOT)} ({canvas.width}x{canvas.height})")


def main() -> None:
    manifest = json.loads((SHOTS / "manifest.json").read_text())
    by_key = {(e["id"], e["style"]): e for e in manifest}
    ids = sorted({e["id"] for e in manifest})

    def shot(sid: str) -> Path:
        return SHOTS / by_key[(sid, STYLE)]["input"]

    def gt(sid: str, layer: str) -> Path:
        return SHOTS / by_key[(sid, STYLE)][f"{layer}_png"]

    def pred(method: str, layer: str, sid: str) -> Path:
        return ROOT / "methods" / method / "outputs" / "svg" / STYLE / f"{sid}_{layer}.png"

    # 1) 原始截图：只保留两套，一行排开
    compose(OUT / "data_row.png",
            [{"key": sid, "group": None, "label": sid} for sid in ids],
            [{"label": "", "paths": {sid: shot(sid) for sid in ids}}])

    # 2) GT 两图层：每列一套图纸，上排本体、下排标注
    compose(OUT / "gt_grid.png",
            [{"key": sid, "group": None, "label": sid} for sid in ids],
            [{"label": "GT 工件本体", "paths": {sid: gt(sid, "body") for sid in ids}},
             {"label": "GT 标注", "paths": {sid: gt(sid, "annotation") for sid in ids}}])

    # 3) 四方案 + GT：每套图纸单独一块（5 行 × 2 列），再上下拼接，避免宽幅图留下大块空白
    methods = [("vtracer", "VTracer"), ("local_clean", "Local 清洗"),
               ("jpg_dwg", "jpg-dwg（图片→DXF）"), ("unlimited_svg", "Unlimited-SVG")]
    blocks = []
    for sid in ids:
        columns = [{"key": f"{sid}|{layer}", "group": sid,
                    "label": "本体" if layer == "body" else "标注"}
                   for layer in ("body", "annotation")]
        rows = [{"label": "GT",
                 "paths": {f"{sid}|body": gt(sid, "body"),
                           f"{sid}|annotation": gt(sid, "annotation")}}]
        for method, title in methods:
            rows.append({"label": title,
                         "paths": {f"{sid}|body": pred(method, "body", sid),
                                   f"{sid}|annotation": pred(method, "annotation", sid)}})
        tmp = OUT / f"_tmp_{sid}.png"
        compose(tmp, columns, rows)
        blocks.append(Image.open(tmp).convert("RGB"))
        tmp.unlink()

    width = max(b.width for b in blocks)
    height = sum(b.height for b in blocks) + GROUP_GAP * (len(blocks) - 1)
    canvas = Image.new("RGB", (width, height), WHITE)
    y = 0
    for b in blocks:
        canvas.paste(b, (0, y))
        y += b.height + GROUP_GAP
    out = OUT / "result_grid.png"
    canvas.save(out)
    print(f"[fig] {out.relative_to(ROOT)} ({canvas.width}x{canvas.height})")


if __name__ == "__main__":
    main()
