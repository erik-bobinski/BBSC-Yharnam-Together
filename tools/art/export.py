# SPDX-FileCopyrightText: Copyright 2026 bbport
# SPDX-License-Identifier: GPL-2.0-or-later
"""Makes the emblem and the icon from the drawn logo. In an empty folder (Pillow needed):

  python <repo>/tools/art/logo.py       writes logo.html: photograph it 1024x1024 on a transparent ground, e.g.
                                        msedge --headless --default-background-color=00000000
                                        --window-size=1024,1024 --screenshot=<folder>/logo.png <folder>/logo.html
  python <repo>/tools/art/export.py     makes the emblem and the icon
  python <repo>/tools/release/setup_art.py   the setup's pictures, from the emblem and the side column

The launcher's two pictures are made by pictures.py.
"""

from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / 'bbport' / 'launcher'
MOON = 512  # the middle of the moon in logo.png, both ways


def cut(image, x, y, half, side):
    box = tuple(int(v) for v in (x - half, y - half, x + half, y + half))
    return image.convert('RGBa').crop(box).resize((side, side), Image.LANCZOS).convert('RGBA')


def small(logo, side):
    """An icon of 64 pixels or less: closer in and brighter, so that the figure still reads."""
    image = cut(logo, MOON, MOON, 430 if side == 64 else 385, side)
    alpha = image.getchannel('A')
    image = ImageEnhance.Contrast(ImageEnhance.Brightness(image).enhance(1.12)).enhance(1.12)
    image = image.filter(ImageFilter.UnsharpMask(0.6, 70, 0))
    image.putalpha(alpha)
    return image


def main():
    logo = Image.open('logo.png').convert('RGBA')
    x0, y0, x1, y1 = logo.getchannel('A').point(lambda v: 255 if v > 70 else 0).getbbox()
    emblem = cut(logo, (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) / 2 + 6, 512)
    emblem.save(ROOT / 'tools' / 'release' / 'logo-512.png', optimize=True)

    def scaled(side):
        return emblem.convert('RGBa').resize((side, side), Image.LANCZOS).convert('RGBA')

    scaled(256).save(LAUNCHER / 'bloodborne.png', optimize=True)
    icons = [scaled(side) if side >= 128 else small(logo, side) for side in (256, 128, 64, 48, 32, 24, 16)]
    icons[0].save(LAUNCHER / 'bloodborne.ico', sizes=[i.size for i in icons], append_images=icons[1:])


if __name__ == '__main__':
    main()
