"""向量级与文字级指标（需要 GT 矢量）。"""

from __future__ import annotations

import difflib

import numpy as np
from scipy.spatial import cKDTree

from ..svgtools import sample_strokes, structure, texts


def vector_metrics(gt_svg: str, pred_svg: str, width: int, height: int, step_px: float = 3.0) -> dict:
    """线条几何（不含文字）的对称 Chamfer，单位 px，并按图像对角线归一化（‰）。"""
    diag = float(np.hypot(width, height))
    a = sample_strokes(gt_svg, width, height, step_px)
    b = sample_strokes(pred_svg, width, height, step_px)
    if len(a) == 0 or len(b) == 0:
        return {"vec_gt_points": int(len(a)), "vec_pred_points": int(len(b))}
    d_ab = cKDTree(b).query(a, workers=-1)[0]
    d_ba = cKDTree(a).query(b, workers=-1)[0]
    def describe(d):
        return {"mean_px": float(d.mean()), "p90_px": float(np.percentile(d, 90)),
                "mean_permil_diag": float(d.mean() / diag * 1000)}

    return {"vec_gt_points": int(len(a)), "vec_pred_points": int(len(b)),
            "vec_gt_to_pred": describe(d_ab), "vec_pred_to_gt": describe(d_ba)}


def _norm(s: str) -> str:
    return "".join(ch.lower() for ch in s if ch.isalnum())


def text_metrics(gt_svg: str, pred_svg: str) -> dict:
    """GT 文本条目在预测文本中的最佳相似度（difflib，忽略大小写与空白）。"""
    gt, pred = texts(gt_svg), texts(pred_svg)
    pn = [_norm(p) for p in pred]
    ratios = []
    for g in gt:
        gn = _norm(g)
        if not gn:
            continue
        best = max((difflib.SequenceMatcher(None, gn, p).ratio() for p in pn), default=0.0)
        ratios.append(best)
    n = len(ratios)
    return {"text_gt_count": n, "text_pred_count": len(pred),
            "text_recall": (float(np.mean(ratios)) if n else None),
            "text_exact_rate": (float(np.mean([r >= 0.999 for r in ratios])) if n else None)}


def structure_metrics(pred_svg: str, gt_svg: str | None = None) -> dict:
    s = structure(pred_svg) if pred_svg else {"parse_error": "no svg"}
    s = {f"pred_{k}": v for k, v in s.items() if k not in ("by_tag", "viewbox")}
    if gt_svg:
        g = structure(gt_svg)
        s["gt_text_elements"] = g.get("text_elements")
        s["gt_shapes"] = g.get("shapes")
    return s
