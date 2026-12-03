"""生成 Jolt 图标：深色圆角方块 + 青色闪电。"""
import os

from PIL import Image, ImageDraw

BG = (27, 28, 31, 255)
EDGE = (51, 54, 60, 255)
ACCENT = (77, 182, 172, 255)
GLOW = (77, 182, 172, 70)

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角底
d.rounded_rectangle([16, 16, S - 16, S - 16], radius=110, fill=BG, outline=EDGE, width=8)

# 闪电（相对 0..1 坐标）
pts = [(0.60, 0.14), (0.30, 0.55), (0.47, 0.55),
       (0.38, 0.86), (0.72, 0.44), (0.53, 0.44)]
bolt = [(x * S, y * S) for x, y in pts]

# 先画一层发光
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
gd = ImageDraw.Draw(glow)
gd.polygon(bolt, fill=GLOW)
from PIL import ImageFilter
glow = glow.filter(ImageFilter.GaussianBlur(14))
img.alpha_composite(glow)

d.polygon(bolt, fill=ACCENT)

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "assets", "jolt.ico")
os.makedirs(os.path.dirname(out), exist_ok=True)
img.save(out, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
png = out.replace(".ico", ".png")
img.resize((256, 256), Image.LANCZOS).save(png)
print("icon:", out, os.path.getsize(out), "bytes")
