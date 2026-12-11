"""按颜色把「工件本体 / 标注」两图层从输入截图中分开。

输入截图约定：本体使用**中性色**（黑 / 白 / 灰），标注使用**彩色**（尺寸红 / 文字蓝 / 中心线绿）。
这与参考工程 ``module_cad/utils/clean.py`` 的 ``ink_split`` 先验一致：
``colored → 辅助（标注）``，``neutral → 本体``。

本模块不使用真值，只按 HSV 色度判断；模糊变体下同样成立。
"""

from __future__ import annotations

import cv2
import numpy as np


def _to_png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("PNG 编码失败")
    return buf.tobytes()


def _render_mask(mask: np.ndarray) -> np.ndarray:
    out = np.full((*mask.shape, 3), 255, np.uint8)
    out[mask] = (0, 0, 0)
    return out


def _otsu(values: np.ndarray, floor: int) -> int:
    """对取值做 Otsu 自适应阈值（不绑定某套配色）；空输入返回 floor。"""
    if values.size == 0:
        return floor
    v = np.clip(values, 0, 255).astype(np.uint8).reshape(-1, 1)
    t, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return max(int(t), floor)


def _kmeans1d(values: np.ndarray, k: int = 3, iters: int = 30) -> np.ndarray:
    """一维 k-means（分位数初始化，结果确定）；返回升序簇心。"""
    vals = values.astype(np.float32).reshape(-1)
    if vals.size == 0:
        return np.zeros(k, np.float32)
    centers = np.quantile(vals, [(i + 0.5) / k for i in range(k)]).astype(np.float32)
    for _ in range(iters):
        idx = np.argmin(np.abs(vals[:, None] - centers[None, :]), axis=1)
        new = np.array([vals[idx == j].mean() if np.any(idx == j) else centers[j]
                        for j in range(k)], np.float32)
        if np.allclose(new, centers):
            break
        centers = new
    return np.sort(centers)


def saturation_threshold(sat: np.ndarray) -> int:
    """油墨像素饱和度 → 「中性 / 彩色」切分点。

    本体恒为中性（饱和度≈0），标注为彩色；对饱和度做一维三均值聚类，最低簇即本体，
    取最低簇与次低簇的中点。下限 40 用于吸收 JPEG 压缩在浅色本体上产生的微弱偏色；
    用饱和度而不是原始色度，是因为暗底细线的色度会被背景拉低，饱和度更稳。
    """
    if sat.size == 0:
        return 40
    centers = _kmeans1d(sat)
    return int(max(40, (float(centers[0]) + float(centers[1])) / 2.0))


def split_layers(png: bytes, **_: object) -> tuple[bytes, bytes, dict]:
    """输入 PNG → (body_png, annotation_png, info)。

    亮度阈值用 Otsu、中性 / 彩色拆分用饱和度一维三均值聚类，均自适应，不针对任何一套配色调参。
    """
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码 PNG")
    band = max(2, int(min(img.shape[:2]) * 0.02))
    border = np.concatenate([
        img[:band].reshape(-1, 3), img[-band:].reshape(-1, 3),
        img[:, :band].reshape(-1, 3), img[:, -band:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    dist8 = np.clip(np.abs(img.astype(np.int32) - bg).sum(axis=2) / 3.0, 0, 255)
    ink = dist8 > _otsu(dist8, floor=25)
    if int(ink.sum()) < 32:
        empty = np.full_like(img, 255)
        return _to_png(img), _to_png(empty), {"ink_px": 0, "body_px": 0, "annotation_px": 0}

    chroma = (img.max(axis=2).astype(np.int16) - img.min(axis=2).astype(np.int16))
    sat = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 1].astype(np.int16)
    t_sat = saturation_threshold(sat[ink])
    colored = ink & (sat > t_sat)
    body_mask = ink & ~colored
    ann_mask = ink & colored
    info = {
        "ink_px": int(ink.sum()),
        "body_px": int(body_mask.sum()),
        "annotation_px": int(ann_mask.sum()),
        "ink_threshold": int(_otsu(dist8, floor=25)),
        "saturation_threshold": t_sat,
        "max_chroma": int(chroma[ink].max()) if ink.any() else 0,
    }
    return _to_png(_render_mask(body_mask)), _to_png(_render_mask(ann_mask)), info


# 标注内部再分两类：尺寸 / 引线等「标注线」与中心线等「辅助线」用不同色相。
# 数据集约定辅助线为绿 / 青系，标注线为红 / 暖色系；阈值按色相区间给，不绑定具体配色。
AUX_HUE_RANGE = (28, 115)  # OpenCV H：约 56°~230°，覆盖绿 / 青 / 蓝绿


def annotation_hue_masks(png: bytes) -> tuple[np.ndarray, np.ndarray, dict]:
    """彩色墨迹 → (dim_mask, aux_mask, info)。

    ``dim``：尺寸 / 尺寸界线 / 箭头 / 文字（暖色）；``aux``：中心线 / 辅助线（绿青系）。
    只依赖色相，不读文件名或 GT 配色；换主题只要标注与辅助仍用两种色相即可。
    """
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码 PNG")
    band = max(2, int(min(img.shape[:2]) * 0.02))
    border = np.concatenate([
        img[:band].reshape(-1, 3), img[-band:].reshape(-1, 3),
        img[:, :band].reshape(-1, 3), img[:, -band:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    dist8 = np.clip(np.abs(img.astype(np.int32) - bg).sum(axis=2) / 3.0, 0, 255)
    ink = dist8 > _otsu(dist8, floor=25)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype(np.int16)
    colored = ink & (sat > saturation_threshold(sat[ink]))
    hue = hsv[:, :, 0]
    aux = colored & (hue >= AUX_HUE_RANGE[0]) & (hue <= AUX_HUE_RANGE[1])
    dim = colored & ~aux
    info = {"dim_px": int(dim.sum()), "aux_px": int(aux.sum()),
            "colored_px": int(colored.sum())}
    return dim, aux, info
