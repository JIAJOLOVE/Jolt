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


def render(size):
    """按目标尺寸决定画什么"""
    s = size * 4                      # 先大后缩，边缘才干净
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([s * 0.03, s * 0.03, s * 0.97, s * 0.97],
                        radius=int(s * 0.22), fill=BG, outline=EDGE, width=max(2, s // 64))

    big = size >= 64                  # 64 以上才用字标
    if big:
        ox, oy, ow, oh = draw_wordmark(d, s, (232, 234, 238, 255))
        # 闪电嵌进 O 的圈里
        cx, cy = ox + ow / 2, oy + oh / 2
        bw = ow * 0.74
        bolt = [(cx + (x - 0.5) * bw, cy + (y - 0.5) * bw * 1.05) for x, y in BOLT]
    else:
        scale = 0.80
        bolt = [((x * scale + 0.5 - 0.5 * scale) * s,
                 (y * scale + 0.5 - 0.5 * scale) * s) for x, y in BOLT]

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
    import io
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
