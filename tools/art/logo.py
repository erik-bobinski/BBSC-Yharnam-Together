# SPDX-FileCopyrightText: Copyright 2026 bbport
# SPDX-License-Identifier: GPL-2.0-or-later
"""The logo: the Moon Presence cradling a hunter before the blood moon. Writes logo.html (one SVG)."""

import math
import random

R = random.Random(11)


def cat(p, n=14):
    """points along a smooth line through p"""
    q = [p[0]] + p + [p[-1]]
    out = []
    for i in range(1, len(q) - 2):
        a, b, c, d = q[i - 1 : i + 3]
        for k in range(n):
            t = k / n
            out.append(
                tuple(
                    0.5
                    * (
                        (2 * b[j])
                        + (-a[j] + c[j]) * t
                        + (2 * a[j] - 5 * b[j] + 4 * c[j] - d[j]) * t * t
                        + (-a[j] + 3 * b[j] - 3 * c[j] + d[j]) * t**3
                    )
                    for j in (0, 1)
                )
            )
    return out + [p[-1]]


def limb(p, w, n=14):
    """a tapered limb along p, w the widths at its points"""
    c = cat(p, n)
    m = len(c)
    W = []
    for i in range(m):
        t = i / (m - 1) * (len(w) - 1)
        k = min(int(t), len(w) - 2)
        f = t - k
        f = f * f * (3 - 2 * f)
        W.append(w[k] * (1 - f) + w[k + 1] * f)
    L = []
    Q = []
    for i, (x, y) in enumerate(c):
        a = c[max(i - 1, 0)]
        b = c[min(i + 1, m - 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        l = math.hypot(dx, dy) or 1
        nx, ny = -dy / l, dx / l
        h = W[i] / 2
        L.append((x + nx * h, y + ny * h))
        Q.append((x - nx * h, y - ny * h))
    return 'M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in L + Q[::-1]) + 'Z'


def blob(p):
    c = cat(p + [p[0]])
    return 'M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in c) + 'Z'


O = []


def g(filt, fill, paths, extra=''):
    O.append(
        f'<g filter="url(#{filt})" fill="{fill}" {extra}>'
        + ''.join(f'<path d="{d}"/>' for d in paths)
        + '</g>'
    )


def spiral(a, length, w, curl, x0, y0, n=11, tight=1.0):
    """a tentacle that leaves along a and winds up at its end"""
    p = [(x0, y0)]
    x, y = x0, y0
    d = a
    sgn = 1 if curl > 0 else -1
    for i in range(n):
        u = i / (n - 1)
        d += curl * (0.05 + 0.62 * u**2.2 * tight) + R.uniform(-0.07, 0.07) - sgn * 0.10 * math.sin(u * 5.2)
        s = length / n * (1.25 - 0.75 * u)
        x += math.cos(d) * s
        y += math.sin(d) * s
        p.append((x, y))
    return limb(p, [w, w * 0.93, w * 0.78, w * 0.58, w * 0.34, 2.2], 9)


back = []
mid = []
for i in range(25):
    t = i / 24
    a = math.pi * (1.02 + 0.96 * t)
    side = -1 if t < 0.5 else 1
    if abs(t - 0.5) < 0.02:
        continue
    back.append(
        spiral(
            a,
            R.uniform(400, 520),
            R.uniform(24, 33),
            side * R.uniform(0.55, 1.25),
            512 + (t - 0.5) * 70,
            352 - 26 * math.sin(math.pi * t),
        )
    )
for i in range(20):
    t = i / 19
    a = math.pi * (0.96 + 1.08 * t)
    side = -1 if t < 0.5 else 1
    mid.append(
        spiral(
            a,
            R.uniform(270, 400),
            R.uniform(17, 25),
            side * R.uniform(0.9, 1.7),
            512 + (t - 0.5) * 86,
            356 - 14 * math.sin(math.pi * t),
        )
    )
g('back', '#1a0610', back)
# the lower body: a knot of roots running down and out
roots = []
for i in range(17):
    t = i / 16
    a = math.pi * (1 - (0.02 + 0.96 * t))
    side = 1 if t < 0.5 else -1
    roots.append(
        spiral(
            a * 0.86 + 0.22,
            R.uniform(225, 320),
            R.uniform(32, 46),
            side * R.uniform(-0.75, 0.35),
            512 + (0.5 - t) * -110,
            716,
        )
    )
g('back', '#17060e', roots[::2])
g('form', '#120509', roots[1::2])
hips = blob(
    [
        (462, 640),
        (512, 628),
        (562, 640),
        (604, 706),
        (600, 764),
        (560, 800),
        (512, 812),
        (464, 800),
        (424, 764),
        (420, 706),
    ]
)
torso = blob(
    [
        (440, 446),
        (476, 418),
        (512, 410),
        (548, 418),
        (584, 446),
        (612, 486),
        (588, 548),
        (560, 612),
        (562, 690),
        (512, 720),
        (462, 690),
        (464, 612),
        (436, 548),
        (412, 486),
    ]
)
g('form', '#130509', [hips, torso])
ribs = []
for i in range(7):
    y = 486 + i * 25
    w = 80 - i * 7
    for s in (-1, 1):
        ribs.append(
            f'<path d="M{512 + s * 7} {y} C{512 + s * w * 0.5:.0f} {y - 15} {512 + s * w:.0f} {y} {512 + s * w * 0.95:.0f} {y + 24}" />'
        )
O.append(
    '<g fill="none" stroke="#7d1f38" stroke-opacity=".75" stroke-width="4.5" stroke-linecap="round" filter="url(#soft)">'
    + ''.join(ribs)
    + '<path d="M512 452 V664"/></g>'
)
g('mid', '#150710', mid)
neck = limb([(522, 470), (514, 424), (502, 380)], [84, 50, 50])
head = blob(
    [
        (512, 296),
        (546, 316),
        (553, 362),
        (536, 414),
        (502, 452),
        (474, 436),
        (458, 392),
        (464, 338),
        (486, 306),
    ]
)
g('form', '#16070d', [neck, head])
O.append(
    '<path d="'
    + blob([(500, 340), (524, 360), (520, 400), (500, 430), (481, 410), (477, 370)])
    + '" fill="#020101" filter="url(#soft)"/>'
)
O.append(
    '<g filter="url(#soft)" stroke="#a3344c" stroke-opacity=".7" stroke-width="3.2" fill="none" stroke-linecap="round"><path d="M476 350 C466 384 470 418 494 442"/><path d="M536 336 C545 370 536 408 512 438"/><path d="M490 322 C500 314 516 314 526 322"/></g>'
)
front = []
for x0, s in ((484, -1), (494, -1), (504, -1), (522, 1), (532, 1), (542, 1)):
    front.append(
        spiral(
            math.pi * 0.5 + s * -R.uniform(0.55, 1.1),
            R.uniform(150, 215),
            R.uniform(13, 18),
            s * R.uniform(-0.2, 0.5),
            x0,
            318 + abs(x0 - 513) * 0.4,
            8,
            0.6,
        )
    )
g('mid', '#1a0910', front)


# the arms that hold: rounded shoulders, long forearms
def capped(p, w):
    return [limb(p, w)] + [
        f'M{p[0][0] - w[0] / 2:.1f} {p[0][1]:.1f}a{w[0] / 2} {w[0] / 2} 0 1 0 {w[0]} 0a{w[0] / 2} {w[0] / 2} 0 1 0 -{w[0]} 0Z'
    ]


armR = capped(
    [(584, 470), (664, 520), (738, 604), (722, 688), (640, 736), (560, 752)], [66, 44, 36, 34, 27, 18]
)
armL = capped(
    [(440, 470), (360, 520), (286, 604), (302, 690), (378, 738), (456, 752)], [66, 44, 36, 34, 27, 18]
)
g('form', '#14060b', armR)
g('form', '#14060b', armL)
# spines along the forearms
sp = [
    limb([(728, 590), (758, 568), (778, 532)], [16, 9, 2]),
    limb([(736, 632), (772, 620), (800, 590)], [15, 8, 2]),
    limb([(296, 590), (266, 568), (246, 532)], [16, 9, 2]),
    limb([(290, 632), (252, 620), (224, 590)], [15, 8, 2]),
]
g('form', '#14060b', sp)
# --- the hunter, lying back: head and hat to the left, legs over the other arm
legs = [
    limb([(592, 668), (668, 626), (730, 664), (752, 748), (758, 812)], [60, 46, 40, 34, 30]),
    limb([(586, 694), (650, 662), (702, 700), (716, 778), (712, 836)], [56, 44, 36, 31, 28]),
]
boots = [
    blob([(741, 800), (776, 800), (778, 828), (806, 846), (802, 858), (744, 856)]),
    blob([(696, 822), (729, 824), (730, 850), (756, 868), (752, 880), (696, 876)]),
]


def turned(p, deg, cx, cy, k=1.0):
    r = math.radians(deg)
    return [
        (cx + k * (x * math.cos(r) - y * math.sin(r)), cy + k * (x * math.sin(r) + y * math.cos(r)))
        for x, y in p
    ]


tails = [
    blob(
        [
            (452, 690),
            (520, 712),
            (600, 712),
            (640, 700),
            (650, 740),
            (628, 800),
            (634, 872),
            (604, 826),
            (592, 900),
            (566, 842),
            (552, 790),
            (540, 850),
            (526, 908),
            (504, 846),
            (486, 880),
            (470, 816),
            (446, 846),
            (446, 770),
            (436, 720),
        ]
    )
]
body = limb([(408, 628), (446, 660), (506, 690), (570, 700), (622, 684)], [64, 92, 92, 84, 66])
cape = blob(
    [
        (396, 592),
        (424, 588),
        (458, 606),
        (492, 636),
        (506, 672),
        (496, 716),
        (478, 690),
        (466, 742),
        (444, 706),
        (428, 752),
        (410, 706),
        (392, 730),
        (384, 676),
        (386, 626),
    ]
)
arm = limb([(404, 652), (386, 730), (360, 800), (354, 858)], [40, 32, 25, 17])
hand = [
    limb([(354, 852), (342, 880), (346, 904)], [12, 9, 3]),
    limb([(356, 854), (356, 888), (362, 906)], [12, 8, 3]),
    limb([(359, 850), (370, 876), (376, 890)], [10, 7, 3]),
]
H = (386, 560)
T = -24
hd = blob(turned([(-24, -20), (0, -28), (24, -20), (27, 8), (16, 34), (-4, 40), (-22, 28), (-28, 4)], T, *H))
scarf = blob(turned([(-27, 10), (0, 16), (27, 8), (34, 34), (22, 54), (-10, 56), (-32, 40)], T, *H))
brim = blob(
    turned(
        [
            (-86, -34),
            (-58, -22),
            (-24, -12),
            (12, -10),
            (46, -16),
            (78, -36),
            (92, -58),
            (66, -48),
            (36, -40),
            (0, -44),
            (-36, -38),
            (-64, -46),
            (-92, -56),
        ],
        T,
        *H,
    )
)
crown = blob(
    turned([(-38, -34), (-36, -66), (-20, -84), (6, -88), (28, -78), (36, -60), (38, -34), (0, -24)], T, *H)
)
g('hunter', '#0a0708', [*legs, *boots])
g('tail', '#080607', tails)
g('hunter', '#0b0809', [body])
g('hunter', '#080607', [arm, *hand])
g('hunter', '#0a0708', [hd])
g('hunter', '#0d090a', [scarf])
g('hunter', '#0c0809', [cape])
g('hunter', '#070506', [crown])
g('hunter', '#060405', [brim])
O.append(
    '<g filter="url(#soft)" stroke="#8a6b4e" stroke-opacity=".5" stroke-width="3" fill="none" stroke-linecap="round"><path d="M532 742 C526 780 536 820 528 868"/><path d="M590 742 C586 780 600 810 598 850"/><path d="M432 604 C444 630 446 660 440 700"/><path d="M462 616 C478 640 482 664 478 690"/><path d="M560 672 C566 690 566 716 560 738"/><path d="M572 672 C578 690 578 716 572 738"/></g>'
)
# her fingers: long and thin, up from below over the back and the knees
fing = []
for x, y, l, b in ((500, 752, 96, -10), (522, 760, 104, -4), (546, 762, 100, 4), (568, 758, 88, 10)):
    fing.append(
        limb(
            [(x, y), (x + b * 0.2 - 6, y - l * 0.42), (x + b * 0.6, y - l * 0.82), (x + b + 10, y - l)],
            [17, 13, 10, 2.5],
        )
    )
for x, y, l, b in ((640, 730, 92, -4), (662, 722, 96, 4), (684, 716, 86, 12)):
    fing.append(
        limb(
            [(x, y), (x + b * 0.2 - 5, y - l * 0.42), (x + b * 0.6, y - l * 0.82), (x + b + 9, y - l)],
            [16, 12, 9, 2.5],
        )
    )
palm = [
    limb([(296, 676), (330, 716), (396, 752), (486, 772), (590, 756)], [33, 31, 30, 30, 12]),
    limb([(727, 672), (712, 712), (668, 738), (604, 746)], [33, 31, 26, 10]),
]
g('form', '#14060b', palm)
g('mid', '#1b0a11', fing)

svg = f"""<html><body style="margin:0;background:transparent"><svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="-34 -52 1092 1092">
<defs>
<radialGradient id="moon" cx=".44" cy=".36" r=".72"><stop offset="0" stop-color="#ffd2b0"/><stop offset=".22" stop-color="#f79a7c"/><stop offset=".52" stop-color="#d9423f"/><stop offset=".82" stop-color="#9c1730"/><stop offset="1" stop-color="#5a0c25"/></radialGradient>
<radialGradient id="halo" cx=".5" cy=".5" r=".5"><stop offset=".70" stop-color="#e0304a" stop-opacity=".55"/><stop offset=".84" stop-color="#8a1c50" stop-opacity=".25"/><stop offset="1" stop-color="#4a1560" stop-opacity="0"/></radialGradient>
<filter id="pits" x="0" y="0" width="1" height="1"><feTurbulence type="fractalNoise" baseFrequency=".0075" numOctaves="5" seed="8"/><feColorMatrix values="0 0 0 0 .28  0 0 0 0 .02  0 0 0 0 .08  1.9 0 0 0 -.86"/><feComposite in2="SourceAlpha" operator="in"/></filter>
<filter id="soft"><feGaussianBlur stdDeviation="1.2"/></filter>
{''.join(f'<filter id="{n}" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur in="SourceAlpha" stdDeviation="{b}" result="b"/><feSpecularLighting in="b" surfaceScale="{s}" specularConstant="{k}" specularExponent="{e}" lighting-color="{c}" result="l"><feDistantLight azimuth="{az}" elevation="{el}"/></feSpecularLighting><feComposite in="l" in2="SourceAlpha" operator="in" result="l2"/><feMorphology in="SourceAlpha" operator="erode" radius="{er}" result="er"/><feComposite in="SourceAlpha" in2="er" operator="out" result="edge"/><feFlood flood-color="{rc}" flood-opacity="{ro}"/><feComposite in2="edge" operator="in" result="rim"/><feGaussianBlur in="rim" stdDeviation=".8" result="rim"/><feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="rim"/><feMergeNode in="l2"/></feMerge></filter>' for n, b, s, k, e, c, az, el, er, rc, ro in (('back', 5, 5, 0.7, 34, '#a82a4c', 250, 24, 1.5, '#d8486a', 0.42), ('mid', 4, 6, 0.8, 34, '#d85070', 248, 24, 1.4, '#ff7f88', 0.50), ('form', 8, 8, 1.0, 30, '#d6405a', 245, 24, 1.9, '#ff7276', 0.62), ('tail', 5, 5, 0.6, 34, '#b08a64', 240, 24, 1.6, '#e8a070', 0.45), ('hunter', 5, 6, 0.85, 34, '#e0b184', 240, 26, 2.3, '#ffc894', 0.9)))}
</defs>
<circle cx="512" cy="500" r="500" fill="url(#halo)"/>
<circle cx="512" cy="500" r="372" fill="url(#moon)"/><circle cx="512" cy="500" r="372" fill="#000" filter="url(#pits)"/><circle cx="512" cy="500" r="370" fill="none" stroke="#ffb199" stroke-opacity=".35" stroke-width="4" filter="url(#soft)"/>
{''.join(O)}
</svg></body></html>"""
open('logo.html', 'w', encoding='utf-8').write(svg)
