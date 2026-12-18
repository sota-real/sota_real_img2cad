"""不重跑模型，从 Unlimited-SVG 已落盘的 batch 输出重新计算指标。

用途：批量推理被中断 / 只跑了部分风格时，用已有 `.txt` 与 `.json` 恢复 metrics.json。

    PYTHONPATH=src .venv/bin/python methods/unlimited_svg/scripts/score_unlimited_outputs.py
"""

from __future__ import annotations

import json

from sota_real_img2cad.base import load_image
from sota_real_img2cad.eval.runner import load_manifest, save_json, score
from sota_real_img2cad.paths import SCREENSHOT_DIR, method_outputs_dir
from sota_real_img2cad.registry import load_adapter


def main() -> None:
    adapter = load_adapter("unlimited_svg")
    raw_out = adapter.RAW_OUT
    out_dir = method_outputs_dir("unlimited_svg")
    batches = sorted([p for p in raw_out.iterdir() if p.is_dir()])
    rows = []
    for e in load_manifest():
        key = f"{e['id']}@{e['style']}"
        png, width, height = load_image(SCREENSHOT_DIR / e["png"])
        tiles, stats = adapter.density_tiles(png, width, height)
        if not tiles:
            tiles = [{"x": 0, "y": 0, "w": width, "h": height, "core": None}]
        found_batch = None
        metas: dict[str, dict] = {}
        for batch in reversed(batches):
            candidate: dict[str, dict] = {}
            for ti in range(len(tiles)):
                job_id = f"{key}#t{ti}"
                meta_path = batch / f"{job_id}.json"
                raw_path = batch / f"{job_id}__r0.txt"
                if meta_path.is_file() and raw_path.is_file():
                    meta = json.loads(meta_path.read_text())
                    meta["batch"] = batch.name
                    candidate[job_id] = meta
            if candidate:
                found_batch, metas = batch, candidate
                break
        if found_batch is not None:
            item = {"id": e["id"], "key": key, "style": e["style"],
                    "png": png, "width": width, "height": height}
            res = adapter._assemble(item, {"tiles": tiles, "density": stats}, metas)
            res.image_id = e["id"]
            if res.svg:
                svg_dir = out_dir / "svg" / e["style"]
                svg_dir.mkdir(parents=True, exist_ok=True)
                (svg_dir / f"{e['id']}.svg").write_text(res.svg)
            row = score(res, e)
            row["extra"] = res.extra
        else:
            row = {"id": e["id"], "style": e["style"], "method": "unlimited_svg",
                   "error": "未运行（batch 中没有该图）",
                   "inference_s": None, "tokens_out": None}
        rows.append(row)
    out = out_dir / "metrics.json"
    save_json(rows, out)
    print(f"{len(rows)} 条 → {out}；失败 {sum(1 for r in rows if r.get('error'))}")


if __name__ == "__main__":
    main()
