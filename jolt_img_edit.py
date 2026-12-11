#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把原版「图片修图」的本地操作补进 jolt_img：调色、旋转、滤镜、DPI 标定。

全是 PIL 的确定性变换，0 token。
"""
import math
import os

from PIL import Image, ImageEnhance, ImageOps

# 原版界面上的滤镜，名字保持一致，方便对着查
FILTERS = {
    "黑白": "L",
    "复古": "sepia",
    "胶片": "film",
    "冷调": "cool",
    "暖调": "warm",
    "高反差": "contrast",
    "褪色": "fade",
}


def _open(path):
    img = Image.open(path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        base = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(base, img).convert("RGB")
    return img


def _out(src, img, suffix):
    stem, _ = os.path.splitext(src)
    p = f"{stem}-{suffix}.png"
    img.save(p)
    return p


def tune(path, brightness=1.0, contrast=1.0, saturation=1.0, warmth=0.0):
    """调色。brightness/contrast/saturation 是倍数（1 为原样），warmth -1..1。"""
    img = _open(path)
    if brightness and float(brightness) != 1.0:
        img = ImageEnhance.Brightness(img).enhance(float(brightness))
    if contrast and float(contrast) != 1.0:
        img = ImageEnhance.Contrast(img).enhance(float(contrast))
    if saturation and float(saturation) != 1.0:
        img = ImageEnhance.Color(img).enhance(float(saturation))
    w = float(warmth or 0)
    if w:
        # 暖：加红减蓝；冷：反过来
        r, g, b = img.split()
        r = r.point(lambda v: max(0, min(255, int(v + 28 * w))))
        b = b.point(lambda v: max(0, min(255, int(v - 28 * w))))
        img = Image.merge("RGB", (r, g, b))
    tag = "调色"
    return _out(path, img, tag)


def rotate(path, degrees=90):
    """旋转，扩展画布不裁切。90 的倍数走无损路径。"""
    img = _open(path)
    d = float(degrees or 90)
    if d % 90 == 0:
        img = img.rotate(-d, expand=True)
    else:
        img = img.rotate(-d, expand=True, resample=Image.BICUBIC)
    return _out(path, img, "旋转")


def apply_filter(path, name="复古"):
    """滤镜。名字见 FILTERS，认不出就报清楚。"""
    key = (name or "").strip()
    kind = FILTERS.get(key)
    if not kind:
        raise ValueError("不认识这个滤镜：%s（可用：%s）" % (key, "、".join(FILTERS)))
    img = _open(path)
    if kind == "L":
        img = ImageOps.grayscale(img).convert("RGB")
    elif kind == "sepia":
        gray = ImageOps.grayscale(img).convert("RGB")
        r, g, b = gray.split()
        r = r.point(lambda v: min(255, int(v * 1.20 + 24)))
        g = g.point(lambda v: min(255, int(v * 1.04 + 6)))
        b = b.point(lambda v: int(v * 0.82))
        img = Image.merge("RGB", (r, g, b))
    elif kind == "film":
        img = ImageEnhance.Contrast(img).enhance(0.88)
        img = ImageEnhance.Color(img).enhance(0.9)
        r, g, b = img.split()
        r = r.point(lambda v: min(255, int(v * 1.04 + 6)))
        b = b.point(lambda v: min(255, int(v * 1.06 + 10)))
        img = Image.merge("RGB", (r, g, b))
    elif kind == "cool":
        r, g, b = img.split()
        r = r.point(lambda v: int(v * 0.94))
        b = b.point(lambda v: min(255, int(v * 1.08 + 8)))
        img = Image.merge("RGB", (r, g, b))
    elif kind == "warm":
        r, g, b = img.split()
        r = r.point(lambda v: min(255, int(v * 1.08 + 10)))
        b = b.point(lambda v: int(v * 0.92))
        img = Image.merge("RGB", (r, g, b))
    elif kind == "contrast":
        img = ImageEnhance.Contrast(img).enhance(1.45)
    elif kind == "fade":
        img = Image.blend(img, Image.new("RGB", img.size, (244, 240, 232)), 0.22)
    return _out(path, img, "滤镜")


def set_dpi(path, dpi=300):
    """写印刷 DPI 标定（只改元数据，不改像素）。"""
    img = Image.open(path)
    d = int(dpi or 300)
    stem, ext = os.path.splitext(path)
    p = f"{stem}-{d}dpi.png"
    img.save(p, dpi=(d, d))
    return p
