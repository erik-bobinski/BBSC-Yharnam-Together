#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Keeps co-op working on the maps whose event files a mod replaces.

The launcher makes the co-op event files from the game's own (tools/party_boss_events.py: a guest can enter a boss
fog, gets the boss item, sees the story's cutscenes...) and puts them under the player's mods. A mod's file replaces
the whole file below it, so on every map a mod changes (a randomizer: nearly all) co-op fell back to the game's
rules for a summoned guest. The same changes are made to the mods' files here, in a layer over them."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import zlib

LAYER = 'co-op event files of the mods'
FOLDER = 'coop-events'
EVENTS = 'dvdroot_ps4/event/'
SUFFIX = '.emevd.dcx'
PATCHER = 'party_boss_events.py'
MADE = 'made.json'  # beside the files: what was left out; written last, so a folder with it is whole


def find_patcher():
    """The co-op event patcher: tools\\ of an install, tools/re of a checkout. None when there is none."""
    port = Path(__file__).resolve().parent.parent
    for folder in (port / 'tools', port.parent / 'tools' / 're'):
        if (folder / PATCHER).is_file():
            return folder / PATCHER
    return None


def load_patcher(path):
    spec = importlib.util.spec_from_file_location('party_boss_events', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def made_by_patcher(source):
    """Whether an event folder's manifest.json is the co-op patcher's."""
    try:
        return json.loads(source.read_text(encoding='utf-8')).get('tool') == PATCHER
    except (OSError, ValueError, AttributeError):
        return False


def modded_events(layers, mod_files):
    """{event file name: (source, layer)} of the event files the game would read from a mod instead of the co-op
    ones. Empty without co-op event files among the layers (a game that is not started for co-op)."""
    coop, shown = False, {}
    for name, root in layers:
        files = {path.as_posix().casefold(): source for path, source in mod_files(root)}
        if EVENTS + 'manifest.json' in files and made_by_patcher(files[EVENTS + 'manifest.json']):
            coop, shown = True, {}  # the co-op files go over what is below them
            continue
        for path, source in files.items():
            if coop and path.startswith(EVENTS) and path.endswith(SUFFIX) and path.count('/') == 2:
                shown[path[len(EVENTS):]] = (source, name)
    return shown


def patch_events(files, patcher, target):
    """Writes the co-op copy of each of `files` {name: bytes} that needs one. Returns {name: why not} of those the
    patcher cannot change."""
    left = {}
    events = target / EVENTS
    events.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        try:
            output = patcher.patch_file(name, data)[0]
        except (patcher.EventPatchError, ValueError, IndexError, struct.error, zlib.error) as error:
            left[name] = str(error)
            continue
        if output is not None:
            (events / name).write_bytes(output)
    return left


def with_coop_events(layers, out, mod_files, patcher_path=None):
    """(layers, notes): the layers with the co-op copies of the mods' event files over them, kept in
    out/coop-events/<their hash> so the same mods are patched once. A file that cannot be patched stays the mod's
    and a note names it: nothing here may stop the game from starting."""
    shown = modded_events(layers, mod_files)
    patcher_path = patcher_path or find_patcher()
    if not shown or not patcher_path:
        return layers, []
    home = Path(out) / FOLDER
    try:
        files = {name: source.read_bytes() for name, (source, _) in sorted(shown.items())}
        digest = hashlib.sha256(Path(patcher_path).read_bytes())
        for name, data in files.items():
            digest.update(name.encode() + b'\0' + hashlib.sha256(data).digest())
        folder = home / digest.hexdigest()[:16]
        if not (folder / MADE).is_file():
            partial = home / f'{folder.name}.part{os.getpid()}'
            shutil.rmtree(partial, ignore_errors=True)
            left = patch_events(files, load_patcher(patcher_path), partial)
            (partial / MADE).write_text(json.dumps({'left': left}, indent=1) + '\n', encoding='utf-8')
            shutil.rmtree(folder, ignore_errors=True)
            partial.replace(folder)
            for other in home.iterdir():  # another choice of mods, or another patcher
                if other != folder:
                    shutil.rmtree(other, ignore_errors=True)
        left = json.loads((folder / MADE).read_text(encoding='utf-8'))['left']
    except (OSError, ValueError, KeyError) as error:
        return layers, [f'co-op rules are missing on the maps the mods change ({error})']
    made = len(list((folder / EVENTS).glob('*' + SUFFIX)))
    mods = ', '.join(sorted({layer for _, layer in shown.values()}))
    notes = [f'co-op rules added to {made} event files of {mods}'] if made else []
    notes += [f"{shown[name][1]}: co-op rules are missing on {name.removesuffix(SUFFIX)} ({why})"
              for name, why in left.items() if name in shown]
    return ([*layers, (LAYER, folder)] if made else layers), notes
