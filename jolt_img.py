#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片的本地操作：加文字、拼图、缩放。

AI 不用参与——它只给文字和坐标，画由这里画。
"""
import os


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
        return Image, ImageDraw, ImageFont
    except ImportError:
        raise RuntimeError(
            "图片操作需要 Pillow：pip install pillow") from None


def _font(size):
    _, _, ImageFont = _pil()
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_text(path, text, x, y, size=24, color="white", out=None):
    """在图片的 (x, y) 处写一行字，返回新图片路径"""
    Image, ImageDraw, _ = _pil()
    if not os.path.isfile(path):
        raise RuntimeError(f"图片不存在: {path}")
    img = Image.open(path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.text((int(x), int(y)), text, font=_font(int(size)), fill=color)
    img = Image.alpha_composite(img, overlay)
    target = out or _next_path(path)
    img.convert("RGB").save(target)
    return target


def _next_path(path):
    base, ext = os.path.splitext(path)
    n = 1
    while True:
        cand = f"{base}-{n}{ext or '.png'}"
        if not os.path.exists(cand):
            return cand
        n += 1


def resize(path, w, h, out=None):
    Image, _, _ = _pil()
    img = Image.open(path)
    img = img.resize((int(w), int(h)))
    target = out or _next_path(path)
    img.save(target)
    return target
