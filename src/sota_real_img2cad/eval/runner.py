"""评测流程：对某个方案跑完所有截图 → 保存 SVG / 渲染 / 指标。"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from ..methods.base import get_method
from ..metrics.raster import ink_mask, mask_metrics
from ..paths import SCREENSHOT_DIR
from ..svgtools import canonicalize_svg, render
from ..types import ExtractionResult
from .vram import VramSampler


def load_manifest() -> list[dict]:
    return json.loads((SCREENSHOT_DIR / "manifest.json").read_text())


def save_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def score(res: ExtractionResult, entry: dict) -> dict:
    """对一条结果计算两图层指标：body / annotation 各一套。"""
    row = {"id": res.image_id, "style": res.style, "method": res.method, "error": res.error}
    perf = res.model_dump(mode="json", exclude={"svg", "svg_body", "svg_annotation", "raw_output"})
    row.update(perf)
    if not res.svg_body and not res.svg_annotation:
        return row
    import numpy as np
    from PIL import Image

    body_gt = np.asarray(Image.open(SCREENSHOT_DIR / entry["body_mask"]).convert("L")) > 0
    ann_gt = np.asarray(Image.open(SCREENSHOT_DIR / entry["annotation_mask"]).convert("L")) > 0
    body_pred = ann_pred = None
    if res.svg_body:
        try:
            body_pred = ink_mask(render(res.svg_body, res.width, res.height))
            row["body"] = mask_metrics(body_pred, body_gt)
        except Exception as ex:  # noqa: BLE001
            row["body_error"] = f"render failed: {type(ex).__name__}: {ex}"[:300]
    if res.svg_annotation:
        try:
            ann_pred = ink_mask(render(res.svg_annotation, res.width, res.height))
            row["annotation"] = mask_metrics(ann_pred, ann_gt)
        except Exception as ex:  # noqa: BLE001
            row["annotation_error"] = f"render failed: {type(ex).__name__}: {ex}"[:300]
    if body_pred is not None or ann_pred is not None:
        combined = np.zeros((res.height, res.width), bool)
        for m in (body_pred, ann_pred):
            if m is not None:
                combined |= m
        ink_gt = body_gt | ann_gt
        from ..metrics.raster import _dilate

        tp = combined & _dilate(ink_gt, 2)
        recall = float((ink_gt & _dilate(combined, 2)).sum() / ink_gt.sum()) if ink_gt.any() else None
        precision = float(tp.sum() / max(int(combined.sum()), 1)) if combined.any() else None
        row["combined"] = {
            "recall": recall, "precision": precision,
            "f1": (2 * precision * recall / (precision + recall))
            if precision and recall and precision + recall > 0 else 0.0,
        }
    return row


def render_svg(svg: str | None, png_path: Path, width: int, height: int) -> None:
    if not svg:
        return
    from PIL import Image

    try:
        Image.fromarray(render(svg, width, height)).save(png_path)
    except Exception as ex:  # noqa: BLE001  渲染失败不应中断整批评测
        print(f"[warn] 预览渲染失败 {png_path.name}: {type(ex).__name__}: {ex}", flush=True)


def _gpu_baseline() -> float:
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True)
    try:
        return float(r.stdout.strip().splitlines()[0]) / 1024
    except (ValueError, IndexError):
        return float("nan")


def run_method(name: str, entries: list[dict], out_dir: Path, device: str = "cuda", repeats: int = 1,
               styles: list[str] | None = None, batch: str | None = None) -> list[dict]:
    spec = get_method(name)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 先清掉旧产物，避免失败的样本在报告里显示上一次的旧图。
    shutil.rmtree(out_dir / "svg", ignore_errors=True)
    entries = [e for e in entries if not styles or e["style"] in styles]
    sampler = VramSampler() if spec.needs_gpu else None
    base = _gpu_baseline() if spec.needs_gpu else 0.0
    results: list[ExtractionResult] = []
    if name == "unlimited_svg":  # 服务方案：整批送进容器；密集图自动拆瓦片，再按核心区拼回
        from ..methods.base import load_image
        from ..methods.unlimited_svg import run_many

        batch = batch or f"b{int(time.time())}"
        items = []
        for e in entries:
            png, _w, _h = load_image(SCREENSHOT_DIR / e["png"])
            items.append({"id": e["id"], "key": f"{e['id']}@{e['style']}", "style": e["style"],
                          "png": png, "width": e["width"], "height": e["height"]})
        sampler.start() if sampler else None
        results = run_many(items, repeats=repeats, batch=batch)
    else:
        sampler.start() if sampler else None
        for e in entries:
            from ..methods.base import load_image

            png, w, h = load_image(SCREENSHOT_DIR / e["png"])
            try:
                r = spec.run(png, w, h, image_id=e["id"], style=e["style"], device=device, repeats=repeats)
            except Exception as ex:  # noqa: BLE001
                r = ExtractionResult(method=name, image_id=e["id"], style=e["style"], width=w, height=h, error=f"{type(ex).__name__}: {ex}"[:300])
            r.image_id = e["id"]
            results.append(r)
            print(f"[{name}] {e['id']} / {e['style']}: " + (f"{r.inference_s:.2f}s" if r.inference_s else r.error), flush=True)
    if sampler:
        sampler.stop()
    rows = []
    for e, res in zip(entries, results):
        # 统一输出配色：白底 / 黑工件 / 红标注 / 绿辅助线。暗底生成结果也能在白底上显形。
        res.svg_body = canonicalize_svg(res.svg_body, "body")
        res.svg_annotation = canonicalize_svg(res.svg_annotation, "annotation")
        p = out_dir / "svg" / e["style"]
        p.mkdir(parents=True, exist_ok=True)
        if res.svg_body:
            (p / f"{e['id']}_body.svg").write_text(res.svg_body)
            render_svg(res.svg_body, p / f"{e['id']}_body.png", res.width, res.height)
        if res.svg_annotation:
            (p / f"{e['id']}_annotation.svg").write_text(res.svg_annotation)
            render_svg(res.svg_annotation, p / f"{e['id']}_annotation.png", res.width, res.height)
        if res.svg:
            (p / f"{e['id']}.svg").write_text(res.svg)
        if res.raw_output:
            (p / f"{e['id']}_raw.txt").write_text(res.raw_output)
        try:
            row = score(res, e)
        except Exception as ex:  # noqa: BLE001
            row = {"id": e["id"], "style": e["style"], "method": name, "error": f"metric failed: {type(ex).__name__}: {ex}"[:300]}
        if res.extra:
            row["extra"] = res.extra
        rows.append(row)
    peak = sampler.peak_gb if sampler else None
    for row in rows:
        row["gpu_used_baseline_gb"] = base
        row["gpu_used_peak_gb"] = peak
    save_json(rows, out_dir / "metrics.json")
    n_err = sum(1 for r in rows if r["error"])
    print(f"[{name}] 完成 {len(rows)} 条，失败 {n_err}，GPU 占用峰值 {peak} GB（基线 {base:.2f} GB）")
    return rows
