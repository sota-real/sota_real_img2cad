"""不重跑模型，从 Unlimited-SVG 已落盘的 batch 输出重新计算指标。

用途：批量推理被中断 / 只跑了部分风格时，用已有 `.txt` 与 `.json` 恢复 metrics.json。

    PYTHONPATH=src .venv/bin/python scripts/score_unlimited_outputs.py
"""

from __future__ import annotations

import json

from sota_real_img2cad.eval.runner import load_manifest, save_json, score
from sota_real_img2cad.methods.unlimited_svg import RAW_OUT, make_result
from sota_real_img2cad.paths import OUTPUT_DIR


def main() -> None:
    batches = sorted([p for p in RAW_OUT.iterdir() if p.is_dir()])
    rows = []
    for e in load_manifest():
        key = f"{e['id']}@{e['style']}"
        found = None
        for batch in reversed(batches):
            meta_path = batch / f"{key}.json"
            raw_path = batch / f"{key}__r0.txt"
            if meta_path.is_file() and raw_path.is_file():
                found = (batch, meta_path)
                break
        if found:
            batch, meta_path = found
            meta = json.loads(meta_path.read_text())
            meta["batch"] = batch.name
            res = make_result(key, meta, e["width"], e["height"], e["style"])
            res.image_id = e["id"]
            if res.svg:
                svg_dir = OUTPUT_DIR / "unlimited_svg" / "svg" / e["style"]
                svg_dir.mkdir(parents=True, exist_ok=True)
                (svg_dir / f"{e['id']}.svg").write_text(res.svg)
                try:
                    from PIL import Image

                    from sota_real_img2cad.svgtools import render
                    render_dir = OUTPUT_DIR / "unlimited_svg" / "render" / e["style"]
                    render_dir.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(render(res.svg, e["width"], e["height"])).save(render_dir / f"{e['id']}.png")
                except Exception:
                    pass
            row = score(res, e)
            row["extra"] = res.extra
        else:
            row = {"id": e["id"], "style": e["style"], "method": "unlimited_svg",
                   "error": "未运行（batch 中没有该图）",
                   "inference_s": None, "tokens_out": None}
        rows.append(row)
    out = OUTPUT_DIR / "unlimited_svg" / "metrics.json"
    save_json(rows, out)
    print(f"{len(rows)} 条 → {out}；失败 {sum(1 for r in rows if r.get('error'))}")


if __name__ == "__main__":
    main()
