"""像素级指标：墨迹 F1 / IoU（带容差）、像素 Chamfer、图层 IoU（语义配色风格）。

- 墨迹：与该图自身背景色（边框像素中位数）色差 > 150 的像素；对黑白背景都成立。
- 容差：预测 / 真值各膨胀 tol 像素后再求交，吸收 1~2 px 的描边偏差。
- 图层 IoU：仅对语义配色风格（color / dark_color）计算；把墨迹像素按最近调色板颜色归入
  几何 / 尺寸 / 文字 / 中心线，再逐类求容差 IoU，衡量「图层分离」能力。
"""

from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage

from ..data.render import STYLES
from ..data.sources import SEMANTIC_COLORS

INK_T = 150


def bg_color(img: np.ndarray) -> np.ndarray:
    border = np.concatenate([img[0], img[-1], img[:, 0], img[:, -1]])
    return np.median(border, axis=0)


def ink_mask(img: np.ndarray) -> np.ndarray:
    return np.abs(img.astype(np.int32) - bg_color(img).astype(np.int32)).sum(-1) > INK_T


def _dilate(mask: np.ndarray, tol: int) -> np.ndarray:
    if tol <= 0:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * tol + 1, 2 * tol + 1))
    return cv2.dilate(mask.astype(np.uint8), k).astype(bool)


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 1.0


def _tol_iou(a: np.ndarray, b: np.ndarray, tol: int) -> float:
    union = a | b
    if not union.any():
        return 1.0
    inter = (a & _dilate(b, tol)) | (b & _dilate(a, tol))
    return float(inter.sum() / union.sum())


def _dist_mean_p90(dist: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    if not mask.any():
        return (float("nan"), float("nan"))
    d = dist[mask]
    return (float(d.mean()), float(np.percentile(d, 90)))


def palette_for(style: str) -> dict[str, np.ndarray] | None:
    cfg = STYLES.get(style)
    if not cfg or not cfg["mode"].startswith("semantic"):
        return None
    pal = {k: np.array([int(v[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.int32) for k, v in SEMANTIC_COLORS.items()}
    if cfg["mode"] == "semantic_invert":
        pal = {k: 255 - v for k, v in pal.items()}
    return pal


def _classify(img: np.ndarray, mask: np.ndarray, pal: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    names = list(pal)
    stack = np.stack([pal[n] for n in names])  # (K,3)
    diff = np.abs(img.astype(np.int32) - stack[None, None]).sum(-1)  # (H,W,K)
    idx = diff.argmin(-1)
    return {n: mask & (idx == i) for i, n in enumerate(names)}


def raster_metrics(gt: np.ndarray, pred: np.ndarray, style: str, tol: int = 2,
                   use_palette: bool = True) -> dict:
    m_gt, m_pred = ink_mask(gt), ink_mask(pred)
    dg = ndimage.distance_transform_edt(~m_gt)
    dp = ndimage.distance_transform_edt(~m_pred)
    g2p = _dist_mean_p90(dp, m_gt)
    p2g = _dist_mean_p90(dg, m_pred)
    recall = float((m_gt & _dilate(m_pred, tol)).sum() / m_gt.sum()) if m_gt.any() else float("nan")
    precision = float((m_pred & _dilate(m_gt, tol)).sum() / m_pred.sum()) if m_pred.sum() else float("nan")
    out = {
        "ink_px_gt": int(m_gt.sum()), "ink_px_pred": int(m_pred.sum()),
        "ink_recall": recall, "ink_precision": precision,
        "ink_f1": (2 * precision * recall / (precision + recall)) if precision and recall and precision + recall > 0 else 0.0,
        "ink_iou": _iou(m_gt, m_pred), "ink_iou_tol": _tol_iou(m_gt, m_pred, tol),
        "gt_to_pred_mean_px": g2p[0], "gt_to_pred_p90_px": g2p[1],
        "pred_to_gt_mean_px": p2g[0], "pred_to_gt_p90_px": p2g[1],
    }
    pal = palette_for(style) if use_palette else None
    if pal is not None:
        cg, cp = _classify(gt, m_gt, pal), _classify(pred, m_pred, pal)
        out["layer_iou"] = {n: _iou(cg[n], cp[n]) for n in pal}
        out["layer_iou_tol"] = {n: _tol_iou(cg[n], cp[n], tol) for n in pal}
        out["layer_recall"] = {n: (float((cg[n] & _dilate(cp[n], tol)).sum() / cg[n].sum()) if cg[n].sum() else None) for n in pal}
    return out


def mask_metrics(pred_ink: np.ndarray, gt_mask: np.ndarray, tol: int = 2) -> dict:
    """把预测的全部墨迹视为「工件候选」，与 GT 的某一图层掩膜比较。"""
    if not gt_mask.any():
        return {"gt_px": 0, "pred_px": int(pred_ink.sum()), "recall": None,
                "precision": None, "f1": None, "iou_tol": None}
    tp = pred_ink & _dilate(gt_mask, tol)
    fp = pred_ink & ~_dilate(gt_mask, tol)
    fn = gt_mask & ~_dilate(pred_ink, tol)
    recall = float((gt_mask & _dilate(pred_ink, tol)).sum() / gt_mask.sum())
    precision = float(tp.sum() / max(int(pred_ink.sum()), 1))
    f1 = (2 * precision * recall / (precision + recall)) if precision + recall > 0 else 0.0
    return {"gt_px": int(gt_mask.sum()), "pred_px": int(pred_ink.sum()),
            "tp_px": int(tp.sum()), "fp_px": int(fp.sum()), "fn_px": int(fn.sum()),
            "recall": recall, "precision": precision, "f1": f1,
            "iou_tol": _tol_iou(pred_ink, gt_mask, tol)}


def layer_coverage(pred_ink: np.ndarray, gt_mask: np.ndarray, tol: int = 2) -> float | None:
    """GT 某图层被预测墨迹覆盖的比例（不惩罚预测多画的部分）。"""
    if not gt_mask.any():
        return None
    return float((gt_mask & _dilate(pred_ink, tol)).sum() / gt_mask.sum())
