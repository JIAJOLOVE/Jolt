"""真正的轮廓追踪：Moore 邻域走边界 + 扫描线洪泛取连通域。

替代上一版的「每行取最左最右」——那种做法会把凹形填成实心块。
"""
import math

import numpy as np


def _find_start(m):
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return None
    k = np.lexsort((xs, ys))[0]
    return int(xs[k]), int(ys[k])


# 顺时针 8 邻域（从正上方开始）
NEIGHBORS = [(0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1)]


def _moore(m, sx, sy):
    """从 (sx, sy) 出发沿边界走一圈，返回像素环"""
    h, w = m.shape
    start = (sx, sy)
    contour = [start]
    cur = start
    b_dir = 7                      # 初始回溯方向：左下
    for _ in range(400000):        # 防御上限
        found = False
        for i in range(8):
            d = (b_dir + i) % 8
            nx, ny = cur[0] + NEIGHBORS[d][0], cur[1] + NEIGHBORS[d][1]
            if 0 <= nx < w and 0 <= ny < h and m[ny, nx]:
                b_dir = (d + 5) % 8    # 回溯方向 = 进来方向的对面偏一格
                cur = (nx, ny)
                contour.append(cur)
                found = True
                break
        if not found:
            break
        if cur == start and len(contour) > 3:
            break
    return contour


def _flood(m, sx, sy):
    """扫描线洪泛，返回该连通域所有像素（用于从工作副本里抹掉）"""
    h, w = m.shape
    stack = [(sx, sy)]
    seen = []
    while stack:
        x, y = stack.pop()
        if not (0 <= x < w and 0 <= y < h) or not m[y, x]:
            continue
        x0 = x
        while x0 > 0 and m[y, x0 - 1]:
            x0 -= 1
        x1 = x
        while x1 + 1 < w and m[y, x1 + 1]:
            x1 += 1
        for xx in range(x0, x1 + 1):
            m[y, xx] = False
            seen.append((xx, y))
        for yy in (y - 1, y + 1):
            if 0 <= yy < h:
                xx = x0
                while xx <= x1:
                    if m[yy, xx]:
                        stack.append((xx, yy))
                        while xx <= x1 and m[yy, xx]:
                            xx += 1
                    xx += 1
    return seen


def components_with_contours(mask, min_area):
    """返回 [(轮廓环, 面积)]，按面积从大到小"""
    m = mask.copy()
    out = []
    while True:
        s = _find_start(m)
        if s is None:
            break
        ring = _moore(m, s[0], s[1])
        interior = _flood(m, s[0], s[1])
        if len(interior) >= min_area and len(ring) >= 3:
            out.append((ring, len(interior)))
    out.sort(key=lambda t: -t[1])
    return out


def rdp(points, eps):
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = math.hypot(dx, dy) or 1e-9
    dmax, index = 0.0, 0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        d = abs(dy * (px - x1) - dx * (py - y1)) / norm
        if d > dmax:
            dmax, index = d, i
    if dmax > eps:
        return rdp(points[:index + 1], eps)[:-1] + rdp(points[index:], eps)
    return [points[0], points[-1]]


def chaikin(points, times):
    for _ in range(times):
        if len(points) < 3:
            break
        out = []
        n = len(points)
        for i in range(n):
            x0, y0 = points[i]
            x1, y1 = points[(i + 1) % n]
            out.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
            out.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
        points = out
    return points


def vectorize(path, colors=8, detail="medium", out=None, bg_skip=True):
    """位图 → SVG。背景色（占比最大的颜色）默认跳过，由白底代替。"""
    from PIL import Image

    eps, min_area, max_side, smooth_n = DETAIL.get(
        (detail or "medium").lower(), DETAIL["medium"])
    colors = max(3, min(16, int(colors or 8)))

    img = Image.open(path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        base = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(base, img)
    img = img.convert("RGB")

    w0, h0 = img.size
    scale = min(1.0, max_side / max(w0, h0))
    if scale < 1.0:
        img = img.resize((max(1, int(w0 * scale)), max(1, int(h0 * scale))), Image.LANCZOS)
    w, h = img.size

    q = img.quantize(colors=colors, method=2)
    pal = q.getpalette() or []
    idx = np.array(q, dtype=np.int16)
    counts = np.bincount(idx.ravel(), minlength=colors)
    bg_index = int(np.argmax(counts)) if bg_skip else -1

    # 全色都画，按面积从大到小叠：先铺背景，字腔这类「内部空洞」
    # 面积更小、后画，正好盖住底下的前景色，字母才不会被填实
    shapes = []
    for ci in range(colors):
        mask = (idx == ci)
        if mask.sum() < min_area:
            continue
        for ring, area in components_with_contours(mask, min_area):
            shapes.append((area, ci, ring))
    shapes.sort(key=lambda t: -t[0])

    paths = []
    for area, ci, ring in shapes:
        r, g, b = pal[ci * 3], pal[ci * 3 + 1], pal[ci * 3 + 2]
        fill = "#%02x%02x%02x" % (r, g, b)
        if True:
            # 闭合轮廓首末点相同，RDP 的基线会退化成 0，必须先去掉重复点
            if len(ring) > 3 and ring[0] == ring[-1]:
                ring = ring[:-1]
            pts = rdp(ring, eps)
            pts = chaikin(pts, smooth_n)
            if len(pts) < 3:
                continue
            d = "M " + " L ".join("%.1f %.1f" % (x, y) for x, y in pts) + " Z"
            paths.append(f'<path d="{d}" fill="{fill}"/>')

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'viewBox="0 0 {w} {h}">\n<rect width="{w}" height="{h}" fill="#ffffff"/>\n'
           + "\n".join(paths) + "\n</svg>\n")

    target = out or (path.rsplit(".", 1)[0] + ".svg")
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    return target


DETAIL = {
    "coarse": (2.4, 32.0, 520, 2),
    "medium": (1.1, 9.0, 700, 2),
    "fine": (0.6, 2.0, 1000, 1),
}
