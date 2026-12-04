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


def scale(path, factor, out=None):
    """按比例缩放——图越小，图像 token 越少"""
    Image, _, _ = _pil()
    img = Image.open(path)
    w = max(1, int(img.width * factor))
    h = max(1, int(img.height * factor))
    img = img.resize((w, h))
    target = out or _next_path(path)
    img.save(target)
    return target


def crop(path, x, y, w, h, out=None):
    """裁一块出来——look 找到大致位置后，放大看细节"""
    Image, _, _ = _pil()
    img = Image.open(path)
    x, y, w, h = int(x), int(y), max(1, int(w)), max(1, int(h))
    img = img.crop((x, y, x + w, y + h))
    target = out or _next_path(path)
    img.save(target)
    return target


def blur(path, x, y, w, h, out=None):
    """把一块打模糊——发给模型前盖掉敏感信息"""
    Image, ImageDraw, _ = _pil()
    from PIL import ImageFilter
    img = Image.open(path).convert("RGB")
    x, y, w, h = int(x), int(y), max(1, int(w)), max(1, int(h))
    region = img.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(12))
    img.paste(region, (x, y))
    target = out or _next_path(path)
    img.save(target)
    return target


def rect(path, x, y, w, h, color="red", width=3, out=None):
    """画个框——标出问题区域，给人看"""
    Image, ImageDraw, _ = _pil()
    img = Image.open(path).convert("RGB")
    d = ImageDraw.Draw(img)
    d.rectangle([int(x), int(y), int(x) + int(w), int(y) + int(h)],
                outline=color, width=int(width))
    target = out or _next_path(path)
    img.save(target)
    return target
