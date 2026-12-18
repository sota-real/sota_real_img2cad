"""从 data/ 与 outputs/ 生成报告图（docs/figures）。

用法：
    PYTHONPATH=src .venv/bin/python scripts/make_figures.py
"""

from __future__ import annotations

import argparse

from PIL import Image, ImageDraw

from sota_real_img2cad.paths import DATA_DIR, DOCS_FIGURES, method_outputs_dir
from sota_real_img2cad.svgtools import render

IDS = ["bottom_plate", "drive_shaft", "gear_pump_subassy", "gripper_assembly_new"]
STYLES = ["white", "dark", "color", "dark_color"]
METHODS = ["vtracer", "local_clean", "unlimited_svg"]


def _row(items: list[tuple[str, Image.Image]], height: int = 420, pad: int = 8) -> Image.Image:
    scaled = []
    for label, img in items:
        img = img.convert("RGB")
        w = max(1, round(img.width * height / img.height))
        scaled.append((label, img.resize((w, height))))
    width = sum(i.width for _, i in scaled) + pad * (len(scaled) + 1)
    canvas = Image.new("RGB", (width, height + 30), "white")
    draw = ImageDraw.Draw(canvas)
    x = pad
    for label, img in scaled:
        canvas.paste(img, (x, 25))
        draw.text((x + 2, 6), label, fill="black")
        x += img.width + pad
    return canvas


def _load_method(method: str, style: str, image_id: str) -> Image.Image | None:
    p = method_outputs_dir(method) / "svg" / style / f"{image_id}.svg"
    if not p.is_file():
        return None
    shot = DATA_DIR / "screenshots" / style / f"{image_id}.png"
    with Image.open(shot) as im:
        w, h = im.size
    return Image.fromarray(render(p.read_text(), w, h))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--methods", default=",".join(METHODS))
    args = ap.parse_args()
    methods = [m for m in args.methods.split(",") if m]
    DOCS_FIGURES.mkdir(parents=True, exist_ok=True)
    shots = DATA_DIR / "screenshots"

    for image_id in IDS:
        items = [("GT", Image.open(shots / "white" / f"{image_id}.png"))]
        for m in methods:
            img = _load_method(m, "white", image_id)
            if img is not None:
                items.append((m, img))
        _row(items, height=520).save(DOCS_FIGURES / f"compare_{image_id}_white.png")

        styles = [(s, Image.open(shots / s / f"{image_id}.png")) for s in STYLES]
        _row(styles, height=380).save(DOCS_FIGURES / f"data_{image_id}.png")

    for style in ("white", "color"):
        _row([(i, Image.open(shots / style / f"{i}.png")) for i in IDS], height=380).save(
            DOCS_FIGURES / f"montage_{style}.png")
    print(f"figures → {DOCS_FIGURES}")


if __name__ == "__main__":
    main()
