#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Writes backend/chalice_glyphs.txt: the chalice dungeons the co-op server knows by glyph.

    python tools/chalice_glyphs.py catalogue.json     writes the list
    python tools/chalice_glyphs.py --check            checks the list there is

catalogue.json is the dungeon list of BB.Chalices.Reborn (https://github.com/LL4nc33/BB.Chalices.Reborn,
MIT, by LL4nc33; compiled from the Tomb Prospectors' research). Of each dungeon it has the glyph, the
layout and the last byte of each feature's code. The rest of a dungeon as the game stores one follows
from the game's own tables, which this tool holds: HolygrailExParam (the feature slots of a root
chalice) and DungeonSubFeatLotParam (the codes a slot can have). Records of real root dungeons have the
same slots.

A line: glyph, layout (m29_<key>_<variant>_<number>, as the game packs a map), chalice (goods id),
SubFeatureFlag, then nine feature slots, each `id:code` or `-`.
"""
import argparse
import json
import pathlib
import sys

LIST = pathlib.Path(__file__).resolve().parent.parent / "backend" / "chalice_glyphs.txt"
HEAD = """\
# Chalice dungeons by glyph, written by tools/chalice_glyphs.py: do not edit.
# From the dungeon list of BB.Chalices.Reborn, https://github.com/LL4nc33/BB.Chalices.Reborn
# Copyright (c) 2026 LL4nc33, MIT License (backend/chalice_glyphs.LICENSE.txt)
"""
EMPTY = (-1, -1)
# The layout's third byte: 0 and 1 a root chalice's, 0x0a and 0x0b a defiled one's, 0x14 and 0x15 a sinister one's.
DEFILED, SINISTER = 1, 2
VARIANTS = {0x00: 0, 0x01: 0, 0x0A: DEFILED, 0x0B: DEFILED, 0x14: SINISTER, 0x15: SINISTER}
# HolygrailExParam: a root chalice's slots 3 and 4 (slots 0 to 2 are always 30, 35 and 50 of its own thousand).
SLOTS_3_4 = {
    6100: (-1, -1), 6200: (9920060, 997700000), 6210: (9921060, 9921011), 6300: (9930060, -1),
    6302: (995010130, -1), 6310: (9931060, 9931011), 6312: (-1, 9931211), 6401: (9940160, 9940111),
    6420: (9942060, -1), 6500: (9950060, 9950011), 6502: (995010130, 9950211), 6520: (9952060, -1),
    6522: (-1, -1), 6530: (9953060, 9953015), 6532: (995010120, 9953215),
}
# DungeonSubFeatLotParam: the slots with one code only.
ONLY_CODE = {
    9950050: 54, 9950250: 54, 995010120: 91, 995010130: 92, 997700000: 77, 9953015: 15, 9953215: 15,
}
# DungeonFeatureParam: a feature's bit in SubFeatureFlag (a rotted offering's codes are 20 to 29).
FLAG_BITS = {11: 0, 40: 2, 73: 4, **{code: 1 for code in range(20, 30)}}


def dungeon(layout, codes):
    """(chalice, nine slots) of a dungeon from its layout and its first five features' codes (None: none)."""
    key, variant = layout >> 16 & 0xFF, VARIANTS[layout >> 8 & 0xFF]
    chalice = 6000 + key * 10 + variant
    own = 9900000 + key * 1000 + variant * 100
    slots = []
    for slot, code in zip((own + 30, own + 35, own + 50, *SLOTS_3_4[chalice]), codes):
        if slot == -1:
            if code is not None:
                raise ValueError(f"chalice {chalice} has no such feature: {code}")
            slots.append(EMPTY)
        else:
            slots.append((slot, ONLY_CODE.get(slot, -1 if code is None else code)))
    # What a defiled chalice (fetid, rotted and cursed) and a sinister one bring by themselves.
    if variant == DEFILED:
        slots += [(key * 1000 + 110, 11), (key * 1000 + 120, 20), (key * 1000 + 170, 73)]
    elif variant == SINISTER:
        slots.append((key * 1000 + 240, 40))
    return chalice, slots + [EMPTY] * (9 - len(slots))


def flags(slots):
    bits = 0
    for _, code in slots:
        if code in FLAG_BITS:
            bits |= 1 << FLAG_BITS[code]
    return bits


def lines_of(catalogue):
    found = {}
    for rows in catalogue.values():
        for row in rows:
            glyph = row["glyph"].strip().lower()
            if len(glyph) != 8 or not (glyph.isascii() and glyph.isalnum()):
                continue
            record = bytes(int(byte, 16) for byte in row["bytes"])
            words = [int.from_bytes(record[i:i + 4], "big") for i in range(0, 124, 4)]
            layout = words[3]
            codes = [None if word == 0xFFFFFFFF else word & 0xFF for word in words[6:16:2]]
            chalice, slots = dungeon(layout, codes)
            text = " ".join("-" if slot == EMPTY else f"{slot[0]}:{slot[1]}" for slot in slots)
            line = f"{glyph} {layout:08x} {chalice} {flags(slots)} {text}"
            if found.setdefault(glyph, line) != line:
                raise ValueError(f"two dungeons of glyph {glyph}")
    return [found[glyph] for glyph in sorted(found)]


def check(text):
    """The number of dungeons in a list, each looked at."""
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    glyphs = []
    for line in lines:
        glyph, layout, chalice, flag, *slots = line.split(" ")
        slots = [EMPTY if slot == "-" else tuple(map(int, slot.split(":"))) for slot in slots]
        codes = [None if slot[1] == -1 else slot[1] for slot in slots[:5]]
        if (int(chalice), slots) != dungeon(int(layout, 16), codes) or int(flag) != flags(slots):
            raise ValueError(f"not as the game has it: {line}")
        glyphs.append(glyph)
    if glyphs != sorted(set(glyphs)):
        raise ValueError("the glyphs are not sorted, or one is there twice")
    return len(glyphs)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("catalogue", nargs="?", type=pathlib.Path)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    if options.catalogue:
        lines = lines_of(json.loads(options.catalogue.read_text(encoding="utf-8")))
        LIST.write_text(HEAD + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    elif not options.check:
        parser.error("a catalogue.json, or --check")
    print(f"{check(LIST.read_text(encoding='utf-8'))} chalice dungeons in {LIST.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
