#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot's first sourdough.

Stdlib-only supersampled rasterizer: draws one 1024x1024 PNG scene of a
tiny earnest kitchen robot hoisting a hilariously lopsided sourdough loaf
overhead like a trophy. Writes /output/entry.png (falls back to ./entry.png
when /output is not writable, for local preview).
"""
import math
import os
import random
import struct
import zlib

SS = 2                 # supersampling factor
W = H = 1024
CW, CH = W * SS, H * SS
rng = random.Random(20261214)


def C(hexstr):
    h = hexstr.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


_TABLES = {}


def _scale_table(alpha):
    if alpha not in _TABLES:
        ia = 1.0 - alpha / 255.0
        _TABLES[alpha] = bytes(int(i * ia) for i in range(256))
    return _TABLES[alpha]


class Canvas:
    def __init__(self):
        self.px = bytearray(CW * CH * 3)

    def span(self, y, x0, x1, col, alpha=255):
        if y < 0 or y >= CH:
            return
        x0 = max(0, int(x0)); x1 = min(CW - 1, int(x1))
        if x1 < x0:
            return
        row = y * CW * 3
        if alpha >= 255:
            seg = bytes(col) * (x1 - x0 + 1)
            self.px[row + x0 * 3: row + (x1 + 1) * 3] = seg
        else:
            # Byte-parallel alpha blend: scale every byte by (1-a) with a
            # translate table, then add the constant colour pattern as one
            # big integer. Each byte sum stays <= 255, so no carry ever
            # crosses into the next channel.
            a = alpha / 255.0
            table = _scale_table(alpha)
            start, end = row + x0 * 3, row + (x1 + 1) * 3
            seg = bytes(self.px[start:end]).translate(table)
            const = bytes((int(col[0] * a), int(col[1] * a),
                           int(col[2] * a))) * (x1 - x0 + 1)
            blended = (int.from_bytes(seg, 'big') +
                       int.from_bytes(const, 'big')).to_bytes(len(seg), 'big')
            self.px[start:end] = blended

    def poly(self, pts, col, alpha=255):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs = []
            for i in range(n):
                x1, y1e = pts[i]
                x2, y2e = pts[(i + 1) % n]
                if (y1e <= yc < y2e) or (y2e <= yc < y1e):
                    xs.append(x1 + (yc - y1e) * (x2 - x1) / (y2e - y1e))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(y, xs[i], xs[i + 1], col, alpha)

    def ellipse(self, cx, cy, rx, ry, col, alpha=255, rot=0.0):
        if rot == 0.0:
            for yy in range(int((cy - ry) * SS), int((cy + ry) * SS) + 1):
                t = ((yy / SS) - cy) / ry
                if abs(t) >= 1:
                    continue
                dx = rx * math.sqrt(1 - t * t)
                self.span(yy, (cx - dx) * SS, (cx + dx) * SS, col, alpha)
        else:
            pts = []
            for i in range(72):
                a = i / 72 * math.tau
                ex, ey = rx * math.cos(a), ry * math.sin(a)
                pts.append((cx + ex * math.cos(rot) - ey * math.sin(rot),
                            cy + ex * math.sin(rot) + ey * math.cos(rot)))
            self.poly(pts, col, alpha)

    def circle(self, cx, cy, r, col, alpha=255):
        self.ellipse(cx, cy, r, r, col, alpha)

    def rrect(self, x, y, w, h, r, col, alpha=255):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                           (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(13):
                a = math.radians(a0 + i * 7.5)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.poly(pts, col, alpha)

    def capsule(self, p1, p2, r, col, alpha=255):
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln * r, dx / ln * r
        self.poly([(p1[0] + nx, p1[1] + ny), (p2[0] + nx, p2[1] + ny),
                   (p2[0] - nx, p2[1] - ny), (p1[0] - nx, p1[1] - ny)], col, alpha)
        self.circle(p1[0], p1[1], r, col, alpha)
        self.circle(p2[0], p2[1], r, col, alpha)

    def stroke(self, pts, r, col, alpha=255):
        for a, b in zip(pts, pts[1:]):
            self.capsule(a, b, r, col, alpha)

    def vgrad(self, y0, y1, top, bot):
        for y in range(int(y0 * SS), int(y1 * SS)):
            t = (y / SS - y0) / max(1, y1 - y0)
            self.span(y, 0, CW - 1, mix(top, bot, t))


def bez(p0, p1, p2, p3, n=28):
    out = []
    for i in range(n + 1):
        t = i / n; u = 1 - t
        out.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return out


def blob(cx, cy, rx, ry, wobble, seed, squash_bottom=0.0):
    r = random.Random(seed)
    harm = [(r.uniform(0.4, 1.0), r.uniform(0, math.tau)) for _ in range(3)]
    pts = []
    for i in range(90):
        a = i / 90 * math.tau
        m = 1 + wobble * sum(h[0] * math.sin((k + 2) * a + h[1]) for k, h in enumerate(harm)) / 2.2
        x = cx + rx * m * math.cos(a)
        y = cy + ry * m * math.sin(a)
        if squash_bottom and y > cy:
            y = cy + (y - cy) * (1 - squash_bottom)
        pts.append((x, y))
    return pts


cv = Canvas()

# ---------- palette ----------
CREAM = C('#fff4dc'); WALL_T = C('#f9dcab'); WALL_B = C('#eda76a')
TERRA = C('#c96f43'); WOOD = C('#7a4a2b'); WOOD_D = C('#5d3720')
TEAL = C('#2e8b8b'); TEAL_D = C('#1f6468'); TEAL_L = C('#57b8ae')
FACE = C('#173a3f'); GLOW = C('#ffd35c'); GLOW_HI = C('#fff3b0')
BRASS = C('#e0a83e'); APRON = C('#fdf6e3'); FLOUR = C('#ffffff')
CRUST = C('#c47b33'); CRUST_D = C('#9a5a22'); CRUST_L = C('#e5a558')
CRUMB = C('#f6dfae'); PINK = C('#ff9d8a'); INK = C('#20303a')

# ---------- kitchen backdrop ----------
cv.vgrad(0, 880, WALL_T, WALL_B)
# arched window halo behind the hero
arch = bez((212, 880), (212, 300), (300, 90), (512, 84)) + \
       bez((512, 84), (724, 90), (812, 300), (812, 880))
cv.poly(arch + [(812, 880), (212, 880)], C('#ffeec4'))
cv.ellipse(512, 470, 270, 380, C('#fff8e2'), alpha=70)   # soft window glow
cv.stroke(arch, 9, C('#e2a26b'))
# side shelves with muted jars / pans (edges only, low contrast)
for sx, flip in ((28, 1), (996, -1)):
    for sy in (330, 520):
        cv.rrect(min(sx, sx + 150 * flip), sy, 150, 14, 6, WOOD, alpha=150)
        for j in range(3):
            jx = sx + flip * (28 + j * 48)
            cv.rrect(min(jx, jx + 34 * flip), sy - 52 - (j % 2) * 16, 34,
                     52 + (j % 2) * 16, 9,
                     [C('#b5654a'), C('#7d9b76'), C('#c99a4a')][j], alpha=135)
            cv.rrect(min(jx, jx + 34 * flip), sy - 60 - (j % 2) * 16, 34, 10, 4,
                     WOOD_D, alpha=135)
cv.circle(96, 210, 44, C('#8a5a3a'), alpha=120)          # hanging pan
cv.circle(96, 210, 34, C('#6e452a'), alpha=120)
cv.capsule((96, 166), (96, 116), 7, WOOD_D, alpha=130)
cv.circle(928, 196, 38, C('#8a5a3a'), alpha=120)
cv.circle(928, 196, 29, C('#6e452a'), alpha=120)
cv.capsule((928, 158), (928, 112), 7, WOOD_D, alpha=130)
# string lights across the top corners
for side in (0, 1):
    pts = bez((side * 1024, 26), (side * 1024 + (1 - 2 * side) * 190, 108),
              (side * 1024 + (1 - 2 * side) * 330, 96),
              (512 + (side * 2 - 1) * 60, 34), n=40)
    cv.stroke(pts, 2.4, WOOD_D, alpha=150)
    for i in range(2, 40, 4):
        x, y = pts[i]
        cv.circle(x, y + 13, 15, GLOW, alpha=52)
        cv.circle(x, y + 13, 7, GLOW_HI)
        cv.rrect(x - 3, y, 6, 8, 2, WOOD_D)
# counter
cv.poly([(0, 872), (1024, 872), (1024, 1024), (0, 1024)], WOOD)
cv.poly([(0, 872), (1024, 872), (1024, 902), (0, 902)], C('#96603a'))
for i in range(6):
    cv.capsule((0, 922 + i * 18), (1024, 916 + i * 18), 2, WOOD_D, alpha=70)
cv.ellipse(512, 918, 330, 40, C('#3d2413'), alpha=110)   # hero shadow

# ---------- robot: legs, torso, apron ----------
for fx in (438, 586):                                     # boots
    cv.ellipse(fx, 902, 62, 24, TEAL_D)
    cv.ellipse(fx - 14, 894, 34, 12, TEAL, alpha=160)
    cv.rrect(fx - 26, 818, 52, 72, 18, TEAL_D)            # legs
cv.rrect(366, 632, 292, 228, 62, TEAL)                    # torso
cv.rrect(366, 632, 292, 228, 62, TEAL_D, alpha=0)
cv.ellipse(430, 690, 90, 120, TEAL_L, alpha=70)           # torso sheen
cv.rrect(486, 612, 52, 44, 12, BRASS)                     # neck collar
# apron (cream, flour-dusted) over torso
cv.poly([(428, 662), (596, 662), (640, 856), (384, 856)], APRON)
cv.poly([(428, 662), (596, 662), (640, 856), (384, 856)], C('#e8d9b8'), alpha=0)
cv.stroke([(428, 662), (596, 662), (640, 856), (384, 856), (428, 662)], 5,
          C('#d9c69c'))
cv.capsule((452, 664), (486, 626), 9, APRON)              # neck straps
cv.capsule((572, 664), (538, 626), 9, APRON)
cv.rrect(466, 792, 92, 50, 12, C('#f3e7c8'))             # pocket
cv.stroke([(466, 792), (558, 792), (558, 842), (466, 842), (466, 792)], 4,
          C('#d9c69c'))
heart = bez((512, 742), (478, 706), (446, 724), (462, 750)) + \
        bez((462, 750), (478, 772), (512, 786), (512, 792)) + \
        bez((512, 792), (512, 786), (546, 772), (562, 750)) + \
        bez((562, 750), (578, 724), (546, 706), (512, 742))
cv.poly(heart, PINK)                                      # stitched heart
for (hx, hy, hr, ha) in ((448, 720, 38, 105), (592, 812, 44, 95),
                         (424, 824, 28, 110)):
    cv.poly(blob(hx, hy, hr, hr * 0.55, 0.35, hx), FLOUR, alpha=ha)
# flour handprint on the apron
cv.ellipse(590, 716, 20, 24, FLOUR, alpha=215)
for i, ang in enumerate((-0.9, -0.45, 0.0, 0.45, 0.95)):
    cv.capsule((590 + 16 * math.sin(ang), 700),
               (590 + 34 * math.sin(ang), 700 - 30 * math.cos(ang) + 8),
               6.5, FLOUR, alpha=215)

# ---------- arms raised, hoisting ----------
for (sh, el, wr) in (((384, 668), (262, 512), (340, 352)),
                     ((640, 668), (762, 498), (688, 374))):
    cv.capsule(sh, el, 37, TEAL_D)
    cv.capsule(sh, el, 30, TEAL)
    cv.capsule(el, wr, 33, TEAL_D)
    cv.capsule(el, wr, 26, TEAL)
    cv.circle(el[0], el[1], 30, BRASS)                    # elbow joint
    cv.circle(el[0], el[1], 17, C('#b97e26'))
    cv.circle(sh[0], sh[1], 42, TEAL_D)                   # shoulder dome
    cv.circle(sh[0] - 10, sh[1] - 12, 20, TEAL_L, alpha=130)
    cv.poly(blob(el[0], el[1] - 18, 34, 18, 0.3, el[0]), FLOUR, alpha=170)

# ---------- head ----------
cv.circle(330, 522, 34, BRASS)                            # ear knobs
cv.circle(694, 522, 34, BRASS)
cv.circle(330, 522, 19, C('#b97e26'))
cv.circle(694, 522, 19, C('#b97e26'))
cv.capsule((392, 392), (316, 306), 9, TEAL_D)             # antenna
cv.circle(308, 298, 21, GLOW)
cv.circle(308, 298, 21, FLOUR, alpha=120)                 # flour on antenna
cv.circle(300, 290, 7, GLOW_HI)
cv.ellipse(512, 512, 192, 166, TEAL_D)                    # head shell
cv.ellipse(512, 504, 192, 166, TEAL)
cv.ellipse(428, 428, 104, 62, TEAL_L, alpha=105)          # head sheen
cv.poly(blob(512, 362, 150, 34, 0.3, 7), FLOUR, alpha=205)   # flour cap
cv.poly(blob(388, 420, 58, 34, 0.4, 11), FLOUR, alpha=180)
cv.poly(blob(648, 452, 44, 58, 0.4, 13), FLOUR, alpha=160)
# face panel
cv.rrect(374, 404, 276, 212, 76, FACE)
cv.rrect(374, 404, 276, 212, 76, C('#0f2b30'), alpha=0)
cv.ellipse(452, 448, 92, 40, C('#2a5a60'), alpha=110)
# brows, raised with pride
cv.stroke(bez((414, 452), (438, 430), (474, 430), (494, 450)), 9, CREAM)
cv.stroke(bez((532, 450), (554, 428), (592, 430), (612, 454)), 9, CREAM)
# left eye: round and glowing; right eye: squinting with pride
cv.circle(454, 496, 40, GLOW, alpha=70)
cv.circle(454, 496, 29, GLOW)
cv.circle(454, 496, 15, C('#8a5a12'))
cv.circle(444, 484, 9, FLOUR)
cv.stroke(bez((538, 504), (558, 476), (590, 476), (610, 502)), 11, GLOW,
          alpha=80)
cv.stroke(bez((538, 504), (558, 476), (590, 476), (610, 502)), 7, GLOW_HI)
# cheeks + open proud smile
cv.ellipse(412, 552, 30, 17, PINK, alpha=190)
cv.ellipse(614, 552, 30, 17, PINK, alpha=190)
cv.ellipse(512, 566, 46, 34, C('#5d2a24'))
cv.poly([(468, 552), (556, 552), (548, 574), (476, 574)], FLOUR)  # teeth
cv.ellipse(512, 590, 26, 13, PINK)
cv.stroke(bez((466, 552), (490, 596), (534, 596), (558, 552)), 7, INK)
# flour splats on the face itself
cv.poly(blob(398, 438, 34, 22, 0.45, 21), FLOUR, alpha=225)
cv.poly(blob(632, 584, 30, 20, 0.45, 23), FLOUR, alpha=215)
cv.poly(blob(560, 420, 24, 14, 0.4, 29), FLOUR, alpha=200)
for _ in range(26):
    cv.circle(rng.uniform(360, 664), rng.uniform(390, 640),
              rng.uniform(2, 6), FLOUR, alpha=rng.randint(90, 220))

# ---------- board, tilting under the loaf ----------
cv.poly([(196, 322), (836, 378), (828, 408), (204, 352)], WOOD_D)
cv.poly([(196, 322), (836, 378), (834, 392), (200, 336)], C('#a06a3c'))
for i in range(4):
    cv.capsule((220, 330 + i * 6), (812, 384 + i * 6), 2, WOOD_D, alpha=80)
cv.poly(blob(300, 330, 90, 14, 0.3, 31), FLOUR, alpha=190)  # flour on board
cv.poly(blob(720, 378, 80, 13, 0.3, 37), FLOUR, alpha=180)
# mitten hands gripping the board from below, fingers over the top edge
for (hx, hy) in ((340, 352), (688, 380)):
    cv.ellipse(hx, hy + 16, 40, 30, CREAM)
    cv.ellipse(hx, hy + 16, 40, 30, C('#e3d3ae'), alpha=0)
    for f in range(4):
        cv.capsule((hx - 27 + f * 18, hy + 8), (hx - 27 + f * 18, hy - 22),
                   8.5, CREAM)
    cv.poly(blob(hx, hy + 2, 34, 18, 0.35, hx), FLOUR, alpha=200)

# ---------- the lopsided sourdough, sagging off the board ----------
def loaf_pts(scale=1.0, dy=0.0):
    pts = blob(512, 228, 275, 150, 0.05, 41, squash_bottom=0.38)
    out = []
    for x, y in pts:
        x = 512 + (x - 512) * scale
        y = 228 + (y - 228) * scale + dy
        y += max(0.0, x - 560) * 0.17          # right side droops down
        y -= max(0.0, 470 - x) * 0.06          # left shoulder peaks up
        out.append((x, y))
    return out


# the sagging overhang: a soft lobe sliding past the board's right end
cv.ellipse(778, 326, 84, 72, CRUST_D, rot=0.5)
cv.ellipse(772, 316, 84, 72, CRUST, rot=0.5)
cv.ellipse(748, 290, 52, 36, CRUST_L, alpha=140, rot=0.5)
cv.stroke(bez((716, 352), (762, 388), (820, 380), (846, 338)), 7, CRUST_D,
          alpha=170)
cv.poly(loaf_pts(1.015, 10), CRUST_D)                       # crust shadow rim
cv.poly(loaf_pts(), CRUST)
cv.poly(loaf_pts(0.92, -20), CRUST_L, alpha=130)            # baked highlight
cv.poly(loaf_pts(0.74, -42), C('#eebd7d'), alpha=95)
cv.ellipse(512, 322, 240, 26, CRUST_D, alpha=90)            # base shadow band
# scoring slashes opening to pale crumb
for (sx, sy, ln, ang) in ((352, 190, 108, -0.45), (492, 148, 124, -0.32),
                          (630, 174, 110, -0.18)):
    for (oy, wd, col) in ((7, 15, CRUST_D), (0, 13, CRUMB),
                          (-3, 7, C('#fff0cd'))):
        leaf = []
        for i in range(25):
            t = -1 + i / 12
            leaf.append((sx + math.cos(ang) * t * ln / 2 -
                         math.sin(ang) * (oy - wd * (1 - t * t) ** 0.7),
                         sy + math.sin(ang) * t * ln / 2 +
                         math.cos(ang) * (oy - wd * (1 - t * t) ** 0.7)))
        for i in range(24, -1, -1):
            t = -1 + i / 12
            leaf.append((sx + math.cos(ang) * t * ln / 2 -
                         math.sin(ang) * (oy + wd * (1 - t * t) ** 0.7),
                         sy + math.sin(ang) * t * ln / 2 +
                         math.cos(ang) * (oy + wd * (1 - t * t) ** 0.7)))
        cv.poly(leaf, col)
# toasted speckles across the crust
for _ in range(340):
    x, y = rng.uniform(250, 800), rng.uniform(90, 340)
    if ((x - 512) / 262) ** 2 + ((y - 228) / 138) ** 2 < 0.92:
        cv.circle(x, y, rng.uniform(1.4, 3.4),
                  CRUST_D if rng.random() < 0.6 else CRUST_L,
                  alpha=rng.randint(50, 130))
# flour dusting across the crust + cracks
for (fx, fy, fr, fa) in ((404, 122, 64, 135), (584, 108, 54, 120),
                         (690, 180, 42, 110), (312, 238, 38, 105)):
    cv.poly(blob(fx, fy, fr, fr * 0.42, 0.4, fx + fy), FLOUR, alpha=fa)
for (cx0, cy0) in ((400, 262), (560, 276), (660, 300)):
    cv.stroke(bez((cx0, cy0), (cx0 + 26, cy0 + 16), (cx0 + 52, cy0 + 6),
                  (cx0 + 78, cy0 + 22)), 4, CRUST_D, alpha=140)
# fingers re-drawn over the board edge, in front of the loaf base
for (hx, hy) in ((340, 352), (688, 380)):
    for f in range(4):
        cv.capsule((hx - 27 + f * 18, hy + 6), (hx - 27 + f * 18, hy - 20),
                   8.5, CREAM)
        cv.circle(hx - 27 + f * 18, hy - 20, 8.5, FLOUR, alpha=170)

# ---------- flour clouds, steam, sparkles ----------
for (px, py, pr) in ((196, 300, 52), (150, 356, 38), (852, 300, 46),
                     (896, 368, 34), (300, 150, 34), (760, 110, 30)):
    for k in range(5):
        cv.circle(px + rng.uniform(-pr, pr) * 0.7,
                  py + rng.uniform(-pr, pr) * 0.45,
                  pr * rng.uniform(0.4, 0.75), FLOUR, alpha=64)
for (sx, sy) in ((400, 74), (560, 52), (700, 84)):          # steam curls
    cv.stroke(bez((sx, sy + 44), (sx - 26, sy + 18), (sx + 26, sy - 6),
                  (sx - 6, sy - 34)), 9, FLOUR, alpha=120)
for (sx, sy, sr) in ((168, 190, 20), (884, 176, 24), (822, 452, 16),
                     (196, 470, 15), (512, 40, 17)):        # sparkles
    cv.poly([(sx, sy - sr), (sx + sr * 0.28, sy - sr * 0.28), (sx + sr, sy),
             (sx + sr * 0.28, sy + sr * 0.28), (sx, sy + sr),
             (sx - sr * 0.28, sy + sr * 0.28), (sx - sr, sy),
             (sx - sr * 0.28, sy - sr * 0.28)], GLOW_HI, alpha=225)
for _ in range(240):                                        # airborne flour
    x, y = rng.uniform(60, 964), rng.uniform(40, 880)
    d = math.hypot(x - 512, y - 430)
    if d < 560:
        cv.circle(x, y, rng.uniform(1.6, 5.2), FLOUR,
                  alpha=rng.randint(70, 230))

# ---------- counter props: spilled flour sack, rolling pin, chalk sign ----------
cv.ellipse(168, 896, 128, 26, FLOUR, alpha=225)             # spill
cv.ellipse(268, 902, 70, 16, FLOUR, alpha=190)
sack = blob(150, 838, 86, 58, 0.16, 53)
cv.poly([(x, y) for x, y in sack], C('#d9b98a'))
cv.poly(blob(128, 818, 58, 34, 0.2, 59), C('#ecd3a4'))
cv.ellipse(216, 862, 40, 26, FLOUR, alpha=235)              # mouth of sack
cv.rrect(96, 822, 92, 44, 10, C('#b5654a'))
cv.capsule((142, 860), (142, 830), 3.5, CREAM)
for wy in (834, 842, 850):
    cv.capsule((142, wy + 6), (128, wy - 4), 3.5, CREAM)
    cv.capsule((142, wy + 6), (156, wy - 4), 3.5, CREAM)
cv.poly(blob(150, 796, 60, 20, 0.35, 61), FLOUR, alpha=210)
cv.capsule((742, 892), (902, 876), 17, C('#c98f57'))        # rolling pin
cv.capsule((742, 892), (902, 876), 10, C('#e0aa6e'))
cv.capsule((712, 895), (744, 892), 8, WOOD_D)
cv.capsule((900, 876), (934, 872), 8, WOOD_D)
cv.poly(blob(822, 880, 66, 12, 0.3, 67), FLOUR, alpha=180)
# little chalk sign: LOAF #1
cv.rrect(806, 726, 172, 118, 12, WOOD_D)
cv.rrect(818, 738, 148, 94, 8, C('#2f4f45'))
FONT = {
    'L': ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    'O': ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    'A': ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    'F': ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    '#': ["01010", "01010", "11111", "01010", "11111", "01010", "01010"],
    '1': ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    '!': ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    ' ': ["00000"] * 7,
}


def chalk(text, x, y, cell=4.6):
    cx = x
    for ch in text:
        for r, row in enumerate(FONT[ch]):
            for c, bit in enumerate(row):
                if bit == '1':
                    cv.circle(cx + c * cell, y + r * cell, cell * 0.52,
                              CREAM, alpha=235)
        cx += cell * 6.4


chalk("LOAF", 838, 748, cell=5.0)
chalk("#1", 862, 790, cell=5.0)
cv.stroke(bez((838, 824), (872, 816), (912, 824), (946, 816)), 3.5, GLOW)

# warm vignette
for (vx, vy) in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
    for k in range(7):
        cv.circle(vx, vy, 560 - k * 62, C('#7a3d1e'), alpha=13)


def write_png(path):
    half = bytes(i >> 1 for i in range(256))

    def avg2(a, b):  # byte-parallel mean; halved bytes never carry
        return (int.from_bytes(a.translate(half), 'big') +
                int.from_bytes(b.translate(half), 'big')).to_bytes(len(a), 'big')

    raw = bytearray()
    px = bytes(cv.px)
    for y in range(H):                                      # 2x2 downsample
        raw.append(0)
        rows = (px[(2 * y) * CW * 3:(2 * y + 1) * CW * 3],
                px[(2 * y + 1) * CW * 3:(2 * y + 2) * CW * 3])
        out = bytearray(W * 3)
        for ch in range(3):
            a = avg2(rows[0][ch::6], rows[0][ch + 3::6])
            b = avg2(rows[1][ch::6], rows[1][ch + 3::6])
            out[ch::3] = avg2(a, b)
        raw += out

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    png = (b'\x89PNG\r\n\x1a\n' +
           chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(bytes(raw), 9)) +
           chunk(b'IEND', b''))
    with open(path, 'wb') as f:
        f.write(png)
    return len(png)


if __name__ == '__main__':
    out = '/output/entry.png'
    try:
        os.makedirs('/output', exist_ok=True)
        size = write_png(out)
    except OSError:
        out = os.path.join(os.getcwd(), 'entry.png')
        size = write_png(out)
    print(f'wrote {out} ({size} bytes, {W}x{H})')
