#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.

Condensation Weather: at 3 a.m. the cold shelf above starts to drip.
A big mushroom holds its own cap up like an umbrella so the peas can
stay dry underneath -- except the one pea who arrived too late.

Pure standard library. Drawn at 2x and box-downsampled for anti-aliasing,
then written as a PNG with a hand-rolled encoder (zlib + struct).
"""
import math
import os
import struct
import zlib

S = 2                 # supersampling factor
W = H = 1024          # final image size
CW, CH = W * S, H * S
px = bytearray(CW * CH * 3)


def clamp(v):
    return 0 if v < 0 else 255 if v > 255 else int(v)


def mix(a, b, t):
    return tuple(clamp(a[i] + (b[i] - a[i]) * t) for i in range(3))


def put(x, y, col, alpha=1.0):
    if 0 <= x < CW and 0 <= y < CH:
        i = (y * CW + x) * 3
        if alpha >= 1.0:
            px[i], px[i + 1], px[i + 2] = col
        else:
            px[i] = clamp(px[i] + (col[0] - px[i]) * alpha)
            px[i + 1] = clamp(px[i + 1] + (col[1] - px[i + 1]) * alpha)
            px[i + 2] = clamp(px[i + 2] + (col[2] - px[i + 2]) * alpha)


def rect(x0, y0, x1, y1, col, alpha=1.0):
    x0, y0, x1, y1 = int(x0 * S), int(y0 * S), int(x1 * S), int(y1 * S)
    x0, x1 = max(0, x0), min(CW, x1)
    if x1 <= x0:
        return
    if alpha >= 1.0:  # fast path: one slice assignment per row
        row_bytes = bytes(col) * (x1 - x0)
        for y in range(max(0, y0), min(CH, y1)):
            i = (y * CW + x0) * 3
            px[i:i + len(row_bytes)] = row_bytes
        return
    for y in range(max(0, y0), min(CH, y1)):
        base = y * CW * 3
        for x in range(x0, x1):
            i = base + x * 3
            px[i] = clamp(px[i] + (col[0] - px[i]) * alpha)
            px[i + 1] = clamp(px[i + 1] + (col[1] - px[i + 1]) * alpha)
            px[i + 2] = clamp(px[i + 2] + (col[2] - px[i + 2]) * alpha)


def vgrad(x0, y0, x1, y1, top, bottom):
    """Vertical gradient rectangle."""
    y0i, y1i = int(y0 * S), int(y1 * S)
    for y in range(max(0, y0i), min(CH, y1i)):
        t = (y - y0i) / max(1, y1i - y0i)
        rect(x0, y / S, x1, y / S + 1 / S, mix(top, bottom, t))


def ellipse(cx, cy, rx, ry, col, alpha=1.0, top=None, bottom=None,
            a0=0.0, a1=math.tau):
    """Filled ellipse (optionally a vertical gradient / angular slice)."""
    x0, x1 = int((cx - rx) * S), int((cx + rx) * S) + 1
    y0, y1 = int((cy - ry) * S), int((cy + ry) * S) + 1
    for y in range(max(0, y0), min(CH, y1)):
        fy = (y / S - cy) / ry
        if abs(fy) > 1:
            continue
        span = rx * math.sqrt(1 - fy * fy)
        xa, xb = int((cx - span) * S), int((cx + span) * S) + 1
        if top is not None:
            c = mix(top, bottom, (fy + 1) / 2)
        else:
            c = col
        base = y * CW * 3
        if alpha >= 1.0 and a1 - a0 >= math.tau - 1e-9:
            xa, xb = max(0, xa), min(CW, xb)
            if xb > xa:
                i = base + xa * 3
                px[i:i + (xb - xa) * 3] = bytes(c) * (xb - xa)
            continue
        for x in range(max(0, xa), min(CW, xb)):
            if a1 - a0 < math.tau - 1e-9:
                ang = math.atan2(y / S - cy, x / S - cx)
                if ang < 0:
                    ang += math.tau
                lo, hi = a0 % math.tau, a1 % math.tau
                inside = lo <= ang <= hi if lo <= hi else (ang >= lo or ang <= hi)
                if not inside:
                    continue
            i = base + x * 3
            if alpha >= 1.0:
                px[i], px[i + 1], px[i + 2] = c
            else:
                px[i] = clamp(px[i] + (c[0] - px[i]) * alpha)
                px[i + 1] = clamp(px[i + 1] + (c[1] - px[i + 1]) * alpha)
                px[i + 2] = clamp(px[i + 2] + (c[2] - px[i + 2]) * alpha)


def ring(cx, cy, rx, ry, thick, col, alpha=1.0, a0=0.0, a1=math.tau):
    """Elliptical ring segment (for mouths, splash arcs, puddle rims)."""
    x0, x1 = int((cx - rx - thick) * S), int((cx + rx + thick) * S) + 1
    y0, y1 = int((cy - ry - thick) * S), int((cy + ry + thick) * S) + 1
    for y in range(max(0, y0), min(CH, y1)):
        for x in range(max(0, x0), min(CW, x1)):
            dx, dy = x / S - cx, y / S - cy
            d = math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
            if abs(d - 1.0) * min(rx, ry) > thick:
                continue
            ang = math.atan2(dy, dx)
            if ang < 0:
                ang += math.tau
            lo, hi = a0 % math.tau, a1 % math.tau
            inside = lo <= ang <= hi if lo <= hi else (ang >= lo or ang <= hi)
            if inside:
                put(x, y, col, alpha)


def polygon(points, col, alpha=1.0, top=None, bottom=None):
    """Scanline polygon fill, optionally with a vertical gradient."""
    ys = [p[1] for p in points]
    y0, y1 = int(min(ys) * S), int(max(ys) * S) + 1
    n = len(points)
    for y in range(max(0, y0), min(CH, y1)):
        fy = y / S
        nodes = []
        for i in range(n):
            xa, ya = points[i]
            xb, yb = points[(i + 1) % n]
            if (ya <= fy < yb) or (yb <= fy < ya):
                nodes.append(xa + (fy - ya) / (yb - ya) * (xb - xa))
        nodes.sort()
        c = mix(top, bottom, (fy - min(ys)) / max(1.0, max(ys) - min(ys))) \
            if top is not None else col
        base = y * CW * 3
        for k in range(0, len(nodes) - 1, 2):
            xa, xb = int(nodes[k] * S), int(nodes[k + 1] * S) + 1
            if alpha >= 1.0:
                xa, xb = max(0, xa), min(CW, xb)
                if xb > xa:
                    i = base + xa * 3
                    px[i:i + (xb - xa) * 3] = bytes(c) * (xb - xa)
                continue
            for x in range(max(0, xa), min(CW, xb)):
                i = base + x * 3
                if alpha >= 1.0:
                    px[i], px[i + 1], px[i + 2] = c
                else:
                    px[i] = clamp(px[i] + (c[0] - px[i]) * alpha)
                    px[i + 1] = clamp(px[i + 1] + (c[1] - px[i + 1]) * alpha)
                    px[i + 2] = clamp(px[i + 2] + (c[2] - px[i + 2]) * alpha)


def capsule(xa, ya, xb, yb, r, col, alpha=1.0):
    """Thick round-ended line segment."""
    x0, x1 = int((min(xa, xb) - r) * S), int((max(xa, xb) + r) * S) + 1
    y0, y1 = int((min(ya, yb) - r) * S), int((max(ya, yb) + r) * S) + 1
    dx, dy = xb - xa, yb - ya
    length2 = dx * dx + dy * dy or 1.0
    for y in range(max(0, y0), min(CH, y1)):
        for x in range(max(0, x0), min(CW, x1)):
            fx, fy = x / S, y / S
            t = max(0.0, min(1.0, ((fx - xa) * dx + (fy - ya) * dy) / length2))
            ex, ey = xa + t * dx - fx, ya + t * dy - fy
            if ex * ex + ey * ey <= r * r:
                put(x, y, col, alpha)


def glow(cx, cy, radius, col, strength):
    """Additive radial light falloff."""
    x0, x1 = int((cx - radius) * S), int((cx + radius) * S) + 1
    y0, y1 = int((cy - radius) * S), int((cy + radius) * S) + 1
    for y in range(max(0, y0), min(CH, y1), S):
        dy = (y / S - cy) / radius
        dy2 = dy * dy
        if dy2 >= 1.0:
            continue
        for x in range(max(0, x0), min(CW, x1), S):
            dx = (x / S - cx) / radius
            d2 = dx * dx + dy2
            if d2 < 1.0:
                d = math.sqrt(d2)
                f = (1.0 - d) ** 2 * strength
                for yy in (y, y + 1):
                    for xx in (x, x + 1):
                        if 0 <= xx < CW and 0 <= yy < CH:
                            i = (yy * CW + xx) * 3
                            px[i] = clamp(px[i] + col[0] * f)
                            px[i + 1] = clamp(px[i + 1] + col[1] * f)
                            px[i + 2] = clamp(px[i + 2] + col[2] * f)


def drop(cx, cy, r, col, alpha=0.9):
    """A teardrop: round bottom, pointed top."""
    ellipse(cx, cy, r, r * 1.05, col, alpha)
    polygon([(cx - r * 0.72, cy - r * 0.35), (cx + r * 0.72, cy - r * 0.35),
             (cx, cy - r * 2.1)], col, alpha)
    ellipse(cx - r * 0.35, cy + r * 0.15, r * 0.28, r * 0.42,
            (235, 250, 255), alpha * 0.85)


# ---------------------------------------------------------------- palette
INK = (24, 26, 38)
WALL_TOP, WALL_BOT = (16, 34, 52), (8, 18, 32)
SHELF = (38, 74, 92)
SHELF_EDGE = (96, 160, 178)
CAP_TOP, CAP_BOT = (238, 84, 52), (176, 34, 34)
CAP_RIM = (122, 20, 26)
CREAM_TOP, CREAM_BOT = (250, 236, 204), (222, 190, 150)
PEA_TOP, PEA_BOT = (128, 214, 84), (58, 148, 52)
PEA_WET_TOP, PEA_WET_BOT = (84, 160, 78), (38, 104, 52)
RAIN = (168, 220, 245)
PUDDLE = (70, 140, 170)


def face(cx, cy, scale, look_x, look_y, mood):
    """Simple readable face: white eyes, pupils, brows, mouth, cheeks."""
    for sgn in (-1, 1):
        ex = cx + sgn * 34 * scale
        ellipse(ex, cy, 17 * scale, 21 * scale, (255, 255, 252))
        ellipse(ex + look_x * 7 * scale, cy + look_y * 8 * scale,
                8.5 * scale, 10.5 * scale, INK)
        ellipse(ex + look_x * 7 * scale - 3 * scale,
                cy + look_y * 8 * scale - 4 * scale,
                3 * scale, 3.6 * scale, (255, 255, 255))
        # brow: raised/worried slant depends on mood
        lift = -30 * scale if mood != "sad" else -26 * scale
        inner = lift - (8 * scale if mood in ("worried", "sad") else 0)
        capsule(ex - sgn * 15 * scale, cy + inner,
                ex + sgn * 15 * scale, cy + lift, 4.2 * scale, INK)
    ellipse(cx - 58 * scale, cy + 26 * scale, 15 * scale, 9 * scale,
            (244, 130, 110), 0.55)
    ellipse(cx + 58 * scale, cy + 26 * scale, 15 * scale, 9 * scale,
            (244, 130, 110), 0.55)
    if mood == "happy":
        ring(cx, cy + 18 * scale, 22 * scale, 18 * scale, 4.5 * scale, INK,
             a0=0.15 * math.pi, a1=0.85 * math.pi)
    elif mood == "sad":
        ring(cx, cy + 52 * scale, 20 * scale, 16 * scale, 4.5 * scale, INK,
             a0=1.15 * math.pi, a1=1.85 * math.pi)
    elif mood == "ooh":
        ellipse(cx, cy + 34 * scale, 11 * scale, 14 * scale, (90, 34, 34))
    else:  # worried: small wavy mouth
        pts = [(cx - 20 * scale, cy + 36 * scale), (cx - 7 * scale, cy + 30 * scale),
               (cx + 6 * scale, cy + 37 * scale), (cx + 20 * scale, cy + 31 * scale)]
        for a, b in zip(pts, pts[1:]):
            capsule(a[0], a[1], b[0], b[1], 4.2 * scale, INK)


def pea(cx, cy, r, mood, wet=False, look=(0, 0)):
    top, bot = (PEA_WET_TOP, PEA_WET_BOT) if wet else (PEA_TOP, PEA_BOT)
    ellipse(cx, cy + r * 0.92, r * 0.95, r * 0.22, (4, 12, 20), 0.45)
    ellipse(cx, cy, r, r, None, top=top, bottom=bot)
    # curly pea tendril on top (not a leaf: these are peas, not apples)
    capsule(cx, cy - r + 8, cx + r * 0.16, cy - r - r * 0.22, 4.5, (34, 110, 48))
    ring(cx + r * 0.30, cy - r - r * 0.24, r * 0.16, r * 0.16, 4,
         (44, 140, 62), a0=0.2 * math.pi, a1=1.9 * math.pi)
    # glossy highlight
    ellipse(cx - r * 0.40, cy - r * 0.46, r * 0.20, r * 0.12,
            (225, 255, 205), 0.45)
    face(cx, cy - r * 0.05, r / 95.0, look[0], look[1], mood)
    if wet:
        for dx, dy, dr in ((-0.55, 0.35, 9), (0.5, 0.55, 11), (0.15, 0.8, 8)):
            drop(cx + dx * r, cy + dy * r, dr, RAIN, 0.85)


def jar(cx, base, w, h, col, lid):
    """Dark background jar/bottle silhouette on a shelf."""
    rect(cx - w / 2, base - h, cx + w / 2, base, col, 0.85)
    ellipse(cx, base - h, w / 2, 10, col, 0.85)
    rect(cx - w * 0.34, base - h - 20, cx + w * 0.34, base - h + 2, lid, 0.9)
    rect(cx - w / 2 + 8, base - h + 16, cx - w / 2 + 18, base - 14,
         (190, 225, 240), 0.20)


def draw():
    # ---- fridge interior: cold dark walls, perspective hints
    vgrad(0, 0, W, H, WALL_TOP, WALL_BOT)
    polygon([(0, 0), (120, 90), (120, 900), (0, H)], (10, 24, 40))
    polygon([(W, 0), (904, 90), (904, 900), (W, H)], (10, 24, 40))
    rect(120, 90, 904, 900, (13, 30, 48))
    vgrad(120, 90, 904, 900, (22, 46, 66), (10, 24, 40))
    # back-wall vent slits
    for i in range(4):
        rect(452, 128 + i * 22, 572, 138 + i * 22, (8, 20, 34), 0.8)

    # ---- fridge bulb, top right: the 3 a.m. light
    glow(856, 150, 520, (255, 196, 110), 0.55)
    ellipse(856, 150, 46, 46, (255, 226, 160))
    ellipse(856, 150, 30, 30, (255, 246, 214))
    rect(838, 84, 874, 112, (70, 84, 96))

    # ---- upper shelf (the dripping one) with silhouetted jars
    jar(196, 196, 92, 118, (26, 58, 74), (120, 60, 52))
    jar(300, 196, 70, 92, (22, 52, 70), (52, 96, 110))
    jar(716, 196, 78, 104, (24, 54, 72), (110, 88, 40))
    rect(96, 196, 928, 216, SHELF)
    rect(96, 196, 928, 204, SHELF_EDGE)
    # condensation beads along the shelf edge
    for bx in range(150, 910, 46):
        ellipse(bx, 222, 5, 7, RAIN, 0.55)

    # ---- lower shelf the cast stands on
    vgrad(60, 868, 964, 1024, (30, 62, 80), (12, 28, 44))
    rect(60, 868, 964, 884, SHELF_EDGE)
    rect(60, 884, 964, 896, SHELF)
    # background jars on the lower shelf, kept dim
    jar(168, 868, 84, 150, (20, 46, 62), (96, 52, 48))
    jar(916, 868, 72, 128, (20, 46, 62), (48, 84, 100))

    # ---- puddles on the shelf (outside the umbrella's cover)
    for cx, cy, rx in ((150, 908, 96), (856, 912, 128), (700, 942, 84),
                       (250, 954, 70)):
        ellipse(cx, cy, rx, rx * 0.20, PUDDLE, 0.55)
        ring(cx, cy, rx * 0.55, rx * 0.11, 3, RAIN, 0.5)

    # ---- rain of condensation: streaks everywhere EXCEPT under the cap
    cap_cx, cap_cy, cap_rx = 438, 408, 348
    rain_spots = []
    for i in range(46):
        x = 110 + (i * 173) % 810
        y = 240 + (i * 211) % 600
        if abs(x - cap_cx) < cap_rx - 6 and y > cap_cy - 40:
            continue  # dry zone under the cap
        rain_spots.append((x, y))
    for x, y in rain_spots:
        capsule(x, y, x - 9, y + 34, 3.2, RAIN, 0.55)
    for x, y in ((128, 300), (104, 470), (150, 590), (884, 300), (934, 520),
                 (806, 420), (70, 700), (962, 680)):
        capsule(x, y, x - 9, y + 36, 3.2, RAIN, 0.6)
    # fat drips falling off the cap rim
    for dx, dy, r in ((-330, 150, 12), (-300, 300, 10), (332, 170, 12),
                      (306, 330, 10), (-348, 40, 9), (350, 60, 9)):
        drop(cap_cx + dx, cap_cy + dy, r, RAIN, 0.9)

    # ---- the mushroom: stem first, then the great cap
    ellipse(438, 878, 210, 30, (4, 12, 20), 0.5)          # ground shadow
    # arms raised, gripping the cap from underneath like an umbrella
    for sgn in (-1, 1):
        capsule(438 + sgn * 78, 640, 438 + sgn * 218, 512, 21, CREAM_BOT)
        capsule(438 + sgn * 78, 640, 438 + sgn * 218, 512, 15, CREAM_TOP)
        ellipse(438 + sgn * 222, 506, 24, 20, CREAM_TOP)  # hand
    # stem (tapered, slightly leaning into the effort)
    polygon([(362, 868), (380, 520), (412, 452), (486, 452), (512, 520),
             (528, 868)], None, top=CREAM_TOP, bottom=CREAM_BOT)
    ellipse(445, 862, 86, 22, CREAM_BOT)
    # little feet braced apart
    ellipse(372, 874, 46, 17, (196, 158, 116))
    ellipse(522, 874, 46, 17, (196, 158, 116))
    # stem shading + speckles
    polygon([(486, 452), (512, 520), (528, 868), (492, 868), (478, 540)],
             (206, 172, 128), 0.65)
    for sx, sy, sr in ((404, 748, 7), (478, 792, 6), (420, 826, 5)):
        ellipse(sx, sy, sr, sr, (206, 172, 128), 0.7)

    # cap underside: pale gills fanning out
    ellipse(cap_cx, cap_cy + 52, cap_rx - 18, 72, None,
             top=(246, 226, 188), bottom=(208, 172, 128))
    for i in range(-6, 7):
        gx = cap_cx + i * 46
        capsule(cap_cx + i * 12, cap_cy + 30, gx, cap_cy + 104, 4,
                (188, 150, 106), 0.8)
    # the cap itself: a huge red dome, rim first for a dark outline
    ellipse(cap_cx, cap_cy + 8, cap_rx + 10, 234, CAP_RIM,
            a0=math.pi, a1=math.tau)
    ellipse(cap_cx, cap_cy, cap_rx, 230, None, top=CAP_TOP, bottom=CAP_BOT,
            a0=math.pi, a1=math.tau)
    rect(cap_cx - cap_rx, cap_cy - 2, cap_cx + cap_rx, cap_cy + 10, CAP_BOT)
    # cream spots, clipped by eye to the dome
    for sx, sy, sr in ((300, 282, 44), (470, 228, 56), (612, 300, 40),
                       (196, 364, 30), (688, 380, 26), (392, 336, 30),
                       (548, 388, 22)):
        ellipse(sx, sy, sr, sr * 0.72, (252, 240, 214), 0.95)
    # wet sheen sweeping over the cap + drips beading on top
    ellipse(360, 268, 190, 66, (255, 214, 190), 0.18)
    for bx, by in ((250, 316), (520, 212), (660, 336), (420, 238)):
        drop(bx, by, 8, RAIN, 0.75)

    # mushroom face: straining upward at the drips, worried but holding
    face(445, 596, 1.15, 0.55, -1.0, "worried")

    # ---- the peas sheltering underneath, dry and grateful
    pea(238, 782, 82, "happy", look=(0.6, -0.7))
    pea(648, 786, 78, "ooh", look=(-0.5, -0.8))
    pea(560, 812, 56, "happy", look=(-0.7, -0.6))
    # one pea squeezing in at the rim, half in the rain
    pea(140, 808, 58, "worried", wet=False, look=(0.8, -0.5))

    # ---- the late pea, out in the condensation rain
    pea(858, 772, 88, "sad", wet=True, look=(-1.0, -0.25))
    # shiver marks
    for dx, dy in ((-118, -40), (118, -30), (-112, 34), (114, 44)):
        capsule(858 + dx, 772 + dy - 22, 858 + dx + (10 if dx < 0 else -10),
                772 + dy + 22, 5, RAIN, 0.8)
    # a drip landing right on its head, droplets bouncing off
    drop(858, 646, 13, RAIN, 0.95)
    for dx, dy in ((-42, -18), (-24, -34), (26, -36), (46, -14)):
        drop(858 + dx, 684 + dy, 6, RAIN, 0.9)
    # its little arms reaching toward the dry group
    capsule(792, 800, 744, 772, 13, PEA_WET_BOT)
    capsule(796, 828, 750, 826, 13, PEA_WET_BOT)

    # crisper drawer front below the shelf, frosty at the corners
    rect(120, 922, 904, 1006, (20, 48, 66), 0.75)
    rect(120, 922, 904, 928, (70, 120, 140), 0.7)
    capsule(452, 948, 572, 948, 7, (120, 185, 200), 0.9)
    for fx, fy in ((150, 950), (190, 986), (860, 958), (826, 992), (512, 988)):
        ellipse(fx, fy, 26, 10, (190, 228, 245), 0.16)

    # warm bulb light washes the scene; cold vignette closes the corners
    glow(856, 150, 580, (255, 190, 105), 0.16)
    for cx, cy in ((0, 0), (W, 0), (0, H), (W, H)):
        glow(cx, cy, 440, (-40, -46, -60), 0.5)


def downsample():
    """Box-downsample the 2x canvas to the final 1024x1024 RGB bytes."""
    out = bytearray(W * H * 3)
    row = CW * 3
    for y in range(H):
        src = (2 * y) * row
        dst = y * W * 3
        for x in range(W):
            i = src + 6 * x
            j = dst + 3 * x
            out[j] = (px[i] + px[i + 3] + px[i + row] + px[i + row + 3]) >> 2
            out[j + 1] = (px[i + 1] + px[i + 4] + px[i + row + 1]
                          + px[i + row + 4]) >> 2
            out[j + 2] = (px[i + 2] + px[i + 5] + px[i + row + 2]
                          + px[i + row + 5]) >> 2
    return bytes(out)


def write_png(path, rgb):
    raw = b"".join(b"\x00" + rgb[y * W * 3:(y + 1) * W * 3]
                   for y in range(H))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    draw()
    rgb = downsample()
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if out_dir:
        path = os.path.join(out_dir, "entry.png")
    elif os.path.isdir("/output") and os.access("/output", os.W_OK):
        path = "/output/entry.png"
    else:
        path = os.path.join(os.getcwd(), "entry.png")
    size = write_png(path, rgb)
    print(f"wrote {path} ({W}x{H}, {size} bytes)")


if __name__ == "__main__":
    main()
