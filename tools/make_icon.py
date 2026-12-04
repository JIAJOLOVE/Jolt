"""生成 Jolt 图标：大尺寸带 JOLT 字标，小尺寸只留闪电。

真实软件的图标都是分尺寸画的——16px 上的字只会糊成一团，
所以小图标放大图形、去掉文字。
"""
import os
import struct

from PIL import Image, ImageDraw, ImageFont, ImageFilter

BG = (27, 28, 31, 255)
EDGE = (51, 54, 60, 255)
ACCENT = (77, 182, 172, 255)
GLOW = (77, 182, 172, 70)

# 闪电（0..1 坐标）
BOLT = [(0.62, 0.12), (0.28, 0.54), (0.47, 0.54),
        (0.36, 0.88), (0.74, 0.42), (0.53, 0.42)]


def _font(size):
    for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render(size):
    """按目标尺寸决定画什么"""
    s = size * 4                      # 先大后缩，边缘才干净
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([s * 0.03, s * 0.03, s * 0.97, s * 0.97],
                        radius=int(s * 0.22), fill=BG, outline=EDGE, width=max(2, s // 64))

    big = size >= 64                  # 64 以上才放字
    scale = 0.80 if not big else 0.62
    top = 0.06 if not big else -0.02

    def pt(x, y):
        return (x * s, (y + top) * s)

    bolt = [pt(x * scale + (0.5 - 0.5 * scale), y * scale * 1.0 + 0.5 * (1 - scale))
            for x, y in BOLT]
    if big:
        bolt = [(x, y * 0.72) for x, y in bolt]     # 上面给字让位

    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(bolt, fill=GLOW)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.03)))
    d.polygon(bolt, fill=ACCENT)

    if big:
        text = "JOLT"
        fs = int(s * 0.20)
        f = _font(fs)
        box = d.textbbox((0, 0), text, font=f)
        tw = box[2] - box[0]
        d.text(((s - tw) / 2 - box[0], s * 0.735), text, font=f, fill=(230, 232, 236, 255))

    return img.resize((size, size), Image.LANCZOS)


def save_ico(path, sizes):
    """手写 ICO 容器，让每个尺寸用不同的图"""
    imgs = [(n, render(n)) for n in sizes]
    blobs = []
    for n, im in imgs:
        import io
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        blobs.append((n, buf.getvalue()))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for n, blob in blobs:
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0,
                               1, 32, len(blob), offset)
        offset += len(blob)
        data += blob
    with open(path, "wb") as f:
        f.write(header + entries + data)


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "assets", "jolt.ico")
    save_ico(out, [16, 24, 32, 48, 64, 128, 256])
    render(256).save(out.replace(".ico", ".png"))
    print("icon:", out, os.path.getsize(out), "bytes")

    # 安装用的单尺寸图（快捷方式提取不出来时兜底）
    render(64).save(os.path.join(root, "assets", "jolt-64.png"))


if __name__ == "__main__":
    main()
