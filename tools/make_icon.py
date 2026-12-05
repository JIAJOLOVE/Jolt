"""生成 Jolt 图标：大尺寸带 JOLT 字标，小尺寸是「一圈 O 里一道闪电」。

为什么分两套：16px 上画字只会糊成一团，所以大图标用 J-T-L 字标（O 压在横杠上），
小图标换成放大的「O 里闪电」——缩到 16px 还能认出是个圈里劈了一下。

为什么不用模型出图：扩散模型给的是「像那么回事」的糊图，做不了精确字形；
图标必须每个尺寸单独调笔画粗细，所以这里全是几何绘制。
"""
import os
import struct

from PIL import Image, ImageDraw, ImageFont, ImageFilter

BG = (27, 28, 31, 255)
EDGE = (51, 54, 60, 255)
BAR = (232, 234, 238, 255)
RING = (236, 238, 242, 255)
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


def draw_wordmark(d, s, color):
    """J T L 一行，O 压在 T 上面——紧凑的方阵标。返回 O 的位置。"""
    f = _font(int(s * 0.32))
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    def box(ch):
        b = probe.textbbox((0, 0), ch, font=f)
        return b[2] - b[0], b[3] - b[1], b

    wj, hj, bj = box("J")
    wt, ht, bt = box("T")
    wl, hl, bl = box("L")
    wo, ho, bo = box("O")

    gap = s * 0.055
    total = wj + gap + wt + gap + wl
    x = (s - total) / 2
    base = s * 0.82

    # 三个字底部共用一条基线
    jx = x - bj[0]
    tx = x + wj + gap - bt[0]
    lx = x + wj + gap + wt + gap - bl[0]
    ty = base - bt[3]
    d.text((jx, base - bj[3]), "J", font=f, fill=color)
    d.text((tx, ty), "T", font=f, fill=color)
    d.text((lx, base - bl[3]), "L", font=f, fill=color)

    # 横杠从 J 一直连到 L，三个字挂在同一条杠上
    stroke = s * 0.042
    bar_y = ty + bt[1] + ht * 0.06 - stroke / 2
    bar_x0 = jx + bj[0] + stroke * 0.30
    bar_x1 = lx + bl[0] + wl - stroke * 0.30
    d.rounded_rectangle([bar_x0, bar_y, bar_x1, bar_y + stroke],
                        radius=stroke * 0.35, fill=color)

    # O 坐在 T 的横杠上，底边压进去一点
    ox = tx + bt[0] + (wt - wo) / 2
    oy = base - bt[3] - ho + s * 0.018
    pos = (ox - bo[0], oy - bo[1])
    d.text(pos, "O", font=f, fill=color)
    bb = d.textbbox(pos, "O", font=f)
    return (bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1])


def scaled_bolt(cx, cy, height, widen=1.0):
    """把 0..1 的闪电按包围盒缩放到目标高度，居中在 (cx, cy)"""
    xs = [p[0] for p in BOLT]
    ys = [p[1] for p in BOLT]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    width = height * (x1 - x0) / (y1 - y0) * widen
    return [(cx + (x - (x0 + x1) / 2) / (x1 - x0) * width,
             cy + (y - (y0 + y1) / 2) / (y1 - y0) * height) for x, y in BOLT]


def small_geometry(size):
    """小图标该多粗、多大：越小的尺寸笔画越粗，否则缩下去圈就断了"""
    if size <= 20:
        return 0.78, 0.150, 0.50
    if size <= 32:
        return 0.74, 0.125, 0.50
    return 0.72, 0.110, 0.48


def render(size):
    """按目标尺寸决定画什么"""
    s = size * 4                      # 先大后缩，边缘才干净
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([s * 0.03, s * 0.03, s * 0.97, s * 0.97],
                        radius=int(s * 0.22), fill=BG, outline=EDGE,
                        width=max(2, s // 64))

    if size >= 64:                    # 大尺寸：J-T-L 字标，闪电嵌进 O 的圈里
        ox, oy, ow, oh = draw_wordmark(d, s, BAR)
        cx, cy = ox + ow / 2, oy + oh / 2
        bw = ow * 0.74
        bolt = [(cx + (x - 0.5) * bw, cy + (y - 0.5) * bw * 1.05)
                for x, y in BOLT]
    else:                             # 小尺寸：放大的 O + 闪电
        ring, stroke, bolt_h = small_geometry(size)
        cx = cy = s / 2
        r = ring * s / 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=RING,
                  width=max(2, int(stroke * s)))
        bolt = scaled_bolt(cx, cy, bolt_h * s, widen=1.12)

    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(bolt, fill=GLOW)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.025)))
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
    for y in range(h - 1, -1, -1):          # 自下而上
        row = bytearray()
        for x in range(w):
            r, g, b, a = px[x, y]
            row += bytes((b, g, r, a))       # BGRA
        rows += bytes(row)
    mask_row = ((w + 31) // 32) * 4
    rows += b"\x00" * (mask_row * h)         # AND 掩码全 0（用 alpha）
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


def preview(sizes=(256, 128, 64, 48, 32, 24, 16)):
    """拼一张对比图：左到右由大到小，一眼看出两套画法的分界"""
    pad = 14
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
