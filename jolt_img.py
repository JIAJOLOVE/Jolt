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

def repaint(path, layers=5, block=4, out=None):
    """一笔一笔重绘：按亮度分层，每层沿梯度方向落笔，颜色取自原图。

    纯确定性计算——没有模型参与。返回新图片路径。
    """
    import math
    from PIL import Image, ImageDraw, ImageFilter

    src = Image.open(path).convert("RGB")
    # 放到合适大小，笔画才有意义
    w, h = src.size
    scale = min(1.0, 640 / max(w, h))
    if scale < 1.0:
        src = src.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    W, H = src.size

    gray = src.convert("L")
    kx = ImageFilter.Kernel((3, 3), [-1, 0, 1, -2, 0, 2, -1, 0, 1], scale=1)
    ky = ImageFilter.Kernel((3, 3), [-1, -2, -1, 0, 0, 0, 1, 2, 1], scale=1)
    gx = gray.filter(kx).load()
    gy = gray.filter(ky).load()
    px = src.load()

    # 先铺一层模糊原图当底色，笔画之间就不会露出白底
    canvas = src.resize((max(1, W // 8), max(1, H // 8)), Image.LANCZOS)
    canvas = canvas.resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(3))
    d = ImageDraw.Draw(canvas)

    cells = []
    for y in range(0, H - block, block):
        for x in range(0, W - block, block):
            cx, cy = x + block // 2, y + block // 2
            r = g = b = n = 0
            for yy in range(y, y + block):
                for xx in range(x, x + block):
                    p0 = px[xx, yy]
                    r += p0[0]; g += p0[1]; b += p0[2]; n += 1
            col = (r // n, g // n, b // n)
            lum = (col[0] * 299 + col[1] * 587 + col[2] * 114) // 1000
            # 梯度决定走向；平坦处梯度为 0，给一个确定性的伪随机角度，
            # 否则所有笔画都会朝同一个方向，画面变成竖条纹
            gxv, gyv = gx[cx, cy], gy[cx, cy]
            mag = abs(gxv) + abs(gyv)
            if mag < 8:
                ang = ((x * 37 + y * 61) % 180) * math.pi / 180
            else:
                ang = math.atan2(gyv, gxv) + math.pi / 2
            cells.append((lum, cx, cy, col, ang))

    # 暗的先画，亮的后压上去——像油画从底色往上堆
    band = (max(1, 255 // max(1, layers)))
    cells.sort(key=lambda c: c[0] // band)

    ln = block * 1.35
    for lum, cx, cy, col, ang in cells:
        dx, dy = math.cos(ang) * ln / 2, math.sin(ang) * ln / 2
        wdt = max(2, int(block * 1.15))
        j = ((cx * 7 + cy * 13) % 13) - 6      # 确定性扰动
        col2 = (max(0, min(255, col[0] + j)),
                max(0, min(255, col[1] + j)),
                max(0, min(255, col[2] + j)))
        d.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=col2, width=wdt)

    # 第二遍：细节区加密。梯度大的地方用半块大小的短笔，
    # 平坦区保持大笔横扫——同样的笔数，细节更清楚
    detail = 0
    for y in range(0, H - block, block // 2):
        for x in range(0, W - block, block // 2):
            cx, cy = x + block // 4, y + block // 4
            gxv, gyv = gx[cx, cy], gy[cx, cy]
            if abs(gxv) + abs(gyv) < 26:
                continue
            r = g = b = n = 0
            hb = max(1, block // 2)
            for yy in range(y, min(y + hb, H)):
                for xx in range(x, min(x + hb, W)):
                    p0 = px[xx, yy]
                    r += p0[0]; g += p0[1]; b += p0[2]; n += 1
            if not n:
                continue
            col = (r // n, g // n, b // n)
            ang = math.atan2(gyv, gxv) + math.pi / 2
            ln2 = block * 0.75
            dx, dy = math.cos(ang) * ln2 / 2, math.sin(ang) * ln2 / 2
            d.line([(cx - dx, cy - dy), (cx + dx, cy + dy)],
                   fill=col, width=max(2, block // 2))
            detail += 1

    target = out or _next_path(path)
    canvas.save(target)
    return target
