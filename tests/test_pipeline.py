from __future__ import annotations

import importlib.util
import json
import shutil

import numpy as np
import pytest

from sota_real_img2cad.base import load_image
from sota_real_img2cad.eval.runner import load_manifest
from sota_real_img2cad.layers import split_layers
from sota_real_img2cad.metrics.raster import mask_metrics
from sota_real_img2cad.paths import SCREENSHOT_DIR
from sota_real_img2cad.registry import load_adapter
from sota_real_img2cad.svgtools import canonicalize_svg, rebase, split_svg_layers

STYLES = {"white", "white_blur", "white_bold", "white_soft", "white_alt", "white_alt2"}
IDS = {"drive_shaft", "gripper_assembly_new"}


def test_manifest_has_two_layers_and_six_styles():
    entries = load_manifest()
    assert len(entries) == 12
    assert {e["id"] for e in entries} == IDS
    assert {e["style"] for e in entries} == STYLES
    for e in entries:
        assert (SCREENSHOT_DIR / e["input"]).is_file()
        assert (SCREENSHOT_DIR / e["body_svg"]).is_file()
        assert (SCREENSHOT_DIR / e["annotation_svg"]).is_file()
        assert (SCREENSHOT_DIR / e["body_mask"]).is_file()
        assert (SCREENSHOT_DIR / e["annotation_mask"]).is_file()


def test_rebase_unwraps_nested_svg():
    inner = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><path d="M0 0L1024 0"/></svg>'
    out = rebase(inner, 0, 0, 100, 100, 100, 100)
    assert out.count("<svg") == 1
    assert "scale(0.097656)" in out


def test_mask_metrics_on_synthetic_masks():
    gt = np.zeros((20, 20), bool)
    gt[5:15, 5:15] = True
    pred = gt.copy()
    m = mask_metrics(pred, gt, tol=1)
    assert m["recall"] == 1.0
    assert m["precision"] == 1.0
    assert m["iou_tol"] == 1.0


def test_layer_split_is_not_empty():
    entry = next(e for e in load_manifest() if e["style"] == "white")
    png, _, _ = load_image(SCREENSHOT_DIR / entry["input"])
    body_png, ann_png, info = split_layers(png)
    assert body_png.startswith(b"\x89PNG")
    assert ann_png.startswith(b"\x89PNG")
    assert info["body_px"] > 0 and info["annotation_px"] > 0


def test_split_svg_layers_by_color():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<defs><style>.ann{fill:none;stroke:#d62728}</style></defs>'
        '<g transform="translate(5,5)">'
        '<path d="M0 0 L50 0" fill="none" stroke="#111111"/>'
        '<circle cx="20" cy="20" r="4" class="ann"/>'
        '</g></svg>'
    )
    body, ann, info = split_svg_layers(svg)
    assert body is not None and ann is not None
    assert "translate(5,5)" in body and "translate(5,5)" in ann
    assert "M0 0 L50 0" in body and "M0 0 L50 0" not in ann
    assert "<circle" in ann and "<circle" not in body
    assert info["annotation_nodes"] == 1


def test_split_svg_layers_text_and_dash_are_annotation():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M0 0 L50 0" fill="none" stroke="#111111"/>'
        '<line x1="0" y1="10" x2="50" y2="10" stroke="#111111" stroke-dasharray="4 2"/>'
        '<text x="5" y="30" fill="#111111">W=10</text>'
        '</svg>'
    )
    body, ann, _ = split_svg_layers(svg)
    assert "<text" in ann and "<text" not in body
    assert 'stroke-dasharray' in ann and 'stroke-dasharray' not in body


def test_canonicalize_svg_colors():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<rect x="0" y="0" width="100" height="100" fill="#101010"/>'
        '<path d="M0 0 L50 0" stroke="#d0d0d0" fill="none"/>'
        '<path d="M0 50 L50 50" stroke="#ff0000" fill="none"/>'
        '<path d="M0 60 L50 60" stroke="#00b050" fill="none"/>'
        '</svg>'
    )
    body = canonicalize_svg(svg, "body")
    ann = canonicalize_svg(svg, "annotation")
    assert "#101010" not in body and "#000000" in body
    assert "#d62728" in ann and "#2ca02c" in ann


def _has_jpg_dwg() -> bool:
    return importlib.util.find_spec("jpg_dwg") is not None or bool(shutil.which("jpg-dwg"))


@pytest.mark.skipif(not _has_jpg_dwg(), reason="需要 pip 安装 jpg-dwg（git+https://github.com/Nisanth-sr/image-dwg）")
def test_jpg_dwg_outputs_two_layers():
    jpg_run = load_adapter("jpg_dwg").run

    entry = next(e for e in load_manifest() if e["id"] == "drive_shaft" and e["style"] == "white")
    png, w, h = load_image(SCREENSHOT_DIR / entry["input"])
    res = jpg_run(png, w, h, image_id=entry["id"], style=entry["style"])
    assert res.svg_body.startswith("<svg") and res.svg_annotation.startswith("<svg")
    assert res.extra["lines"] > 0


def test_split_svg_layers_keeps_nested_defs_and_expands_use():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g transform="scale(1)">'
        '<defs><pattern id="h" width="4" height="4"><path d="M0 0 L4 4" stroke="#d0d0d0"/></pattern>'
        '<g id="part"><rect x="0" y="0" width="10" height="10" stroke="#d0d0d0" fill="none"/>'
        '<circle cx="5" cy="5" r="2" stroke="#ff0000" fill="none"/></g></defs>'
        '<rect x="10" y="10" width="20" height="20" fill="url(#h)"/>'
        '<use href="#part" x="30" y="30"/>'
        '</g></svg>'
    )
    body, ann, _ = split_svg_layers(svg)
    for out in (body, ann):
        assert "<defs" in out and 'id="h"' in out
        assert "<use" not in out
    # 被引用组里的中性矩形只进本体，红色圆只进标注（defs 里的定义本身两边都会保留）
    assert body.count("<rect") == 3 and body.count("<circle") == 1
    assert ann.count("<circle") == 2


def test_canonicalize_svg_recolors_defs_pattern():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<defs><pattern id="h" width="4" height="4"><path d="M0 0 L4 4" stroke="#d0d0d0"/></pattern></defs>'
        '<rect x="10" y="10" width="30" height="30" fill="url(#h)"/>'
        '</svg>'
    )
    body = canonicalize_svg(svg, "body")
    assert 'stroke:#000000' in body or 'stroke="#000000"' in body


def test_local_clean_returns_two_svg_layers():
    local_run = load_adapter("local_clean").run
    entry = next(e for e in load_manifest() if e["id"] == "drive_shaft" and e["style"] == "white")
    png, w, h = load_image(SCREENSHOT_DIR / entry["input"])
    res = local_run(png, w, h, image_id=entry["id"], style=entry["style"], repeats=1)
    assert res.svg_body.startswith("<svg")
    assert res.svg_annotation.startswith("<svg")
    assert res.extra["body_px"] > 0
    assert res.extra["annotation_px"] > 0
    assert res.width == w and res.height == h
    json.dumps(res.model_dump())
