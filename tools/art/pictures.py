# SPDX-FileCopyrightText: Copyright 2026 bbport
# SPDX-License-Identifier: GPL-2.0-or-later
"""The launcher's two pictures, from screenshots of the game: the home banner (Cathedral Ward, six turned pictures
joined into a wide one) and the side column (the bridge and the gate of the Upper Cathedral Ward).

The screenshots come from the rig, alone, drawn at 3840x2160 (ini.output_res, ini.preset 0) with the blood moon on
(set-flag 9800 0, 9801 0, 9802 1 before the trip). SHOTS lists each one's `camera` line; `live` lets one try places
while the game runs. The health bars stay in the screenshots: the banner takes those spots from the neighbouring
picture, the side column does not reach them. Then, with <name>.png of every shot in a folder:

  python tools/art/pictures.py <folder> [moon|gate]
"""

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ART = Path(__file__).resolve().parents[2] / 'bbport' / 'launcher' / 'art'
FOV = 50  # the banner's shots, up to down
PLACE = '-44.5 1.3 144.5'  # m24_00, the graveyard; travel 2402950 first, then teleport -64.3 -0.4 135.3
SHOTS = {
    **{
        f'p{i + 1}': f'camera {PLACE} {h} {p} {FOV}'
        for i, (h, p) in enumerate((h, p) for p in (-6, -32) for h in (-25, 10, 40))
    },
    'gate': 'camera -8 44.6 228.5 327 -12 58',  # m24_02, travel 2422950, the lamp lit
    'moon': 'camera -29 42.4 257.5 152 -12 58',
}
BARS = ((0.035, 0.03, 0.255, 0.205), (0.805, 0.045, 0.96, 0.155))  # the health bars: left, top, right, bottom


def looking(heading, pitch):
    """The camera's right, up and ahead."""
    h, p = math.radians(heading), math.radians(pitch)
    ahead = np.array([math.sin(h) * math.cos(p), -math.sin(p), math.cos(h) * math.cos(p)])
    right = np.array([math.cos(h), 0, -math.sin(h)])
    up = np.cross(ahead, right)
    return right, up if up[1] > 0 else -up, ahead


def panini(width, height, heading, pitch, wide, bend, shift):
    """Where each point of a very wide picture looks: `bend` 0 is a plain camera, 1 keeps the sides from
    stretching; upright walls stay upright."""
    x, y = np.meshgrid(
        ((np.arange(width) + 0.5) / width * 2 - 1).astype(np.float32),
        (1 - (np.arange(height) + 0.5) / height * 2).astype(np.float32),
    )
    right, up, ahead = looking(heading, pitch)
    half = math.radians(wide / 2)
    reach = (bend + 1) / (bend + math.cos(half)) * math.sin(half)
    x *= reach
    k = x * x / (bend + 1) ** 2
    cosine = (-k * bend + np.sqrt(np.maximum(k * k * bend**2 - (k + 1) * (k * bend**2 - 1), 0))) / (k + 1)
    scale = (bend + 1) / (bend + cosine)
    side = np.arctan2(x, scale * cosine)
    rise = np.arctan2(y * reach * height / width + shift, scale)
    ways = (
        (np.sin(side) * np.cos(rise))[..., None] * right
        + np.sin(rise)[..., None] * up
        + (np.cos(side) * np.cos(rise))[..., None] * ahead
    )
    return ways / np.linalg.norm(ways, axis=-1, keepdims=True)


def join(folder, ways):
    """The banner's shots along `ways`, soft at the seams, and how well each point is covered."""
    total = np.zeros((*ways.shape[:2], 3), np.float32)
    weight = np.zeros(ways.shape[:2], np.float32)
    for name in (f'p{i + 1}' for i in range(6)):
        heading, pitch = (float(v) for v in SHOTS[name].split()[4:6])
        shot = np.asarray(Image.open(folder / f'{name}.png').convert('RGB'), np.float32)
        h, w = shot.shape[:2]
        right, up, ahead = looking(heading, pitch)
        half = math.tan(math.radians(FOV / 2))
        depth = ways @ ahead
        seen = depth > 0.05
        depth = np.where(seen, depth, 1)
        px = ((ways @ right) / depth / (half * w / h) + 1) / 2
        py = (1 - (ways @ up) / depth / half) / 2
        edge = np.minimum(np.minimum(px, 1 - px) * w / h, np.minimum(py, 1 - py))
        good = np.clip(edge / 0.12, 0, 1) ** 2
        for left, top, end, foot in BARS:
            away = np.maximum(np.maximum(left - px, px - end) * w / h, np.maximum(top - py, py - foot))
            good = good * np.clip(away / 0.05, 0, 1)
        good = np.where(seen, good, 0) ** 3
        fx, fy = np.clip(px * w - 0.5, 0, w - 1.001), np.clip(py * h - 0.5, 0, h - 1.001)
        x, y = fx.astype(np.int32), fy.astype(np.int32)
        fx, fy = (fx - x)[..., None], (fy - y)[..., None]
        upper = shot[y, x] * (1 - fx) + shot[y, x + 1] * fx
        lower = shot[y + 1, x] * (1 - fx) + shot[y + 1, x + 1] * fx
        total += (upper * (1 - fy) + lower * fy) * good[..., None]
        weight += good
    return total / np.maximum(weight, 1e-6)[..., None], weight


def grade(picture, gain, gamma, colour, violet=0.2):
    x = np.clip(picture / 255 * gain, 0, None)
    x = np.clip(x / (1 + x * 0.12), 0, 1) ** gamma
    grey = (x * np.array([0.3, 0.55, 0.15])).sum(-1, keepdims=True)
    x = grey + (x - grey) * colour
    sky = np.clip((x[..., 2:] - x[..., 1:2]) * 4, 0, 1)
    return np.clip(x + sky * np.array([0.35, -0.10, 0.18]) * violet, 0, 1) * 255


def smooth(start, end, x):
    t = np.clip((x - start) / (end - start), 0, 1)
    return t * t * (3 - 2 * t)


def banner(folder, width=2064, height=512):
    joined, weight = join(folder, panini(width * 2, height * 2, -12, -14, 124, 0.8, 0.27))
    covered = Image.fromarray(np.uint8((weight > 0) * 255)).filter(ImageFilter.GaussianBlur(60))
    joined = grade(joined, 1.28, 0.88, 1.18) * np.clip(np.asarray(covered, np.float32) / 127.5 - 1, 0, 1)[..., None]
    light = (0.10 + 0.90 * smooth(520, 1120, np.arange(width * 2) / 2))[None, :, None]  # dark for the title
    joined = joined * light + np.array([11, 8, 16]) * (1 - light)
    whole = Image.fromarray(np.clip(joined, 0, 255).astype(np.uint8))
    whole.resize((width, height), Image.LANCZOS).save(ART / 'home-banner.jpg', quality=93)


def side(folder, name, width=640, height=1054):
    middle, gain, gamma, colour = {'gate': (0.465, 1.18, 0.92, 1.34), 'moon': (0.60, 1.12, 0.94, 1.22)}[name]
    shot = Image.open(folder / f'{name}.png').convert('RGB')
    w = shot.height * width / height
    left = middle * shot.width - w / 2
    column = shot.crop((int(left), 0, int(left + w), shot.height)).resize((width, height), Image.LANCZOS)
    fade = smooth(0, 260, np.arange(height, dtype=np.float32))[:, None] * np.ones((1, width)) * 255
    picture = np.dstack([grade(np.asarray(column, np.float32), gain, gamma, colour), fade])
    Image.fromarray(picture.clip(0, 255).astype(np.uint8), 'RGBA').save(ART / 'side-skyline.png', optimize=True)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__ + '\n' + '\n'.join(f'{name}: {line}' for name, line in SHOTS.items()))
    banner(Path(sys.argv[1]))
    side(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else 'moon')
