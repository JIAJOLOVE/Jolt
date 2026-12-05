"""生成 Jolt 图标：一个 O，里面一道闪电。

为什么不用模型出图：图标要在 16px 上还能认出形状，必须每个尺寸单独调笔画粗细，
扩散模型给的是「像那么回事」的糊图，缩到 16px 就只剩一团噪点。

所以这里全是几何绘制：外圈 O 用圆环，闪电用多边形，按尺寸调粗 →
大尺寸细一点、16px 粗一点，缩下去才不会断。
"""
import os
import struct

from PIL import Image, ImageDraw, ImageFilter

BG = (27, 28, 31, 255)
EDGE = (51, 54, 60, 255)
O_RING = (236, 238, 242, 255)
ACCENT = (77, 182, 172, 255)
GLOW = (77, 182, 172, 90)

# 闪电（0..1 坐标，按包围盒缩放）
BOLT = [(0.62, 0.10), (0.26, 0.56), (0.46, 0.56),
        (0.38, 0.90), (0.76, 0.44), (0.55, 0.44)]


def scaled_bolt(cx, cy, height, widen=1.0):
    """把 0..1 的闪电按包围盒缩放到目标高度，居中在 (cx, cy)"""
    xs = [p[0] for p in BOLT]
    ys = [p[1] for p in BOLT]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    width = height * (x1 - x0) / (y1 - y0) * widen
    return [(cx + (x - (x0 + x1) / 2) / (x1 - x0) * width,
             cy + (y - (y0 + y1) / 2) / (y1 - y0) * height) for x, y in BOLT]


def geometry(size):
    """这个尺寸该多粗、多大：小图标要更粗，否则缩下去圈就断了"""
    if size <= 20:
        return 0.78, 0.150, 0.50
    if size <= 32:
        return 0.74, 0.125, 0.50
    return 0.70, 0.092, 0.50


def render(size):
    s = size * 4                                  # 先大后缩，边缘才干净
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([s * 0.03, s * 0.03, s * 0.97, s * 0.97],
                        radius=int(s * 0.22), fill=BG, outline=EDGE,
                        width=max(2, s // 64))

    ring, stroke, bolt_h = geometry(size)
    cx = cy = s / 2
    r = ring * s / 2
    w = max(2, int(stroke * s))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=O_RING, width=w)

    bolt = scaled_bolt(cx, cy, bolt_h * s, widen=1.12)
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(bolt, fill=GLOW)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.022)))
    d.polygon(bolt, fill=ACCENT)

    return img.resize((size, size), Image.LANCZOS)


def _dib(img):
    """把 RGBA 图变成 ICO 要求的 DIB（BITMAPINFOHEADER + BGRA + 掩码）。

    PNG 压缩条目只有新版 Windows 认；System.Drawing 之类的老 API 会读成花屏，
    所以 256 以下一律用未压缩的 DIB。
    """
    w, h = img.size
    px = img.convert("RGBA").load()
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = b""
    for y in range(h - 1, -1, -1):                # 自下而上
        row = bytearray()
        for x in range(w):
            r, g, b, a = px[x, y]
            row += bytes((b, g, r, a))            # BGRA
        rows += bytes(row)
    mask_row = ((w + 31) // 32) * 4
    rows += b"\x00" * (mask_row * h)              # AND 掩码全 0（用 alpha）
    return header + rows


def save_ico(path, sizes):
    """手写 ICO 容器，让每个尺寸用不同的图"""
    blobs = []
    for n in sizes:
        im = render(n)
        if n >= 256:
            import io
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            blobs.append((n, buf.getvalue()))
        else:
            blobs.append((n, _dib(im)))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for n, blob in blobs:
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0,
                               1, 32, len(blob), offset)
        offset += len(blob)
        data += blob
    with open(path, "wb") as fh:
        fh.write(header + entries + data)


def preview(sizes=(256, 64, 48, 32, 24, 16)):
    """拼一张对比图：左到右由大到小，直接看每档清不清楚"""
    pad = 16
    width = sum(sizes) + pad * (len(sizes) + 1)
    height = max(sizes) + pad * 2
    sheet = Image.new("RGBA", (width, height), (245, 246, 248, 255))
    x = pad
    for n in sizes:
        im = render(n)
        sheet.alpha_composite(im, (x, (height - n) // 2))
        x += n + pad
    return sheet


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "assets", "jolt.ico")
    save_ico(out, [16, 24, 32, 48, 64, 128, 256])
    render(256).save(out.replace(".ico", ".png"))
    render(64).save(os.path.join(root, "assets", "jolt-64.png"))
    preview().save(os.path.join(root, "assets", "_preview.png"))
    print("icon:", out, os.path.getsize(out), "bytes")
    print("preview:", os.path.join(root, "assets", "_preview.png"))


if __name__ == "__main__":
    main()
