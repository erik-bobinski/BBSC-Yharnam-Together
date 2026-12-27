#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bloodborne launcher for Windows (launcher/bbport_launcher.py is the Linux one).

This is everything the launcher knows and does. Its window is another program, launcher-ui (Rust, GPUI): the
pages below say what is on it (bbport_window.py), and it draws that and sends back what the player does.

Every setting of the port in one window: the game folder and saves, bbport.ini (upscaler,
preset, output, effects), start-up options passed to run.py as environment variables
(frame rate, presentation, HDR, ...), mods, third-party patches and the FSR 4 assets.
Launcher options live in %APPDATA%/bbport-launcher/settings.json. BB_LAUNCHER_ANIMATIONS=0 turns the
motion off.

In a release BLauncher.exe is the window, and this is _internal\\BLauncherCore.exe (PyInstaller,
packaging/windows/package.sh), which the window starts. It also runs the game without the window (`--play`),
run.py (`--run`) and the preparation scripts (`--script`), so a packaged port needs no Python installation;
BLauncher.exe passes those on.

From a source tree: `cargo build --release` in launcher-ui, then start this file with Python.
"""
import collections
import ctypes
import json
import math
import os
from pathlib import Path
import queue
import re
import runpy
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.parse
import urllib.request
import webbrowser
import zipfile

FROZEN = getattr(sys, 'frozen', False)
EXE = '.exe' if sys.platform == 'win32' else ''  # the port's own programs; Linux: no suffix
# In a release this is _internal\BLauncherCore.exe, two folders into the install (packaging/windows/package.sh).
PORT_DIR = Path(sys.executable).resolve().parent.parent if FROZEN else Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PORT_DIR / 'scripts'))
sys.path.insert(0, str(PORT_DIR / 'tools'))  # fetch_fsr4vk.py in a source tree; the frozen launcher bundles it
try:
    import fetch_fsr4vk  # noqa: E402
    FETCH_FSR4VK_ERROR = ''
except Exception as _error:  # a missing or broken helper turns off the FSR 4.1.1 download only
    fetch_fsr4vk, FETCH_FSR4VK_ERROR = None, f'{type(_error).__name__}: {_error}'
DATA_DIR = Path(os.environ.get('BB_DATA_DIR', PORT_DIR))
# Co-op test build: its own settings, and no updates (a public release would replace it).
# This repository's build carries the seamless co-op, which upstream releases don't.
COOP_TEST = True
CONFIG_DIR = Path(os.environ.get('APPDATA', Path.home())) / ('bbport-launcher-coop' if COOP_TEST else 'bbport-launcher')
if (PORT_DIR / 'portable.txt').is_file():  # the portable zip keeps everything in its folder (bbport_coop.PORTABLE_MARK)
    CONFIG_DIR = DATA_DIR / 'user' / 'launcher'
CONFIG_FILE = CONFIG_DIR / 'settings.json'
PATCH_VERSION = '01.09'
MAX_LOG_LINES = 6000
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# This build; GitHub release tags are windows-v<VERSION>.
# Co-op: the community server that answers the game's own server requests.
COMMUNITY_SERVER = 'https://thehuntersdream.com'
VERSION = '1.7.1'
# GitHub's /releases list leaves nothing out (pre-releases included); /releases/latest hides them.
RELEASES_PER_PAGE = 100
RELEASE_PAGES = 3  # newest first; more than 300 newer entries of other tags would be a repository gone wrong
# By repository id, not owner/name: the id survives a rename of the owner, and whoever later takes an old
# owner name (AdrianCsT was renamed to 0xCydral) cannot serve releases to this launcher.
RELEASES_API = f'https://api.github.com/repositories/1409457490/releases?per_page={RELEASES_PER_PAGE}'
RELEASES_PAGE = 'https://github.com/0xCydral/bloodborne_pc/releases/latest'
PACKAGE_ASSET = 'bbport-windows.zip'  # a release can carry other zips too (the fsr4vk build and its source)
TAG_PREFIX = 'windows-v'


def version_tuple(text):
    """A sort key for '1.6.16', '1.7.0-beta.1', 'windows-v1.7.0' or a game version such as '01.09': the
    numbers, then 1 for a final release and 0 for a pre-release (so 1.7.0 is above 1.7.0-beta.2), then
    the pre-release parts (beta.10 above beta.2, rc above beta)."""
    match = re.match(r'\D*?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z][0-9A-Za-z.-]*))?', text or '')
    numbers = tuple(int(part) for part in match.group(1).split('.')) if match else ()
    numbers += (0,) * (4 - len(numbers))
    parts = tuple((0, int(part), '') if part.isdigit() else (1, 0, part)
                  for part in ((match and match.group(2)) or '').split('.') if part)
    return numbers, 0 if parts else 1, parts


def is_prerelease(version):
    return version_tuple(version)[1] == 0


def release_version(tag):
    """'1.7.0-beta.1' from the tag 'windows-v1.7.0-beta.1'."""
    return re.sub(r'^(?:windows-)?v', '', tag or '')


def newest_release(releases, beta):
    """(version, zip URL, page URL) of the newest release in RELEASES (GitHub's /releases list) that
    this launcher may offer: stable ones, and pre-releases only when BETA. None when there is none.
    Only windows-v<version> tags count; drafts never do."""
    if not isinstance(releases, list):
        raise ValueError('GitHub did not return a list of releases')
    best = None
    for release in releases:
        tag = release.get('tag_name') if isinstance(release, dict) else None
        if not isinstance(tag, str) or not tag.startswith(TAG_PREFIX) or release.get('draft'):
            continue
        version = release_version(tag)
        if (release.get('prerelease') or is_prerelease(version)) and not beta:
            continue
        if best is None or version_tuple(version) > version_tuple(best[0]):
            assets = release.get('assets')
            package = next((asset for asset in assets if isinstance(asset, dict) and isinstance(asset.get('name'), str)
                            and asset['name'].lower() == PACKAGE_ASSET), None) if isinstance(assets, list) else None
            # no package, no URL: install_update then opens the release page instead of installing another zip
            best = (version, package.get('browser_download_url') if package else None, release.get('html_url') or RELEASES_PAGE)
    return best


def fetch_update_release(beta=False):
    """newest_release() of the releases GitHub lists now (raises OSError or ValueError on a failure).
    The list holds every tag, newest first: it is read page by page until a page has a release this
    launcher may offer, so a run of newer entries of other tags cannot hide it."""
    for page in range(1, RELEASE_PAGES + 1):
        request = urllib.request.Request(f'{RELEASES_API}&page={page}',
                                         headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'bbport-launcher'})
        with urllib.request.urlopen(request, timeout=15) as response:
            releases = json.load(response)
        found = newest_release(releases, beta)
        if found or len(releases) < RELEASES_PER_PAGE:
            return found
    return None
UPDATE_DIR = Path(tempfile.gettempdir()) / 'bbport-update'
# Never copied over an installation by an update (the package does not hold them either). fsr4vk is the
# experimental FSR 4.1.1 download (fsr4vk_dir()).
USER_FILES = ('user', 'out', 'mods', 'bbport.ini', 'mods.json', 'patches.json', 'last_run.log', 'fsr4vk')
# ReShade (packaging/windows/package.sh): turned on per game run through the Vulkan loader's layer
# variables, see game_environment().
RESHADE_DIR = PORT_DIR / 'bin' / 'reshade'
RESHADE_LAYER = 'VK_LAYER_bbport_reshade'
RESHADE_PRESET_PREFIX = 'Bloodborne - '  # the shipped presets; the dropdowns show the rest of the name


# ---------------------------------------------------------------------------------------------
# Command line roles of the frozen executable.

def attach_stdio():
    """A windowed executable starts without sys.stdout; inherited pipes or a console still exist."""
    import msvcrt
    for name, std in (('stdout', -11), ('stderr', -12)):
        if getattr(sys, name) is not None:
            continue
        stream = None
        handle = ctypes.windll.kernel32.GetStdHandle(std)
        if handle and handle != ctypes.c_void_p(-1).value:
            try:
                stream = open(msvcrt.open_osfhandle(handle, os.O_WRONLY), 'w', encoding='utf-8',
                              errors='replace', buffering=1)
            except OSError:
                stream = None
        setattr(sys, name, stream or open(os.devnull, 'w'))


def run_role(argv):
    """--run [args]: run.py; --script <file> [args]: a preparation script. Returns an exit code."""
    attach_stdio()
    # UTF-8 whatever the Windows code page, as run.py reads it: a frozen launcher ignores PYTHONIOENCODING, and
    # on a Russian Windows mods.py's game view path reached run.py as '????' (Kaniel 2026-10-27: Cyrillic user
    # names, "the game doesn't start at all"). Line by line, to keep messages in order with the game's output.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        except (AttributeError, ValueError):
            pass
    if argv[0] == '--script':
        path, sys.argv = argv[1], argv[1:]
    else:
        path = str(PORT_DIR / 'run.py')
        sys.argv = [path, *argv[1:]]
    # The script's own folder first, as python puts it: its sibling modules (mods.py's hud_patch)
    # are the files next to it, not the copies frozen into this launcher, which look for their
    # data files (party_hud_icons.bin) in the launcher's folder (Kaniel 2026-10-13: no portraits).
    sys.path.insert(0, str(Path(path).resolve().parent))
    try:
        runpy.run_path(path, run_name='__main__')
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        print(stop.code, file=sys.stderr)  # sys.exit('message'), as python prints it
        return 1
    except Exception:  # into the log: frozen, it was PyInstaller's popup and an empty log
        import traceback
        traceback.print_exc(file=sys.stderr)
        return 1
    return 0


def run_command():
    """The command that starts run.py: this executable when frozen, else Python."""
    return [sys.executable, '--run'] if FROZEN else [sys.executable, str(PORT_DIR / 'run.py')]


def stop_servers_command():
    """This launcher as the one that stops the co-op server once nothing uses it (bbport_coop.STOP_WHEN_UNUSED)."""
    return [sys.executable, *([] if FROZEN else [str(Path(__file__).resolve())]), bbport_coop.STOP_WHEN_UNUSED]


# ---------------------------------------------------------------------------------------------
# Languages: every text is written in English with the Russian next to it; the other
# languages are in bbport_lang.py, keyed by the English text.

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bbport_window  # noqa: E402
from bbport_window import (  # noqa: E402
    Banner, Bar, BooleanVar, Button, Combobox, DoubleVar, Entry, Frame, Gem, Label, Listbox, Log, PlayButton, Rule, Scroll,
    Side, Slider, Spinner, StatusIcon, StatusLine, StringVar, Switch, Tabs, TclError, Toplevel)
import bbport_lang  # noqa: E402
import bbport_controls  # noqa: E402
import bbport_steam  # noqa: E402
import bbport_coop  # noqa: E402
import bbport_auth  # noqa: E402
import bbport_upnp  # noqa: E402
import bbport_support  # noqa: E402

LANG = 'en'

# The seamless co-op release (BLauncher.exe with the co-op files beside it, or BB_COOP_INSTALL=1): the
# Play page sets co-op up and PLAY plays it, always at the game's fixed 60 FPS (bbport_coop; it took
# over the release's bat files, Kaniel 2026-10-13).
# Kaniel 2026-11-04 ("remove cheats in production mode"): a release (package.sh writes
# scripts/build_info.json {"production": true}) offers no cheats and no debug menu or camera; the
# game and patches.py leave them out too. A dev build (no such file) keeps them.
def production_build(port_dir=PORT_DIR):
    try:
        info = json.loads((Path(port_dir) / 'scripts' / 'build_info.json').read_text(encoding='utf-8'))
        return isinstance(info, dict) and info.get('production') is True
    except (OSError, ValueError):
        return False


PRODUCTION = production_build()
DEV_TOOL_EXTRAS = ('debug_camera', 'debug_menu')
COOP_INSTALL = os.environ.get('BB_COOP_INSTALL') == '1' or (PORT_DIR / 'event-reference.json').is_file()
# This fork's own name, not that of the project it comes from (credited in CREDITS.txt).
COOP_NAME = COOP_SHORT_NAME = "syan's Better Co-op"


def coop_release_version():
    """The co-op release's version from VERSION.txt (make-release.ps1 writes it), else ''."""
    try:
        first = (PORT_DIR / 'VERSION.txt').read_text(encoding='utf-8').splitlines()[0]
    except (OSError, IndexError):
        return ''
    match = re.search(r'v(\d+\.\d+\.\d+\S*)', first)
    return match.group(1) if match else ''


WARN = '  ⚠'  # marks a risky choice; the text before it is translated as usual


def _(en, ru=None):
    if en.endswith(WARN):
        return _(en[:-len(WARN)], ru and ru.removesuffix(WARN)) + WARN
    if LANG == 'ru':
        return ru or bbport_lang.table('ru').get(en) or en
    return bbport_lang.table(LANG).get(en) or en


def windows_language():
    try:
        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff
    except (AttributeError, OSError):
        return 'en'
    return bbport_lang.WINDOWS_LANGUAGES.get(primary, 'en')


# ---------------------------------------------------------------------------------------------
# Settings. bbport.ini keys (the game reads them, the in-game menu edits them) and the
# launcher's own settings.json (passed to run.py as environment variables).

EFFECTS = [
    ('effect_chromatic_aberration', ('Chromatic aberration', 'Хроматическая аберрация'), True),
    ('effect_dof', ('Depth of field', 'Глубина резкости (DoF)'), True),
    ('effect_motion_blur', ('Motion blur', 'Размытие в движении'), True),
    ('effect_ssao', ('Ambient occlusion (SSAO)', 'Затенение SSAO'), True),
    ('effect_game_aa', ("The game's own anti-aliasing", 'Собственное сглаживание игры'), True),
    ('effect_dynamic_shadows', ('Shadows of dynamic lights', 'Тени от динамических источников'), True),
    ('effect_ssr', ('Screen-space reflections (not in the original)', 'Отражения SSR (не было в игре)'), False),
]
EXTRAS = [
    ('skip_intro', ('Skip the intro logos and movie', 'Пропуск заставок при запуске'), False),
    ('debug_camera', ('Free camera (hold Cross + L3; keyboard E + C)', 'Свободная камера (Cross + L3 / E + C)'), False),
    ('debug_menu', ('Game debug menu (left touchpad / Tab; needs the debug fonts)',
                    'Debug menu (левый touchpad / Tab; нужны шрифты)'), False),
]
# Cheats and gameplay tweaks: game patches for 1.09 (patches.py EFFECTS), off by default.
CHEATS = [
    ('cheat_no_death', ('Never die (health stops at 1 HP)', 'Бессмертие (здоровье не ниже 1 HP)'), False),
    ('cheat_stealth', ('Enemies do not see you (unless attacked)', 'Враги не видят вас (пока не атакованы)'), False),
    ('cheat_silent', ('Enemies do not hear you', 'Враги не слышат вас'), False),
    ('cheat_rally_no_decay', ('Rally never fades', 'Rally не угасает'), False),
    ('cheat_enemy_control', ('Control the targeted enemy (R3; L3 to go back; not with the free camera)',
                             'Управление выбранным врагом (R3; L3 — назад; не вместе со свободной камерой)'), False),
]
TWEAKS = [
    ('tweak_no_rally', ('No Rally (hits do not give health back)', 'Без Rally (удары не возвращают здоровье)'), False),
    ('tweak_camera_distance', ('Camera further from the character', 'Камера дальше от персонажа'), False),
    ('tweak_no_camera_rotation', ('No camera auto-rotation while moving', 'Без автоповорота камеры при движении'), False),
    ('tweak_easy_run', ('Run with less stick tilt (about 70%)', 'Бег при меньшем наклоне стика (около 70%)'), False),
    ('tweak_ragdoll', ('Dark Souls-style ragdoll physics (corpses fly further)',
                       'Физика тел как в Dark Souls (тела отлетают дальше)'), False),
]
# Why an entry of the Mods folder is not a mod (scripts/mods.py PROBLEMS, a test keeps the two equal), as the
# Mods page shows it after "Not loaded".
MOD_PROBLEMS = [
    ('empty', ('empty', 'пусто')),
    ('still an archive: extract it here', ('still an archive: extract it here', 'ещё в архиве: распакуйте его здесь')),
    ('several folders: put each mod in its own folder in Mods (each with dvdroot_ps4, or folders like chr, parts, map)',
     ('several folders: put each mod in its own folder in Mods (each with dvdroot_ps4, or folders like chr, parts, map)',
      'несколько папок: положите каждый мод в свою папку в папке модов (в каждой dvdroot_ps4 или папки вроде chr, '
      'parts, map)')),
    ('no game files: expected dvdroot_ps4, or folders like chr, parts, map',
     ('no game files: expected dvdroot_ps4, or folders like chr, parts, map',
      'нет файлов игры: нужна папка dvdroot_ps4 или папки вроде chr, parts, map')),
    ('an archive: extract it into a folder of its own in Mods',
     ('an archive: extract it into a folder of its own in Mods', 'архив: распакуйте его в отдельную папку в папке модов')),
    ('a game file outside a mod folder: put it in a folder of its own, under the game folder it belongs in (chr, parts, map …)',
     ('a game file outside a mod folder: put it in a folder of its own, under the game folder it belongs in (chr, parts, map …)',
      'файл игры вне папки мода: положите его в отдельную папку, внутрь папки игры, к которой он относится '
      '(chr, parts, map …)')),
]
INI_FLAGS = {'sharpen', 'object_motion', 'frame_generation', 'frame_gen_fit_display', 'show_fps', 'hdr',
             'fast_shader_math',
             'mouse_camera', 'mouse_invert_y',
             'mouse_no_auto_rotation', *(k for k, _t, _o in EFFECTS + EXTRAS + CHEATS + TWEAKS)}
INI_FLOATS = {'sharpness', 'mouse_sensitivity'}  # written with two decimals
INI_DEFAULTS = {'upscaler': 'fsr4', 'preset': '1', 'sharpen': '1', 'sharpness': '0.50',
                'object_motion': '1', 'frame_generation': '0', 'show_fps': '1',
                'frame_gen_provider': 'fsr3', 'frame_gen_multiplier': '2', 'frame_gen_fit_display': '1',
                'output_res': '1920x1080', 'aspect_ratio': 'auto', 'model_lod': '0', 'map_3d': '0',
                'live_resolution': 'auto', 'window_mode': 'windowed', 'hdr': '0', 'fast_shader_math': '0',
                'button_icons': bbport_controls.ICON_DEFAULT, **bbport_controls.MOUSE_DEFAULTS,
                **{key: '1' if on else '0' for key, _t, on in EFFECTS + EXTRAS + CHEATS + TWEAKS}}
# Kaniel 2026-10-19: the map's 3D view (bbport.ini map_3d: BbSettings::Map3d).
MAP_3D = [('0', ('Off', 'Выкл.')), ('1', ('Prerendered', 'Заранее нарисованная')), ('2', ('Live', 'В реальном времени'))]


def map_areas(dvdroot):
    """The game's map areas (map/MapStudio/mAA_BB_00_00.msb.dcx), as the prepare step draws them."""
    studio = Path(dvdroot) / 'map' / 'MapStudio'
    try:
        return sorted(p.name[:6] for p in studio.glob('m??_??_00_00.msb.dcx'))
    except OSError:
        return []


def map_prepared(dvdroot, user):
    """(areas with their 3D view drawn, areas) in the saves folder's map/."""
    areas = map_areas(dvdroot)
    done = sum(1 for a in areas if (Path(user) / 'map' / f'{a}_00_00_v1.bbmap').is_file())
    return done, len(areas)


INI_FLOAT_RANGES = {'sharpness': (0.0, 2.0), 'mouse_sensitivity': bbport_controls.MOUSE_SENSITIVITY_RANGE}


def ini_float(key, value):
    """A saved float setting as a number: the default when it is not a finite number, else clamped to the range
    the runtime accepts (nan passes both comparisons of a clamp)."""
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        return float(INI_DEFAULTS[key])
    low, high = INI_FLOAT_RANGES[key]
    return min(max(number, low), high)


APP_DEFAULTS = {'ui_language': '', 'game_dir': str(PORT_DIR.parent / 'CUSA03173'), 'user_dir': '',
                'mods_dir': '', 'mods_enabled': True, 'patches_dir': '', 'language': '1',
                'player_name': '', 'fullscreen': False, 'hdr': False, 'present_mode': 'Mailbox',
                'fps_mode': '60' if COOP_INSTALL else 'uncap', 'frame_cap': '', 'draw_pipe': '', 'readbacks': '',
                'frames_ahead': '', 'frame_stats': False, 'gpu_profile': False,
                'vk_validation': False, 'extra_env': '', 'close_on_play': False,
                'check_updates': True, 'animations': True, 'auto_update': False,
                'addcont': '', 'pkg_dir': '', 'pkg_src': '', 'reshade': False, 'online': False, 'online_server': 'srv.shadps4.net:31313',
                'online_webapi': '', 'online_npid': '', 'online_password': '',
                'online_community': COMMUNITY_SERVER,
                'beta_versions': is_prerelease(VERSION),  # a beta user keeps getting betas unless they say no
                'experimental': False, 'object_motion_amd': False, 'monitor': '',  # monitor: a name from --displays; '' is the primary
                'gamepad': '', 'gamepad_name': ''}  # gamepad: a GUID from --gamepads (BB_GAMEPAD); '' takes the first one

SIDE_BUTTONS = {0x05: 'Mouse X1', 0x06: 'Mouse X2'}  # virtual keys of the mouse's side buttons
MOUSE_BUTTONS = {0x02: 3, 0x04: 2}  # and of the right and the middle one: their numbers as the click events have them

UPSCALERS = [('dlss', ('DLSS (NVIDIA GeForce RTX)',)),
             ('xess', ('XeSS (Intel, any recent GPU)', 'XeSS (Intel, любая современная видеокарта)')),
             ('fsr4', ('FSR 4 (best quality)', 'FSR 4 (лучшее качество)')),
             ('fsr411', ('FSR 4.1.1 (experimental)', 'FSR 4.1.1 (экспериментально)')),
             ('fsr3', ('FSR 3.1 (every GPU)', 'FSR 3.1 (любая видеокарта)')),
             ('taa', ('TAA (native resolution anti-aliasing)', 'TAA (нативное сглаживание)')),
             ('off', ('Off', 'Выключен'))]
PRESETS = [('0', ('Native AA (×1.0)',)), ('1', ('Quality (×1.5)',)), ('2', ('Balanced (×1.7)',)),
           ('3', ('Performance (×2)',)), ('4', ('Ultra Performance (×3)',))]
# Kaniel 2026-10-24: the output resolutions are the monitor's own (any shape: 21:9, 32:9, 16:10,
# 4:3), as the game's menus offer them (gpu/shim/bbport_output_sizes.h); output_choices below.
STANDARD_OUTPUTS = [(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)]
MIN_OUTPUT, MAX_OUTPUT = (1024, 576), (7680, 4320)
# bbport.ini aspect_ratio: auto follows the output (a wider screen sees more to the sides), 16:9 keeps
# the game's picture with bars.
ASPECTS = [('auto', ('Auto (the screen\'s shape)', 'Авто (по форме экрана)')),
           ('16:9', ('16:9 (black bars)', '16:9 (чёрные полосы)'))]


def aspect_name(width, height):
    """'21:9' for 2560x1080, 3440x1440 and 3840x1600 alike; '' for a shape far from all of these."""
    if width <= 0 or height <= 0:
        return ''
    names = [(4 / 3, '4:3'), (5 / 4, '5:4'), (16 / 10, '16:10'), (16 / 9, '16:9'), (64 / 27, '21:9'), (32 / 9, '32:9')]
    ratio = width / height
    best = min(names, key=lambda n: abs(math.log(ratio / n[0])))
    return best[1] if abs(math.log(ratio / best[0])) < 0.06 else ''


def default_output(desktop):
    """The output before one is chosen: the game's 1080 lines in the desktop's shape (2560x1080 on a
    21:9 monitor), as the game itself has it (BbOutputSizes::DefaultOutput)."""
    if not desktop or desktop[0] <= 0 or desktop[1] <= 0:
        return (1920, 1080)
    return (min(max(2, round(1080 * desktop[0] / desktop[1] / 2) * 2), MAX_OUTPUT[0]), 1080)


def output_choices(modes, desktop, current=''):
    """The Output resolution dropdown: (value, (label,)) for the monitor's modes (each size once, 1024x576
    to 7680x4320), its desktop size and the 16:9 sizes that fit it (windowed play; all four when the
    monitor is unknown), and the current bbport.ini value; fewest pixels first (BbOutputSizes::Choices)."""
    sizes = []

    def add(size):
        w, h = size
        if (MIN_OUTPUT[0] <= w <= MAX_OUTPUT[0] and MIN_OUTPUT[1] <= h <= MAX_OUTPUT[1]
                and (w, h) not in sizes):
            sizes.append((w, h))
    for mode in modes:
        add(mode)
    if desktop:
        add(desktop)
    for size in STANDARD_OUTPUTS:
        if not desktop or (size[0] <= desktop[0] and size[1] <= desktop[1]):
            add(size)
    try:
        w, h = (int(v) for v in str(current).lower().replace(' ', '').split('x'))
        if w > 0 and h > 0 and (w, h) not in sizes:
            sizes.append((w, h))
    except ValueError:
        pass
    sizes.sort(key=lambda s: (s[0] * s[1], s[0]))
    out = []
    for w, h in sizes:
        shape = aspect_name(w, h)
        out.append((f'{w}x{h}', (f'{w} × {h}' + (f' ({shape})' if shape else ''),)))
    return out


_display_modes = None


def display_modes():
    """(modes, desktop) of the primary monitor from Win32 (EnumDisplaySettingsW): every resolution it
    has and its current one; ([], None) when Windows cannot say. Read once per run."""
    global _display_modes
    if _display_modes is None:
        _display_modes = ([], None)
        try:
            from ctypes import wintypes

            class DEVMODEW(ctypes.Structure):
                _fields_ = [('dmDeviceName', wintypes.WCHAR * 32), ('dmSpecVersion', wintypes.WORD),
                            ('dmDriverVersion', wintypes.WORD), ('dmSize', wintypes.WORD),
                            ('dmDriverExtra', wintypes.WORD), ('dmFields', wintypes.DWORD),
                            ('dmPosition', ctypes.c_long * 2), ('dmDisplayOrientation', wintypes.DWORD),
                            ('dmDisplayFixedOutput', wintypes.DWORD), ('dmColor', ctypes.c_short),
                            ('dmDuplex', ctypes.c_short), ('dmYResolution', ctypes.c_short),
                            ('dmTTOption', ctypes.c_short), ('dmCollate', ctypes.c_short),
                            ('dmFormName', wintypes.WCHAR * 32), ('dmLogPixels', wintypes.WORD),
                            ('dmBitsPerPel', wintypes.DWORD), ('dmPelsWidth', wintypes.DWORD),
                            ('dmPelsHeight', wintypes.DWORD), ('dmDisplayFlags', wintypes.DWORD),
                            ('dmDisplayFrequency', wintypes.DWORD), ('dmICMMethod', wintypes.DWORD),
                            ('dmICMIntent', wintypes.DWORD), ('dmMediaType', wintypes.DWORD),
                            ('dmDitherType', wintypes.DWORD), ('dmReserved1', wintypes.DWORD),
                            ('dmReserved2', wintypes.DWORD), ('dmPanningWidth', wintypes.DWORD),
                            ('dmPanningHeight', wintypes.DWORD)]
            mode = DEVMODEW()
            mode.dmSize = ctypes.sizeof(DEVMODEW)
            modes = []
            index = 0
            while index < 2000 and ctypes.windll.user32.EnumDisplaySettingsW(None, index, ctypes.byref(mode)):
                size = (int(mode.dmPelsWidth), int(mode.dmPelsHeight))
                if size not in modes:
                    modes.append(size)
                index += 1
            desktop = None
            if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):  # ENUM_CURRENT_SETTINGS
                desktop = (int(mode.dmPelsWidth), int(mode.dmPelsHeight))
            _display_modes = (modes, desktop)
        except (AttributeError, OSError, ImportError):
            pass
    return _display_modes
LIVE = [('auto', ('Auto (by graphics card)', 'Авто (по видеокарте)')), ('0', ('Off (faster)', 'Выключена (быстрее)')),
        ('1', ('On (change without restarting)', 'Включена (без перезапуска)'))]
LODS = [('0', ('As in the game', 'Как в игре')), ('-2', ('Highest (−2)', 'Максимальная (−2)')),
        ('1', ('Lower (1)', 'Ниже (1)')), ('2', ('Lowest (2)', 'Минимальная (2)'))]
FPS_MODES = [('uncap', ('Unlocked (frame-time patch)', 'Без ограничения (патч)')), ('60', ('60 FPS',)),
             ('90', ('90 FPS',)), ('30', ('30 FPS (as on PS4)', '30 FPS (как на PS4)'))]
# bbport.ini window_mode; the game's System menu and the Insert menu change it too.
# Frame generation's provider and multiplier (bbport.ini frame_gen_provider, frame_gen_multiplier).
FRAME_GEN_PROVIDERS = [('fsr3', ('FSR 3.1 (any GPU, 2×)', 'FSR 3.1 (любая видеокарта, 2×)')),
                       ('dlss', ('DLSS (GeForce RTX 40: 2×, RTX 50: up to 4×)',
                                 'DLSS (GeForce RTX 40: 2×, RTX 50: до 4×)'))]
FRAME_GEN_MULTIPLIERS = [('2', ('2×',)), ('3', ('3× (DLSS, GeForce RTX 50)',)), ('4', ('4× (DLSS, GeForce RTX 50)',))]
WINDOW_MODES = [('windowed', ('Windowed', 'В окне')),
                ('borderless', ('Borderless window (full screen)', 'Окно без рамки (на весь экран)')),
                ('fullscreen', ('Exclusive fullscreen', 'Эксклюзивный полный экран'))]
PRESENT_MODES = [('Mailbox', ('Mailbox (low latency, no tearing)', 'Mailbox (без разрывов)')),
                 ('Fifo', ('FIFO (VSync)',)), ('FifoRelaxed', ('FIFO Relaxed',)),
                 ('Immediate', ('Immediate (tearing)', 'Immediate (с разрывами)'))]
# The game's language (BB_LANGUAGE, the PS4 system language id): every one the game has text in,
# in its own name. The port's menus follow it (scripts/menu_texts.py).
LANGUAGES = [('1', ('English',)), ('18', ('English (UK)',)), ('8', ('Русский',)), ('0', ('日本語',)),
             ('2', ('Français',)), ('3', ('Español',)), ('20', ('Español (Latinoamérica)',)),
             ('4', ('Deutsch',)), ('5', ('Italiano',)), ('6', ('Nederlands',)), ('7', ('Português',)),
             ('17', ('Português (Brasil)',)), ('9', ('한국어',)), ('10', ('繁體中文',)), ('11', ('简体中文',)),
             ('12', ('Suomi',)), ('13', ('Svenska',)), ('14', ('Dansk',)), ('15', ('Norsk',)),
             ('16', ('Polski',)), ('19', ('Türkçe',))]
DRAW_PIPE = [('', ('Auto (8+ threads)', 'Авто (8+ потоков)')), ('1', ('On', 'Включён')),
             ('0', ('Off (more stable)', 'Выключен (стабильнее)'))]
READBACKS = [('', ('Relaxed (default)', 'Relaxed (по умолчанию)')), ('0', ('Off', 'Выключены')),
             ('2', ('Precise',))]
# Frame cap of the unlocked mode (BB_FPS_LIMIT), Advanced only. '' is Auto: no cap while frame
# generation is off, half the display refresh (at most 120) while it is on (see game_environment).
# The caps above 120 carry the warning mark: the game's movement timing breaks above about 120 FPS.
FRAME_CAPS = [('', ('Auto', 'Авто')),
              ('60', ('60 FPS',)), ('90', ('90 FPS',)), ('120', ('120 FPS',)), ('144', ('144 FPS  ⚠',)),
              ('165', ('165 FPS  ⚠',)), ('240', ('240 FPS  ⚠',)), ('0', ('No limit  ⚠', 'Без ограничения  ⚠'))]


# The game's 1080 lines in the monitor's shape until an output is chosen (the game does the same).
INI_DEFAULTS['output_res'] = '%dx%d' % default_output(display_modes()[1])

_refresh_hz = None


def display_refresh():
    """Current refresh rate (Hz) of the primary display from Win32, 0 when unknown. Read once per run."""
    global _refresh_hz
    if _refresh_hz is None:
        _refresh_hz = 0
        try:
            from ctypes import wintypes

            class DEVMODEW(ctypes.Structure):
                _fields_ = [('dmDeviceName', wintypes.WCHAR * 32), ('dmSpecVersion', wintypes.WORD),
                            ('dmDriverVersion', wintypes.WORD), ('dmSize', wintypes.WORD),
                            ('dmDriverExtra', wintypes.WORD), ('dmFields', wintypes.DWORD),
                            ('dmPosition', ctypes.c_long * 2), ('dmDisplayOrientation', wintypes.DWORD),
                            ('dmDisplayFixedOutput', wintypes.DWORD), ('dmColor', ctypes.c_short),
                            ('dmDuplex', ctypes.c_short), ('dmYResolution', ctypes.c_short),
                            ('dmTTOption', ctypes.c_short), ('dmCollate', ctypes.c_short),
                            ('dmFormName', wintypes.WCHAR * 32), ('dmLogPixels', wintypes.WORD),
                            ('dmBitsPerPel', wintypes.DWORD), ('dmPelsWidth', wintypes.DWORD),
                            ('dmPelsHeight', wintypes.DWORD), ('dmDisplayFlags', wintypes.DWORD),
                            ('dmDisplayFrequency', wintypes.DWORD), ('dmICMMethod', wintypes.DWORD),
                            ('dmICMIntent', wintypes.DWORD), ('dmMediaType', wintypes.DWORD),
                            ('dmDitherType', wintypes.DWORD), ('dmReserved1', wintypes.DWORD),
                            ('dmReserved2', wintypes.DWORD), ('dmPanningWidth', wintypes.DWORD),
                            ('dmPanningHeight', wintypes.DWORD)]
            mode = DEVMODEW()
            mode.dmSize = ctypes.sizeof(DEVMODEW)
            if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):  # ENUM_CURRENT_SETTINGS
                hz = int(mode.dmDisplayFrequency)
                _refresh_hz = hz if hz > 1 else 0  # 0 and 1 mean "the hardware default"
        except (AttributeError, OSError, ImportError):
            pass
    return _refresh_hz


def work_area(screen=(1280, 720)):
    """(left, top, right, bottom) of the primary monitor's work area: the screen without the taskbar."""
    try:
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right, rect.bottom
    except (AttributeError, OSError, ImportError):
        pass
    return 0, 0, screen[0], screen[1]


def work_area_of(hwnd, screen=(1280, 720)):
    """(left, top, right, bottom) of the work area of the monitor a window is on (the primary one's when
    Windows cannot say)."""
    try:
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT), ('work', wintypes.RECT),
                        ('flags', wintypes.DWORD)]
        user32 = ctypes.windll.user32
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):  # MONITOR_DEFAULTTONEAREST
            return info.work.left, info.work.top, info.work.right, info.work.bottom
    except (AttributeError, OSError, ImportError):
        pass
    return work_area(screen)


def auto_cap(refresh):
    """The Auto frame cap while frame generation is on: half the refresh rate, 30 to 120 (60 when the
    rate is unknown). At or below half the refresh the game keeps generation on all the time."""
    return min(120, max(30, refresh // 2)) if refresh else 60


def cap_fits(cap, refresh):
    """True when twice the cap fits the display (a rate that is unknown is taken to fit)."""
    return not refresh or 2 * cap <= refresh + 2


def frame_cap_value(cap, frame_generation, refresh):
    """BB_FPS_LIMIT for a saved frame cap, '' for none. A saved 'half' (v1.6.13) is Auto."""
    cap = '' if cap == 'half' else str(cap or '')
    return cap or (str(auto_cap(refresh)) if frame_generation else '')


def simple_cap_line(cap, refresh):
    """The Simple page line under the frame generation switch (it is on): what the game and the screen show."""
    cap = '' if cap == 'half' else str(cap or '')
    if cap == '0':
        return _('With no frame cap, frame generation can pause: set Auto in Advanced.',
                 'Без ограничения FPS генерация кадров может приостанавливаться: выберите «Авто» в режиме «Дополнительно».')
    if cap and not cap_fits(int(cap), refresh):
        return _('Your frame cap of {} FPS is too high to double on this screen: set Auto in Advanced.',
                 'Ограничение в {} FPS слишком велико, чтобы удвоить кадры на этом экране: выберите «Авто» '
                 'в режиме «Дополнительно».').format(cap)
    if not cap and refresh and refresh < 100:
        return _('Your screen is {} Hz: frame generation helps little here, it is better left off.',
                 'Ваш экран работает на {} Гц: генерация кадров почти не поможет, лучше её выключить.').format(refresh)
    fps = int(cap) if cap else auto_cap(refresh)
    if refresh:
        return _('Up to {} game FPS, {} on your {} Hz screen.',
                 'До {} FPS в игре, {} на вашем экране в {} Гц.').format(fps, 2 * fps, refresh)
    return _('Up to {} game FPS, {} on screen.', 'До {} FPS в игре, {} на экране.').format(fps, 2 * fps)


def advanced_cap_hint(cap, frame_generation, refresh):
    """The line under the Advanced frame cap dropdown, in plain words for the current cap and switch."""
    cap = '' if cap == 'half' else str(cap or '')
    if not frame_generation:
        return (_('No cap.', 'Без ограничения.') if cap in ('', '0') else
                _('Caps the game at {} FPS.', 'Ограничивает игру до {} FPS.').format(cap))
    if cap == '0':
        return _("No frame limit: frame generation pauses whenever the game runs faster than half your "
                 "screen's rate. Choose Auto.",
                 'Без ограничения: генерация кадров приостанавливается, когда игра работает быстрее половины '
                 'частоты экрана. Выберите «Авто».')
    if cap and not cap_fits(int(cap), refresh):
        return _('Too high to double on your {} Hz screen, so frame generation pauses. Choose Auto.',
                 'Слишком много, чтобы удвоить на вашем экране в {} Гц, поэтому генерация кадров '
                 'приостанавливается. Выберите «Авто».').format(refresh)
    fps = int(cap) if cap else auto_cap(refresh)
    return _('With frame generation: {} game FPS, {} on screen.',
             'С генерацией кадров: {} FPS в игре, {} на экране.').format(fps, 2 * fps)


FRAMES_AHEAD = [('', ('1 (default)', '1 (по умолчанию)')), ('2', ('2',)), ('0', ('Unbounded', 'Без ограничения'))]
UI_LANGUAGES = bbport_lang.LANGUAGE_NAMES

FSR4_COMMIT = 'ae8d628fae208813172446d1e49ed94150b04658'
FSR4_BASE = f'https://raw.githubusercontent.com/FireBurn/Q2RTX/{FSR4_COMMIT}/baseq2/fsr4_shaders'


def fsr4_files():
    """The FSR 4 v07 asset set of tools/fetch_fsr4_assets.sh (1080 and 2160 tiers)."""
    files = ['LICENSE-FSR4-v07.txt', 'rcas.spv', 'spd_auto_exposure.spv']
    for model in ('native', 'quality', 'balanced', 'performance', 'ultraperf', 'drs'):
        files += [f'fsr4_model_v07_i8_{model}_initializers.bin', f'fsr4_model_v07_i8_{model}_pre_weights.bin',
                  f'fsr4_model_v07_i8_{model}_shader_manifest.json']
        for tier in ('1080', '2160'):
            files += [f'fsr4_model_v07_i8_{model}_{tier}_pre.spv', f'fsr4_model_v07_i8_{model}_{tier}_post.spv']
            files += [f'fsr4_model_v07_i8_{model}_{tier}_pass{n}.spv' for n in range(1, 13)]
    return files


def fsr4_missing():
    folder = PORT_DIR / 'fsr4_shaders'
    return [name for name in fsr4_files() if not (folder / name).is_file() or not (folder / name).stat().st_size]


# FSR 4.1.1 on Windows (experimental): the game loads fsr4vk's DLL at run time (tools/fetch_fsr4vk.py
# downloads it). It is not in the package; it lives in a folder of the install that updates keep.
FSR4VK_FILES_REASON = 'FSR 4.1.1 files are not downloaded'  # also what bb-gpu-capabilities --upscalers says
FSR4VK_OFF_REASON = 'switched off (BB_FSR4VK=0)'  # likewise: the tool obeys BB_FSR4VK, which says nothing of the PC
FSR4VK_EXPERIMENTAL_REASON = 'turn on Experimental features in Advanced'


def fsr4vk_dir():
    return PORT_DIR / 'fsr4vk'


def fsr4vk_shown(*more):
    """fsr4vk_dir() (and what is below it) as the FSR 4.1.1 card shows it: 'fsr4vk\\LICENSES', relative to
    the install; short_path() when the folder is elsewhere."""
    path = fsr4vk_dir().joinpath(*more)
    try:
        return str(path.relative_to(PORT_DIR))
    except ValueError:
        return short_path(path)


def fsr4vk_present():
    """True when the provider DLL is in fsr4vk_dir(); the game and bb-gpu-capabilities check no more
    than that (the download itself is verified by SHA-256)."""
    return (fsr4vk_dir() / 'amd_fidelityfx_upscaler_vk.dll').is_file()


FSR4VK_VERDICT = None  # (stamp of the pinned files, files_ok()): a 17.6 MB hash is not repeated for the same files


def fsr4vk_stamp():
    """Name, size and mtime of every pinned file; None when one is missing."""
    stamp = []
    for _member, name, _size, _sha in fetch_fsr4vk.FILES:
        try:
            info = (fsr4vk_dir() / name).stat()
        except OSError:
            return None
        stamp.append((str(fsr4vk_dir() / name), info.st_size, info.st_mtime_ns))
    return tuple(stamp)


def fsr4vk_outdated(wait=True):
    """True when the provider DLL is in fsr4vk_dir() but the folder is not the pinned build (the original
    upstream DLL, which fails on AMD's driver; the game keeps using it). Hashes the files once per change;
    with wait=False it returns None instead of hashing a stamp it has not seen. Hashing takes tens of ms."""
    global FSR4VK_VERDICT
    if fetch_fsr4vk is None or not fsr4vk_present():
        return False
    stamp = fsr4vk_stamp()
    if stamp is None:
        return True
    if not FSR4VK_VERDICT or FSR4VK_VERDICT[0] != stamp:
        if not wait:
            return None
        FSR4VK_VERDICT = (stamp, fetch_fsr4vk.files_ok(fsr4vk_dir()))
    return not FSR4VK_VERDICT[1]


def fsr4vk_download_problem():
    """Why the download cannot run in this build ('' when it can): tools/fetch_fsr4vk.py did not import."""
    return f'the download helper did not load ({FETCH_FSR4VK_ERROR})' if fetch_fsr4vk is None else ''


def download_fsr4vk(progress=None):
    """Downloads the pinned fsr4vk release into fsr4vk_dir(); progress(done, total) is optional. Returns
    '' or the reason it failed. Run it off the window's thread."""
    if fsr4vk_download_problem():
        return fsr4vk_download_problem()
    try:
        fetch_fsr4vk.fetch(fsr4vk_dir(), progress)
    except (fetch_fsr4vk.FetchError, OSError) as error:
        return str(error)
    return ''


UPSCALER_LINE = re.compile(r'^UPSCALER (\w+) (supported|unsupported)(?:: (.*))?$')


def parse_upscaler_support(output):
    """{name: (supported, note)} from the UPSCALER lines of `bb-gpu-capabilities --upscalers`; the note
    is the reason when unsupported, a warning (FSR 4 on an RDNA2 GPU) when supported."""
    support = {}
    for line in output.splitlines():
        found = UPSCALER_LINE.match(line.strip())
        if found:
            support[found[1]] = (found[2] == 'supported', found[3] or '')
    return support


def gpu_tool():
    """(bb-gpu-capabilities.exe, the environment to run it with): the packaged copy, else out/."""
    exe = PORT_DIR / 'bin' / f'bb-gpu-capabilities{EXE}'
    if not exe.is_file():
        exe = PORT_DIR / 'out' / f'bb-gpu-capabilities{EXE}'
    env = dict(os.environ)
    env['BB_FSR4VK_DIR'] = str(fsr4vk_dir())  # where the check looks for the experimental FSR 4.1.1 files
    env.pop('BB_FSR4VK', None)  # the check asks what the PC can run; the launcher's own switch decides the rest
    if sys.platform == 'win32' and not (exe.parent / 'SDL3.dll').is_file():
        clang64 = Path(os.environ.get('MSYS2_ROOT', r'C:\msys64')) / 'clang64' / 'bin'
        env['PATH'] = f'{clang64}{os.pathsep}{env.get("PATH", "")}'
    return exe, env


def parse_displays(output):
    """The monitors of `bb-gpu-capabilities --displays`: one tab-separated line each (number from 1,
    name, WxH, refresh Hz or 0, primary 1/0). Lines that do not fit are skipped."""
    monitors = []
    for line in output.splitlines():
        fields = line.rstrip('\r\n').split('\t')
        if len(fields) == 5 and fields[0].isdigit() and fields[3].isdigit() and fields[1].strip():
            monitors.append({'number': int(fields[0]), 'name': fields[1].strip(), 'size': fields[2],
                             'hz': int(fields[3]), 'primary': fields[4] == '1'})
    return monitors


def display_label(monitor):
    """'2: DELL U2417H, 1920x1080, 60 Hz' (no Hz part when the refresh rate is unknown)."""
    parts = [f"{monitor['number']}: {monitor['name']}", monitor['size']]
    if monitor['hz']:
        parts.append(f"{monitor['hz']} Hz")
    return ', '.join(parts)


_displays = None


def connected_displays():
    """The monitors the game would see, asked of bb-gpu-capabilities once per run ([] when it fails).
    Run it off the window's thread."""
    global _displays
    if _displays is None:
        _displays = []
        exe, env = gpu_tool()
        try:
            result = subprocess.run([str(exe), '--displays'], capture_output=True, text=True, encoding='utf-8',
                                    errors='replace', timeout=30, env=env, creationflags=NO_WINDOW)
            if result.returncode == 0:
                _displays = parse_displays(result.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return _displays


def parse_gamepads(output):
    """[(GUID, name)] from `bb-gpu-capabilities --gamepads`: one "GUID<TAB>name" line each; others are skipped."""
    pads = []
    for line in output.splitlines():
        guid, tab, name = line.rstrip('\r\n').partition('\t')
        if tab and guid.strip() and name.strip():
            pads.append((guid.strip(), name.strip()))
    return pads


def list_gamepads():
    """The gamepads the game would see (SDL asks, as the game does), or None when the tool cannot run.
    Run it off the window's thread."""
    exe, env = gpu_tool()
    if not exe.is_file():
        return None
    try:
        result = subprocess.run([str(exe), '--gamepads'], capture_output=True, text=True, encoding='utf-8',
                                errors='replace', timeout=30, env=env, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_gamepads(result.stdout) if result.returncode == 0 else None


def gamepad_options(pads, saved, saved_name):
    """[(value, text)] of the controller dropdown: Automatic first, the connected gamepads, and the saved
    choice while it is not connected (it is used as soon as it connects)."""
    options = [('', _('Automatic (first connected)', 'Авто (первый подключённый)'))] + list(pads)
    if saved and saved not in [value for value, _text in options]:
        options.append((saved, _('{} (not connected)', '{} (не подключён)').format(saved_name or saved)))
    return options


def fsr411_state(support, experimental, files_present):
    """('ok' | 'no', reason) of the experimental FSR 4.1.1: a GPU that cannot run it keeps its own reason,
    then it needs Experimental features, then the downloaded files (also when the check ran before them).
    A verdict that only says the files are missing, or that BB_FSR4VK=0 switched it off, describes the
    moment and environment of that check and not the GPU, so it is not held against it."""
    verdict = (support or {}).get('fsr411')
    if verdict and not verdict[0] and verdict[1] not in (FSR4VK_FILES_REASON, FSR4VK_OFF_REASON):
        return 'no', verdict[1]
    if not experimental:
        return 'no', FSR4VK_EXPERIMENTAL_REASON
    if not files_present:
        return 'no', FSR4VK_FILES_REASON
    return 'ok', ''


def upscaler_state(name, support, assets_missing, experimental=False, fsr4vk_files=False):
    """('ok' | 'slow' | 'no', reason) of one upscaler. support is None until the GPU check has run (and
    when it could not): then only the missing FSR 4 assets are known."""
    if name == 'fsr411':
        return fsr411_state(support, experimental, fsr4vk_files)
    verdict = (support or {}).get(name)
    if verdict and not verdict[0]:
        return 'no', verdict[1]
    if name == 'fsr4' and assets_missing:
        return 'no', 'download the FSR 4 assets in Graphics'
    if verdict and verdict[1]:
        return 'slow', verdict[1]
    return 'ok', ''


UPSCALER_REASONS_RU = {
    FSR4VK_FILES_REASON: 'файлы FSR 4.1.1 не скачаны',
    FSR4VK_EXPERIMENTAL_REASON: 'включите «Экспериментальные функции» в «Дополнительно»',
    'download the FSR 4 assets in Graphics': 'скачайте ассеты FSR 4 на вкладке «Графика»',
    'may be slow on this GPU': 'на этой видеокарте может быть медленно',
    'the GPU or driver lacks the INT8 features FSR 4 needs': 'видеокарте или драйверу не хватает INT8, нужного FSR 4',
    'needs a Vulkan extension that no Windows driver is known to support yet':
        'нужно расширение Vulkan, которое пока не поддерживает ни один известный драйвер Windows',
    'not an NVIDIA RTX GPU': 'не видеокарта NVIDIA RTX',
    'bbport_dlss.dll and nvngx_dlss.dll are not installed': 'bbport_dlss.dll и nvngx_dlss.dll не установлены',
    'libbbport_dlss.so and libnvidia-ngx-dlss.so are not installed':
        'libbbport_dlss.so и libnvidia-ngx-dlss.so не установлены',
    'this GPU or driver does not support DLSS (GeForce RTX needed)':
        'эта видеокарта или драйвер не поддерживает DLSS (нужна GeForce RTX)',
    'libxess.dll is not installed': 'libxess.dll не установлена',
    'this GPU or driver does not support XeSS (DP4a needed)':
        'эта видеокарта или драйвер не поддерживает XeSS (нужен DP4a)',
}


DLSS_FILES = ('bbport_dlss.dll', 'nvngx_dlss.dll', 'nvngx_dlssg.dll')  # bin\, next to bb-probe.exe
# Linux: the bridge and NVIDIA's libraries (versioned names) beside bb-probe, as build.sh copies them.
DLSS_FILES_LINUX = ('libbbport_dlss.so', 'libnvidia-ngx-dlss.so.*', 'libnvidia-ngx-dlssg.so.*')


def platform_text(text):
    """A text naming Windows, naming Linux off Windows ('native port · Windows'); every translation keeps
    the word, Arabic in its own script."""
    if sys.platform == 'win32':
        return text
    return text.replace('Windows', 'Linux').replace('ويندوز', 'لينكس')


def dlss_files_hint_linux(port_dir=None):
    """dlss_files_hint on Linux: the folder of bb-probe (bin/ packaged, else out/ as build.sh leaves it)."""
    root = Path(port_dir or PORT_DIR)
    folder = root / 'bin' if (root / 'bin' / 'bb-probe').is_file() else root / 'out'
    missing = [name for name in DLSS_FILES_LINUX if not any(folder.glob(name))]
    if not missing:
        return _('DLSS uses {} in {} (✓ found). On other GPUs FSR 3.1 is used.',
                 'DLSS использует {} в {} (✓ найдены). На других видеокартах используется FSR 3.1.').format(
            ', '.join(DLSS_FILES_LINUX), folder)
    return _('DLSS needs {} in {}: {} missing (build.sh copies them when DLSS_SDK_ROOT is set). Until then FSR 3.1 '
             'is used.',
             'Для DLSS нужны {} в {}: нет {} (build.sh копирует их, если задан DLSS_SDK_ROOT). Пока используется '
             'FSR 3.1.').format(', '.join(DLSS_FILES_LINUX), folder, ', '.join(missing))


def dlss_files_hint(port_dir=None):
    """The note under 'Frame generation provider': the exact folder the DLSS files belong in, and whether they
    are there. It used to say 'next to the game', and players looked in their Bloodborne game folder (v1.2.1)."""
    if sys.platform != 'win32':
        return dlss_files_hint_linux(port_dir)
    bin_dir = Path(port_dir or PORT_DIR) / 'bin'
    missing = [name for name in DLSS_FILES if not (bin_dir / name).is_file()]
    if not missing:
        return _('DLSS uses {} in {} (the setup installs them there; ✓ found). On other GPUs FSR 3.1 is used.',
                 'DLSS использует {} в {} (их ставит установщик; ✓ найдены). На других видеокартах используется '
                 'FSR 3.1.').format(', '.join(DLSS_FILES), bin_dir)
    return _('DLSS needs {} in {}: {} missing. Run the setup again; if they vanish again, your antivirus removed '
             'them. Until then FSR 3.1 is used.',
             'Для DLSS нужны {} в {}: нет {}. Запустите установщик ещё раз; если они снова пропадут, их удалил '
             'антивирус. Пока используется FSR 3.1.').format(', '.join(DLSS_FILES), bin_dir, ', '.join(missing))


def reason_text(reason):
    """A reason of the GPU check in the launcher's language (unknown ones stay in English)."""
    return _(reason, UPSCALER_REASONS_RU.get(reason))


def experimental_hint():
    """The note under the Experimental features switch: what it unlocks for now."""
    return _('Unlocks options that are still being tested and marked (experimental). For now: frame generation '
             '(it can crash the game), FSR 4.1.1, and object motion vectors on AMD graphics cards, which can '
             'lower the frame rate or draw some objects wrong.',
             'Открывает функции, которые ещё проверяются и помечены (экспериментально). Пока это генерация кадров '
             '(с ней игра может вылетать), FSR 4.1.1 и векторы движения объектов на видеокартах AMD: они могут '
             'снижать FPS или неправильно рисовать объекты.')


def object_motion_hint(experimental):
    """The note under 'Object motion vectors'. On AMD graphics cards the game keeps it off, unless
    Experimental features (Advanced) is on and the player turns on the AMD switch below it."""
    note = (_('(experimental) On AMD graphics cards it cost frame rate and drew some objects wrong with frame '
              'generation, so it stays off there unless you turn on the switch below.',
              '(экспериментально) На видеокартах AMD это снижало FPS и неправильно рисовало некоторые объекты с '
              'генерацией кадров, поэтому там оно выключено, пока вы не включите переключатель ниже.') if experimental else
            _('Off on AMD graphics cards: there it cost frame rate and drew some objects wrong with frame generation.',
              'На видеокартах AMD выключено: там снижало FPS и неправильно рисовало некоторые объекты с генерацией кадров.'))
    return _('Less ghosting on characters, cloth and weapons; costs about 10% FPS.',
             'Меньше гостинга на персонажах и одежде; стоит около 10% FPS.') + ' ' + note


def best_upscaler(support):
    """The upscaler a PC falls back to when the saved one cannot run: DLSS on an RTX GPU, else FSR 3.1."""
    return 'dlss' if (support or {}).get('dlss', (False, ''))[0] else 'fsr3'


def upscaler_fallback(current, support, experimental, fsr4vk_files):
    """(better, reason) when the saved upscaler cannot run on this PC, else None. Only what the GPU
    check or the FSR 4.1.1 rules rule out counts: a missing FSR 4 download is left to the game."""
    if current == 'fsr411':
        state, reason = fsr411_state(support, experimental, fsr4vk_files)
    else:
        verdict = (support or {}).get(current)
        state, reason = ('no', verdict[1]) if verdict and not verdict[0] else ('ok', '')
    return (best_upscaler(support), reason) if state == 'no' else None


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def load_app_settings():
    """settings.json over the defaults. A frame cap that is not one FRAME_CAPS offers is Auto: the Play page's Browse
    button wrote the chosen game folder into it (AdrianCsT c4bc36a), and every start then failed. That folder becomes
    the game folder again when it holds the game and the saved game folder does not."""
    settings = {**APP_DEFAULTS, **load_json(CONFIG_FILE, {})}
    cap = str(settings.get('frame_cap') or '')
    if cap not in {value for value, _label in FRAME_CAPS} | {'half'}:
        if (Path(cap) / 'eboot.bin').is_file() and not (Path(settings['game_dir'] or '.') / 'eboot.bin').is_file():
            settings['game_dir'] = cap
        settings['frame_cap'] = ''
    return settings


def ini_path():
    return Path(os.environ.get('BB_CONFIG', DATA_DIR / 'bbport.ini'))


def load_ini():
    values, lines = dict(INI_DEFAULTS), []
    try:
        lines = ini_path().read_text(encoding='utf-8').splitlines()
    except OSError:
        pass
    for line in lines:
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values, lines


def migrate_display_settings(ini, lines, app):
    """The launcher's old Fullscreen and Allow HDR switches (settings.json) become the bbport.ini
    keys the game's menus share, once, for a file that has neither yet."""
    present = {line.split('=', 1)[0].strip() for line in lines if '=' in line and not line.lstrip().startswith('#')}
    if 'window_mode' not in present:
        ini['window_mode'] = 'borderless' if app.get('fullscreen') else 'windowed'
    if 'hdr' not in present:
        ini['hdr'] = '1' if app.get('hdr') else '0'


def migrate_old_output(ini, lines, desktop):
    """Kaniel 2026-10-26: before every resolution of the monitor was offered (#387) the launcher wrote one
    of its four 16:9 sizes and no aspect_ratio, whatever the monitor; players on 21:9 kept 1920x1080 after
    updating. On a desktop of another shape that size is no choice: the desktop's shape at its height (at
    most the desktop's) and aspect_ratio=auto, written once (BbOutputSizes::OldLauncherRefit, patches.py)."""
    present = {line.split('=', 1)[0].strip() for line in lines if '=' in line and not line.lstrip().startswith('#')}
    if ('aspect_ratio' in present or 'output_res' not in present or not desktop or desktop[1] <= 0
            or abs(desktop[0] / desktop[1] - 16 / 9) < 0.02):  # 16:9 as patches.is_16x9 has it
        return
    try:
        w, h = (int(v) for v in ini.get('output_res', '').lower().replace(' ', '').split('x'))
    except ValueError:
        return
    if (w, h) not in STANDARD_OUTPUTS:
        return
    h = min(h, desktop[1])
    ini['output_res'] = '%dx%d' % (min(max(2, round(h * desktop[0] / desktop[1] / 2) * 2), MAX_OUTPUT[0]), h)
    ini['aspect_ratio'] = 'auto'


def launcher_ini(app):
    """(ini, saved) as the launcher opens: bbport.ini with the old display switches and the old launcher's
    16:9 output moved in, and what the file held for the keys the launcher writes (collect writes only what
    differs from it)."""
    ini, lines = load_ini()
    saved = ini_values(ini)
    migrate_display_settings(ini, lines, app)
    migrate_old_output(ini, lines, display_modes()[1])
    return ini, saved


def save_ini(values, lines):
    """Rewrites the edited keys in place, appends missing ones, keeps comments and other keys. A key
    whose value is None is removed (a control back to its default)."""
    written, out = set(), []
    for line in lines:
        if '=' in line and not line.lstrip().startswith('#'):
            key = line.split('=', 1)[0].strip()
            if key in values:
                if values[key] is not None:
                    out.append(f'{key}={values[key]}')
                written.add(key)
                continue
        out.append(line)
    if not lines:
        out.append('# bbport settings (in-game menu: Insert / L3+R3)')
    out += [f'{key}={value}' for key, value in values.items() if key not in written and value is not None]
    ini_path().write_text('\n'.join(out) + '\n', encoding='utf-8')


def save_ini_changes(saved, values):
    """Writes onto bbport.ini as it is now the keys whose value differs from `saved` (what the launcher
    read or last wrote) and the launcher's own keys the file has none of. A remap or setting changed
    since then in the game's menu, another launcher or by hand is kept (Kaniel 2026-10-18: remaps must
    never be overwritten)."""
    lines = load_ini()[1]
    present = {line.split('=', 1)[0].strip() for line in lines if '=' in line and not line.lstrip().startswith('#')}
    save_ini({key: value for key, value in values.items()
              if value != saved.get(key) or (key in INI_DEFAULTS and key not in present)}, lines)


def ini_values(ini):
    """What collect() saves: the launcher's own bbport.ini keys and the controls (key.* / pad.*)."""
    return {**{key: ini[key] for key in INI_DEFAULTS}, **bbport_controls.ini_updates(ini)}


def dlc_text(game, label):
    """(what the DLC row says, whether the game gets The Old Hunters) for the game folder and the label of
    the player's DLC package: an edition sold with the DLC has it without a package (Dinkles 2026-10-31: a
    Game of the Year edition said "Not installed")."""
    label = str(label).strip()
    if label:
        return label, True
    if bbport_coop.edition_addcont(game):
        return _('Included in this edition', 'Входит в это издание'), True
    return _('Not installed', 'Не установлено'), False


def game_info(folder):
    """(title, app version) of a game folder, or None without eboot.bin."""
    folder = Path(folder or '.')
    if not (folder / 'eboot.bin').is_file():
        return None
    try:
        from prepare import sfo
        values = sfo((folder / 'sce_sys/param.sfo').read_bytes())
        return values.get('TITLE', 'Bloodborne').replace('™', '').strip(), values.get('APP_VER', '?')
    except (OSError, ValueError, ImportError):
        return 'Bloodborne', '?'


def webapi_address(server):
    """The shadNet WebAPI of a server address host:port (the server's default port 31315)."""
    host = server.rsplit(':', 1)[0] if server.count(':') == 1 else server
    return f'http://{host}:31315'


def community_address(value):
    """The game server (messages, bloodstains, ghosts) as https://host, The Hunter's Dream by default."""
    value = str(value).strip() or COMMUNITY_SERVER
    scheme, _sep, rest = value.rpartition('://')
    host = rest.split('/')[0].split(':')[0]  # the game picks the ports (20443, 18671)
    return f'{scheme or "https"}://{host}'


def webapi_setting(s):
    """The WebAPI field, unless it holds the game server's address (a common mix-up): then the
    co-op server's own WebAPI is used."""
    webapi = str(s['online_webapi']).strip()
    community_host = community_address(s['online_community']).split('://', 1)[1].split(':')[0]
    if webapi and community_host in webapi:
        webapi = ''
    return webapi or webapi_address(str(s['online_server']).strip() or APP_DEFAULTS['online_server'])


def server_check(server, webapi, community):
    """A line about each online address: reachable, or why not (runs off the window's thread)."""
    import socket
    lines = []
    try:
        with urllib.request.urlopen(community + ':20443/bb-eu/ss.info', timeout=6) as reply:
            reply.read(64)
        lines.append(_('Game server {0}: reachable').format(community))
    except (OSError, ValueError) as error:
        lines.append(_('Game server {0}: not reachable ({1})').format(community, error))
    host, _sep, port = server.rpartition(':')
    try:
        socket.create_connection((host or server, int(port or 31313)), timeout=4).close()
        lines.append(_('Server {0}: reachable').format(server))
    except (OSError, ValueError) as error:
        lines.append(_('Server {0}: not reachable ({1})').format(server, error))
    try:
        with urllib.request.urlopen(webapi.rstrip('/') + '/status', timeout=4) as reply:
            ok = b'"ok":true' in reply.read(512).replace(b' ', b'')
        lines.append(_('WebAPI {0}: reachable').format(webapi) if ok else
                     _('WebAPI {0}: answered, but it is not a shadNet server').format(webapi))
    except (OSError, ValueError) as error:
        lines.append(_('WebAPI {0}: not reachable ({1})').format(webapi, error))
    return '\n'.join(lines)


def reshade_ready():
    """True when this build ships ReShade (a source tree has no bin/reshade)."""
    return all((RESHADE_DIR / name).is_file() for name in ('ReShade64.dll', RESHADE_LAYER + '.json', 'ReShade.ini'))


def reshade_presets():
    """Names (file stems) of the presets in bin/reshade/presets."""
    return sorted((path.stem for path in (RESHADE_DIR / 'presets').glob('*.ini')), key=str.casefold)


def reshade_preset_label(name):
    """The dropdown text of a preset: "Bloodborne - Natural" shows as Natural (translated)."""
    text = name.removeprefix(RESHADE_PRESET_PREFIX)
    return _(text, {'Natural': 'Естественный', 'Vivid': 'Яркий'}.get(text))


def get_reshade_preset():
    """The preset ReShade starts with: PresetPath of bin/reshade/ReShade.ini, without folder and extension."""
    try:
        lines = (RESHADE_DIR / 'ReShade.ini').read_text(encoding='utf-8').splitlines()
    except OSError:
        return ''
    for line in lines:
        key, _sep, value = line.partition('=')
        if key.strip() == 'PresetPath':
            return Path(value.strip().replace('\\', '/')).stem
    return ''


def set_reshade_preset(name):
    """Writes PresetPath in the [GENERAL] section of bin/reshade/ReShade.ini, keeping the rest of the file."""
    path = RESHADE_DIR / 'ReShade.ini'
    line = f'PresetPath=.\\presets\\{name}.ini'
    lines, section, done = path.read_text(encoding='utf-8').splitlines(), None, False
    for i, text in enumerate(lines):
        if text.strip().startswith('['):
            section = text.strip().lower()
        elif section == '[general]' and text.partition('=')[0].strip() == 'PresetPath':
            lines[i], done = line, True
    if not done:
        general = next((i for i, text in enumerate(lines) if text.strip().lower() == '[general]'), None)
        if general is None:
            lines[:0] = ['[GENERAL]', line, '']
        else:
            lines.insert(general + 1, line)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def icons_environment(s, ini):
    """The environment entries of the button icons for one Play: BB_ICONS_DIR (a folder run.py puts under the mods,
    holding a common.tpf.dcx generated from the player's own copy, see bbport_icons.py) and BB_ICONS_NOTE (a line for
    the log). The icon set is resolved now, from the controller connected: it stays until the next start. {} when the
    game keeps its own icons (PlayStation, or no game file to redraw)."""
    import button_icons  # scripts/: run.py decides with it too, on a start without the launcher
    return button_icons.environment(s['game_dir'], DATA_DIR / 'out', ini, s['mods_dir'] or DATA_DIR / 'mods',
                                    DATA_DIR / 'mods.json', '1' if s['mods_enabled'] else '0',
                                    str(s.get('gamepad', '')), lambda: list_gamepads())


def game_environment(s, frame_generation=None):
    """The environment of the game. Frame generation is read from bbport.ini unless the caller knows it."""
    ini = load_ini()[0]
    if frame_generation is None:
        frame_generation = ini.get('frame_generation') == '1'
    # Auto caps the game only while frame generation can run: the game turns it off with the
    # upscaler off or with HDR output, and the cap would then only cost frames.
    # Frame generation is hidden until it works (Discord 2026-10-21..11-01: toggling it crashed the
    # game, and it did nothing at co-op's 60 FPS): only Experimental features offer it.
    frame_generation = (frame_generation and bool(s.get('experimental'))
                        and ini.get('upscaler', INI_DEFAULTS['upscaler']) != 'off')
    env = dict(os.environ)
    env['BB_GAME_DIR'] = s['game_dir']
    if s['user_dir']:
        env['BB_USER_DIR'] = s['user_dir']
    env['BB_MODS_DIR'] = s['mods_dir'] or str(DATA_DIR / 'mods')
    env['BB_MODS_CONFIG'] = str(DATA_DIR / 'mods.json')
    env['BB_MODS_ENABLED'] = '1' if s['mods_enabled'] else '0'
    env.pop('BB_ICONS_DIR', None)  # only this launch's choice counts, not one inherited from an earlier run
    env.pop('BB_ICONS_NOTE', None)
    env.pop('BB_PROMPT_SETS', None)
    env.update(icons_environment(s, ini))
    env['BB_PATCHES_DIR'] = s['patches_dir'] or str(DATA_DIR / 'patches')
    env['BB_PATCHES_CONFIG'] = str(DATA_DIR / 'patches.json')
    env['BB_LANGUAGE'] = s['language']
    # Build check on join: the co-op server refuses a game of another release and says both versions.
    env['BB_RELEASE_VERSION'] = coop_release_version() or 'dev'
    if str(s['player_name']).strip():
        env['BB_USER_NAME'] = str(s['player_name']).strip()
    # The player's DLC package, else the edition's own (bbport_coop.DLC_EDITIONS).
    addcont = str(s.get('addcont', '')).strip() or bbport_coop.edition_addcont(s.get('game_dir'))
    if addcont:
        env['BB_ADDCONT'] = addcont
    # Window mode and HDR are bbport.ini keys (window_mode, hdr) the game reads itself.
    if str(s.get('monitor', '')).strip():  # the game opens on the primary monitor when this one is gone
        env['BB_DISPLAY'] = str(s['monitor']).strip()
    env['BB_PRESENT_MODE'] = s['present_mode']
    if str(s.get('gamepad', '')).strip():  # runtime_pad.c takes this one of the connected gamepads (GUID or part of the name)
        env['BB_GAMEPAD'] = str(s['gamepad']).strip()
    env['BB_FPS'] = s['fps_mode']
    cap = frame_cap_value(s.get('frame_cap', ''), frame_generation, display_refresh())
    if cap:
        env['BB_FPS_LIMIT'] = cap
    for key, name in (('draw_pipe', 'BB_DRAW_PIPE'), ('readbacks', 'BB_READBACKS'), ('frames_ahead', 'BB_FRAMES_AHEAD')):
        if s[key]:
            env[name] = s[key]
    for key, name in (('frame_stats', 'BB_FRAME_STATS'), ('gpu_profile', 'BB_GPU_PROFILE'),
                      ('vk_validation', 'BB_VK_VALIDATION')):
        if s[key]:
            env[name] = '1'
    # The game forces object motion vectors off on AMD under Windows (they cost FPS and broke objects with
    # frame generation) unless it is told otherwise; it reads this only on AMD, so the variable does nothing
    # on other GPUs. The player asks for it with its own switch, which needs Experimental features: the
    # Experimental switch alone, or a saved object_motion=1, never turns it on.
    if s.get('experimental') and s.get('object_motion_amd') \
            and ini.get('object_motion', INI_DEFAULTS['object_motion']) == '1':
        env['BB_OBJECT_MOTION_AMD'] = '1'
    # The game keeps frame generation off and shows no rows for it (BbSettings::FrameGenHidden).
    if s.get('experimental'):
        env.pop('BB_FRAME_GEN_HIDDEN', None)
    else:
        env['BB_FRAME_GEN_HIDDEN'] = '1'
    # FSR 4.1.1 (fsr4vk) is experimental: its DLL sits in the install's fsr4vk folder and is loaded only
    # while the switch is on.
    env['BB_FSR4VK_DIR'] = str(fsr4vk_dir())
    if not s.get('experimental'):
        env['BB_FSR4VK'] = '0'
    else:
        env.pop('BB_FSR4VK', None)  # the switch decides: an inherited 0 would leave the dropdown on and the game off
    # Overlay layers that crash the game while it makes its Vulkan device, before the first frame: the
    # loader skips them for this run only (extra_env can set VK_LOADER_LAYERS_DISABLE back).
    # The list is bbport_support.CRASHING_OVERLAYS.
    reshade_on = bool(s.get('reshade') and reshade_ready())
    env['VK_LOADER_LAYERS_DISABLE'] = bbport_support.layers_to_skip(env.get('VK_LOADER_LAYERS_DISABLE', ''),
                                                                    bbport_support.vulkan_layers(), reshade=reshade_on)
    for item in str(s['extra_env']).split():
        if '=' in item:
            key, value = item.split('=', 1)
            env[key] = value
    if s.get('online'):
        server = str(s['online_server']).strip() or APP_DEFAULTS['online_server']
        env['BB_ONLINE'] = '1'
        env['BB_SHADNET_SERVER'] = server
        env['BB_SHADNET_WEBAPI'] = webapi_setting(s)
        env['BB_SHADNET_NPID'] = str(s['online_npid']).strip()
        env['BB_SHADNET_PASSWORD'] = str(s['online_password'])
        env['BB_COMMUNITY_SERVER'] = community_address(s['online_community'])
    if reshade_on:
        # An explicit layer for this run only; its files, settings and log stay in bin/reshade.
        for name, value in (('VK_ADD_LAYER_PATH', str(RESHADE_DIR)), ('VK_INSTANCE_LAYERS', RESHADE_LAYER)):
            env[name] = os.pathsep.join(filter(None, (env.get(name), value)))
        env['RESHADE_BASE_PATH_OVERRIDE'] = str(RESHADE_DIR)
    env['PYTHONUNBUFFERED'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


# ---------------------------------------------------------------------------------------------
# PlayStation 4 .pkg files. A package is classified from its header and its param.sfo (the way
# the bloodborne-kit's prepare.ps1 does) and extracted with PkgTool (maxton/LibOrbisPkg, LGPL-3.0).

BB_TITLE_IDS = bbport_coop.TITLE_IDS  # every Bloodborne release
PKG_MAGIC = b'\x7fCNT'
PKG_ENTRY_PARAM_SFO = 0x1000  # a plain entry of the package, outside the extracted files
PKG_SPACE_FACTOR = 1.1


class PkgError(Exception):
    """A problem with the chosen packages or with PkgTool; the message is meant for the player."""


def kind_name(category):
    return {'gd': _('Game package', 'Пакет игры'), 'gp': _('Update package', 'Пакет обновления'),
            'ac': _('DLC package', 'Пакет DLC')}[category]


def size_text(size):
    return f'{size / 2 ** 30:.1f} GB' if size >= 2 ** 30 else f'{size / 2 ** 20:.0f} MB'


def pkg_param_sfo(stream, head):
    """The bytes of the package's param.sfo, or None."""
    count, table = struct.unpack('>I', head[0x10:0x14])[0], struct.unpack('>I', head[0x18:0x1c])[0]
    for index in range(min(count, 1024)):
        stream.seek(table + 32 * index)
        entry_id, _name, _flags1, _flags2, offset, size = struct.unpack('>6I', stream.read(24))
        if entry_id == PKG_ENTRY_PARAM_SFO and 0 < size <= 1 << 20:
            stream.seek(offset)
            return stream.read(size)
    return None


def read_pkg(path):
    """Header and param.sfo of one .pkg as a dict: category 'gd' (game), 'gp' (update) or 'ac' (add-on),
    title_id, app_ver, content_id, label (the add-on's entitlement label), has_data (a file system
    image to extract). Raises PkgError."""
    path = Path(path)
    try:
        with open(path, 'rb') as stream:
            head = stream.read(0x420)
            if len(head) < 0x420 or head[:4] != PKG_MAGIC:
                raise PkgError(_('{} is not a PlayStation 4 .pkg file.', '{} не является .pkg файлом PlayStation 4.')
                               .format(path.name))
            raw = pkg_param_sfo(stream, head)
        size = path.stat().st_size
    except (OSError, struct.error) as failure:
        raise PkgError(_('Could not read {}: {}', 'Не удалось прочитать {}: {}').format(path.name, failure))
    content_id = head[0x40:0x64].split(b'\0')[0].decode('ascii', 'replace')
    drm, content_type, flags = struct.unpack('>3I', head[0x70:0x7c])
    try:
        from prepare import sfo
        values = sfo(raw) if raw else {}
    except (ValueError, IndexError, struct.error, ImportError):
        values = {}
    category = values.get('CATEGORY')
    if category not in ('gd', 'gp', 'ac') and content_type in (0x1b, 0x1c):  # add-on types
        category = 'ac'
    if category not in ('gd', 'gp', 'ac'):
        raise PkgError(_('{} is not a game, update or DLC package.', '{} не является пакетом игры, обновления или DLC.')
                       .format(path.name))
    return {'path': path, 'size': size, 'content_id': content_id, 'category': category,
            'title_id': values.get('TITLE_ID') or content_id[7:16], 'title': values.get('TITLE', '').replace('™', '').strip(),
            'app_ver': values.get('APP_VER') or values.get('VERSION', ''), 'sfo': raw, 'drm': drm,
            'content_type': content_type, 'flags': flags, 'label': content_id.split('-')[-1],
            'has_data': struct.unpack('>I', head[0x404:0x408])[0] > 0 and struct.unpack('>Q', head[0x418:0x420])[0] > 0}


def check_bloodborne(info):
    if info['title_id'] not in BB_TITLE_IDS:
        raise PkgError(_('{} is not Bloodborne (it is {}). Only Bloodborne packages can be installed.',
                         '{} — не Bloodborne (это {}). Можно установить только пакеты Bloodborne.').format(
            info['path'].name, f"{info['title']} ({info['title_id']})" if info['title'] else info['title_id']))


def classify_pkgs(paths):
    """check_pkgs of the Bloodborne packages in these files; raises PkgError for any file that is not one."""
    infos = [read_pkg(path) for path in paths]
    for info in infos:
        check_bloodborne(info)
    return check_pkgs(infos)


def pkg_description(info):
    return {'gd': _('Game v{}', 'Игра v{}'), 'gp': _('Update v{}', 'Обновление v{}'),
            'ac': _('DLC {}', 'DLC {}')}[info['category']].format(info['label'] if info['category'] == 'ac' else info['app_ver'])


def scan_pkg_files(folder, depth=3, limit=200):
    """The .pkg files in a folder and its subfolders down to this depth."""
    folder, found = Path(folder), []
    for here, dirs, files in os.walk(folder):
        dirs.sort()
        found += [Path(here) / name for name in sorted(files) if name.lower().endswith('.pkg')]
        if len(Path(here).relative_to(folder).parts) >= depth or len(found) >= limit:
            dirs.clear()
    return found[:limit]


def read_candidates(paths):
    """One row per file for the install window: {'path', 'info' (a package dict) or None, 'error'}, usable
    Bloodborne packages first (game, update, DLC)."""
    rows = []
    for path in paths:
        try:
            info = read_pkg(path)
            check_bloodborne(info)
            rows.append({'path': Path(path), 'info': info, 'error': None})
        except PkgError as problem:
            rows.append({'path': Path(path), 'info': None, 'error': str(problem)})
    order = {'gd': 0, 'gp': 1, 'ac': 2}
    return sorted(rows, key=lambda row: order[row['info']['category']] if row['info'] else 3)


def preselect(rows):
    """The paths ticked at first: the biggest game package, the highest update of its region, each DLC once."""
    infos = [row['info'] for row in rows if row['info']]
    base = max((i for i in infos if i['category'] == 'gd'), key=lambda i: i['size'], default=None)
    update = max((i for i in infos if i['category'] == 'gp' and (not base or i['title_id'] == base['title_id'])),
                 key=lambda i: version_tuple(i['app_ver']), default=None)
    chosen, labels = [info for info in (base, update) if info], set()
    for info in infos:
        if info['category'] == 'ac' and info['label'] not in labels:
            labels.add(info['label'])
            chosen.append(info)
    return {info['path'] for info in chosen}


def free_space(path):
    """Free bytes on the drive of a folder that may not exist yet, or None."""
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def check_pkgs(infos):
    """([package dicts: game, update, DLCs], [warnings]). Raises PkgError for a set that does not belong
    together (two games, two updates, different regions)."""
    chosen = {}
    for info in infos:
        if info['category'] == 'ac':
            continue
        if info['category'] in chosen:
            raise PkgError(_('Choose only one {}: {} and {} are the same kind.', 'Выберите только один пакет ({}): {} и {} '
                             'одного вида.').format(kind_name(info['category']), chosen[info['category']]['path'].name,
                                                   info['path'].name))
        chosen[info['category']] = info
    base, update = chosen.get('gd'), chosen.get('gp')
    if base and update and base['title_id'] != update['title_id']:
        raise PkgError(_('The game and the update are from different regions ({} and {}).',
                         'Игра и обновление из разных регионов ({} и {}).').format(base['title_id'], update['title_id']))
    warnings = []
    if update and update['app_ver'] != PATCH_VERSION:
        warnings.append(_('Update version {}: the community patches (60+ FPS, effects) need 01.09, so the game would '
                          'run at 30 FPS.', 'Версия обновления {}: патчам сообщества (60+ FPS, эффекты) нужна 01.09, '
                          'поэтому игра будет работать в 30 FPS.').format(update['app_ver'] or '?'))
    if update and not base:
        warnings.append(_('Without the game package, the update alone is not playable.',
                          'Без пакета игры одно обновление играть не позволяет.'))
    order = {'gd': 0, 'gp': 1, 'ac': 2}
    return sorted(infos, key=lambda info: order[info['category']]), warnings


def pkgtool_path():
    """PkgTool.exe: BB_PKGTOOL, the package's bin/pkgtool, or out/pkgtool of a source tree."""
    candidates = [PORT_DIR / 'bin' / 'pkgtool' / 'PkgTool.exe', PORT_DIR / 'out' / 'pkgtool' / 'PkgTool.exe']
    if os.environ.get('BB_PKGTOOL'):
        candidates.insert(0, Path(os.environ['BB_PKGTOOL']))
    return next((path for path in candidates if path.is_file()), None)


def find_game_folder(dest):
    """The folder with eboot.bin inside an extraction target (uroot for the game, Image0 for some dumps)."""
    dest = Path(dest)
    for guess in (dest / 'uroot', dest / 'Image0', dest):
        if (guess / 'eboot.bin').is_file():
            return guess
    for folder, dirs, files in os.walk(dest):
        if 'eboot.bin' in files:
            return Path(folder)
        if len(Path(folder).relative_to(dest).parts) >= 3:
            dirs.clear()
        dirs.sort()
    return None


def write_param_sfo(game, info):
    """The package's param.sfo into <game>/sce_sys when that file is missing or older (PkgTool does not extract
    it); returns True when written."""
    target = Path(game) / 'sce_sys' / 'param.sfo'
    try:
        from prepare import sfo
        current = sfo(target.read_bytes()).get('APP_VER')
    except (OSError, ValueError, IndexError, struct.error, ImportError):
        current = None
    if not info['sfo'] or (current and version_tuple(current) >= version_tuple(info['app_ver'])):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(info['sfo'])
    return True


def error_lines(lines):
    """The line that names the exception or error and the last lines PkgTool printed, each cut at 160 characters."""
    lead = next((line for line in lines if re.search(r'exce|error', line, re.I)), None)
    keep = lines[-3:]
    return '\n'.join(line.strip()[:160] for line in ([lead] if lead and lead not in keep else []) + keep)


def console_encoding():
    try:
        return f'cp{ctypes.windll.kernel32.GetOEMCP()}'
    except (AttributeError, OSError):
        return 'utf-8'


# The home page's banner. Its news are this fork's own releases (fetch_patch_notes), never those of the
# project it comes from.
RELEASES_WEB = 'https://github.com/erik-bobinski/syans-Better-Co-op/releases'
# The co-op connection help's links: the website's Radmin VPN guide and Radmin's own download page.
RADMIN_GUIDE = 'https://bloodborne.seamlesscoop.dev/docs/radmin'
RADMIN_DOWNLOAD = 'https://www.radmin-vpn.com'
NEWS = {
    'kicker': 'Seamless Co-op',
    'title': 'Hunt together',
    'version': '',
    'date': '',
    'intro': 'Up to five hunters share one world: no bells, no signs, no peer-to-peer. Set the co-op up once, '
             'press PLAY, then make or join a team on the screen after Continue.',
    'notes': [],
    'link': {'text': 'All releases', 'url': RELEASES_WEB},
}


# Under the banner, every release's patch notes from the latest back to the first (Kaniel 2026-10-20,
# in place of the website's info cards): the releases' own (bbport_coop.release_notes), the last list
# read kept for a start offline.
PATCH_NOTES_FILE = 'patch-notes.json'
OWN_SINCE = (1, 6, 0)  # the fork's first release; a kept list may still hold the project's older ones


def valid_patch_notes(data):
    """The release_notes() entries of a list read back from the cache; anything else is dropped."""
    def texts(value):
        return [t for t in value if isinstance(t, str) and t.strip()] if isinstance(value, list) else []
    return [{'version': r['version'], 'date': r.get('date') if isinstance(r.get('date'), str) else '',
             'notes': texts(r.get('notes')), 'known': texts(r.get('known')),
             'leads': [n if isinstance(n, int) else 0 for n in r['leads']] if isinstance(r.get('leads'), list) else []}
            for r in data if isinstance(r, dict) and isinstance(r.get('version'), str) and
            (bbport_coop.version_key(r['version'])[0] or (0,)) >= OWN_SINCE] if isinstance(data, list) else []


def cached_patch_notes():
    return valid_patch_notes(load_json(CONFIG_DIR / PATCH_NOTES_FILE, None))


def fetch_patch_notes():
    """Every release's notes as GitHub lists them now; None when they cannot be read."""
    try:
        return valid_patch_notes(bbport_coop.release_notes(bbport_coop.fetch_releases(timeout=10))) or None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------
# What is in the window. BB_LAUNCHER_ANIMATIONS=0 (or the Animations switch) turns off all that moves there.

# Names of its colours (launcher-ui/src/theme.rs has them).
TEXT, MUTED, DIM, GOLD = 'text', 'muted', 'dim', 'gold'
OK, BAD, CAUTION = 'ok', 'bad', 'caution'




def short_path(path, limit=44):
    """A path for display: %LOCALAPPDATA% & co. for the usual roots, the middle cut out when still long."""
    text = str(path)
    for name in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE'):
        base = os.environ.get(name)
        if base and text.lower().startswith(base.lower()):
            text = f'%{name}%' + text[len(base):]
            break
    parts = text.split('\\')
    if len(text) > limit and len(parts) > 3:
        text = '\\'.join([parts[0], '…', *parts[-2:]])
    return text


class Launcher:
    def __init__(self, root, messagebox, filedialog):
        self.messagebox, self.filedialog = messagebox, filedialog
        self.root = root
        self.app = load_app_settings()
        self.ini, self.ini_saved = launcher_ini(self.app)
        self.vars = {}
        # The ReShade preset lives in bin/reshade/ReShade.ini (the game's menu changes it too), not in settings.json.
        self.reshade_preset = StringVar(value=get_reshade_preset() if reshade_ready() else '')
        self.reshade_started, self.reshade_refreshers = self.reshade_preset.get(), []
        self.process = self.job = None
        self.downloading = self.downloading_fsr4vk = self.fsr4vk_hashing = self.rechecking = False
        self.updating, self.update_release = False, None  # the co-op release's update (coop_check_update)
        self.close_scheduled = False  # "Close the launcher when the game starts" is armed once per run
        self.server_checking = self.server_starting = False  # the server line: a check, a Start server under way
        self.installing, self.install_proc, self.install_cancel = False, None, threading.Event()
        self.install_card = self.install_hide = self.pkg_dialog = None
        self.output = queue.Queue()
        self.gpu_text = _('• Checking the graphics card…', '• Проверка видеокарты…')
        self.gpu_checking = True
        # bb-gpu-capabilities --upscalers: None until it has run; the dropdowns of the Simple and
        # Advanced views; the one-time line that says the saved upscaler was changed.
        self.upscaler_support, self.upscaler_boxes, self.upscaler_notice = None, [], ''
        self.ui_calls = queue.Queue()  # work for the window's thread from helper threads
        self.mod_order, self.mod_vars, self.patch_vars = [], {}, {}
        # Controls page: the row waiting for a key, the rows' widgets, the gamepads SDL listed (None: not asked; False:
        # the list could not be read), and the message under the card.
        self.capturing, self.control_rows, self.gamepads, self.listing_gamepads = None, {}, None, False
        # A Shift, Ctrl or Alt pressed while an input waits: bound when it is let go, unless a mouse input comes
        # first (then it is the combination's modifier); the side buttons held when the wait began.
        self.pending_modifier, self.keys_down, self.key_watch = None, set(), None
        self.controls_message = None
        root.title(COOP_NAME if COOP_INSTALL else 'Bloodborne — bbport')
        self.animations = os.environ.get('BB_LAUNCHER_ANIMATIONS', '1') != '0'
        root.order('animate', on=self.animations and bool(self.app.get('animations', True)))
        self.build()
        self.show('home')
        if COOP_INSTALL and self.coop_needs_setup():
            self.open_coop(required=True)
        if COOP_INSTALL:
            self.coop_offer_public()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.drain_output)
        if COOP_INSTALL:
            root.after(500, self.coop_watch_server)
        threading.Thread(target=self.detect_gpu, daemon=True).start()
        if self.app.get('check_updates', True) and not COOP_TEST:
            threading.Thread(target=self.check_update, daemon=True).start()
        if COOP_INSTALL:
            threading.Thread(target=self.coop_check_update, kwargs={'auto': True}, daemon=True).start()



    # ---- widget helpers ----------------------------------------------------------------------
    def var(self, key, store):
        """The variable of a setting (one per setting, shared by every widget that shows it)."""
        if key not in self.vars:
            if store == 'ini':
                value = self.ini.get(key, INI_DEFAULTS[key])
                if key in INI_FLAGS:
                    v = BooleanVar(value=value == '1')
                elif key in INI_FLOATS:
                    v = DoubleVar(value=ini_float(key, value))
                else:
                    v = StringVar(value=value)
            else:
                value = self.app.get(key, APP_DEFAULTS[key])
                if isinstance(APP_DEFAULTS[key], bool):
                    v = BooleanVar(value=bool(value))
                else:
                    v = StringVar(value=str(value))
            v.store = store
            self.vars[key] = v
        return self.vars[key]

    def output_options(self):
        """The Output resolution dropdown's choices: the monitor's resolutions and the one in bbport.ini."""
        modes, desktop = display_modes()
        return output_choices(modes, desktop, self.var('output_res', 'ini').get())

    def choice(self, parent, key, store, options, width=None):
        """A combobox over (value, (english, russian)) pairs, kept in sync with its variable."""
        var = self.var(key, store)
        values = [v for v, _t in options]
        texts = [_(*text) for _v, text in options]
        box = Combobox(parent, values=texts, state='readonly',
                                width=width or min(62, max(30, max(map(len, texts)) + 3)))
        if var.get() not in values:
            var.set(values[0])

        def show(*_args):
            current = var.get()
            box.current(values.index(current) if current in values else 0)
        show()
        box.bind('<<ComboboxSelected>>', lambda _e: var.set(values[box.current()]))
        var.trace_add('write', show)
        return box

    def upscaler_states(self):
        """{upscaler: (state, reason)} for the dropdown, from the GPU check, the FSR 4 assets and, for
        the experimental FSR 4.1.1, the Experimental features switch and its downloaded files."""
        missing, experimental, files = bool(fsr4_missing()), bool(self.var('experimental', 'app').get()), fsr4vk_present()
        return {value: upscaler_state(value, self.upscaler_support, missing, experimental, files)
                for value, _t in UPSCALERS}

    def upscaler_choice(self, parent, width=None):
        """The Upscaler dropdown. What this PC cannot run reads 'FSR 4.1.1 (not available: reason)', is
        greyed in the open list and refuses to be picked; the Simple and Advanced views share it."""
        var = self.var('upscaler', 'ini')
        values = [v for v, _t in UPSCALERS]
        box = Combobox(parent, width=width or 44)
        if var.get() not in values:
            var.set(values[0])

        def fill(*_args):
            texts, grey = [], []
            for index, (value, (state, reason)) in enumerate(zip(values, self.upscaler_states().values())):
                label = _(*dict(UPSCALERS)[value])
                if state != 'ok':
                    note = _('not available: {}', 'недоступно: {}').format(reason_text(reason)) if state == 'no' \
                        else reason_text(reason)
                    label = f"{label.split(' (')[0]} ({note})"
                if state == 'no':
                    grey.append(index)
                texts.append(label)
            box.configure(values=texts, grey=grey)
            box.current(values.index(var.get()) if var.get() in values else 0)

        def picked(_event):
            value = values[box.current()]
            if value == var.get() or self.upscaler_states()[value][0] != 'no':
                var.set(value)
            else:
                fill()  # refused: the list still shows the old choice

        box.refresh = fill
        box.bind('<<ComboboxSelected>>', picked)
        var.trace_add('write', fill)
        self.upscaler_boxes.append(box)
        fill()
        return box

    def apply_upscaler_support(self):
        """After the GPU check, the FSR 4 download, or a change of Experimental features: re-mark the
        dropdowns; a saved upscaler this PC cannot run (the GPU, or FSR 4.1.1 without Experimental features
        or its files) becomes the best one that works (DLSS on an RTX GPU, else FSR 3.1), said once."""
        current = self.var('upscaler', 'ini').get()
        fallback = upscaler_fallback(current, self.upscaler_support, bool(self.var('experimental', 'app').get()),
                                     fsr4vk_present())
        if fallback:
            better, reason = fallback
            name = lambda value: _(*dict(UPSCALERS)[value]).split(' (')[0]
            self.upscaler_notice = _('⚠ {} is not available on this PC ({}). The upscaler is now {}.',
                                     '⚠ {} недоступен на этом ПК ({}). Теперь выбран {}.').format(
                name(current), reason_text(reason), name(better))
            self.var('upscaler', 'ini').set(better)
        for box in self.upscaler_boxes:
            box.refresh()
        if self.upscaler_notice:
            self.refresh_status()

    def button(self, parent, text, command, kind='ghost', **options):
        return Button(parent, text=text, command=command, kind=kind, **options)

    def label(self, parent, text, style='body', fg=TEXT, **options):
        return Label(parent, text=text, style=style, fg=fg, **options)

    def heading(self, parent, title, style='h2'):
        """A panel or page heading over an ornamental rule."""
        head = Frame(parent)
        self.label(head, title, style).pack(anchor='w')
        Rule(head).pack(fill='x', pady=(8, 2))
        return head

    def card(self, parent, title=None, grid=None, pad=24):
        """A framed panel; returns the frame to put rows in."""
        frame = Frame(parent, look='card')
        if grid:
            frame.grid(sticky='nsew', **grid)
        else:
            frame.pack(fill='x', padx=32, pady=(0, 16))
        body = Frame(frame)
        body.pack(fill='both', expand=True, padx=pad, pady=pad - 4)
        body.columnconfigure(0, minsize=226)
        body.columnconfigure(1, weight=1)
        body.frame = frame
        if title:
            self.heading(body, title).grid(row=0, column=0, columnspan=2, sticky='we', pady=(0, 2))
        return body

    def next_row(self, parent):
        return parent.grid_size()[1]

    def row(self, parent, title, widget, hint=None, fill=False):
        r = self.next_row(parent)
        self.label(parent, title, wraplength=200).grid(row=r, column=0, sticky='nw', padx=(0, 16),
                                                                           pady=(18, 0))
        widget.grid(row=r, column=1, sticky='we' if fill else 'w', pady=(10, 0))
        if hint:
            self.label(parent, hint, 'small', MUTED, wraplength=560).grid(
                row=r + 1, column=1, sticky='w', pady=(4, 0))
        return widget

    def switch(self, parent, var, text, wrap=0):
        frame = Frame(parent)
        knob = frame.knob = Switch(frame, var)
        knob.pack(side='left')
        label = self.label(frame, text, wraplength=wrap)
        label.pack(side='left', padx=(12, 0))
        frame.caption = label
        label.bind('<Button-1>', lambda _e: knob.toggle())
        return frame

    def check(self, parent, key, store, title, hint=None):
        """A switch row with an optional note under it; returns (switch frame, note label or None)."""
        r = self.next_row(parent)
        row = self.switch(parent, self.var(key, store), title, 560)
        row.grid(row=r, column=0, columnspan=2, sticky='w', pady=(12, 0))
        note = None
        if hint:
            note = self.label(parent, hint, 'small', MUTED, wraplength=560)
            note.grid(row=r + 1, column=0, columnspan=2, sticky='w', padx=(54, 0), pady=(2, 0))
        return row, note

    def grey_with_upscaler(self, row, *notes):
        """Frame generation works on top of an upscaler: the switch is greyed while the upscaler is Off
        (its value is kept), and while Experimental features (Advanced) are off: it is hidden in the
        game until it works."""
        upscaler, experimental = self.var('upscaler', 'ini'), self.var('experimental', 'app')

        def apply(*_args):
            on = upscaler.get() != 'off' and bool(experimental.get())
            row.knob.set_enabled(on)
            row.caption.configure(fg=TEXT if on else DIM)
            for note in notes:
                if note is not None:
                    note.configure(fg=MUTED if on else DIM)
        upscaler.trace_add('write', apply)
        experimental.trace_add('write', apply)
        apply()

    def note(self, parent, text, top=12):
        self.label(parent, text, 'small', MUTED, wraplength=680).grid(
            row=self.next_row(parent), column=0, columnspan=2, sticky='w', pady=(top, 0))

    def section(self, parent, title, top=18):
        """A heading inside a card (the Online page's groups)."""
        self.label(parent, title, 'body_bold').grid(row=self.next_row(parent), column=0, columnspan=2, sticky='w',
                                                     pady=(top, 2))

    def folder(self, parent, key, title, prompt, hint=None, on_change=None):
        var = self.var(key, 'app')
        holder = Frame(parent)
        entry = Entry(holder, textvariable=var, width=40)
        entry.pack(side='left', fill='x', expand=True)

        def browse():
            chosen = self.filedialog.askdirectory(title=prompt, initialdir=var.get() or str(PORT_DIR))
            if chosen:
                var.set(str(Path(chosen)))
        self.button(holder, _('Browse…', 'Обзор…'), browse).pack(side='left', padx=(8, 0))
        self.button(holder, _('Open', 'Открыть'), lambda: self.open_path(var.get(), key)).pack(side='left', padx=(8, 0))
        if on_change:
            var.trace_add('write', lambda *_a: on_change())
        return self.row(parent, title, holder, hint, fill=True)

    def scrolled_page(self, name, title, subtitle):
        """A page: a heading (none for the Home page), then cards that scroll when they are taller than the
        window. Returns the frame that holds the cards."""
        outer = Frame(self.content)
        if title:
            head = self.heading(outer, title, 'h1')
            head.pack(fill='x', padx=32, pady=(20, 14))
            self.label(head, subtitle, 'small', MUTED, wraplength=820).pack(anchor='w', pady=(4, 0))
        inner = Scroll(outer)
        inner.pack(fill='both', expand=True)
        self.pages[name] = outer
        return inner

    # ---- layout ------------------------------------------------------------------------------
    def build(self):
        root = self.root
        # Like a game's title menu: the side column (emblem, title, a short menu, a night scene) on the
        # left; the chosen page and, under it, the bar with the ready check, the server and PLAY on the right.
        # Kaniel 2026-10-16: no Simple/Advanced views; Home shows the patch notes, Co-op opens the co-op
        # settings over the window, and every other page sits under Settings.
        entries = [('home', _('Home', 'Главная'))]
        if COOP_INSTALL:
            entries.append(('coop', _('Co-op', 'Кооператив')))
        entries.append(('settings', _('Settings', 'Настройки')))
        self.tab_names = tuple(entries)
        self.settings_tabs = (('general', _('General', 'Основное')), ('graphics', _('Graphics', 'Графика')),
                              ('display', _('Display & FPS', 'Экран и FPS')),
                              ('controls', _('Controls', 'Управление')),
                              ('game', _('Game & effects', 'Игра и эффекты')),
                              ('cheats', _('Gameplay tweaks', 'Игровой процесс') if PRODUCTION else _('Cheats', 'Читы')),
                              ('mods', _('Mods & patches', 'Моды и патчи')),
                              ('advanced', _('Advanced', 'Дополнительно')), ('log', _('Log', 'Журнал')))
        self.last_settings = 'general'
        self.side = Side(root, self.tab_names, self.menu_pick, self.coop_check_now if COOP_INSTALL else None,
                         _('Check for updates', 'Проверить обновления'))
        self.side.pack(side='left', fill='y')
        main = Frame(root)
        main.pack(side='left', fill='both', expand=True, pady=(34, 0))  # under the window's own buttons
        self.build_footer(main)
        self.subtabs = Tabs(main, self.settings_tabs, self.show)
        self.content = Frame(main)
        self.content.pack(side='top', fill='both', expand=True)
        if COOP_INSTALL:
            # The co-op release's own version (VERSION.txt), never the upstream port's (Kaniel 2026-10-16).
            release = coop_release_version()
            self.side.set_version(f'v{release}' if release else _('development build', 'сборка разработчика'))
        else:
            self.side.set_version(platform_text(_('native port · Windows', 'нативный порт · Windows')) +
                                  f'  ·  v{VERSION}')
        self.update_box = None
        self.current_page = None
        self.pages = {}
        self.build_home()
        self.build_general()
        self.build_graphics()
        self.build_display()
        self.build_controls()
        self.build_game()
        self.build_cheats()
        self.build_online()
        self.build_mods()
        self.build_advanced()
        self.build_log()
        if COOP_INSTALL:
            self.build_coop_popup()
        self.refresh_game_line()
        self.refresh_status()
        threading.Thread(target=self.load_news, daemon=True).start()

    def build_footer(self, main):
        """The bottom bar: the ready check as icons (their lines as tooltips) and the co-op server's
        buttons, under them the server's state and what is happening, Stop and the big PLAY on the right."""
        footer = Frame(main, look='footer', height=98)
        footer.pack(side='bottom', fill='x')
        self.play_button = PlayButton(footer, text=_('PLAY', 'ИГРАТЬ'), command=self.play)
        self.play_button.pack(side='right', padx=(8, 24))
        self.stop_button = Button(footer, text=_('Stop', 'Остановить'), command=self.stop)
        # Shown once a newer release is out (coop_check_update); a press on the version in the side column asks.
        self.update_button = Button(footer, text=_('Update', 'Обновить'), command=self.coop_install_update, kind='primary')
        left = Frame(footer)
        left.pack(side='left', fill='both', expand=True, padx=(28, 16), pady=(14, 10))
        icons = Frame(left)
        icons.pack(side='top', anchor='w')
        self.checks = {}
        for key in ('game', 'saves', 'gpu', 'fsr4', 'upscaler'):
            self.checks[key] = StatusIcon(icons, key)
            self.checks[key].pack(side='left', padx=(0, 6))
        self.checks['upscaler'].pack_forget()  # only once the saved upscaler was changed
        self.server_row = None
        # Both lines have the whole width left of the buttons and wrap there: beside the buttons the server's
        # line was cut off in a narrow window.
        line = Frame(left)
        line.pack(side='top', fill='x', pady=(8, 0))
        if COOP_INSTALL:
            # The host's one server, started and stopped only here (Kaniel 2026-10-21: PLAY no longer starts
            # it); the line says whether it runs.
            row = self.server_row = Frame(icons)
            row.pack(side='left', padx=(8, 0))
            Frame(row, look='line', width=1, height=24).pack(side='left', padx=(0, 14))
            self.server_start = self.button(row, _('Start server', 'Запустить сервер'), self.coop_start_servers)
            self.server_stop = self.button(row, _('Stop server', 'Остановить сервер'), self.coop_stop_servers)
            self.show_server_button(False)
            self.coop_server_line = self.label(line, '', 'small', MUTED, one_line=True)
            self.coop_server_line.pack(side='left', padx=(0, 14))
        self.busy = Spinner(line, size=16)
        self.status = self.label(line, '', 'small', MUTED, one_line=True)
        self.status.pack(side='left', fill='x', expand=True)
        self.footer = footer

    def show_server_button(self, runs):
        """Start server or Stop server, whichever does something now: both and a line did not fit beside each other."""
        shown, hidden = (self.server_stop, self.server_start) if runs else (self.server_start, self.server_stop)
        hidden.pack_forget()
        shown.pack(side='left')

    def show_update_button(self):
        """Update, once a newer release is out; not while the game runs, which has to be closed for it."""
        if self.update_release and not self.process:
            self.update_button.pack(side='right', padx=(0, 4), after=self.play_button)
        else:
            self.update_button.pack_forget()

    def set_running(self, running, preparing=False):
        """The footer while the game runs: Stop appears, PLAY rests, a spinner shows during start-up."""
        self.show_update_button()
        if running:
            self.stop_button.pack(side='right', padx=(0, 4))
            self.play_button.configure(state='disabled')
        else:
            self.stop_button.pack_forget()
        if preparing:
            self.busy.pack(side='left', padx=(0, 8), before=self.status)
        else:
            self.busy.pack_forget()

    def menu_pick(self, name):
        """The side menu: Co-op opens its settings over the window, Settings the page last open under it."""
        if name == 'coop':
            self.open_coop()
        elif name == 'settings':
            self.show(self.last_settings)
        else:
            self.show(name)

    def show(self, name):
        self.stop_capture()
        old, new = self.pages.get(self.current_page), self.pages[name]
        changed = name != self.current_page
        self.current_page = name
        settings = name != 'home'
        if settings:
            if name in dict(self.settings_tabs):
                self.last_settings = name
                self.subtabs.select(name)
            if not self.subtabs.winfo_manager():
                self.subtabs.pack(side='top', fill='x', before=self.content)
        else:
            self.subtabs.pack_forget()
        self.side.select('settings' if settings else name)
        if changed:
            if old:
                old.place_forget()
            new.place(relwidth=1, relheight=1)
        if name == 'mods':
            self.refresh_lists()
        elif name == 'controls' and self.gamepads is None:
            self.refresh_gamepads()
        elif name == 'graphics':
            self.refresh_fsr4()
            self.refresh_fsr4vk()
            self.refresh_reshade()
        elif name in ('home', 'general'):
            self.refresh_status()
            self.refresh_reshade()

    def cell(self, parent, row, column, title, span=1):
        """A settings field: a small caption above, the control returned in a frame."""
        holder = Frame(parent)
        holder.grid(row=row, column=column, columnspan=span, sticky='nwe', pady=(12, 0),
                    padx=(0, 16) if column == 0 and span == 1 else 0)
        if title:
            self.label(holder, title, 'small', MUTED).pack(anchor='w', pady=(0, 5))
        return holder

    def flow(self, parent, text, style='body', fg=TEXT):
        """A label that takes the width its parent gives it and wraps there."""
        return self.label(parent, text, style, fg)

    # --- home: the patch notes ---------------------------------------------------------------

    def build_home(self):
        """The home page: the banner of the latest patch notes, every earlier release's under it."""
        page = self.scrolled_page('home', None, None)
        self.news_holder = Frame(page)
        self.news_holder.pack(fill='both', expand=True)
        self.patch_notes = cached_patch_notes()
        self.render_news(NEWS)

    def load_news(self):
        """Off the window's thread: the releases' patch notes; kept for the next start offline."""
        notes = fetch_patch_notes()
        if not notes:
            return
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            (CONFIG_DIR / PATCH_NOTES_FILE).write_text(json.dumps(notes, ensure_ascii=False, indent=1),
                                                       encoding='utf-8')
        except OSError:
            pass

        def show():
            self.patch_notes = notes
            self.render_news(NEWS)
        self.ui_calls.put(show)

    def news_point(self, parent, row, text, fg=TEXT, lead=0):
        """One point of the notes: a small mark and the text wrapping beside it, its first LEAD characters bold."""
        line = Frame(parent)
        line.grid(row=row, column=0, columnspan=2, sticky='we', pady=(9, 0))
        Gem(line, fg=GOLD if fg == TEXT else DIM).pack(side='left', anchor='n', padx=(0, 12))
        words = self.flow(line, text, 'body', fg)
        words.configure(lead=lead)
        words.pack(side='left', fill='x', expand=True)

    def render_news(self, news):
        self.news = news
        for child in self.news_holder.winfo_children():
            child.destroy()
        # The banner is the latest release's (Kaniel 2026-10-20: its notes as the release has them), NEWS
        # while there is none to show.
        releases = getattr(self, 'patch_notes', None) or []
        latest = releases[0] if releases else None
        points, known = (latest['notes'], latest['known']) if latest else (news['notes'], [])
        leads = latest['leads'] if latest else []  # empty in a copy an earlier launcher kept
        if latest:
            news = dict(news, kicker=_('Patch notes'), version=f"v{latest['version']}", date=latest['date'],
                        title=_("What's new in v{}").format(latest['version']), intro='')
        banner = self.card(self.news_holder, None, pad=34)
        banner.frame.pack_configure(pady=(4, 18))
        # The Cathedral Ward (launcher/art/home-banner.jpg, a picture taken in the game) across the top of the
        # card, the release and the title over its dark left side.
        meta = '   ·   '.join(part for part in (news['kicker'], news['version'], news['date']) if part)
        self.news_header = Banner(banner.frame, meta=meta, title=news['title'])
        self.news_header.pack(side='top', fill='x', before=banner)
        r = 3
        if news['intro']:
            self.flow(banner, news['intro'], 'body', MUTED).grid(row=r, column=0, columnspan=2, sticky='we',
                                                                 pady=(10, 0))
            r += 1
        for note, lead in zip(points, leads + [0] * len(points)):
            self.news_point(banner, r, note, lead=lead)
            r += 1
        for note in known:
            self.news_point(banner, r, _('Known issue: {}').format(note), MUTED)
            r += 1
        if news['link']:
            link = news['link']
            self.button(banner, link['text'], lambda url=link['url']: webbrowser.open(url)).grid(
                row=r, column=0, columnspan=2, sticky='w', pady=(20, 0))
        if len(releases) > 1:
            # every earlier release in a row, newest first, back to the first one
            earlier = self.card(self.news_holder, _('Earlier releases'), pad=30)
            earlier.frame.pack_configure(pady=(0, 24))
            for release in releases[1:]:
                head = '   ·   '.join(part for part in (f"v{release['version']}", release['date']) if part)
                self.label(earlier, head, 'small_bold', GOLD).grid(
                    row=self.next_row(earlier), column=0, columnspan=2, sticky='w', pady=(22, 2))
                for note, lead in zip(release['notes'], release['leads'] + [0] * len(release['notes'])):
                    self.news_point(earlier, self.next_row(earlier), note, lead=lead)
                for note in release['known']:
                    self.news_point(earlier, self.next_row(earlier), _('Known issue: {}').format(note), MUTED)

    # --- settings: general --------------------------------------------------------------------

    def build_general(self):
        """Settings, General: what the old Play page held (the quick settings, the saves folder, Steam)."""
        page = self.scrolled_page('general', _('General', 'Основное'),
                                  _('The settings most players change. Every other one is in the tabs above.',
                                    'Настройки, которые меняют чаще всего. Остальные — во вкладках выше.'))
        quick = self.card(page, _('Quick settings', 'Основное'))
        quick.columnconfigure(0, weight=1, minsize=0)
        quick.columnconfigure(1, weight=1, minsize=0)
        r = 1
        if not COOP_INSTALL:  # co-op: the game folder is in the co-op settings
            cell = self.cell(quick, r, 0, _('Game folder', 'Папка игры'), span=2)
            var = self.var('game_dir', 'app')
            holder = Frame(cell)
            holder.pack(fill='x')
            Entry(holder, textvariable=var, width=30).pack(side='left', fill='x', expand=True)
            self.button(holder, _('Browse…', 'Обзор…'), lambda game_dir=var: self.browse_game(game_dir)).pack(side='left',
                                                                                         padx=(8, 0))
            self.pkg_button(cell).pack(anchor='w', pady=(8, 0))
        for r, pairs in enumerate((((_('Output', 'Разрешение'), 'output_res', 'ini', None),
                                    (_('Frame rate (60 recommended in co-op)', 'Частота кадров (в кооперативе лучше 60)')
                                     if COOP_INSTALL
                                     else _('Frame rate', 'Частота кадров'), 'fps_mode', 'app', FPS_MODES)),
                                   ((_('Upscaler', 'Апскейлер'), 'upscaler', 'ini', UPSCALERS),
                                    (_('Preset', 'Пресет'), 'preset', 'ini', PRESETS)),
                                   ((_('Game language', 'Язык игры'), 'language', 'app', LANGUAGES),
                                    (_('Launcher language', 'Язык лаунчера'), 'ui_language', 'app', UI_LANGUAGES))), 2):
            for column, (title, key, store, options) in enumerate(pairs):
                holder = self.cell(quick, r, column, title)
                box = (self.upscaler_choice(holder, 16) if key == 'upscaler' else
                       self.choice(holder, key, store, self.output_options() if key == 'output_res' else options, 16))
                box.pack(fill='x')
                if key == 'fps_mode':
                    self.coop_frame_rate(box)
        if reshade_ready():
            self.reshade_box(self.cell(quick, 5, 0, _('ReShade look', 'Стиль ReShade')), simple=True).pack(fill='x')
            holder = self.cell(quick, 5, 1, ' ')
        else:
            holder = self.cell(quick, 5, 0, '', span=2)
        self.choice(holder, 'window_mode', 'ini', WINDOW_MODES, 30).pack(anchor='w')
        holder = self.cell(quick, 6, 0, '', span=2)
        row = self.switch(holder, self.var('frame_generation', 'ini'),
                          _('Frame generation', 'Генерация кадров'))
        row.pack(anchor='w')
        note = self.label(holder, '', 'small', MUTED, wraplength=560)
        note.pack(anchor='w', padx=(54, 0), pady=(2, 0))
        self.grey_with_upscaler(row, note)
        generation, cap = self.var('frame_generation', 'ini'), self.var('frame_cap', 'app')

        def show_note(*_args):
            """Off: what the switch does. On: what the frame cap (set in Advanced) gives on this screen."""
            note.configure(text=simple_cap_line(cap.get(), display_refresh()) if generation.get() else
                           _('Doubles the frame rate; adds a little input lag. Best with at least 60 FPS.',
                             'Удваивает частоту кадров; добавляет немного задержки ввода. Лучше всего от 60 FPS.'))
        for var in (generation, cap):
            var.trace_add('write', show_note)
        show_note()
        experimental = self.var('experimental', 'app')

        def offer(*_args, cell=holder):
            """The Simple page shows the switch only while Experimental features (Advanced) offer it."""
            cell.grid() if experimental.get() else cell.grid_remove()
        experimental.trace_add('write', offer)
        offer()
        for key in ('fps_mode', 'upscaler', 'output_res'):
            self.vars[key].trace_add('write', lambda *_a: self.refresh_status())
        self.build_map_card(page)
        files = self.card(page, _('Saves and shortcuts', 'Сохранения и ярлыки'))
        holder = Frame(files)
        holder.grid(row=self.next_row(files), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.button(holder, _('Open the saves folder', 'Открыть папку сохранений'),
                    lambda: self.open_path(self.var('user_dir', 'app').get(), 'user_dir')).pack(side='left')
        self.button(holder, _('Add to Steam', 'Добавить в Steam'), self.add_to_steam).pack(side='left', padx=(8, 0))
        self.note(files, _("In the game, Insert or L3 + R3 opens the port's menu.",
                           'В игре Insert или L3 + R3 открывает меню порта.'), top=14)
        if COOP_INSTALL:
            # Kaniel 2026-10-16: updates from this repository's releases, by the Update button in the
            # bottom bar, or at the start with this switch on.
            card = self.card(page, _('Updates', 'Обновления'))
            current = coop_release_version()
            self.label(card, _('This version: v{}', 'Эта версия: v{}').format(current) if current else
                       _('This build has no release version.', 'У этой сборки нет версии релиза.'),
                       'body', MUTED).grid(row=self.next_row(card), column=0, columnspan=2, sticky='w', pady=(12, 0))
            self.check(card, 'auto_update', 'app', _('Update automatically when the launcher starts',
                                                     'Обновлять автоматически при запуске лаунчера'),
                       _('Every release counts, test builds too: everyone plays the same build. Without this '
                         'switch, the Update button in the bottom bar installs a new version.',
                         'Учитываются все релизы, тестовые тоже: все играют на одной сборке. Без этого '
                         'переключателя новую версию ставит кнопка «Обновить» внизу.'))
            holder = Frame(card)
            holder.grid(row=self.next_row(card), column=0, columnspan=2, sticky='w', pady=(14, 0))
            self.button(holder, _('Check for updates', 'Проверить обновления'),
                        lambda: threading.Thread(target=self.coop_check_update, args=(True,), daemon=True).start()
                        ).pack(side='left')
            self.update_line = self.label(holder, '', 'small', MUTED)
            self.update_line.pack(side='left', padx=(14, 0))

    # --- the map's 3D view ----------------------------------------------------------------------

    def build_map_card(self, page):
        """Kaniel 2026-10-19 ("prerender should happen during setup/in launcher on visible place"): the map
        screen's 3D view, and a button that draws every area's map and 3D view ahead, so the game shows them
        at once."""
        card = self.card(page, _('Map', 'Карта'))
        self.row(card, _('3D map', '3D-карта'), self.choice(card, 'map_3d', 'ini', MAP_3D, 26),
                 _('L3 on the in-game map shows the place from the game\'s own models, from an angle. Prerendered: '
                   'drawn ahead (below), the map opens in 3D. Live: drawn by the graphics card as you turn the view; '
                   'needs video memory.',
                   'L3 на карте в игре показывает местность из моделей самой игры под углом. Заранее '
                   'нарисованная: рисуется заранее (ниже), карта открывается в 3D. В реальном времени: рисует '
                   'видеокарта, пока вы поворачиваете вид; нужна видеопамять.'))
        self.map_label = self.label(card, '', wraplength=640)
        self.map_label.grid(row=self.next_row(card), column=0, columnspan=2, sticky='w', pady=(14, 0))
        holder = Frame(card)
        holder.grid(row=self.next_row(card), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.map_button = self.button(holder, _('Prepare the 3D map', 'Подготовить 3D-карту'), self.prepare_map,
                                      'primary')
        self.map_button.pack(side='left')
        self.map_progress = Bar(holder, width=280)
        self.map_progress.pack(side='left', padx=16)
        self.note(card, _('Draws every area of your game once, about 15 seconds each (a few minutes in all, about '
                          '140 MB), into the saves folder. The game then never has to draw them.',
                          'Рисует каждую область вашей игры один раз, около 15 секунд на каждую (всего несколько '
                          'минут, около 140 МБ), в папку сохранений. Тогда игре не нужно рисовать их самой.'), top=10)
        self.preparing_map = False
        self.refresh_map()

    def map_folders(self):
        """(dvdroot_ps4 of the game, the saves folder), the game's None when no game is chosen."""
        game = self.coop_game_folder() if COOP_INSTALL else self.var('game_dir', 'app').get()
        user = Path(self.var('user_dir', 'app').get() or DATA_DIR / 'user')
        dvdroot = Path(game) / 'dvdroot_ps4' if game else None
        return (dvdroot if dvdroot and dvdroot.is_dir() else None), user

    def refresh_map(self):
        if not hasattr(self, 'map_label') or self.preparing_map:
            return
        dvdroot, user = self.map_folders()
        if dvdroot is None:
            self.map_label.configure(text=_('Choose your game folder first.', 'Сначала выберите папку игры.'))
            self.map_button.configure(state='disabled')
            self.map_progress.set(0.0)
            return
        done, total = map_prepared(dvdroot, user)
        self.map_label.configure(text=_('Prepared: all {} areas.', 'Подготовлено: все {} областей.').format(total)
                                 if total and done == total else
                                 _('Prepared: {} of {} areas.', 'Подготовлено: {} из {} областей.').format(done, total))
        self.map_progress.set(done / total if total else 0.0)
        self.map_button.configure(state='normal' if total and done < total else 'disabled')

    def prepare_map(self):
        """bb-probe --prepare-map in the background, its lines moving the bar; then the 3D map is on
        (Prerendered) unless the player chose Live."""
        dvdroot, user = self.map_folders()
        probe = PORT_DIR / 'bin' / f'bb-probe{EXE}'
        if dvdroot is None or not probe.is_file():
            return
        self.preparing_map = True
        self.map_button.configure(state='disabled')
        self.map_label.configure(text=_('Preparing…', 'Подготовка…'))

        def work():
            error = None
            try:
                user.mkdir(parents=True, exist_ok=True)
                process = subprocess.Popen([str(probe), '--prepare-map', str(dvdroot), str(user)], cwd=str(PORT_DIR),
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, creationflags=NO_WINDOW, text=True,
                                           encoding='utf-8', errors='replace')
                for line in process.stdout:
                    found = re.match(r'Map prepare: (\d+)/(\d+) (\S+)', line.strip())
                    if found:
                        n, total, area = int(found[1]), int(found[2]), found[3]
                        self.ui_calls.put(lambda n=n, total=total, area=area: (
                            self.map_progress.set((n - 1) / total),
                            self.map_label.configure(text=_('Preparing {} ({} of {})…', 'Подготовка {} ({} из {})…')
                                                     .format(area[:6], n, total))))
                if process.wait() != 0:
                    error = _('the drawing stopped (code {})', 'рисование прервано (код {})').format(process.returncode)
            except OSError as failure:
                error = str(failure)

            def done():
                self.preparing_map = False
                if not error and self.var('map_3d', 'ini').get() == '0':
                    self.var('map_3d', 'ini').set('1')  # Kaniel: the prepared 3D view is the default
                self.refresh_map()
                if error:
                    self.messagebox.showerror(_('3D map', '3D-карта'),
                                              _('Could not prepare the map: {}', 'Не удалось подготовить карту: {}')
                                              .format(error))
            self.ui_calls.put(done)
        threading.Thread(target=work, daemon=True).start()

    # --- seamless co-op (the release: COOP_INSTALL) ---------------------------------------------

    def coop_frame_rate(self, box):
        """Co-op plays at 60 FPS unless the player picks Unlocked or 90 FPS, which is experimental: picking
        one warns (Kaniel 2026-10-22: a warning, not a switch, which was hard to find)."""
        if COOP_INSTALL and not hasattr(self, 'coop_fps_shown'):
            mode = self.var('fps_mode', 'app')
            self.coop_fps_shown = mode.get()
            mode.trace_add('write', lambda *_a: self.warn_coop_frame_rate())
        return box

    def warn_coop_frame_rate(self):
        mode = self.var('fps_mode', 'app').get()
        before, self.coop_fps_shown = self.coop_fps_shown, mode
        if mode == before or not bbport_coop.unlocked_fps(mode):
            return
        self.root.after_idle(lambda: self.messagebox.showwarning(
            _('Frame rate in co-op', 'Частота кадров в кооперативе'),
            _('Above 60 FPS in co-op is still in testing. Unlocked goes up to 120 FPS and 90 FPS up to 90; '
              'your game still sends its updates to the team as often as at 60.\n\n'
              'If you or your team see enemies or players lag, set the frame rate back to 60 FPS.',
              'Больше 60 FPS в кооперативе — пока в тестировании. «Без ограничения» — до 120 FPS, 90 FPS — '
              'до 90; игра по-прежнему отправляет обновления команде так же часто, как при 60.\n\n'
              'Если у вас или у команды лагают враги или игроки, верните 60 FPS.')))

    def build_coop_popup(self):
        """The co-op settings, over the whole window (Kaniel 2026-10-16): opened from the menu, and by
        itself at the first start; the launcher stays behind it until the game folder and the host's IP
        are set and Done is pressed. Kaniel 2026-10-25: steps instead of one page of switches. Kaniel
        2026-11-11: the server, then the game and the host; no party settings (the enemies, Rot, travel and
        the boss tempo are the team's, its leader's on the game's team screen)."""
        self.coop = bbport_coop.load_settings(PORT_DIR)
        self.coop_busy = self.coop_searching = False
        self.coop_required = False
        cover = self.coop_cover = Frame(self.root, look='cover')
        holder = Frame(cover)
        holder.place(relx=0.5, rely=0.5, anchor='center', width=820)
        self.coop_help_holder = holder
        card = self.card(holder, _('Co-op', 'Кооператив'), pad=32)
        card.frame.pack_configure(padx=0, pady=0)
        card.columnconfigure(0, weight=1, minsize=0)
        card.columnconfigure(1, weight=1, minsize=0)
        self.coop_vars = {}

        def var(key, value=None):
            v = StringVar(value=self.coop.get(key, '') if value is None else value)
            v.trace_add('write', lambda *_a: self.coop_changed_soon())
            self.coop_vars[key] = v
            return v

        self.coop_intro = self.flow(card, '', 'body', MUTED)
        self.coop_intro.grid(row=1, column=0, columnspan=2, sticky='we', pady=(6, 4))
        self.coop_step_names = [_('Server', 'Сервер'), _('Game and host', 'Игра и хост')]
        self.coop_tabs = Tabs(card, list(enumerate(self.coop_step_names)), self.coop_go, look='steps')
        self.coop_tabs.grid(row=2, column=0, columnspan=2, sticky='we', pady=(14, 2))
        steps = [Frame(card) for _name in self.coop_step_names]
        for step in steps:
            step.columnconfigure(0, weight=1, minsize=0)
            step.columnconfigure(1, weight=1, minsize=0)
        self.coop_steps, self.coop_step = steps, 0

        # Step 1 (Kaniel 2026-11-01): which kind of server.
        self.build_coop_server(steps[0], var)

        # Step 2: the game and the host.
        page = steps[1]
        cell = self.cell(page, 0, 0, _('Your Bloodborne folder (version 1.09, or with the 1.09 update next to it)',
                                       'Папка Bloodborne (версия 1.09 или с обновлением 1.09 рядом)'), span=2)
        row = Frame(cell)
        row.pack(fill='x')
        Entry(row, textvariable=var('game'), width=30).pack(side='left', fill='x', expand=True)
        self.button(row, _('Browse…', 'Обзор…'), self.coop_browse).pack(side='left', padx=(8, 0))
        self.button(row, _('Find it for me', 'Найти автоматически'),
                    lambda: self.coop_search(None)).pack(side='left', padx=(8, 0))
        self.pkg_button(row).pack(side='left', padx=(8, 0))
        self.coop_game_line = StatusLine(cell)
        self.coop_game_line.pack(fill='x', pady=(6, 0))
        # No Player/Host switch (Kaniel 2026-10-16): the host types their own address and starts the server
        # with Start server (Kaniel 2026-10-21: PLAY no longer starts it).
        cell = self.coop_host_cell = self.cell(page, 1, 0, _("Host's IP address (VPN or public; the host types their own)",
                                                             'IP хоста (VPN или внешний; хост вводит свой)'), span=2)
        Entry(cell, textvariable=var('host_ip')).pack(fill='x')
        # A public server (docs/HOSTED_SERVER.md) goes in the same field, by its name or address.
        self.flow(cell, _(bbport_coop.PUBLIC_SERVER_HELP), 'small', MUTED).pack(fill='x', pady=(4, 0))
        # No account name or password (phase 11): the player's id is made once and kept in coop.json,
        # and the others see the character's name. No party settings: the team is made in the game (the team screen after Continue).
        # Kaniel 2026-11-01: off by default; a friend joins from Discord only on a public server.
        if bbport_coop.DISCORD_APP_ID:
            self.coop_rule_switch(self.cell(page, 3, 0, '', span=2), 'discord_status',
                                  _('Show my game on Discord', 'Показывать мою игру в Discord'))
        cell = self.cell(page, 2, 0, '', span=2)
        # Two lines: in the longer languages the four did not fit the card in one.
        row = Frame(cell)
        row.pack(anchor='w')
        # Players were lost at the VPN step (Kaniel 2026-10-21): the steps are one press away.
        self.button(row, _('How to connect', 'Как подключиться'), self.open_coop_help).pack(side='left')
        self.button(row, _('Bring saves from another folder…', 'Перенести сохранения из папки…'),
                    self.coop_import_saves).pack(side='left', padx=(8, 0))
        row = Frame(cell)
        row.pack(anchor='w', pady=(8, 0))
        # Kaniel 2026-10-25: one press makes the zip a bug report needs (bbport_support).
        self.button(row, _('Support bundle', 'Пакет для поддержки'), self.make_support_bundle).pack(side='left')
        self.button(row, _('Restore saves…', 'Восстановить сохранения…'),
                    self.open_save_backups).pack(side='left', padx=(8, 0))
        # Kaniel 2026-10-25: teammates drawn without the blue phantom glow, off by default. Each player's own
        # look, not a team rule. The switch takes a BooleanVar; the setting is '1' or ''.
        glow = self.cell(page, 4, 0, '', span=2)
        stored = var('hide_glow')
        self.coop_glow_var = BooleanVar(value=stored.get() == '1')
        self.coop_glow_var.trace_add('write', lambda *_a: stored.set('1' if self.coop_glow_var.get() else ''))
        self.switch(glow, self.coop_glow_var, _(bbport_coop.NO_GLOW_TEXT, 'Показывать союзников без синего '
                                                'свечения фантома (только на вашем экране)')).pack(anchor='w')

        # Kaniel 2026-11-11: no Enemies or Travel steps: the team's rules are set in the game.
        self.note(page, _('Make or join a team in the game: Continue, Load Game or New Game opens the team screen. '
                          'Windows asks once to let co-op through its firewall.',
                          'Команду собирают в игре: «Продолжить», «Загрузить» или «Новая игра» открывают экран '
                          'команды. Windows один раз спросит разрешение для брандмауэра.'), top=8)

        self.coop_step_row = 3
        done_row = Frame(card)
        done_row.grid(row=4, column=0, columnspan=2, sticky='we', pady=(22, 0))
        self.coop_back = self.button(done_row, _('Back', 'Назад'), lambda: self.coop_go(self.coop_step - 1),
                                     width=120)
        self.coop_next = self.button(done_row, _('Next', 'Далее'), lambda: self.coop_go(self.coop_step + 1),
                                     'primary', width=150)
        self.coop_done = self.button(done_row, _('Done', 'Готово'), self.close_coop, 'primary', width=150)
        self.coop_missing = self.label(done_row, '', 'small', CAUTION)
        self.coop_host = done_row  # coop_changed waits for the card to be built
        self.coop_card = card.frame
        self.coop_help = None
        self.coop_go(0)
        if not self.coop_game_folder():
            self.coop_search(None, quiet=True)
        self.coop_server_row_follows()

    def build_coop_server(self, page, var):
        """The first step: Local (a host's own server, as ever) or Global (the public server: its own accounts,
        a name and a password, Kaniel 2026-11-03; password only, 2026-11-04)."""
        self.coop_server_type = var('server_type', 'global' if self.coop.get('server_type') == 'global' else 'local')
        self.coop_option(page, self.coop_server_type, 'local',
                         _('Local: your own or a friend\'s server', 'Локальный: свой сервер или сервер друга'),
                         _('Someone starts the server on their PC and the others join by its address.',
                           'Кто-то запускает сервер на своём ПК, остальные подключаются по его адресу.')).grid(
            row=0, column=0, columnspan=2, sticky='we', pady=(14, 0))
        chosen = self.coop_option(page, self.coop_server_type, 'global',
                                  _('Global: the public server', 'Глобальный: публичный сервер'),
                                  _('Hunters from everywhere, quick match, your account on any PC.',
                                    'Охотники со всего мира, быстрый подбор, ваш аккаунт на любом ПК.'))
        if bbport_coop.global_url(self.coop):  # else there is no public server to offer
            chosen.grid(row=1, column=0, columnspan=2, sticky='we', pady=(8, 0))
        self.build_coop_accounts(chosen.extra)
        # The server's address may come later (a test server): the view follows the choice.
        self.coop_server_type.trace_add('write', lambda *_a: self.coop_auth_follows())

    # --- Global: the server's own accounts (bbport_auth.py) ----------------------------------------
    # Views: 'sign_in' and 'create' (two tabs), 'forgot', 'code' (the recovery code, once), 'signed_in',
    # 'change'. The passwords live in this window's fields only: sent once, then the fields are emptied;
    # nothing but the signed secret is kept (bbport_coop.signed_in_global).

    def build_coop_accounts(self, parent):
        self.coop_auth_host = Frame(parent)
        self.coop_auth_host.pack(fill='x', pady=(8, 0))
        self.coop_auth_fields = {key: StringVar() for key in ('name', 'password', 'new_password', 'code')}
        self.coop_auth_fields['new_password'].trace_add('write', lambda *_a: self.coop_auth_strength_shown())
        self.coop_auth_fields['password'].trace_add('write', lambda *_a: self.coop_auth_strength_shown())
        self.coop_auth_saved = BooleanVar(value=False)
        self.coop_auth_saved.trace_add('write', lambda *_a: self.coop_auth_code_follows())
        self.coop_auth_busy = False
        self.coop_auth_code = ''
        self.coop_auth_view = 'signed_in' if bbport_coop.is_signed_in_global(self.coop) else 'sign_in'
        self.coop_auth_show()

    def coop_auth_follows(self):
        """Built again when it was built without a server and has one now (or the other way)."""
        closed = not bbport_coop.global_url(self.coop)
        if not self.coop_auth_busy and closed != self.coop_auth_closed:
            self.coop_auth_view = 'signed_in' if bbport_coop.is_signed_in_global(self.coop) else 'sign_in'
            self.coop_auth_show()

    def coop_auth_clear(self, *keys):
        for key in keys or ('password', 'new_password', 'code'):
            self.coop_auth_fields[key].set('')

    def coop_auth_go(self, view):
        if self.coop_auth_busy:
            return
        self.coop_auth_clear()
        self.coop_auth_view = view
        self.coop_auth_show()

    def coop_auth_field(self, parent, title, key, secret=False):
        """A titled field; a secret one hides what is typed until its eye is pressed."""
        self.label(parent, title, 'small', MUTED).pack(fill='x', pady=(6, 2))
        row = Frame(parent)
        row.pack(fill='x')
        entry = Entry(row, textvariable=self.coop_auth_fields[key], width=34, show='•' if secret else '')
        entry.pack(side='left', fill='x', expand=True)
        if secret:
            def toggle():
                hidden = entry.cget('show') != ''
                entry.configure(show='' if hidden else '•')
                eye.configure(text=_('Hide', 'Скрыть') if hidden else _('Show', 'Показать'))
            eye = self.button(row, _('Show', 'Показать'), toggle, width=110)
            eye.pack(side='left', padx=(8, 0))
            entry.eye = eye
        entry.bind('<Return>', lambda _e: self.coop_auth_pressed())
        return entry

    def coop_auth_show(self):
        """The view's widgets, built again each time it changes."""
        self.coop_auth_action = None
        for child in self.coop_auth_host.winfo_children():
            child.destroy()
        host, view = self.coop_auth_host, self.coop_auth_view
        self.coop_auth_entries = {}
        self.coop_auth_strength = None
        self.coop_auth_other = None
        self.coop_auth_closed = not bbport_coop.global_url(self.coop)
        if self.coop_auth_closed:
            self.coop_auth_text = self.label(host, _(bbport_coop.GLOBAL_CLOSED_TEXT), 'body', TEXT)
            self.coop_auth_text.pack(fill='x')
            self.coop_auth_error = self.label(host, '', 'small', CAUTION)
            return
        if view in ('sign_in', 'create'):
            tabs = Frame(host)
            tabs.pack(fill='x')
            self.coop_auth_tab_sign_in = self.button(tabs, _('Sign in', 'Вход'), lambda: self.coop_auth_go('sign_in'),
                                                     'primary' if view == 'sign_in' else 'ghost', width=150)
            self.coop_auth_tab_sign_in.pack(side='left')
            self.coop_auth_tab_create = self.button(tabs, _('Create account', 'Создать аккаунт'),
                                                    lambda: self.coop_auth_go('create'),
                                                    'primary' if view == 'create' else 'ghost', width=210)
            self.coop_auth_tab_create.pack(side='left', padx=(8, 0))
        texts = {
            'sign_in': _('Your hunter\'s account on the public server, on any PC.',
                         'Аккаунт охотника на публичном сервере, на любом ПК.'),
            'create': _('Pick a name and a password of at least 10 characters. A long phrase is best.',
                        'Выберите имя и пароль не короче 10 символов. Лучше всего длинная фраза.'),
            'forgot': _('Your name and the recovery code you saved when you made the account.',
                        'Ваше имя и код восстановления, сохранённый при создании аккаунта.'),
            'code': _('Your recovery code. It is the only way back in if you forget your password, and it is shown '
                      'only now: write it down or keep it somewhere safe.',
                      'Ваш код восстановления. Только с ним можно вернуться, если забудете пароль, и он показан '
                      'только сейчас: запишите его или сохраните в надёжном месте.'),
            'signed_in': _('Signed in as {}', 'Вход выполнен: {}').format(self.coop.get('global_name', '')),
            'change': _('Your password now, then the new one. Your other PCs are signed out.',
                        'Текущий пароль, затем новый. На других ПК потребуется войти заново.'),
        }
        self.coop_auth_text = self.label(host, texts[view], 'body', TEXT,
                                         wraplength=600)
        self.coop_auth_text.pack(fill='x', pady=(8, 0))
        fields = {
            'sign_in': [('name', _('Name', 'Имя'), False), ('password', _('Password', 'Пароль'), True)],
            'create': [('name', _('Name', 'Имя'), False), ('password', _('Password', 'Пароль'), True)],
            'forgot': [('name', _('Name', 'Имя'), False), ('code', _('Recovery code', 'Код восстановления'), False),
                       ('new_password', _('New password', 'Новый пароль'), True)],
            'change': [('password', _('Password now', 'Текущий пароль'), True),
                       ('new_password', _('New password', 'Новый пароль'), True)],
        }.get(view, [])
        for key, title, secret in fields:
            self.coop_auth_entries[key] = self.coop_auth_field(host, title, key, secret)
        if view in ('create', 'forgot', 'change'):
            self.coop_auth_strength = self.label(host, '', 'small', MUTED)
            self.coop_auth_strength.pack(fill='x', pady=(2, 0))
            self.coop_auth_strength_shown()
        if view == 'code':
            # A read-only entry, not a label, so the code can also be selected and copied by hand.
            code = StringVar(value=self.coop_auth_code)
            self.coop_auth_code_text = Entry(host, textvariable=code, state='readonly', style='body_bold',
                                             width=len(self.coop_auth_code) + 2)
            self.coop_auth_code_text.var = code
            self.coop_auth_code_text.pack(anchor='w', pady=(8, 0))
            self.coop_auth_saved.set(False)
            saved = self.switch(host, self.coop_auth_saved, _('I saved it', 'Я сохранил(а) его'))
            saved.pack(anchor='w', pady=(8, 0))
        buttons = Frame(host)
        buttons.pack(fill='x', pady=(10, 0))
        actions = {
            'sign_in': _('Sign in', 'Войти'), 'create': _('Create account', 'Создать аккаунт'),
            'forgot': _('Set the new password', 'Задать новый пароль'), 'code': _('Continue', 'Продолжить'),
            'signed_in': _('Sign out', 'Выйти'), 'change': _('Change password', 'Сменить пароль'),
        }
        self.coop_auth_action = self.button(buttons, actions[view], self.coop_auth_pressed,
                                            'ghost' if view == 'signed_in' else 'primary', width=230)
        self.coop_auth_action.pack(side='left')
        if view == 'code':
            self.coop_auth_other = self.button(buttons, _('Copy', 'Копировать'), self.coop_auth_copy, width=130)
        elif view == 'sign_in':
            self.coop_auth_other = self.button(buttons, _('Forgot password?', 'Забыли пароль?'),
                                               lambda: self.coop_auth_go('forgot'), width=210)
        elif view == 'signed_in':
            self.coop_auth_other = self.button(buttons, _('Change password', 'Сменить пароль'),
                                               lambda: self.coop_auth_go('change'), width=230)
        elif view in ('forgot', 'change'):
            self.coop_auth_other = self.button(buttons, _('Back', 'Назад'), lambda: self.coop_auth_go(
                'signed_in' if view == 'change' else 'sign_in'), width=120)
        if self.coop_auth_other:
            self.coop_auth_other.pack(side='left', padx=(8, 0))
        self.coop_auth_error = self.label(host, '', 'small', CAUTION, wraplength=600)
        self.coop_auth_error.pack(fill='x', pady=(4, 0))
        self.coop_auth_code_follows()

    def coop_auth_strength_shown(self):
        label = getattr(self, 'coop_auth_strength', None)
        if label is None or not label.winfo_exists():
            return
        key = 'password' if self.coop_auth_view == 'create' else 'new_password'
        typed = self.coop_auth_fields[key].get()
        words = [_('At least 10 characters', 'Не короче 10 символов'), _('Strength: weak', 'Надёжность: слабый'),
                 _('Strength: fair', 'Надёжность: средний'), _('Strength: strong', 'Надёжность: высокая')]
        score = bbport_auth.strength(typed)
        label.configure(text=words[score] if typed else words[0],
                        fg=(CAUTION if score <= 1 else MUTED) if typed else MUTED)

    def coop_auth_code_follows(self):
        if getattr(self, 'coop_auth_view', '') == 'code' and getattr(self, 'coop_auth_action', None) is not None:
            self.coop_auth_action.configure(state='normal' if self.coop_auth_saved.get() else 'disabled')

    def coop_auth_copy(self):
        """Copies the recovery code and says so on the button (Kaniel 2026-11-05: Copy seemed to do nothing)."""
        self.root.clipboard_clear()
        self.root.clipboard_append(self.coop_auth_code)
        # Windows: hand the text to the system clipboard now, not at the next idle moment.
        self.root.update()
        button = self.coop_auth_other
        if button is None:
            return
        button.configure(text=_('Copied', 'Скопировано'))

        def back():
            if button.winfo_exists():
                button.configure(text=_('Copy', 'Копировать'))
        self.root.after(2000, back)

    def coop_auth_pressed(self):
        """The view's main button."""
        if self.coop_auth_busy or self.coop_auth_action is None or not bbport_coop.global_url(self.coop):
            return
        view, url = self.coop_auth_view, bbport_coop.global_url(self.coop)
        self.coop_auth_error.configure(text='')
        if view == 'code':
            if self.coop_auth_saved.get():
                self.coop_auth_code = ''
                self.coop_auth_go('signed_in')
            return
        if view == 'signed_in':
            account, secret = bbport_coop.player_id_for(bbport_coop.played_settings(self.coop), url)
            threading.Thread(target=bbport_auth.sign_out, args=(url, account, secret), daemon=True).start()
            self.coop.update(bbport_coop.signed_out_global(self.coop))
            self.coop_auth_fields['name'].set('')
            self.coop_auth_saved_settings()
            self.coop_auth_go('sign_in')
            return
        field = {key: var.get() for key, var in self.coop_auth_fields.items()}
        name = field['name'].strip() or self.coop.get('global_name', '')
        calls = {
            'sign_in': (bbport_auth.sign_in, (url, name, field['password'])),
            'create': (bbport_auth.sign_up, (url, name, field['password'])),
            'forgot': (bbport_auth.recover, (url, name, field['code'], field['new_password'])),
            'change': (bbport_auth.change_password, (url, name, field['password'], field['new_password'])),
        }
        call, args = calls[view]
        del field, calls
        self.coop_auth_busy = True
        self.coop_auth_action.configure(text=_('Working…', 'Подождите…'), state='disabled')
        bbport_auth.run_thread(call, lambda account, failed: self.ui_calls.put(
            lambda: self.coop_auth_answered(view, account, failed)), *args)
        del args

    def coop_auth_answered(self, view, account, failed):
        self.coop_auth_busy = False
        if failed is not None:
            text = _(failed.text())
            if len(failed.args) > 1:
                text = text.format(failed.args[1])
            self.coop_auth_show_again(text)
            return
        self.coop_auth_clear()
        code = account.pop('recovery_code', '')
        self.coop.update(bbport_coop.signed_in_global(self.coop, account))
        self.coop_auth_saved_settings()
        self.coop_auth_code = code
        self.coop_auth_view = 'code' if code else 'signed_in'
        self.coop_auth_show()

    def coop_auth_show_again(self, error):
        """The same view after a refusal, its fields kept (but the passwords), the reason under it."""
        self.coop_auth_clear('password', 'new_password')
        self.coop_auth_show()
        self.coop_auth_error.configure(text=error)

    def coop_auth_saved_settings(self):
        try:
            bbport_coop.save_settings(PORT_DIR, self.coop)
        except OSError:
            pass
        self.coop_changed_soon()

    def coop_rule_var(self, key):
        """A switch's '1' or '' in the co-op settings (off by default)."""
        v = StringVar(value='1' if self.coop.get(key) == '1' else '')
        v.trace_add('write', lambda *_a: self.coop_changed_soon())
        self.coop_vars[key] = v
        return v

    def coop_rule_switch(self, parent, key, title):
        text = self.coop_rule_var(key)
        on = BooleanVar(value=text.get() == '1')
        on.trace_add('write', lambda *_a: text.set('1' if on.get() else ''))
        text.trace_add('write', lambda *_a: on.get() != (text.get() == '1') and on.set(text.get() == '1'))
        row = self.switch(parent, on, title, 640)
        row.pack(anchor='w', pady=(4, 0))
        return row

    def coop_option(self, parent, mode, value, title, text):
        """One answer of a step: a framed row with a diamond that fills while it is the chosen one; what
        goes with that answer goes in its .extra frame."""
        frame = Frame(parent, look='box')
        gem = Gem(frame, pick=True)
        gem.pack(side='left', anchor='n', padx=(16, 12), pady=(15, 0))
        side = Frame(frame)
        side.pack(side='left', fill='both', expand=True, padx=(0, 16), pady=(12, 12))
        head = self.label(side, title, 'body_bold')
        head.pack(fill='x')
        words = self.flow(side, text, 'small', MUTED)
        words.pack(fill='x', pady=(2, 0))
        frame.extra = Frame(side)
        frame.extra.pack(fill='x')
        for widget in (frame, gem, head, words):
            widget.bind('<Button-1>', lambda _e: mode.set(value))

        def paint(*_a):
            chosen = mode.get() == value
            frame.configure(line='gold' if chosen else '')
            gem.configure(on=chosen)
            head.configure(fg=TEXT if chosen else MUTED)
        mode.trace_add('write', paint)
        paint()
        return frame

    def coop_visible_steps(self):
        """The co-op page's steps: Server and Game (Kaniel 2026-11-11: none for the team's rules)."""
        return [0, 1]

    def coop_go(self, step):
        """Shows a step of the co-op setup; a later one only once the ones before it lack nothing."""
        step = max(0, min(step, self.coop_visible_steps()[-1]))
        if getattr(self, 'coop_change_job', None):
            self.root.after_cancel(self.coop_change_job)
        self.coop_changed()  # what was just typed counts
        if any(at < step for at, _text in self.coop_missing_by_step()):
            return
        self.coop_steps[self.coop_step].grid_forget()
        self.coop_step = step
        self.coop_steps[step].grid(row=self.coop_step_row, column=0, columnspan=2, sticky='we')
        self.coop_show_step()

    def coop_show_step(self):
        """The step bar, Back, and Next or Done, as the current step and what is missing allow."""
        visible = self.coop_visible_steps()
        last = visible[-1]
        step = self.coop_step
        # Kaniel 2026-11-05: the setup's steps (Back, Next) only until it was done once; after that the
        # same pages are plain settings: any tab, and Done on each.
        setup = self.coop_setup_mode()
        # Kaniel 2026-11-11: the team's rules are nowhere in the launcher, on any server.
        if setup:
            intro = _('Set co-op up once, in two steps. Everyone uses this same release; the others see your '
                      'character\'s name. Enemies and travel are the team leader\'s, on the game\'s team screen.',
                      'Настройте кооператив один раз, в два шага. Все используют один релиз; другие видят '
                      'имя вашего персонажа. Враги и путешествия выбирает лидер команды, на экране команды '
                      'в игре.')
        else:
            intro = _('Your co-op settings: pick a tab to change it. Enemies and travel are the team '
                      'leader\'s, on the game\'s team screen.',
                      'Ваши настройки кооператива: выберите вкладку, чтобы изменить. Враги и путешествия '
                      'выбирает лидер команды, на экране команды в игре.')
        self.coop_intro.configure(text=intro)
        missing = self.coop_missing_by_step()
        blocked = min((at for at, _text in missing), default=last + 1)
        self.coop_tabs.greyed = [index for index in visible if index > blocked]
        self.coop_tabs.select(step)
        for widget in (self.coop_back, self.coop_next, self.coop_done, self.coop_missing):
            widget.pack_forget()
        if step and setup:
            self.coop_back.pack(side='left')
        here = [text for at, text in missing if at <= step] if setup else [text for _at, text in missing]
        button = self.coop_done if step == last or not setup else self.coop_next
        button.configure(state='disabled' if here else 'normal')
        button.pack(side='right')
        self.coop_missing.configure(text=_('Still needed: {}', 'Ещё нужно: {}').format(', '.join(here))
                                    if here else '')
        self.coop_missing.pack(side='right', padx=(0, 16))

    def coop_flush(self):
        """Saves a change still waiting for typing to pause (Done or closing the launcher right after typing)."""
        if getattr(self, 'coop_change_job', None):
            self.root.after_cancel(self.coop_change_job)
            self.coop_changed()

    def build_coop_help(self):
        """How the players reach the host, in the co-op card's place (Kaniel 2026-10-21: players got lost at
        the VPN step): the Radmin VPN steps of the website's guide, this PC's VPN address with a button that
        makes it the host's, what to check when nothing connects, and the full guide with pictures."""
        card = self.card(self.coop_help_holder, _('How to connect', 'Как подключиться'), pad=32)
        card.frame.pack_configure(padx=0, pady=0)
        card.columnconfigure(0, minsize=28)  # the steps' numbers
        self.flow(card, _("The host's PC runs the co-op server, so every other player has to reach it. The easy "
                          'way is Radmin VPN: free, no account, no router settings. Each player sets it up once.',
                          'Сервер кооператива работает на ПК хоста, и остальным нужно до него достучаться. Проще '
                          'всего через Radmin VPN: бесплатно, без аккаунта и настроек роутера. Каждый настраивает '
                          'его один раз.'), 'body', MUTED).grid(
            row=1, column=0, columnspan=2, sticky='we', pady=(6, 4))
        steps = [
            _('Everyone: install Radmin VPN, open it and turn it on with the power button at the top.',
              'Все: установите Radmin VPN, откройте его и включите кнопкой питания вверху.'),
            _('The host: Network → Create a new network. Pick a name nobody else uses and a password, and '
              'send both to the others.',
              'Хост: «Сеть» → «Создать сеть». Придумайте редкое имя и пароль и отправьте их остальным.'),
            _('Everyone else: Network → Join an existing network, with that name and password.',
              'Остальные: «Сеть» → «Присоединиться к сети» с этим именем и паролем.'),
            _("Everyone, the host too, types the host's Radmin address (it starts with 26.) into Host's IP "
              'address. In Radmin VPN, right-click the host → Copy IP address.',
              'Все, и хост тоже, вписывают Radmin-адрес хоста (начинается с 26.) в «IP хоста». В Radmin VPN: '
              'правый клик по хосту → «Копировать IP-адрес».'),
            _('The host presses Start server (bottom left), then PLAY. Windows asks once to let co-op through its '
              'firewall: allow it.',
              'Хост нажимает «Запустить сервер» (внизу слева), затем «Играть». Windows один раз спросит про '
              'брандмауэр: разрешите.'),
        ]
        for number, text in enumerate(steps, 1):
            row = self.next_row(card)
            self.label(card, f'{number}.', 'body_bold', GOLD).grid(row=row, column=0, sticky='nw', pady=(8, 0))
            self.flow(card, text).grid(row=row, column=1, sticky='we', pady=(8, 0))
        mine = Frame(card)
        mine.grid(row=self.next_row(card), column=0, columnspan=2, sticky='we', pady=(14, 0))
        self.coop_help_address = self.label(mine, '', 'body', TEXT)
        self.coop_help_address.pack(side='left')
        self.coop_help_use = self.button(mine, _("I'm the host: use it", 'Я хост: подставить'), self.coop_use_own_vpn)
        # Without a VPN: Start server asked the router to open the ports (bbport_upnp, Kaniel 2026-10-21).
        internet = Frame(card)
        internet.grid(row=self.next_row(card), column=0, columnspan=2, sticky='we', pady=(8, 0))
        self.coop_help_public = self.flow(internet, '', 'body', MUTED)
        self.coop_help_public.pack(side='left', fill='x', expand=True)
        self.coop_help_copy = self.button(internet, _('Copy', 'Копировать'), self.coop_copy_public)
        # Kaniel 2026-10-21 asked for a UPnP button: the same ask as Start server makes, by hand.
        self.coop_help_router = self.button(internet, _('Open ports (UPnP)', 'Открыть порты (UPnP)'),
                                            self.coop_router_pressed)
        self.flow(card, _("Still no connection? Turn other VPNs such as NordVPN off, check that the host has a "
                          "green dot in Radmin VPN, and that every PC has the host's 26. address.",
                          'Всё равно не подключается? Выключите другие VPN, например NordVPN, проверьте, что у '
                          'хоста зелёная точка в Radmin VPN и что на каждом ПК вписан 26.-адрес хоста.'),
                  'small', MUTED).grid(row=self.next_row(card), column=0, columnspan=2, sticky='we', pady=(14, 0))
        buttons = Frame(card)
        buttons.grid(row=self.next_row(card), column=0, columnspan=2, sticky='we', pady=(20, 0))
        self.button(buttons, _('Get Radmin VPN', 'Скачать Radmin VPN'),
                    lambda: webbrowser.open(RADMIN_DOWNLOAD)).pack(side='left')
        self.button(buttons, _('Full guide with pictures', 'Подробная инструкция с картинками'),
                    lambda: webbrowser.open(RADMIN_GUIDE)).pack(side='left', padx=(8, 0))
        self.button(buttons, _('Back', 'Назад'), self.close_coop_help, 'primary', width=150).pack(side='right')
        return card.frame

    def open_coop_help(self):
        if self.coop_help is None:
            self.coop_help = self.build_coop_help()
        self.coop_help_refresh()
        self.coop_card.pack_forget()
        self.coop_help.pack(fill='x')

    def close_coop_help(self):
        self.coop_help.pack_forget()
        self.coop_card.pack(fill='x')

    def coop_help_refresh(self):
        """This PC's VPN address (looked up each time the help opens: Radmin VPN may have just been turned on)."""
        found = bbport_coop.vpn_addresses()
        self.coop_own_vpn = found[0][1] if found else ''
        self.coop_help_refresh_public()
        if found:
            self.coop_help_address.configure(text=_("This PC's {} address: {}", 'Адрес этого ПК в {}: {}').format(
                *found[0]), fg=TEXT)
            if self.coop_vars['host_ip'].get().strip() == self.coop_own_vpn:
                self.coop_help_use.pack_forget()
            else:
                self.coop_help_use.pack(side='left', padx=(12, 0))
        else:
            self.coop_help_address.configure(text=_('No Radmin VPN address on this PC yet: install it and turn it on.',
                                                    'На этом ПК пока нет адреса Radmin VPN: установите и включите его.'),
                                             fg=CAUTION)
            self.coop_help_use.pack_forget()

    def coop_help_refresh_public(self):
        """The internet address Start server got from the router, or how to get one."""
        upnp = getattr(self, 'coop_upnp', None) or {}
        if upnp.get('state') == 'open':
            self.coop_help_public.configure(text=_('Without a VPN, friends type your internet address: {}',
                                                   'Без VPN друзья вписывают ваш интернет-адрес: {}').format(
                upnp['public']), fg=TEXT)
            self.coop_help_copy.pack(side='left', padx=(12, 0))
            self.coop_help_router.pack_forget()
            return
        if getattr(self, 'coop_upnp_asking', False):
            self.coop_help_public.configure(text=_('Asking your router…', 'Спрашиваем роутер…'), fg=MUTED)
        elif upnp.get('said'):
            self.coop_help_public.configure(text=upnp['said'], fg=CAUTION)
        else:
            self.coop_help_public.configure(
                text=_('No VPN? The host can ask their router to open the co-op ports (UPnP) with this button. '
                       'Start server does it too.',
                       'Без VPN? Хост может попросить роутер открыть порты кооператива (UPnP) этой кнопкой. '
                       '«Запустить сервер» тоже это делает.'), fg=MUTED)
        self.coop_help_copy.pack_forget()
        self.coop_help_router.pack(side='left', padx=(12, 0))

    def coop_router_pressed(self):
        """The UPnP button: asks the router off the window's thread and shows the answer in the help."""
        if getattr(self, 'coop_upnp_asking', False):
            return
        self.coop_upnp_asking = True
        self.coop_help_refresh_public()

        def work():
            try:
                said = self.coop_open_router()
            finally:
                self.coop_upnp_asking = False
            self.ui_calls.put(self.coop_help_refresh_public)
            self.coop_say(said, OK if (self.coop_upnp or {}).get('state') == 'open' else MUTED)
        threading.Thread(target=work, daemon=True).start()

    def coop_copy_public(self):
        upnp = getattr(self, 'coop_upnp', None) or {}
        if upnp.get('public'):
            self.root.clipboard_clear()
            self.root.clipboard_append(upnp['public'])

    def coop_use_own_vpn(self):
        if self.coop_own_vpn:
            self.coop_vars['host_ip'].set(self.coop_own_vpn)
            self.coop_help_refresh()

    def coop_ready(self):
        """What the co-op settings still lack (the window's words), [] when PLAY can start."""
        return [text for _step, text in self.coop_missing_by_step()]

    def coop_missing_by_step(self):
        """(step, what) of each thing the co-op settings lack: the step of the setup that asks for it."""
        missing = []
        on_global = self.coop.get('server_type') == 'global'
        if on_global and not bbport_coop.is_signed_in_global(self.coop):
            # No public server yet: nothing to sign in to, Local is the way meanwhile.
            missing.append((0, _('Sign in to the public server', 'Вход на публичный сервер')
                            if bbport_coop.global_url(self.coop) else
                            _('Local (the public server is not open yet)',
                              'Локальный (публичный сервер ещё не открыт)')))
        if not self.coop_game_folder():
            missing.append((1, _('the game folder', 'папка игры')))
        if not on_global and not bbport_coop.valid_host(self.coop.get('host_ip', '')):
            missing.append((1, _("the host's IP", 'IP хоста')))
        return missing

    def open_coop(self, required=False):
        self.coop_required = required
        if self.coop_help is not None and self.coop_help.winfo_manager():
            self.close_coop_help()
        self.coop_cover.place(x=0, y=0, relwidth=1, relheight=1)
        self.coop_cover.lift()
        self.coop_go(0)
        if getattr(self, 'public_offer', None) is not None:
            self.public_offer.lift()  # the question stays on top until it is answered

    def close_coop(self):
        self.coop_flush()
        if self.coop_ready():
            return
        self.coop['confirmed'] = '1'
        try:
            bbport_coop.save_settings(PORT_DIR, self.coop)
        except OSError:
            pass
        self.coop_required = False
        self.coop_cover.place_forget()
        self.refresh_status()

    def coop_setup_mode(self):
        """The co-op page is the step-by-step setup until it was done once (Done saved 'confirmed')."""
        return self.coop.get('confirmed') != '1'

    def coop_needs_setup(self):
        """At the start: the co-op settings open by themselves until they were done once and still hold."""
        return COOP_INSTALL and (self.coop.get('confirmed') != '1' or bool(self.coop_ready()))

    def coop_game_folder(self):
        """The game folder the co-op card names (None when none is set: the folder the launcher runs
        from is its install folder, which a lookup would walk three levels deep on every refresh)."""
        folder = (getattr(self, 'coop', None) or {}).get('game', '')
        if not folder:
            return None
        cached = getattr(self, 'coop_found', None)
        if cached and cached[0] == folder and time.monotonic() - cached[1] < 1.0:
            return cached[2]
        found = bbport_coop.find_game_folder(folder)
        self.coop_found = (folder, time.monotonic(), found)
        return found

    def coop_changed_soon(self):
        """A co-op setting changed (a key typed): the settings file, the game line, the status and
        the banner art follow once typing pauses for 250 ms, not for every key (each round looked the
        game up several times and redrew the art: the launcher lagged, 2026-10-15)."""
        if getattr(self, 'coop_change_job', None):
            self.root.after_cancel(self.coop_change_job)
        self.coop_change_job = self.root.after(250, self.coop_changed)

    def coop_changed(self):
        self.coop_change_job = None
        if not hasattr(self, 'coop_done'):
            return
        for key, v in self.coop_vars.items():
            self.coop[key] = v.get().strip()
        # The map's page names the game folder too: it asks again when the folder changes.
        if getattr(self, 'map_game_seen', None) != self.coop.get('game'):
            self.map_game_seen = self.coop.get('game')
            self.refresh_map()
        try:
            bbport_coop.save_settings(PORT_DIR, self.coop)
        except OSError:
            pass
        on_global = self.coop.get('server_type') == 'global'
        self.coop['role'] = 'host' if not on_global and bbport_coop.is_this_pc(self.coop.get('host_ip', '')) else 'guest'
        # The host's address is Local's; Global's comes with the launcher.
        if on_global:
            self.coop_host_cell.grid_remove()
        else:
            self.coop_host_cell.grid()
        self.coop_server_row_follows()
        if not self.coop_searching:
            self.coop_show_game()
        self.coop_show_step()
        if hasattr(self, 'checks'):
            self.refresh_status()
            self.refresh_game_line()

    def coop_server_row_follows(self):
        """Start server and Stop server are a Local host's: on the public server nobody runs one (Kaniel
        2026-11-06), so the bottom bar shows them only while Local is chosen."""
        row = getattr(self, 'server_row', None)
        if row is None:
            return
        if self.coop.get('server_type') == 'global':
            row.pack_forget()
        elif not row.winfo_manager():
            row.pack(side='left', padx=(14, 0))

    # --- the public server, offered once to every player (Kaniel 2026-11-06) ----------------------

    def coop_offer_public(self):
        """Once per install: a player not on the public server is asked to make it their default. Yes picks
        Global and opens the co-op settings on its sign-in; Keep Local leaves everything as it was. Either
        answer is kept ('public_asked'), so the question never comes back; Co-op settings still switch."""
        if (not COOP_INSTALL or self.coop.get('server_type') == 'global' or self.coop.get('public_asked') == '1'
                or not bbport_coop.global_url(self.coop)):
            return None
        cover = self.public_offer = Frame(self.root, look='cover')
        holder = Frame(cover)
        holder.place(relx=0.5, rely=0.45, anchor='center', width=640)
        card = self.card(holder, _('Play on the public server?'), pad=32)
        card.frame.pack_configure(padx=0, pady=0)
        host = urllib.parse.urlsplit(bbport_coop.global_url(self.coop)).hostname or ''
        self.label(card, _('The public server {} is open: hunters from everywhere, quick match, and your account on '
                           'any PC. Nobody has to start a server or share an IP address. Make it your default? You '
                           'can switch back to Local at any time in the Co-op settings.').format(host),
                   'body', MUTED, wraplength=560).grid(
            row=1, column=0, columnspan=2, sticky='w', pady=(6, 20))
        buttons = Frame(card)
        buttons.grid(row=2, column=0, columnspan=2, sticky='e')
        self.public_keep = self.button(buttons, _('Keep Local'), lambda: self.coop_answer_public(False))
        self.public_keep.pack(side='right')
        self.public_switch = self.button(buttons, _('Switch to the public server'),
                                         lambda: self.coop_answer_public(True), 'primary')
        self.public_switch.pack(side='right', padx=(0, 10))
        cover.place(x=0, y=0, relwidth=1, relheight=1)
        cover.lift()
        return cover

    def coop_answer_public(self, switch):
        cover = getattr(self, 'public_offer', None)
        if cover is None:
            return
        self.public_offer = None
        cover.destroy()
        self.coop['public_asked'] = '1'
        if switch:
            self.coop['server_type'] = 'global'
            if 'server_type' in getattr(self, 'coop_vars', {}):
                self.coop_vars['server_type'].set('global')  # the setup follows (coop_auth_follows)
        try:
            bbport_coop.save_settings(PORT_DIR, self.coop)
        except OSError:
            pass
        if switch:
            self.coop_changed()
            self.open_coop(required=bool(self.coop_ready()))  # the first tab: sign in or make an account
        if hasattr(self, 'checks'):
            self.refresh_status()

    def coop_game_info(self):
        """(title, version) of the co-op card's game as co-op runs it: 01.09 when the update is next to it."""
        game = self.coop_game_folder()
        if not game:
            return None
        title, version = bbport_coop.game_version(game) or ('CUSA03173', '?')
        if version != bbport_coop.GAME_VERSION and bbport_coop.update_folder(game):
            version = bbport_coop.GAME_VERSION
        return title, version

    def coop_show_game(self):
        folder = self.coop.get('game', '')
        game = self.coop_game_folder()
        if not game:
            self.coop_game_line.set('⚠ ' + (_('No game there: Browse, Find it for me, or Install from PKG.',
                                               'Игры там нет: Обзор, Найти автоматически или Установить из PKG.')
                                             if folder else _('Choose your Bloodborne folder.',
                                                              'Выберите папку Bloodborne.')))
            return
        title, version = bbport_coop.game_version(game) or ('?', '?')
        if version == bbport_coop.GAME_VERSION:
            self.coop_game_line.set('✓ ' + _('{} · version {} · {}', '{} · версия {} · {}').format(title, version, game))
        elif bbport_coop.update_folder(game):
            self.coop_game_line.set('✓ ' + _('{} · version {} with the 1.09 update next to it · {}',
                                             '{} · версия {} с обновлением 1.09 рядом · {}').format(title, version, game))
        else:
            self.coop_game_line.set('✗ ' + _('{} · version {}: co-op needs 1.09. Put the update folder next to the game '
                                             '({}-patch), or install both from your .pkg files.',
                                             '{} · версия {}: нужна 1.09. Положите папку обновления рядом ({}-patch) '
                                             'или установите обе из .pkg.').format(title, version, title))

    def coop_browse(self):
        chosen = self.filedialog.askdirectory(title=_('Choose your Bloodborne folder', 'Выберите папку Bloodborne'),
                                              initialdir=self.coop.get('game') or str(PORT_DIR))
        if not chosen:
            return
        found = bbport_coop.find_game_folder(chosen)
        if found:
            self.coop_vars['game'].set(str(found))
        else:
            self.coop_search(chosen)

    def coop_search(self, near, quiet=False):
        """Looks for the game in the background: near a folder the player picked first, then around the
        install, in the usual folders and on the drives."""
        self.coop_game_line.set(_('Looking for Bloodborne on this PC…', 'Поиск Bloodborne на этом ПК…'), busy=True)
        self.coop_searching = True

        def work():
            found = bbport_coop.search_game(PORT_DIR, near=near)

            def done():
                self.coop_searching = False
                if found:
                    self.coop_vars['game'].set(str(found))
                    return
                self.coop_show_game()
                if not quiet:
                    self.coop_game_line.set('⚠ ' + _('Bloodborne was not found. Choose the folder with eboot.bin, or '
                                                     'install the game from your .pkg files.',
                                                     'Bloodborne не найдена. Выберите папку с eboot.bin или '
                                                     'установите игру из .pkg.'))
            self.ui_calls.put(done)
        threading.Thread(target=work, daemon=True).start()

    def coop_import_saves(self):
        chosen = self.filedialog.askdirectory(title=_('Choose the folder with your saves',
                                                      'Выберите папку с сохранениями'))
        if not chosen:
            return
        try:
            copied = bbport_coop.import_saves(PORT_DIR, chosen)
        except OSError as error:
            self.messagebox.showerror('Bloodborne', str(error))
            return
        if copied:
            self.messagebox.showinfo('Bloodborne', _('Copied your saves from {}.',
                                                     'Сохранения скопированы из {}.').format(copied))
        else:
            self.messagebox.showwarning('Bloodborne', _("No saves there: choose a folder holding a CUSA... folder of "
                                                        "saves, a shadPS4 'user' folder or an older co-op folder.",
                                                        'Сохранений нет: выберите папку с папкой CUSA..., папку '
                                                        "shadPS4 'user' или старую папку кооператива."))

    def save_backup_line(self, backup, now=None):
        """A backup's line in Restore saves: when, how long ago, and who made it."""
        made = time.mktime(backup['when'])
        minutes = max(0, int(((now or time.time()) - made) // 60))
        if minutes < 120:
            ago = _('{} min ago').format(minutes)
        elif minutes < 48 * 60:
            ago = _('{} h ago').format(minutes // 60)
        else:
            ago = _('{} days ago').format(minutes // (24 * 60))
        if not backup['launcher']:
            kind = _('While playing')
        elif backup['note'].startswith('before restoring'):
            kind = _('Before a restore')
        else:
            kind = _('Before PLAY')
        return f"{time.strftime('%Y-%m-%d %H:%M', backup['when'])}   ·   {ago}   ·   {kind}"

    def open_save_backups(self):
        """Restore saves (Kaniel 2026-10-25): the backups in user\\save-backups, newest first; the chosen one
        goes back as the saves, after the saves as they are are copied (bbport_coop.restore_saves)."""
        win = Toplevel(self.root)
        body = Frame(win)
        body.pack(fill='both', expand=True, padx=26, pady=22)
        self.label(body, _('Restore saves'), 'h2').pack(anchor='w')
        self.label(body, _('While you play, the game copies your saves every 10 minutes and keeps the newest 20; the '
                           'launcher copies them before each PLAY and keeps the last 10. Restoring puts the chosen '
                           'copy back for every character on this PC. Your saves as they are now are copied first, so '
                           'you can come back to them.'), 'small', MUTED, wraplength=620).pack(anchor='w', pady=(4, 14))
        listing = Listbox(body, height=10)
        listing.pack(fill='both', expand=True)
        note = self.label(body, '', 'small', MUTED, wraplength=620)
        note.pack(anchor='w', pady=(10, 0))
        backups = []

        def fill():
            backups[:] = bbport_coop.save_backups(PORT_DIR)
            listing.delete(0, 'end')
            for backup in backups:
                listing.insert('end', '  ' + self.save_backup_line(backup))
            if backups:
                listing.selection_set(0)
            else:
                note.configure(text=_('No backups yet: the first one is made when you press PLAY.'), fg=MUTED)
            picked()

        def picked(*_args):
            restore.configure(state='normal' if backups and listing.curselection() else 'disabled')

        def go():
            if self.process or getattr(self, 'coop_busy', False):
                note.configure(text=_('Close the game first.'), fg=BAD)
                return
            backup = backups[listing.curselection()[0]]
            when = time.strftime('%Y-%m-%d %H:%M', backup['when'])
            if not self.messagebox.askyesno('Bloodborne', _('Put back the saves of {}? Your saves as they are now are '
                                                            'copied first.').format(when), parent=win):
                return
            try:
                bbport_coop.restore_saves(PORT_DIR, backup['name'])
            except (OSError, ValueError) as error:
                note.configure(text=_('Could not restore: {}').format(error), fg=BAD)
                return
            fill()
            note.configure(text=_('Your saves are back as they were at {}.').format(when), fg=OK)

        listing.bind('<<ListboxSelect>>', picked)
        foot = Frame(body)
        foot.pack(fill='x', pady=(18, 0))
        restore = self.button(foot, _('Restore'), go, 'primary')
        restore.pack(side='right')
        self.button(foot, _('Close', 'Закрыть'), win.destroy).pack(side='right', padx=(0, 8))
        self.button(foot, _('Open folder', 'Открыть папку'),
                    lambda: os.startfile(str(bbport_coop.save_backup_folder(PORT_DIR)))).pack(side='left')
        win.parts = {'listing': listing, 'restore': restore, 'note': note, 'backups': backups}
        fill()
        self.save_backups_dialog = win
        return win

    def coop_say(self, text, color=GOLD):
        self.ui_calls.put(lambda: self.status.configure(text=text, fg=color))

    def coop_start_servers(self):
        if not bbport_coop.valid_ip(self.coop.get('host_ip', '')):
            self.messagebox.showerror('Bloodborne', _("Type the host's IP address first (yours, as the guests reach you).",
                                                      'Сначала введите IP хоста (ваш, по которому вас видят гости).'))
            return
        if not bbport_coop.is_this_pc(self.coop['host_ip']):
            self.messagebox.showerror('Bloodborne', _("The host's IP is not an address of this PC: to host, type your "
                                                      'own (the one the others reach you at).',
                                                      'IP хоста — не адрес этого ПК: чтобы стать хостом, введите '
                                                      'свой (по которому вас видят другие).'))
            return
        self.coop_server_line.configure(text=_('Starting…', 'Запуск…'), fg=MUTED)
        host_ip = self.coop['host_ip']
        self.server_starting = True
        self.show_server_button(True)

        def work():
            try:
                self.coop_firewall()
                said = bbport_coop.start_servers(PORT_DIR, host_ip)
            except Exception as error:  # noqa: BLE001 - 2026-11-05: an error left the line on Starting… for good
                import traceback
                traceback.print_exc()
                said = [_('Start server stopped on an unexpected error: {}', 'Запуск сервера остановлен ошибкой: {}'
                          ).format(f'{type(error).__name__}: {error}')]
            finally:
                self.server_starting = False
            state = bbport_coop.server_state()
            running = state != 'stopped'
            text, color = {'running': (_('Running', 'Работает'), OK),
                           'no_backend': (_(bbport_coop.NO_BACKEND_TEXT), CAUTION)}.get(
                state, (_('Not running', 'Не работает'), BAD))
            self.ui_calls.put(lambda: self.coop_server_line.configure(text=text, fg=color))
            said = [_(line) for line in said]
            if running and bbport_coop.wants_router(host_ip):
                said.append(self.coop_open_router())
            if said:
                self.coop_say(' '.join(said), MUTED)
        threading.Thread(target=work, daemon=True).start()

    def coop_open_router(self):
        """Off the window's thread: asks the router to forward the host's ports (UPnP) and says what came of
        it. On a VPN address the friends come over the VPN and the router is left alone."""
        try:
            result = bbport_upnp.open_ports()
        except Exception as error:  # a broken router answer must never stop the server from hosting
            result = {'state': 'none', 'public': '', 'local': '', 'failed': [], 'error': str(error)}
        self.coop_upnp = result
        said = self.coop_router_said(result)
        result['said'] = said
        if self.coop_help is not None:
            self.ui_calls.put(self.coop_help_refresh_public)
        return said

    def coop_router_said(self, result):
        state = result['state']
        if state == 'open':
            return _('Your router opened the co-op ports. Friends without a VPN type your internet address: {}',
                     'Роутер открыл порты кооператива. Друзья без VPN вписывают ваш интернет-адрес: {}').format(
                result['public'])
        if state == 'cgnat':
            return _("Your connection has no internet address of its own (carrier-grade NAT), so the router can't "
                     'open ports: friends need Radmin VPN.',
                     'У вашего подключения нет своего интернет-адреса (NAT провайдера), роутер не может открыть '
                     'порты: друзьям нужен Radmin VPN.')
        if state == 'refused':
            return _('Your router refused to open {}: friends need Radmin VPN, or forward the ports by hand.',
                     'Роутер не открыл {}: друзьям нужен Radmin VPN или ручной проброс портов.').format(
                ', '.join(result['failed']) or '?')
        return _('No router answered the automatic port opening (UPnP is off or missing): friends need Radmin '
                 'VPN, or forward the ports by hand.',
                 'Роутер не ответил на автоматическое открытие портов (UPnP выключен или его нет): друзьям нужен '
                 'Radmin VPN или ручной проброс портов.')

    def coop_stop_servers(self):
        def work():
            if bbport_coop.wants_router(self.coop.get('host_ip', '')) or \
                    (getattr(self, 'coop_upnp', None) or {}).get('state') == 'open':
                try:
                    bbport_upnp.close_ports()
                except Exception:  # the forwards stay until the next Stop; the server stops regardless
                    pass
                self.coop_upnp = None
                if self.coop_help is not None:
                    self.ui_calls.put(self.coop_help_refresh_public)
            stopped = bbport_coop.stop_servers(PORT_DIR)
            self.ui_calls.put(lambda: self.show_server_button(False))
            self.ui_calls.put(lambda: self.coop_server_line.configure(
                text=_('Stopped ({})', 'Остановлен ({})').format(stopped), fg=MUTED))
        threading.Thread(target=work, daemon=True).start()

    def coop_watch_server(self):
        """Every few seconds the server line says whether this PC's co-op server runs (Reddit 2026-10-21: it
        stayed empty while the server ran)."""
        if not self.server_checking and not self.server_starting:
            self.server_checking = True
            threading.Thread(target=self.coop_check_server, daemon=True).start()
        self.root.after(SERVER_CHECK_MS, self.coop_watch_server)

    def coop_check_server(self):
        try:
            state = bbport_coop.server_state()
            if state == 'running':
                text, color = _('Running', 'Работает'), OK
            elif state == 'no_backend':
                text, color = _(bbport_coop.NO_BACKEND_TEXT), CAUTION
            elif bbport_coop.is_this_pc(self.coop.get('host_ip', '')):
                text, color = _('Not running: press Start server to host',
                                'Не работает: чтобы стать хостом, нажмите «Запустить сервер»'), CAUTION
            else:
                text, color = '', MUTED  # a guest's server is the host's
            if not self.server_starting:
                self.ui_calls.put(lambda: self.coop_server_line.configure(text=text, fg=color))
                self.ui_calls.put(lambda: self.show_server_button(state != 'stopped'))
        finally:
            self.server_checking = False

    def coop_firewall(self):
        """This install's firewall rules, asking Windows for them (one UAC prompt) when they are missing."""
        host = bbport_coop.is_this_pc(self.coop.get('host_ip', ''))
        if bbport_coop.firewall_ready(PORT_DIR, host):
            return True
        self.coop_say(_('Windows asks to let co-op through its firewall…', 'Windows спрашивает разрешение брандмауэра…'))
        if not bbport_coop.allow_through_firewall(PORT_DIR, host):
            return False
        for _i in range(20):
            time.sleep(0.5)
            if bbport_coop.firewall_ready(PORT_DIR, host):
                return True
        return False

    def play_coop(self):
        if self.coop_busy:
            return
        self.coop_changed()
        if bbport_coop.missing(self.coop) or self.coop_ready():
            self.open_coop(required=True)
            return
        self.collect()
        self.coop_busy = True
        self.coop_id_tries = 0  # new ids made after the server refused this one's address (coop_watch_line)
        self.play_button.configure(state='disabled')
        self.set_running(False, preparing=True)
        threading.Thread(target=self.coop_prepare_and_play,
                         args=(dict(bbport_coop.played_settings(self.coop)),), daemon=True).start()

    def coop_prepare_and_play(self, settings):
        """Off the window's thread: the firewall and the game folder; then the game starts on the window's
        thread. The host's server is not started here: only Start server starts it (Kaniel 2026-10-21)."""
        failed, note, root = None, '', None
        try:
            self.coop_firewall()
            # Kaniel 2026-10-25: the saves as this session finds them, to come back to (Restore saves).
            try:
                bbport_coop.back_up_saves(PORT_DIR, 'before PLAY')
            except OSError:
                pass  # a full disk or a locked file costs this one copy, not the game
            # No account step (phase 11): the host's server makes the player's account at its first
            # sign-in, and the game's team screen says when it cannot reach the server.
            def prepared(key):
                self.coop['prepared'] = key
                bbport_coop.save_settings(PORT_DIR, self.coop)
            # The same steps Bloodborne.exe and a Steam shortcut take (play_coop_without_window).
            settings, root, note = bbport_coop.launch_settings(
                PORT_DIR, settings, say=lambda text: self.coop_say(_(text)), on_prepared=prepared)
        except bbport_coop.UnknownServer as error:
            failed = _(bbport_coop.UNKNOWN_SERVER_TEXT).format(error.host)
        except (RuntimeError, OSError, ValueError) as error:
            failed = str(error)
        except Exception as error:  # noqa: BLE001 - 2026-11-05: any other error left PLAY spinning for good
            import traceback
            traceback.print_exc()  # launcher-errors.txt
            failed = _('PLAY stopped on an unexpected error: {}. Press Support bundle and send the zip.',
                       'PLAY остановился из-за непредвиденной ошибки: {}. Нажмите «Пакет для поддержки» и '
                       'отправьте архив.').format(f'{type(error).__name__}: {error}')
        self.ui_calls.put(lambda: self.coop_start_game(settings, root, failed, note))

    def coop_start_game(self, settings, root, failed, note):
        self.coop_busy = False
        self.play_button.configure(state='normal')
        if failed:
            self.set_running(False)
            self.status.configure(text=_('Co-op could not start.', 'Кооператив не запустился.'), fg=BAD)
            self.messagebox.showerror('Bloodborne', failed)
            return
        playing = (dict(settings), root)
        log_path = bbport_coop.rotate_logs(PORT_DIR)
        # Phase 11: a crash's dump and logs go to the host's server by themselves, alongside.
        threading.Thread(target=bbport_coop.send_reports, args=(PORT_DIR, dict(settings)),
                         daemon=True).start()
        settings = dict(settings, unlocked_fps='1' if bbport_coop.unlocked_fps(self.app.get('fps_mode')) else '')
        env = bbport_coop.game_environment(game_environment(self.app), settings, PORT_DIR, root)
        self.set_log('')
        if note:
            self.append(note + '\n')
        try:
            self.process = start_game(run_command(), env, log_path)
        except OSError as error:
            self.set_running(False)
            self.status.configure(text=_('Could not start: {}', 'Не удалось запустить: {}').format(error), fg=BAD)
            self.process = None
            return
        self.job = GameJob(self.process)
        self.coop_playing = playing
        threading.Thread(target=self.read_output, args=(self.process, self.job, log_path), daemon=True).start()
        self.set_running(True, preparing=True)
        self.status.configure(text=_('Preparing the game; it opens in its own window…',
                                     'Подготовка игры; она откроется в своём окне…'), fg=GOLD)

    def coop_watch_line(self, line):
        """A line of the co-op game's log. A server refuses a new id whose virtual address another account
        has (docs/HOSTED_SERVER.md): the launcher then makes a new id for that server, saves it and starts the
        game again, NEW_ID_TRIES times; after that it stops the game and the status line says why."""
        if not getattr(self, 'coop_playing', None) or getattr(self, 'coop_new_id', None):
            return
        # Link version 4: the key the game trusted at its first link with this server is kept for it.
        key = bbport_coop.learned_key(line)
        if key:
            learned = bbport_coop.learn_link_key(self.coop, self.coop_playing[0]['server'], key)
            if learned is None:
                return
            self.coop = learned
            try:
                bbport_coop.save_settings(PORT_DIR, self.coop)
            except OSError:
                pass
            return
        if bbport_coop.other_key(line):
            self.status.configure(text=_(bbport_coop.OTHER_KEY_TEXT), fg=BAD)
            return
        # Global: no new id without a sign-in, and no other id to try.
        if bbport_coop.needs_sign_in(line):
            # An old or signed-out secret: forgotten, so the first step asks for the sign-in again.
            self.coop.update(bbport_coop.signed_out_global(self.coop))
            if getattr(self, 'coop_auth_host', None) is not None and self.coop_auth_host.winfo_exists():
                self.coop_auth_view = 'sign_in'
                self.coop_auth_show()
            self.coop_auth_saved_settings()
            self.status.configure(text=_('Sign in again (Co-op settings, the first step).',
                                         'Войдите снова (настройки кооператива, первый шаг).'), fg=BAD)
            self.coop_new_id = 'give_up_account'
            if self.job:
                self.job.terminate()
            return
        tries = getattr(self, 'coop_id_tries', 0)
        what = bbport_coop.id_retry(line, tries)
        if what is None:
            # Any other refusal: the server's own reason stays in the status line (the game's team
            # screen has one short line of it, gone with the window).
            reason = bbport_coop.refusal_reason(line)
            if reason:
                self.status.configure(text=_(bbport_coop.REFUSED_TEXT).format(reason), fg=BAD)
            return
        if what == 'retry':
            self.coop_id_tries = tries + 1
            # For this server only: the friends' home hosts keep the player's one id (and its worlds).
            self.coop['server_ids'] = bbport_coop.with_server_id(self.coop, self.coop_playing[0]['server'])['server_ids']
            try:
                bbport_coop.save_settings(PORT_DIR, self.coop)
            except OSError:
                pass
            self.status.configure(text=_(bbport_coop.NEW_ID_TEXT), fg=GOLD)
        else:
            self.status.configure(text=_(bbport_coop.NEW_ID_FAILED_TEXT).format(tries), fg=BAD)
        self.coop_new_id = what
        if self.job:
            self.job.terminate()

    def coop_game_ended(self):
        """The co-op game ended: started again with the new id coop_watch_line made, or the status line
        keeps saying why it was stopped."""
        what, self.coop_new_id = getattr(self, 'coop_new_id', None), None
        playing, self.coop_playing = getattr(self, 'coop_playing', None), None
        if what == 'retry' and playing:
            settings, root = playing
            account, secret = bbport_coop.player_id_for(self.coop, settings['server'])
            self.coop_start_game(dict(settings, account=account, password=secret), root, None, '')
        elif what == 'give_up_account':
            pass  # the status line already says why (coop_watch_line)
        elif what == 'give_up':
            self.status.configure(text=_(bbport_coop.NEW_ID_FAILED_TEXT).format(getattr(self, 'coop_id_tries', 0)),
                                  fg=BAD)

    def browse_game(self, var):
        chosen = self.filedialog.askdirectory(title=_('Choose the folder with eboot.bin', 'Выберите папку с eboot.bin'),
                                              initialdir=var.get() or str(PORT_DIR))
        if chosen:
            var.set(str(Path(chosen)))

    def refresh_game_line(self):
        """The game line under the title, for the selected game folder."""
        folder = Path(self.var('game_dir', 'app').get() or '.')
        info = self.coop_game_info() if COOP_INSTALL else game_info(folder)
        self.side.set_game(_('CUSA03173 · game version {}', 'CUSA03173 · версия игры {}').format(info[1]) if info
                           else _('Game folder not set', 'Папка игры не выбрана'))

    def build_graphics(self):
        page = self.scrolled_page('graphics', _('Graphics', 'Графика'),
                                  _('Stored in bbport.ini; the in-game menu (Insert or L3+R3) changes the same values.',
                                    'Хранится в bbport.ini; в игре меняется через меню (Insert или L3+R3).'))
        f = self.card(page, _('Upscaling', 'Апскейлинг'))
        self.row(f, _('Upscaler', 'Апскейлер'), self.upscaler_choice(f),
                 _("Temporal upscaling with the game's own motion vectors. FSR 4 needs its assets (below) and "
                   'a GPU with INT8 dot products; otherwise the game falls back to FSR 3.1 by itself.',
                   'Временной апскейлинг с векторами движения игры. FSR 4 нужны ассеты (ниже) и GPU с INT8; '
                   'иначе игра сама переключится на FSR 3.1.'))
        self.row(f, _('Quality preset', 'Пресет'), self.choice(f, 'preset', 'ini', PRESETS),
                 _('Render scale per axis: Quality renders at 1/1.5 of the output size.',
                   'Масштаб рендера по каждой оси: Quality рисует в 1/1.5 размера вывода.'))
        self.row(f, _('Output resolution', 'Разрешение вывода'),
                 self.choice(f, 'output_res', 'ini', self.output_options()),
                 _("What the upscaler produces; the HUD is drawn at this size too. The monitor's own "
                   'resolutions, ultrawide ones too; exclusive fullscreen switches the monitor to it.',
                   'Что выдаёт апскейлер; интерфейс рисуется в этом же размере. Разрешения самого '
                   'монитора, сверхширокие тоже; эксклюзивный полный экран переключает монитор на него.'))
        self.row(f, _('Aspect ratio', 'Соотношение сторон'), self.choice(f, 'aspect_ratio', 'ini', ASPECTS),
                 _('Auto: a wider screen (21:9, 32:9) shows more to the sides, a taller one (16:10, 4:3) more '
                   "above and below, with the HUD at the screen's edges. 16:9: the game's picture with bars.",
                   'Авто: на широком экране (21:9, 32:9) видно больше по бокам, на высоком (16:10, 4:3) — '
                   'сверху и снизу, интерфейс у краёв экрана. 16:9: картинка игры с полосами.'))
        self.row(f, _('Live resolution changes', 'Смена разрешения на лету'), self.choice(f, 'live_resolution', 'ini', LIVE),
                 _('Off: outputs other than 1080p are set by a patch at start (fastest; changing them in the '
                   'game restarts it). On: change output and preset in the game without a restart, at a cost.',
                   'Выкл.: разрешения кроме 1080p задаются патчем при запуске (быстрее). Вкл.: менять в игре '
                   'без перезапуска, но медленнее.'))
        self.check(f, 'sharpen', 'ini', _('Sharpening (RCAS)', 'Резкость (RCAS)'))
        holder = Frame(f)
        Slider(holder, self.var('sharpness', 'ini'), 0.0, 2.0, 300).pack(side='left')
        value = self.label(holder, '', width=5)
        value.pack(side='left', padx=10)
        show = lambda *_a: value.configure(text=f'{self.vars["sharpness"].get():.2f}')
        self.vars['sharpness'].trace_add('write', show)
        show()
        self.row(f, _('Sharpness', 'Сила резкости'), holder)
        experimental = self.var('experimental', 'app')
        motion_note = self.check(f, 'object_motion', 'ini', _('Object motion vectors', 'Векторы движения объектов'),
                                 object_motion_hint(experimental.get()))[1]
        experimental.trace_add('write', lambda *_a: motion_note.configure(text=object_motion_hint(experimental.get())))
        # On AMD cards object motion is its own choice, usable only with Experimental features on.
        amd_motion = self.check(f, 'object_motion_amd', 'app',
                                _('Object motion vectors on AMD cards (experimental)',
                                  'Векторы движения объектов на видеокартах AMD (экспериментально)'))[0]

        def grey_amd_motion(*_args):
            on = bool(experimental.get())
            amd_motion.knob.set_enabled(on)
            amd_motion.caption.configure(fg=TEXT if on else DIM)
        experimental.trace_add('write', grey_amd_motion)
        grey_amd_motion()
        experimental.trace_add('write', lambda *_a: self.experimental_changed())  # FSR 4.1.1 needs it
        self.grey_with_upscaler(*self.check(
            f, 'frame_generation', 'ini', _('Frame generation', 'Генерация кадров'),
            _('Doubles the frame rate; adds a little input lag. Best with at least 60 FPS.',
              'Удваивает частоту кадров; добавляет немного задержки ввода. Лучше всего от 60 FPS.')))
        self.row(f, _('Frame generation provider', 'Технология генерации кадров'),
                 self.choice(f, 'frame_gen_provider', 'ini', FRAME_GEN_PROVIDERS),
                 dlss_files_hint())
        self.row(f, _('Frame generation multiplier', 'Множитель генерации кадров'),
                 self.choice(f, 'frame_gen_multiplier', 'ini', FRAME_GEN_MULTIPLIERS),
                 _('Frames shown per game frame. FSR 3.1 makes one (2×); DLSS on a GeForce RTX 50 up to three '
                   '(4×). Each one more uses some video memory.',
                   'Кадров на экране на каждый кадр игры. FSR 3.1 делает один (2×); DLSS на GeForce RTX 50 — '
                   'до трёх (4×). Каждый следующий занимает видеопамять.'))
        self.check(f, 'frame_gen_fit_display', 'ini', _('Fit frame generation to the display refresh',
                                                         'Генерация кадров под частоту экрана'),
                   _('On: no more frames than the display shows (an uncapped game gets fewer generated frames, '
                     'and the GPU does less). Off: the multiplier as chosen. With V-Sync always fitted.',
                     'Вкл.: не больше кадров, чем показывает экран (при снятом ограничении FPS генерируется '
                     'меньше, видеокарта меньше нагружена). Выкл.: множитель как выбран. С V-Sync — всегда.'))
        self.build_reshade(page)
        f = self.card(page, _('FSR 4 assets', 'Ассеты FSR 4'))
        self.fsr4_label = self.label(f, '', wraplength=640)
        self.fsr4_label.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(10, 0))
        holder = Frame(f)
        holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.fsr4_button = self.button(holder, _('Download FSR 4 assets', 'Скачать ассеты FSR 4'), self.download_fsr4,
                                       'primary')
        self.fsr4_button.pack(side='left')
        self.fsr4_progress = Bar(holder, width=280)
        self.fsr4_progress.pack(side='left', padx=16)
        self.note(f, _("From FireBurn/Q2RTX on GitHub (built from AMD's MIT-licensed FidelityFX source), "
                       'about 30 MB, into the fsr4_shaders folder of the port.',
                       'С GitHub FireBurn/Q2RTX (собраны из MIT-исходников AMD FidelityFX), около 30 МБ, '
                       'в папку fsr4_shaders порта.'), top=10)
        f = self.card(page, _('FSR 4.1.1 (experimental)', 'FSR 4.1.1 (экспериментально)'))
        self.fsr4vk_label = self.label(f, '', wraplength=640)
        self.fsr4vk_label.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(10, 0))
        holder = Frame(f)
        holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.fsr4vk_button = self.button(holder, _('Download FSR 4.1.1 (about 14 MB)', 'Скачать FSR 4.1.1 (около 14 МБ)'),
                                         self.start_fsr4vk_download, 'primary')
        self.fsr4vk_button.pack(side='left')
        self.fsr4vk_progress = Bar(holder, width=280)
        self.fsr4vk_progress.pack(side='left', padx=16)
        self.note(f, _("Downloaded from this port's release on GitHub: fsr4vk v0.4.3 with a fix for AMD cards "
                       '(GPL-3.0; the licenses and SOURCE.txt, which links the source, are in {}). '
                       'It needs Experimental features in Advanced.',
                       'Скачивается из релиза этого порта на GitHub: fsr4vk v0.4.3 с исправлением для карт AMD '
                       '(GPL-3.0; лицензии и SOURCE.txt со ссылкой на исходники лежат в {}). '
                       'Нужны «Экспериментальные функции» в «Дополнительно».').format(fsr4vk_shown()), top=10)
        self.refresh_fsr4vk()
        f = self.card(page, _('Detail', 'Детализация'))
        self.row(f, _('Model detail (LOD)', 'Детализация моделей'), self.choice(f, 'model_lod', 'ini', LODS),
                 _('A game patch (game version 1.09).', 'Патч игры (версия 1.09).'))
        self.check(f, 'show_fps', 'ini', _('Show the FPS counter', 'Показывать FPS'))

    def build_reshade(self, page):
        f = self.card(page, _('ReShade', 'ReShade'))
        if not reshade_ready():
            self.note(f, _('ReShade is not included in this build.', 'ReShade не входит в эту сборку.'), top=10)
            return
        self.check(f, 'reshade', 'app', _('Enable ReShade', 'Включить ReShade'),
                   _('Sharpening, contrast and colour filters on top of the game. Applied when the game starts; '
                     'costs a few percent of FPS.',
                     'Фильтры резкости, контраста и цвета поверх игры. Применяется при запуске игры; '
                     'стоит несколько процентов FPS.'))
        self.row(f, _('Preset', 'Пресет'), self.reshade_box(f, simple=False, width=36),
                 _("Make more in the game's ReShade menu, or copy .ini presets into the presets folder.",
                   'Новые пресеты создаются в меню ReShade в игре или копируются как .ini в папку пресетов.'))
        holder = Frame(f)
        holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.button(holder, _('Open presets folder', 'Открыть папку пресетов'),
                    lambda: self.open_path(RESHADE_DIR / 'presets')).pack(side='left')
        self.note(f, _("In the game press Home to open ReShade's menu.", 'В игре нажмите Home, чтобы открыть меню ReShade.'),
                  top=10)

    def reshade_box(self, parent, simple, width=16):
        """A dropdown of the ReShade presets. The Simple one also holds Off: it is the ReShade switch and
        the preset in one."""
        on, preset = self.var('reshade', 'app'), self.reshade_preset
        box = Combobox(parent, state='readonly', width=width)

        def show(*_args):
            found = [(name, reshade_preset_label(name)) for name in reshade_presets()]
            box.options = ([('', _('Off', 'Выключен'))] if simple else []) + found
            current = '' if simple and not on.get() else preset.get()
            box.configure(values=[text for _value, text in box.options])
            box.set(next((text for value, text in box.options if value == current),
                         reshade_preset_label(current) if current else ''))

        def pick(_event):
            value = box.options[box.current()][0]
            if simple:
                on.set(bool(value))
            if value:
                preset.set(value)
        box.bind('<<ComboboxSelected>>', pick)
        on.trace_add('write', show)
        preset.trace_add('write', show)
        self.reshade_refreshers.append(show)
        show()
        return box

    def refresh_reshade(self):
        """The presets folder may have changed since the dropdowns were filled."""
        for show in self.reshade_refreshers:
            show()

    def build_display(self):
        page = self.scrolled_page('display', _('Display & FPS', 'Экран и FPS'),
                                  _('Applied when the game starts.', 'Применяется при запуске игры.'))
        f = self.card(page, _('Frame rate', 'Частота кадров'))
        self.version_warning(f)
        self.row(f, _('Frame rate', 'Режим'), self.coop_frame_rate(self.choice(f, 'fps_mode', 'app', FPS_MODES)),
                 _("Community patches for game version 1.09. Unlocked makes the game use the real frame time. "
                   'Other game versions always run at 30 FPS (the patches would corrupt them).',
                   'Патчи сообщества для версии 1.09. «Без ограничения» — игра использует реальное время кадра. '
                   'Другие версии всегда работают в 30 FPS.'))
        holder = Frame(f)
        self.coop_frame_rate(self.choice(holder, 'frame_cap', 'app', FRAME_CAPS, 30)).pack(anchor='w')
        hint = self.label(holder, '', 'small', MUTED, wraplength=560)
        hint.pack(anchor='w', pady=(6, 0))
        generation, cap = self.var('frame_generation', 'ini'), self.var('frame_cap', 'app')
        experimental = self.var('experimental', 'app')  # frame generation runs only with it on

        def show_hint(*_args):
            hint.configure(text=advanced_cap_hint(cap.get(), generation.get() and experimental.get(),
                                                  display_refresh()))
        for var in (generation, cap, experimental):
            var.trace_add('write', show_hint)
        show_hint()
        self.row(f, _('Frame cap (unlocked mode)', 'Ограничение FPS (режим без ограничения)'), holder,
                 _("Above about 120 FPS the game's movement timing breaks (running and rolling get slower, "
                   'physics and animations can glitch): higher caps are at your own risk.',
                   'Выше ~120 FPS ломается тайминг движения игры (бег и перекаты замедляются, возможны '
                   'сбои физики и анимаций): более высокие значения — на ваш риск.'))
        self.row(f, _('Frames ahead of the GPU', 'Кадров впереди GPU'), self.choice(f, 'frames_ahead', 'app', FRAMES_AHEAD),
                 _('1 keeps frame pacing even; more can raise FPS when the graphics card is the limit.',
                   '1 — ровная подача кадров; больше может поднять FPS, если упирается в видеокарту.'))
        f = self.card(page, _('Window', 'Окно'))
        self.row(f, _('Window mode', 'Режим окна'), self.choice(f, 'window_mode', 'ini', WINDOW_MODES),
                 _('Borderless fills the screen without taking it over (quick Alt+Tab, overlays work); '
                   'exclusive fullscreen takes the display over.',
                   'Без рамки — на весь экран без захвата дисплея (быстрый Alt+Tab, оверлеи работают); '
                   'эксклюзивный режим захватывает дисплей.'))
        self.row(f, _('Presentation', 'Режим показа кадров'), self.choice(f, 'present_mode', 'app', PRESENT_MODES))
        self.check(f, 'hdr', 'ini', _('HDR output', 'Вывод HDR'),
                   _('Used when HDR is on in Windows and the display supports it. Peak brightness, UI '
                     'brightness and highlights are set in the game (System menu, Screen; or Insert).',
                     'Работает, если HDR включён в Windows и монитор его поддерживает. Пиковая яркость, '
                     'яркость интерфейса и светов — в игре (System, Экран; или Insert).'))
        # The Monitor row lives in a frame of its own (empty, so it takes no room, until a PC with several
        # monitors is detected); apply_displays fills it once and only refreshes it on later GPU checks.
        self.monitor_frame = Frame(f)
        self.monitor_frame.grid(row=self.next_row(f), column=0, columnspan=2, sticky='we')
        self.monitor_frame.columnconfigure(0, minsize=210)  # as the card's own columns
        self.monitor_frame.columnconfigure(1, weight=1)
        self.monitor_note = None

    def build_controls(self):
        """Controls (README: "Controls > Controller"): the gamepad the game uses (BB_GAMEPAD) and the keyboard keys
        and gamepad buttons of every input, written as the key.* / pad.* lines of bbport.ini that runtime_pad.c reads."""
        page = self.scrolled_page('controls', _('Controls', 'Управление'),
                                  _('Applied when the game starts.', 'Применяется при запуске игры.'))
        f = self.card(page, _('Controller', 'Контроллер'))
        holder = Frame(f)
        self.gamepad_box = Combobox(holder, state='readonly', width=48)
        self.gamepad_box.pack(side='left')
        self.gamepad_box.bind('<<ComboboxSelected>>', lambda _e: self.gamepad_picked())
        self.button(holder, _('Refresh', 'Обновить'), self.refresh_gamepads).pack(side='left', padx=(8, 0))
        r = self.next_row(f)
        self.row(f, _('Controller', 'Контроллер'), holder)
        self.gamepad_note = self.label(f, '', 'small', MUTED, wraplength=560)
        self.gamepad_note.grid(row=r + 1, column=1, sticky='w', pady=(4, 0))
        self.gamepad_values = ['']  # the value of each entry of the dropdown
        self.apply_gamepads(None)

        f = self.card(page, _('Button icons', 'Значки кнопок'))
        self.row(f, _('Button icons', 'Значки кнопок'), self.choice(f, 'button_icons', 'ini', bbport_controls.ICON_CHOICES))
        self.note(f, _('The buttons the game shows on screen. Automatic follows what you play with while the game '
                       'runs: your keys and mouse buttons while you use the keyboard and mouse, the controller\'s '
                       'own buttons (PlayStation, Xbox or Switch) while you use one. A mod with its own '
                       'menu/common.tpf.dcx keeps priority.',
                       'Кнопки, которые игра показывает на экране. «Автоматически» следует за тем, чем вы играете: '
                       'ваши клавиши и кнопки мыши, пока вы за клавиатурой и мышью, кнопки контроллера '
                       '(PlayStation, Xbox или Switch), пока в руках контроллер. Мод со своим '
                       'menu/common.tpf.dcx имеет приоритет.'), top=4)

        f = self.card(page, _('Mouse', 'Мышь'))
        self.check(f, 'mouse_camera', 'ini', _('Mouse controls the camera', 'Мышь управляет камерой'),
                   _('While the game window has focus, the mouse turns the camera and its buttons and wheel can be '
                     'bound below. Insert (the port menu) or Alt+Tab lets go of the mouse.',
                     'Пока окно игры в фокусе, мышь поворачивает камеру, а её кнопки и колесо можно назначить ниже. '
                     'Insert (меню порта) или Alt+Tab освобождают мышь.'))
        holder = Frame(f)
        Slider(holder, self.var('mouse_sensitivity', 'ini'), 0.1, 5.0, 300).pack(side='left')
        value = self.label(holder, '', width=5)
        value.pack(side='left', padx=10)
        show = lambda *_a: value.configure(text=self.mouse_sensitivity_text())
        self.vars['mouse_sensitivity'].trace_add('write', show)
        show()
        self.row(f, _('Mouse sensitivity', 'Чувствительность мыши'), holder)
        self.check(f, 'mouse_invert_y', 'ini', _('Invert vertical look', 'Инвертировать вертикаль'))
        self.check(f, 'mouse_no_auto_rotation', 'ini',
                   _('Camera turns only by the mouse while walking', 'Камера поворачивается только мышью при ходьбе'),
                   _('The game stops turning the camera by itself as the character walks. Leave it off to keep the '
                     'gamepad camera as it was.',
                     'Игра перестаёт сама поворачивать камеру при ходьбе. Оставьте выключенным, чтобы камера '
                     'геймпада работала как раньше.'))

        # AzoreKun on Discord asked for this switch; it was only in Gameplay tweaks (same setting, shown twice).
        f = self.card(page, _('Camera', 'Камера'))
        self.check(f, 'tweak_no_camera_rotation', 'ini',
                   _('No camera auto-rotation while moving', 'Без автоповорота камеры при движении'),
                   _('For the keyboard and a gamepad alike: a game patch (version 1.09) that stops the camera turning '
                     'by itself as you move. The same switch is in Gameplay tweaks.',
                     'И для клавиатуры, и для геймпада: патч игры (версия 1.09), после которого камера не '
                     'поворачивается сама, пока вы двигаетесь. Тот же переключатель есть в «Игровом процессе».'))

        f = self.card(page, _('Button assignments', 'Назначение кнопок'))
        self.controls_hint = _('Press Change, then a key, a mouse button or the wheel. Add gives the input a second '
                               'one. Applied when the game starts.',
                               'Нажмите «Изменить», затем клавишу, кнопку мыши или колесо. «Добавить» назначает входу '
                               'второе. Применяется при запуске игры.')
        self.controls_message = self.label(f, self.controls_hint, 'small', MUTED, wraplength=680)
        self.controls_message.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(8, 0))
        self.controls_after = None
        self.button(f, _('Dark Souls III layout', 'Раскладка Dark Souls III'), self.apply_ds3_layout).grid(
            row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(12, 0))
        self.note(f, _('Fills the keyboard and mouse bindings with the Dark Souls III layout: WASD to move, the mouse '
                       'to look, left button R1, Shift + left button R2, right button L1, Left Ctrl L2, Space dodge, '
                       'E interact. Gamepad bindings are not changed.',
                       'Заполняет назначения клавиатуры и мыши раскладкой Dark Souls III: WASD — движение, мышь — '
                       'камера, левая кнопка R1, Shift + левая кнопка R2, правая кнопка L1, левый Ctrl L2, пробел — '
                       'уклонение, E — действие. Назначения геймпада не меняются.'), top=4)
        grid = Frame(f)  # one grid for every row, so the columns line up
        grid.grid(row=self.next_row(f), column=0, columnspan=2, sticky='we', pady=(4, 0))
        for column, (width, share) in enumerate(((150, 0), (90, 1), (92, 0), (74, 0), (184, 0), (82, 0))):
            grid.columnconfigure(column, minsize=width, weight=share)
        self.label(grid, _('Keyboard', 'Клавиатура'), 'small', MUTED).grid(row=0, column=1, columnspan=3, sticky='w')
        self.label(grid, _('Gamepad', 'Геймпад'), 'small', MUTED).grid(row=0, column=4, sticky='w', padx=(14, 0))
        for index, (name, russian, _keys, pad) in enumerate(bbport_controls.CONTROLS, 1):
            top = (8, 0)
            self.label(grid, _(bbport_controls.LABELS[name], russian)).grid(
                row=index, column=0, sticky='we', padx=(0, 12), pady=top)
            row = self.control_rows[name] = {}
            row['keys'] = self.label(grid, '')
            row['keys'].bind('<Button-1>', self.control_mouse)
            row['keys'].grid(row=index, column=1, sticky='we', pady=top)
            row['change'] = self.button(grid, _('Change', 'Изменить'), lambda n=name: self.start_capture(n, False))
            row['change'].grid(row=index, column=2, sticky='e', pady=top)
            row['add'] = self.button(grid, _('Add', 'Добавить'), lambda n=name: self.start_capture(n, True))
            row['add'].grid(row=index, column=3, sticky='e', pady=top)
            if pad is not None:  # the movement and camera keys have no gamepad side
                row['pad'] = Combobox(grid, width=20)
                row['pad'].grid(row=index, column=4, sticky='we', padx=(14, 0), pady=top)
                row['pad'].bind('<<ComboboxSelected>>', lambda _e, n=name: self.pad_picked(n))
            row['reset'] = self.button(grid, _('Reset', 'Сбросить'), lambda n=name: self.reset_control(n))
            row['reset'].grid(row=index, column=5, sticky='e', pady=top)
            self.show_control(name)
        self.button(f, _('Reset all', 'Сбросить всё'), self.reset_all_controls).grid(
            row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(16, 0))
        self.root.bind('<MouseWheel>', self.control_mouse)

    def apply_gamepads(self, pads):
        """The controller dropdown, from the gamepads SDL listed (None: not asked yet; False: the list could not be read)."""
        self.gamepads = pads
        saved, name = self.var('gamepad', 'app').get(), self.var('gamepad_name', 'app').get()
        options = gamepad_options(pads or [], saved, name)
        self.gamepad_values = [value for value, _text in options]
        self.gamepad_box.configure(values=[text for _value, text in options])
        self.gamepad_box.current(self.gamepad_values.index(saved) if saved in self.gamepad_values else 0)
        self.gamepad_note.configure(text=_(
            'The list of controllers could not be read; Automatic uses the first one.',
            'Не удалось прочитать список контроллеров; «Авто» берёт первый.') if pads is False else _(
            'The chosen controller is used as soon as it connects.',
            'Выбранный контроллер используется, как только подключится.'))

    def refresh_gamepads(self):
        if self.listing_gamepads:
            return
        self.listing_gamepads = True

        def work():
            try:
                pads = list_gamepads()
            except Exception:  # whatever the tool raises, the flag must be cleared, or the list never refreshes
                pads = None

            def done():
                self.listing_gamepads = False
                self.apply_gamepads(False if pads is None else pads)
            self.ui_calls.put(done)
        threading.Thread(target=work, daemon=True).start()

    def gamepad_picked(self):
        value = self.gamepad_values[self.gamepad_box.current()]
        name, previous = self.var('gamepad_name', 'app'), self.var('gamepad', 'app')
        name.set(dict(self.gamepads or []).get(value) or (name.get() if value == previous.get() else ''))
        previous.set(value)

    def show_control(self, name):
        """Shows what is in force for an input: the saved line or the default, with the default marked."""
        row = self.control_rows[name]
        parts = bbport_controls.current_binding(self.ini, 'key', name)
        text = bbport_controls.join_binding(parts) or _('Not assigned', 'Не назначено')
        custom = f'key.{name}' in self.ini
        row['keys'].configure(text=text if custom else _('{} (default)', '{} (по умолчанию)').format(text),
                              fg=TEXT if custom else MUTED)
        if 'pad' in row:
            value = bbport_controls.join_binding(bbport_controls.current_binding(self.ini, 'pad', name))
            values = [''] + [button for button, _label in bbport_controls.PAD_BUTTONS]
            if value not in values:  # several buttons, as the touchpad's Back + Touchpad
                values.append(value)
            row['pad_values'] = values
            row['pad'].configure(values=[bbport_controls.pad_text(v) or _('Not assigned', 'Не назначено')
                                         for v in values])
            row['pad'].current(values.index(value))

    def write_control(self, kind, name, parts):
        """Sets key.<name> / pad.<name>; the default is no line at all."""
        key = f'{kind}.{name}'
        if parts == bbport_controls.split_binding(bbport_controls.default_binding(kind, name)):
            self.ini.pop(key, None)
        else:
            self.ini[key] = bbport_controls.join_binding(parts)
        self.show_control(name)

    def pad_picked(self, name):
        row = self.control_rows[name]
        self.write_control('pad', name, bbport_controls.split_binding(row['pad_values'][row['pad'].current()]))

    def reset_control(self, name):
        self.stop_capture()
        for kind in ('key', 'pad'):
            self.ini.pop(f'{kind}.{name}', None)
        self.show_control(name)

    def reset_all_controls(self):
        for name in self.control_rows:
            self.reset_control(name)

    def say_controls(self, text, color=MUTED):
        """A message in place of the hint under the card; the hint is back after a few seconds."""
        if self.controls_after:
            self.root.after_cancel(self.controls_after)
        self.controls_message.configure(text=text, fg=color)
        self.controls_after = self.root.after(4000, lambda: self.controls_message.configure(
            text=self.controls_hint, fg=MUTED))

    def start_capture(self, name, add):
        """Change / Add: the next key pressed is taken (the button turns into Cancel; pressing it again cancels)."""
        again = self.capturing == (name, add)
        self.stop_capture()
        if again:
            return
        row = self.control_rows[name]
        row['add' if add else 'change'].configure(text=_('Cancel', 'Отмена'))
        row['keys'].configure(text=_('Press a key…', 'Нажмите клавишу…'), fg=GOLD)
        self.capturing = (name, add)
        self.pending_modifier = None
        self.keys_down = bbport_controls.keys_held()
        self.say_controls(_('Press a key, a mouse button or the wheel; hold Shift, Ctrl or Alt first for a combination. '
                            'For the left button, click the highlighted text.',
                            'Нажмите клавишу, кнопку мыши или крутите колесо; для сочетания сначала зажмите Shift, '
                            'Ctrl или Alt. Для левой кнопки щёлкните по выделенному тексту.'))
        self.root.order('capture', on=True)  # the window acts on no key and scrolls nothing meanwhile
        self.key_watch = self.root.after(15, self.watch_keys)

    def stop_capture(self):
        if not self.capturing:
            return
        self.root.order('capture', on=False)
        if self.key_watch:  # one watch per capture: a restart at once must not leave the old one running
            self.root.after_cancel(self.key_watch)
            self.key_watch = None
        name, _add = self.capturing
        self.capturing = self.pending_modifier = None
        row = self.control_rows[name]
        row['change'].configure(text=_('Change', 'Изменить'))
        row['add'].configure(text=_('Add', 'Добавить'))
        self.show_control(name)

    def control_key(self, event):
        """The key pressed while an input waits for one."""
        if not self.capturing:
            return None
        name, add = self.capturing
        key = bbport_controls.tk_key_to_sdl(event.keysym, event.keycode, bbport_controls.windows_scan,
                                           bbport_controls.windows_key_down)
        if key is None:
            self.say_controls(_("Insert opens the port's menu in the game; choose another key.",
                                'Insert открывает меню порта в игре; выберите другую клавишу.')
                              if event.keysym == 'Insert' else
                              _('That key cannot be used in the game. Press another one.',
                                'Игра не может использовать эту клавишу. Нажмите другую.'), BAD)
            return 'break'
        if bbport_controls.is_modifier_keysym(event.keysym):
            self.pending_modifier = key  # bound when let go; a mouse input first makes it the combination's modifier
            return 'break'
        self.assign_key(name, add, key)
        return 'break'

    def control_key_release(self, event):
        """A Shift, Ctrl or Alt let go with nothing pressed meanwhile: that key is the binding."""
        if self.capturing and self.pending_modifier and bbport_controls.is_modifier_keysym(event.keysym):
            name, add = self.capturing
            self.assign_key(name, add, self.pending_modifier)
            return 'break'
        return None

    def control_mouse(self, event):
        """A mouse button or wheel step while an input waits. The left button counts only when it hits the text of
        the waiting row (it also presses the page's own buttons); the others and the wheel count anywhere."""
        if not self.capturing:
            return None
        name, add = self.capturing
        if hasattr(event, 'delta'):
            button = bbport_controls.wheel_to_sdl(event.delta)
        else:
            button = bbport_controls.mouse_button_to_sdl(event.num)
            if button == 'Mouse Left' and event.widget is not self.control_rows[name]['keys']:
                return None
        if button is None:
            return None
        self.assign_key(name, add, bbport_controls.with_modifiers(
            button, *bbport_controls.held_modifiers(bbport_controls.windows_key_down)))
        return 'break'

    def watch_keys(self):
        """While an input waits, the keyboard and the mouse are read as they are: the window names keys by what
        they type, the game by where they are, and only Windows tells the left Shift from the right."""
        if not self.capturing:
            return
        held, before = bbport_controls.keys_held(), self.keys_down
        self.keys_down = held
        if self.root.focused:
            for key in sorted(before - held):
                self.control_key_release(types.SimpleNamespace(keysym=bbport_controls.keysym_of(key)))
            for key in sorted(held - before):
                if not self.capturing:
                    return
                if key in SIDE_BUTTONS:
                    self.assign_key(*self.capturing, bbport_controls.with_modifiers(
                        SIDE_BUTTONS[key], *bbport_controls.held_modifiers(bbport_controls.windows_key_down)))
                elif key in MOUSE_BUTTONS:
                    self.control_mouse(types.SimpleNamespace(num=MOUSE_BUTTONS[key], widget=None))
                else:
                    self.control_key(types.SimpleNamespace(keysym=bbport_controls.keysym_of(key), keycode=key))
        if self.capturing:
            self.key_watch = self.root.after(15, self.watch_keys)

    def assign_key(self, name, add, key):
        """Gives the waiting input the captured key, button or wheel step (Add keeps the ones it has)."""
        parts = bbport_controls.current_binding(self.ini, 'key', name) if add else []
        if key not in parts:
            if len(parts) >= bbport_controls.MAX_BIND:
                self.say_controls(_('At most {} keys per input.', 'Не больше {} клавиш на вход.').format(
                    bbport_controls.MAX_BIND), BAD)
            else:
                self.write_control('key', name, parts + [key])
        self.stop_capture()

    def apply_ds3_layout(self):
        """Dark Souls III layout: after a confirmation every keyboard and mouse binding is replaced, the gamepad's stay."""
        self.stop_capture()
        if not self.messagebox.askokcancel('Bloodborne', _(
                'Replace your keyboard and mouse bindings with the Dark Souls III layout? Gamepad bindings are not '
                'changed.', 'Заменить ваши назначения клавиатуры и мыши раскладкой Dark Souls III? Назначения '
                'геймпада не изменятся.')):
            return
        self.ini = bbport_controls.apply_ds3(self.ini)
        for name in self.control_rows:
            self.show_control(name)
        self.say_controls(_('Dark Souls III layout applied. Reset all brings the defaults back.',
                            'Раскладка Dark Souls III применена. «Сбросить всё» возвращает стандартные назначения.'))

    def mouse_sensitivity_text(self):
        try:
            return f'{self.vars["mouse_sensitivity"].get():.2f}'
        except TclError:
            return ''

    def build_game(self):
        page = self.scrolled_page('game', _('Game & effects', 'Игра и эффекты'),
                                  _('Your game dump, saves and the game patches.', 'Дамп игры, сохранения и патчи игры.'))
        f = self.card(page, _('Game', 'Игра'))
        self.folder(f, 'game_dir', _('Game folder', 'Папка игры'),
                    _('Choose the folder with eboot.bin', 'Выберите папку с eboot.bin'),
                    _('Your own dump of CUSA03173 (eboot.bin, sce_module, sce_sys, dvdroot_ps4); version 1.09 '
                      'for the community patches.', 'Ваш дамп CUSA03173 (eboot.bin, sce_module, sce_sys, '
                      'dvdroot_ps4); версия 1.09 для патчей сообщества.'), on_change=self.game_changed)
        self.row(f, _('PlayStation 4 packages', 'Пакеты PlayStation 4'), self.pkg_button(f),
                 _('Pick the game .pkg, the v1.09 update and the DLC. They are extracted for you and the game folder '
                   'is filled in.', 'Выберите .pkg игры, обновление 1.09 и DLC. Они распакуются сами, а папка игры '
                   'заполнится.'))
        self.row(f, _('DLC (The Old Hunters)', 'DLC (The Old Hunters)'), self.dlc_field(f),
                 _('Reported to the game as an installed add-on. The Old Hunters areas ship with the v1.09 data; '
                   'install the DLC .pkg to switch it on.', 'Передаётся игре как установленное дополнение. Области '
                   'The Old Hunters входят в данные 1.09; установите .pkg с DLC, чтобы включить.'))
        self.folder(f, 'user_dir', _('Saves folder', 'Папка сохранений'),
                    _('Choose the saves folder', 'Выберите папку сохранений'),
                    _('Empty: {} (shader caches are kept there too).',
                      'Пусто: {} (там же кэш шейдеров).').format(short_path(DATA_DIR / 'user')), on_change=self.refresh_status)
        # Players asked for a Brazilian Portuguese voice option (Discord 2026-11-12): the voice follows the language.
        self.row(f, _('Game language', 'Язык игры'), self.choice(f, 'language', 'app', LANGUAGES),
                 _('The voices follow the game language: French, Italian, German, Spanish, Latin American Spanish and '
                   'Brazilian Portuguese have their own voice-over, the other languages use the English voices. There '
                   'is no separate voice setting.',
                   'Озвучка следует за языком игры: у французского, итальянского, немецкого, испанского, '
                   'латиноамериканского испанского и бразильского португальского есть своя озвучка, остальные языки '
                   'звучат по-английски. Отдельной настройки озвучки нет.'))
        self.row(f, _('Player name', 'Имя игрока'), Entry(f, textvariable=self.var('player_name', 'app'), width=30),
                 _('Where the game shows the PSN name; empty: the default.', 'Где игра показывает имя PSN; пусто — по умолчанию.'))
        f = self.card(page, _('Effects', 'Эффекты'))
        self.version_warning(f)
        for key, title, _on in EFFECTS:
            self.check(f, key, 'ini', _(*title))
        f = self.card(page, _('Extras', 'Дополнительно'))
        for key, title, _on in EXTRAS:
            if PRODUCTION and key in DEV_TOOL_EXTRAS:
                continue  # a release has no debug tools
            self.check(f, key, 'ini', _(*title))
        self.note(f, _('Effects and extras are game patches for version 1.09, applied at start.',
                       'Эффекты и дополнения — патчи игры для версии 1.09, применяются при запуске.'))

    def build_cheats(self):
        if PRODUCTION:
            # A release: the gameplay tweaks alone (no cheats in it).
            page = self.scrolled_page('cheats', _('Gameplay tweaks', 'Игровой процесс'),
                                      _('Game patches for version 1.09, applied at start.',
                                        'Патчи игры для версии 1.09, применяются при запуске.'))
            f = self.card(page, _('Gameplay tweaks', 'Изменения игрового процесса'))
            self.version_warning(f)
            for key, title, _on in TWEAKS:
                self.check(f, key, 'ini', _(*title))
            return
        page = self.scrolled_page('cheats', _('Cheats', 'Читы'),
                                  _('Game patches for version 1.09, applied at start. Leave them off for a normal '
                                    'play-through.', 'Патчи игры для версии 1.09, применяются при запуске. Для обычного '
                                    'прохождения оставьте их выключенными.'))
        f = self.card(page, _('Cheats', 'Читы'))
        self.version_warning(f)
        for key, title, _on in CHEATS:
            self.check(f, key, 'ini', _(*title))
        f = self.card(page, _('Gameplay tweaks', 'Изменения игрового процесса'))
        for key, title, _on in TWEAKS:
            self.check(f, key, 'ini', _(*title))
        # Enemy control and the free camera share their buttons: one at a time.
        control, camera = self.var('cheat_enemy_control', 'ini'), self.var('debug_camera', 'ini')
        control.trace_add('write', lambda *_a: control.get() and camera.set(False))
        camera.trace_add('write', lambda *_a: camera.get() and control.set(False))

    def build_online(self):
        f = self.scrolled_page('online', _('Online co-op'),
                               _("Messages, bloodstains and ghosts come from The Hunter's Dream; bells and summons "
                                 'go through a shadNet server.'))
        self.check(f, 'online', 'app', _('Play online'),
                   _('Off: the game stays offline, as before.'))
        self.var('online', 'app').trace_add('write', lambda *_a: self.refresh_status())
        self.section(f, _('Game server (messages, bloodstains, ghosts)'))
        community = self.var('online_community', 'app')
        self.row(f, _('Game server'), Entry(f, textvariable=community, width=40),
                 _('The Hunter\'s Dream by default. Only the name is needed; the game picks the ports.'))
        self.section(f, _('Co-op server (bells and summons)'))
        server = self.var('online_server', 'app')
        self.row(f, _('Server address'), Entry(f, textvariable=server, width=40),
                 _('Enter the server address (host:port) you get from the person who hosts your '
                   'party.'))
        self.row(f, _('WebAPI address'), Entry(f, textvariable=self.var('online_webapi', 'app'), width=40),
                 _('Of the shadNet server, not the game server. Leave empty: the server address with '
                   'port 31315 is used.'))
        self.section(f, _('Account'))
        self.row(f, _('Online ID (NPID)'), Entry(f, textvariable=self.var('online_npid', 'app'), width=40),
                 _('Your shadNet account name, not your email: the one on the server of the person who hosts '
                   'your party.'))
        self.row(f, _('Password'), Entry(f, textvariable=self.var('online_password', 'app'), width=40, show='•'),
                 _('Saved on this PC with the other launcher settings.'))
        result = self.label(f, '', 'small', MUTED)

        def check():
            values = {key: self.var(key, 'app').get()
                      for key in ('online_server', 'online_webapi', 'online_community')}
            address = values['online_server'].strip() or APP_DEFAULTS['online_server']
            webapi, game = webapi_setting(values), community_address(values['online_community'])
            online_on = self.var('online', 'app').get()
            result.configure(text=_('Checking…'))

            def work():
                text = server_check(address, webapi, game)
                if values['online_webapi'].strip() and values['online_webapi'].strip() != webapi:
                    text += '\n' + _('The WebAPI box holds the game server address; it is ignored.')
                if not online_on:
                    text += '\n' + _('"Play online" is off: the game starts offline.')
                self.ui_calls.put(lambda: result.configure(text=text))
            threading.Thread(target=work, daemon=True).start()
        self.row(f, '', self.button(f, _('Test connection'), check))
        result.grid(row=self.next_row(f), column=1, sticky='w', pady=(6, 0))
        self.note(f, _('Everyone in a session needs the same game version (1.09) and the same server. '
                       'Cheats change the game for the other players too: turn them off when you play together.'))

    def build_mods(self):
        page = self.scrolled_page('mods', _('Mods & patches', 'Моды и патчи'),
                                  _('The game files are never changed: mods are layered over them at start.',
                                    'Файлы игры не меняются: моды накладываются при запуске.'))
        f = self.card(page, _('Mods', 'Моды'))
        self.check(f, 'mods_enabled', 'app', _('Load mods', 'Загружать моды'),
                   _('Loose-file mods, each in its own folder (with dvdroot_ps4, or chr\\, parts\\ … directly).',
                     'Моды из файлов, каждый в своей папке (с dvdroot_ps4 или chr\\, parts\\ … напрямую).'))
        self.folder(f, 'mods_dir', _('Mods folder', 'Папка модов'), _('Choose the mods folder', 'Выберите папку модов'),
                    _('Empty: {}', 'Пусто: {}').format(short_path(DATA_DIR / 'mods')), on_change=self.refresh_lists)
        self.mods_frame = Frame(f)
        self.mods_frame.grid(row=self.next_row(f), column=0, columnspan=2, sticky='we', pady=(12, 0))
        f = self.card(page, _('Third-party patches', 'Сторонние патчи'))
        self.folder(f, 'patches_dir', _('Patches folder', 'Папка патчей'), _('Choose the patches folder', 'Выберите папку патчей'),
                    _('shadPS4/GoldHEN XML patch files for version 1.09. Empty: {}',
                      'XML-патчи shadPS4/GoldHEN для версии 1.09. Пусто: {}').format(short_path(DATA_DIR / 'patches')),
                    on_change=self.refresh_lists)
        self.patches_frame = Frame(f)
        self.patches_frame.grid(row=self.next_row(f), column=0, columnspan=2, sticky='we', pady=(12, 0))
        self.button(f, _('Refresh', 'Обновить'), self.refresh_lists).grid(
            row=self.next_row(f), column=0, sticky='w', pady=(16, 0))

    def build_advanced(self):
        page = self.scrolled_page('advanced', _('Advanced', 'Дополнительно'),
                                  _('Launcher options, performance switches and diagnostics.',
                                    'Настройки лаунчера, производительность и диагностика.'))
        f = self.card(page, _('Launcher', 'Лаунчер'))
        self.row(f, _('Launcher language', 'Язык лаунчера'), self.choice(f, 'ui_language', 'app', UI_LANGUAGES),
                 _('Applies when the launcher opens again.', 'Применится при следующем открытии лаунчера.'))
        self.check(f, 'close_on_play', 'app', _('Close the launcher when the game starts', 'Закрывать лаунчер при запуске игры'))
        if not COOP_INSTALL:  # the co-op release updates from Settings > General
            self.check(f, 'check_updates', 'app', _('Check for updates when the launcher opens',
                                                    'Проверять обновления при открытии лаунчера'))
            self.check(f, 'beta_versions', 'app', _('Beta versions', 'Бета-версии'),
                       _('Also offer beta releases when checking for updates. They are tested less than stable ones.',
                         'Предлагать и бета-версии при проверке обновлений. Они проверены меньше, чем стабильные.'))
        self.check(f, 'animations', 'app', _('Animations', 'Анимации'))
        self.vars['animations'].trace_add('write', lambda *_a: self.animations_changed())
        holder = Frame(f)
        holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(16, 0))
        self.button(holder, _('Desktop shortcut', 'Ярлык на рабочем столе'), self.shortcut).pack(side='left')
        self.button(holder, _('Port folder', 'Папка порта'), lambda: self.open_path(DATA_DIR)).pack(side='left', padx=8)
        self.button(holder, 'bbport.ini', lambda: self.open_path(ini_path())).pack(side='left')
        if not COOP_INSTALL:
            holder = Frame(f)
            holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(10, 0))
            self.button(holder, _('Check for updates', 'Проверить обновления'),
                        lambda: threading.Thread(target=self.check_update, daemon=True,
                                                 args=(True, bool(self.var('beta_versions', 'app').get()))).start()
                        ).pack(side='left')
            self.label(holder, f'v{VERSION}', 'small', MUTED).pack(side='left', padx=12)
        holder = Frame(f)
        holder.grid(row=self.next_row(f), column=0, columnspan=2, sticky='w', pady=(10, 0))
        self.button(holder, _('Clear shader cache', 'Очистить кэш шейдеров'), self.clear_cache).pack(side='left')
        self.label(holder, _('If the game only shows a black screen, this usually helps.',
                             'Если игра показывает только чёрный экран, обычно это помогает.'), 'small', MUTED).pack(
            side='left', padx=12)
        f = self.card(page, _('Performance', 'Производительность'))
        self.check(f, 'experimental', 'app', _('Experimental features', 'Экспериментальные функции'), experimental_hint())
        self.row(f, _('Two-stage GPU pipeline', 'Двухстадийный конвейер GPU'), self.choice(f, 'draw_pipe', 'app', DRAW_PIPE),
                 _('20–30% faster; switch it off if the game is unstable.', 'Быстрее на 20–30%; при нестабильности выключите.'))
        self.row(f, _('GPU readbacks', 'Чтение данных GPU'), self.choice(f, 'readbacks', 'app', READBACKS),
                 _('How exactly data the GPU writes is copied back for the game.',
                   'Насколько точно данные, записанные GPU, возвращаются игре.'))
        self.check(f, 'fast_shader_math', 'ini', _('Fast shader math', 'Быстрая математика шейдеров'),
                   _('Pixel and compute shaders use faster, less strict float math: a little more FPS, the '
                     'picture can differ slightly. Shaders are compiled again once after a change.',
                     'Пиксельные и вычислительные шейдеры считают быстрее и менее строго: чуть больше FPS, '
                     'картинка может немного отличаться. После изменения шейдеры один раз компилируются заново.'))
        f = self.card(page, _('Diagnostics', 'Для разработчика'))
        self.check(f, 'frame_stats', 'app', _('Frame statistics in the log (every 5 s)', 'Статистика кадров в журнале (раз в 5 с)'))
        self.check(f, 'gpu_profile', 'app', _('GPU time per pass in the log', 'Профиль GPU в журнале'))
        self.check(f, 'vk_validation', 'app', _('Vulkan validation layers (needs the Vulkan SDK; much slower)',
                                                'Слои валидации Vulkan (нужен Vulkan SDK; сильно замедляет)'))
        self.row(f, _('Extra variables', 'Доп. переменные'), Entry(f, textvariable=self.var('extra_env', 'app'), width=58),
                 _('NAME=value pairs separated by spaces (README lists them).', 'Пары ИМЯ=значение через пробел (список в README).'),
                 fill=True)

    def animations_changed(self):
        """The Animations switch: motion stops at once, or starts again."""
        self.root.order('animate', on=self.animations and bool(self.vars['animations'].get()))

    def build_log(self):
        page = Frame(self.content)
        self.pages['log'] = page
        top = Frame(page)
        top.pack(fill='x', padx=32, pady=(20, 14))
        row = Frame(top)
        row.pack(fill='x')
        self.label(row, _('Log', 'Журнал'), 'h1').pack(side='left')
        self.button(row, _('Copy', 'Копировать'), self.copy_log).pack(side='right')
        self.button(row, _('Support bundle', 'Пакет для поддержки'), self.make_support_bundle).pack(side='right', padx=8)
        self.button(row, _('Clear', 'Очистить'), lambda: self.set_log('')).pack(side='right')
        Rule(top).pack(fill='x', pady=(8, 2))
        self.log = Log(page)
        self.log.pack(fill='both', expand=True, padx=32, pady=(0, 20))

    def version_warning(self, parent):
        """A banner shown while the selected game is not version 1.09 (refresh_status)."""
        label = Label(parent, style='notice', text=_(
            'Your game is version {}: these options are patches for 1.09 and are not applied; the game runs '
            'at 30 FPS. Update the dump to 1.09 to use them.',
            'Ваша игра версии {}: эти настройки — патчи для 1.09 и не применяются; игра работает в 30 FPS. '
            'Обновите дамп до 1.09, чтобы их использовать.'))
        label.grid(row=self.next_row(parent), column=0, columnspan=2, sticky='we', pady=(12, 0))
        label.template = label.cget('text')
        self.warnings = getattr(self, 'warnings', []) + [label]

    # ---- state -------------------------------------------------------------------------------
    def game_changed(self):
        self.refresh_game_line()
        self.refresh_map()
        self.refresh_status()

    def refresh_status(self):
        if getattr(self, 'dlc_show', None):
            self.dlc_show()
        info = self.coop_game_info() if COOP_INSTALL else game_info(self.var('game_dir', 'app').get())
        if not info:
            game = (_('✗ Choose your Bloodborne folder in Co-op', '✗ Выберите папку Bloodborne в разделе «Кооператив»')
                    if COOP_INSTALL else
                    _('✗ No eboot.bin in the game folder (Game & effects)', '✗ В папке игры нет eboot.bin («Игра и эффекты»)'))
        elif info[1] == PATCH_VERSION:
            game = _('✓ Game version {}: every patch available', '✓ Версия игры {}: доступны все патчи').format(info[1])
            untested = bbport_coop.untested_warning(info[0]) if COOP_INSTALL else None
            if untested:
                text, args = untested
                game = '⚠ ' + _(text).format(*args)
        else:
            game = _('⚠ Game version {}: runs at 30 FPS without the community patches (they are for 1.09)',
                     '⚠ Версия игры {}: 30 FPS без патчей сообщества (они для 1.09)').format(info[1])
        user = Path(self.var('user_dir', 'app').get() or DATA_DIR / 'user')
        saves = list((user / 'savedata').glob('*/*/SPRJ*')) if (user / 'savedata').is_dir() else []
        save = (_('✓ Saves found in {}', '✓ Найдены сохранения в {}').format(short_path(user)) if saves
                else _('• No saves yet: the game creates them in {}', '• Сохранений пока нет: игра создаст их в {}').format(short_path(user)))
        missing = fsr4_missing()
        fsr4 = (_('✓ FSR 4 assets installed', '✓ Ассеты FSR 4 установлены') if not missing else
                _('• FSR 4 assets missing (Graphics); FSR 3.1 is used meanwhile',
                  '• Нет ассетов FSR 4 («Графика»); пока используется FSR 3.1'))
        for key, text in (('game', game), ('saves', save), ('gpu', self.gpu_text), ('fsr4', fsr4)):
            self.checks[key].set(text, busy=key == 'gpu' and self.gpu_checking)
        if self.upscaler_notice:
            self.checks['upscaler'].set(self.upscaler_notice)
            if not self.checks['upscaler'].winfo_manager():
                self.checks['upscaler'].pack(side='left', padx=(0, 6), after=self.checks['fsr4'])
        for label in getattr(self, 'warnings', []):
            if info and info[1] != PATCH_VERSION:
                label.configure(text=label.template.format(info[1]))
                label.grid()
            else:
                label.grid_remove()
        if not self.process and not self.installing:
            self.play_button.configure(state='normal' if info else 'disabled')
            self.status.configure(text=self.summary() if info else _('Choose the game folder first.',
                                                                     'Сначала выберите папку игры.'), fg=MUTED)

    def summary(self):
        fps = dict(FPS_MODES).get(self.var('fps_mode', 'app').get(), ('?',))
        info = self.coop_game_info() if COOP_INSTALL else game_info(self.var('game_dir', 'app').get())
        if info and info[1] != PATCH_VERSION:
            fps = ('30 FPS',)
        upscaler = dict(UPSCALERS).get(self.var('upscaler', 'ini').get(), ('?',))[0].split(' (')[0]
        output = self.var('output_res', 'ini').get().replace('x', ' × ')
        parts = [_(*fps).split(' (')[0], upscaler, output]
        if not COOP_INSTALL:  # there it is always co-op
            parts.append(_('Online') if self.var('online', 'app').get() else _('Offline'))
        return '  ·  '.join(parts)

    def check_upscalers(self, tool=None):
        """What each upscaler needs of this PC (bb-gpu-capabilities --upscalers); unknown (every upscaler
        offered) when this fails. TOOL is gpu_tool()'s answer when the caller has it already. Run it off
        the window's thread."""
        exe, env = tool or gpu_tool()
        try:
            check = subprocess.run([str(exe), '--upscalers'], capture_output=True, text=True, timeout=30,
                                   env=env, creationflags=NO_WINDOW)
            self.upscaler_support = parse_upscaler_support(check.stdout) or None
        except (OSError, subprocess.TimeoutExpired):
            pass

    def detect_gpu(self):
        tool = gpu_tool()
        exe, env = tool
        text = _('• Graphics card: not checked', '• Видеокарта: не проверена')
        self.check_upscalers(tool)
        try:
            result = subprocess.run([str(exe), '--live-resolution'], capture_output=True, text=True, timeout=30,
                                    env=env, creationflags=NO_WINDOW)
            names = [line[5:].split(':')[0] for line in result.stderr.splitlines() if line.startswith('GPU: ')]
            if names:
                text = _('✓ Graphics card: {}', '✓ Видеокарта: {}').format(names[0])
            elif result.returncode:
                text = _('✗ No Vulkan 1.3 graphics card found (update the driver)',
                         '✗ Не найдена видеокарта с Vulkan 1.3 (обновите драйвер)')
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.gpu_text, self.gpu_checking = text, False
        self.ui_calls.put(self.apply_upscaler_support)
        self.ui_calls.put(self.refresh_status)
        connected_displays()  # asked here, off the window's thread; the picker is filled from the cache
        self.ui_calls.put(self.apply_displays)

    def apply_displays(self):
        """The monitor picker of Display & FPS: shown only when the PC has more than one monitor."""
        shown = connected_displays()
        if len(shown) < 2:
            return
        saved = str(self.var('monitor', 'app').get())
        names = [monitor['name'] for monitor in shown]
        note = (_('The saved monitor "{}" is not connected; the primary monitor is used.',
                  'Сохранённый монитор «{}» не подключён; используется основной.').format(saved)
                if saved and saved not in names else None)
        # The game takes the first monitor whose name contains the saved one: twins of one model share an entry.
        options = [('', ('Primary monitor', 'Основной монитор'))] + [
            (monitor['name'], (display_label(monitor),)) for index, monitor in enumerate(shown)
            if monitor['name'] not in names[:index]]
        hint = note or _('Which monitor the game opens on. The primary monitor is used when the chosen one is '
                         'not connected.', 'На каком мониторе откроется игра. Если выбранный не подключён, '
                         'используется основной.')
        if self.monitor_note is not None:  # a later GPU check: the row is there, only its note can change
            self.monitor_note.configure(text=hint)
            return
        self.row(self.monitor_frame, _('Monitor', 'Монитор'), self.choice(self.monitor_frame, 'monitor', 'app', options))
        self.monitor_note = self.label(self.monitor_frame, hint, 'small', MUTED, wraplength=560)
        self.monitor_note.grid(row=1, column=1, sticky='w', pady=(4, 0))

    def refresh_fsr4(self):
        total, missing = len(fsr4_files()), len(fsr4_missing())
        self.fsr4_progress.set((total - missing) / total)
        self.fsr4_label.configure(
            text=_('Installed: {} files in {}.', 'Установлены: {} файлов в {}.').format(total, PORT_DIR / 'fsr4_shaders')
            if not missing else _('{} of {} files missing in {}.', 'Нет {} из {} файлов в {}.').format(
                missing, total, PORT_DIR / 'fsr4_shaders'))
        self.fsr4_button.configure(state='normal' if missing and not self.downloading else 'disabled')
        for box in self.upscaler_boxes:  # FSR 4 becomes selectable once its assets are there
            box.refresh()

    def download_fsr4(self):
        self.downloading = True
        self.fsr4_button.configure(state='disabled')
        folder = PORT_DIR / 'fsr4_shaders'

        def work():
            error = None
            try:
                folder.mkdir(parents=True, exist_ok=True)
                for name in fsr4_missing():
                    part = folder / (name + '.part')
                    with urllib.request.urlopen(f'{FSR4_BASE}/{name}', timeout=60) as response:
                        part.write_bytes(response.read())
                    part.replace(folder / name)
                    self.ui_calls.put(self.refresh_fsr4)
            except OSError as failure:
                error = failure

            def done():
                self.downloading = False
                self.refresh_fsr4()
                self.refresh_status()
                if error:
                    self.messagebox.showerror('FSR 4', _('Download failed: {}', 'Не удалось скачать: {}').format(error))
            self.ui_calls.put(done)
        threading.Thread(target=work, daemon=True).start()

    def experimental_changed(self):
        """The Experimental features switch moved: the dropdown and the FSR 4.1.1 card follow at once. When
        it went on and the last GPU check said FSR 4.1.1 cannot run, that check is asked again in the
        background (a verdict from another moment must not keep the entry gray until a restart)."""
        self.apply_upscaler_support()
        self.refresh_fsr4vk()
        verdict = (self.upscaler_support or {}).get('fsr411')
        if not (self.var('experimental', 'app').get() and verdict and not verdict[0]) or self.rechecking:
            return
        self.rechecking = True

        def work():
            try:
                self.check_upscalers()
            finally:
                self.ui_calls.put(self.apply_upscaler_support)
                self.rechecking = False  # after the apply is queued: a watcher never sees both down
        threading.Thread(target=work, daemon=True).start()

    def refresh_fsr4vk(self):
        """The FSR 4.1.1 card: what is downloaded, and the button (only while Experimental features is on)."""
        if not hasattr(self, 'fsr4vk_button'):  # the Graphics page builds the card; a switch can change before it exists
            return
        ready, problem = fsr4vk_present(), fsr4vk_download_problem()
        outdated = fsr4vk_outdated(wait=False) if ready else False
        if outdated is None:  # files not hashed yet: hash them off this thread, then draw the card again
            outdated = False
            if not self.fsr4vk_hashing:
                self.fsr4vk_hashing = True

                def hash_files():
                    global FSR4VK_VERDICT
                    try:
                        fsr4vk_outdated()
                    except Exception:  # files that cannot be read (a locked DLL): not outdated, and not hashed again
                        FSR4VK_VERDICT = (fsr4vk_stamp(), True)
                    finally:
                        self.fsr4vk_hashing = False
                        self.ui_calls.put(self.refresh_fsr4vk)
                threading.Thread(target=hash_files, daemon=True).start()
        self.fsr4vk_label.configure(text=_('An update is available that makes FSR 4.1.1 work on AMD cards. '
                                           'The version in {} is used until you update.',
                                           'Доступно обновление, с которым FSR 4.1.1 работает на картах AMD. '
                                           'Пока вы не обновите, используется версия из {}.').format(fsr4vk_shown())
                                    if outdated
                                    else _('Installed in {}.', 'Установлено в {}.').format(fsr4vk_shown()) if ready
                                    else _('The download is not available in this build: {}',
                                           'В этой сборке скачивание недоступно: {}').format(problem) if problem
                                    else _('Not downloaded.', 'Не скачано.'))
        if not self.downloading_fsr4vk:
            self.fsr4vk_progress.set(1.0 if ready and not outdated else 0.0)
        usable = ((outdated or not ready) and not problem and not self.downloading_fsr4vk
                  and bool(self.var('experimental', 'app').get()))
        self.fsr4vk_button.configure(
            text=_('Update FSR 4.1.1', 'Обновить FSR 4.1.1') if outdated
            else _('Download FSR 4.1.1 (about 14 MB)', 'Скачать FSR 4.1.1 (около 14 МБ)'),
            state='normal' if usable else 'disabled')

    def start_fsr4vk_download(self):
        """Downloads the fsr4vk files in the background, then re-runs the capability check so the
        dropdown entry can be picked."""
        if self.process and fsr4vk_present():  # an update: the running game has the old DLL loaded, and Windows refuses the swap
            self.messagebox.showinfo('FSR 4.1.1', _('Close the game before updating.', 'Закройте игру перед обновлением.'))
            return
        self.downloading_fsr4vk = True
        self.refresh_fsr4vk()

        def progress(done, total):
            if total > 0:  # a server that sends no length has nothing to show
                self.ui_calls.put(lambda: self.fsr4vk_progress.set(done / total))

        def work():
            try:
                error = download_fsr4vk(progress)
                if not error:
                    self.check_upscalers()
            except Exception as failure:  # nothing may end this thread before done() is queued
                error = f'{type(failure).__name__}: {failure}'

            def done():
                self.downloading_fsr4vk = False
                self.refresh_fsr4vk()
                self.apply_upscaler_support()
                if error:
                    self.messagebox.showerror('FSR 4.1.1', _('Download failed: {}', 'Не удалось скачать: {}').format(error))
            self.ui_calls.put(done)
        threading.Thread(target=work, daemon=True).start()

    def refresh_lists(self):
        if not hasattr(self, 'patches_frame'):
            return
        from mods import discover, unrecognized
        from patches import external_patches
        for holder in (self.mods_frame, self.patches_frame):
            for widget in holder.winfo_children():
                widget.destroy()
        root = Path(self.var('mods_dir', 'app').get() or DATA_DIR / 'mods')
        profile = load_json(DATA_DIR / 'mods.json', {})
        available = discover(root)
        if set(self.mod_order) != set(available):
            known = [n for n in profile.get('order', []) if n in available]
            self.mod_order = known + [n for n in available if n not in known]
        old = {n: v.get() for n, v in self.mod_vars.items()}
        self.mod_vars = {}
        if not available:
            self.label(self.mods_frame, _('No mods in {} yet.', 'В {} пока нет модов.').format(short_path(root)), 'small', MUTED).pack(
                anchor='w')
        problems = dict(MOD_PROBLEMS)
        for index, name in enumerate(self.mod_order):
            line = Frame(self.mods_frame)
            line.pack(fill='x', pady=3)
            var = BooleanVar(value=old.get(name, name not in profile.get('disabled', [])))
            self.mod_vars[name] = var
            self.button(line, '▲', lambda i=index: self.move_mod(i, -1), width=32).pack(side='left')
            self.button(line, '▼', lambda i=index: self.move_mod(i, 1), width=32).pack(side='left', padx=(4, 14))
            self.switch(line, var, f'{index + 1}.  {name}').pack(side='left')
        if len(self.mod_order) > 1:
            self.label(self.mods_frame, _('Lower in the list loads later and wins conflicts.',
                                          'Ниже в списке — загружается позже и перекрывает.'), 'small', MUTED).pack(
                anchor='w', pady=(6, 0))
        # Folders that are not mods are named, with why, instead of left out silently.
        # Caller on Discord (1.5.0) dropped Nexus mods in and saw only "Not loaded": how to install comes with it.
        not_mods = unrecognized(root)
        for name, problem in not_mods:
            why = _(*problems[problem]) if problem in problems else problem
            self.label(self.mods_frame, _('Not loaded: {}: {}', 'Не загружен: {}: {}').format(name, why),
                       'small', MUTED, wraplength=620).pack(anchor='w', pady=(4, 0))
        if not_mods or not available:
            self.label(self.mods_frame, _(
                'To install a mod: extract its download, then move the folder that holds dvdroot_ps4 (or game folders '
                'such as chr, parts, map) into the Mods folder (Open shows it), one folder per mod, and press Refresh. '
                'The mod then appears here with a switch.',
                'Как установить мод: распакуйте скачанный архив и перенесите папку, в которой лежит dvdroot_ps4 (или '
                'папки игры вроде chr, parts, map), в папку модов (её показывает «Открыть»), по папке на мод, затем '
                'нажмите «Обновить». Мод появится здесь с переключателем.'),
                'small', MUTED, wraplength=620).pack(anchor='w', pady=(8, 0))
        chosen = load_json(DATA_DIR / 'patches.json', {})
        found = external_patches(Path(self.var('patches_dir', 'app').get() or DATA_DIR / 'patches'), PATCH_VERSION)
        old = {n: v.get() for n, v in self.patch_vars.items()}
        self.patch_vars = {}
        if not found:
            self.label(self.patches_frame, _('No patch files for version 1.09 yet.', 'Пока нет патчей для версии 1.09.'),
                       'small', MUTED).pack(anchor='w')
        for key, _path, meta in found:
            on = key in chosen.get('enabled', []) or (key not in chosen.get('disabled', []) and
                                                      meta.get('isEnabled', 'false').lower() == 'true')
            var = BooleanVar(value=old.get(key, on))
            self.patch_vars[key] = var
            author = meta.get('Author')
            self.switch(self.patches_frame, var, key + (f'  —  {author}' if author else '')).pack(anchor='w', pady=3)

    def move_mod(self, index, step):
        other = index + step
        if 0 <= other < len(self.mod_order):
            self.mod_order[index], self.mod_order[other] = self.mod_order[other], self.mod_order[index]
            self.refresh_lists()

    def collect(self):
        """Writes settings.json, bbport.ini, mods.json and patches.json."""
        for key, var in self.vars.items():
            try:
                value = var.get()
            except TclError:  # an unfinished number in a field
                value = APP_DEFAULTS.get(key, INI_DEFAULTS.get(key))
            if var.store == 'ini':
                self.ini[key] = ('1' if value else '0') if key in INI_FLAGS else \
                    f'{float(value):.2f}' if key in INI_FLOATS else str(value)
            else:
                self.app[key] = value
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(self.app, indent=2, ensure_ascii=False), encoding='utf-8')
        values = ini_values(self.ini)
        save_ini_changes(self.ini_saved, values)
        self.ini_saved = values
        preset = self.reshade_preset.get()
        if reshade_ready() and preset and preset != self.reshade_started:  # not undoing a change made in the game
            set_reshade_preset(preset)
            self.reshade_started = preset
        if self.mod_order:
            (DATA_DIR / 'mods.json').write_text(json.dumps(
                {'order': self.mod_order, 'disabled': [n for n, v in self.mod_vars.items() if not v.get()]},
                indent=2), encoding='utf-8')
        if self.patch_vars:
            chosen = load_json(DATA_DIR / 'patches.json', {})
            shown = set(self.patch_vars)
            enabled = {k for k in chosen.get('enabled', []) if k not in shown} | {k for k, v in self.patch_vars.items() if v.get()}
            disabled = {k for k in chosen.get('disabled', []) if k not in shown} | {k for k, v in self.patch_vars.items() if not v.get()}
            (DATA_DIR / 'patches.json').write_text(json.dumps(
                {'enabled': sorted(enabled), 'disabled': sorted(disabled)}, indent=2), encoding='utf-8')

    # ---- game process ------------------------------------------------------------------------
    def play(self):
        if self.process or self.installing:
            return
        if COOP_INSTALL:
            self.play_coop()
            return
        online, npid = self.var('online', 'app'), self.var('online_npid', 'app')
        if not online.get() and npid.get().strip():
            choice = self.messagebox.askyesnocancel(
                'Bloodborne', _('An online account is filled in, but "Play online" is off.\n\n'
                                'Yes: play online.   No: play offline.'))
            if choice is None:
                return
            online.set(bool(choice))
        if online.get() and '@' in npid.get():
            self.messagebox.showwarning(
                'Bloodborne', _('The Online ID is the account name (NPID) you registered on the server, '
                                'not your email address.'))
            self.show('online')
            return
        self.collect()
        if not game_info(self.app['game_dir']):
            self.messagebox.showerror('Bloodborne', _('Choose the game folder with eboot.bin (CUSA03173).',
                                                      'Выберите папку игры с eboot.bin (CUSA03173).'))
            self.show('general')
            return
        self.set_log('')
        log_path = Path(self.app.get('user_dir') or DATA_DIR / 'user') / 'last_run.log'
        env = game_environment(self.app)
        # What a game that closes while starting may blame (drain_output): see start_crash_suspects.
        self.run_started, self.run_up, self.run_stopped = False, False, False
        self.run_layers_disabled = env.get('VK_LOADER_LAYERS_DISABLE', '')
        self.run_reshade = RESHADE_LAYER in env.get('VK_INSTANCE_LAYERS', '')
        try:
            self.process = start_game(run_command(), env, log_path)
        except OSError as error:
            self.append(_('Could not start: {}', 'Не удалось запустить: {}').format(error) + '\n')
            self.status.configure(text=_('Could not start: {}', 'Не удалось запустить: {}').format(error), fg=BAD)
            self.process = None
            return
        self.job = GameJob(self.process)
        threading.Thread(target=self.read_output, args=(self.process, self.job, log_path), daemon=True).start()
        self.set_running(True, preparing=True)
        self.status.configure(text=_('Preparing the game; it opens in its own window…',
                                     'Подготовка игры; она откроется в своём окне…'), fg=GOLD)

    def read_output(self, process, job, log_path):
        # The game writes last_run.log itself (start_game), so a crash report survives the launcher
        # being closed and scripts (amd-motion-test) find it in one place; this only follows the file.
        code = -1
        try:
            if job is not None:  # game_over accepts no job; nothing before the finally may raise
                job.say = self.output.put
            try:
                follow_log(log_path, lambda: game_over(process, job), self.output.put)
            except OSError as error:  # the log cannot be read: say so, and still wait for the game to end
                self.output.put('\n' + _('— could not follow the game log: {} —', '— не удалось читать журнал игры: {} —'
                                         ).format(error) + '\n')
                while not game_over(process, job):
                    time.sleep(0.2)
            code = process.wait()
            try:
                with open(log_path, 'a', encoding='utf-8') as log:
                    log.write(f'\n-- the game exited (code {code}) --\n')
            except OSError:
                pass
        finally:
            self.output.put((code,))  # the window learns the game ended whatever went wrong above

    def drain_output(self):
        while not self.ui_calls.empty():
            self.ui_calls.get_nowait()()
        try:
            for _i in range(500):
                item = self.output.get_nowait()
                if isinstance(item, tuple):
                    self.append(_('\n— the game exited (code {}) —\n', '\n— игра завершилась (код {}) —\n').format(item[0]))
                    self.process = None
                    if self.job:
                        self.job.close()
                    self.set_running(False)
                    self.refresh_status()
                    self.coop_game_ended()
                    self.say_start_crash(item[0])
                else:
                    self.coop_watch_line(item)
                    if bbport_support.GAME_STARTING_LINE in item:
                        self.run_started = True
                    if game_is_up(item):  # mods, patches and shaders are prepared; the window exists
                        self.run_up = True
                        self.set_running(True)
                        self.status.configure(text=_('The game is running.', 'Игра запущена.'), fg=GOLD)
                        if self.app.get('close_on_play') and not self.close_scheduled:  # both GAME_UP_LINES arrive
                            self.close_scheduled = True
                            self.coop_release_server()  # the server stays for the game, then stops
                            self.root.after(CLOSE_AFTER_UP_MS, self.root.destroy)  # the game keeps running
                    elif 'restarting through run.py' in item:
                        self.set_running(True, preparing=True)
                        self.status.configure(text=_('Restarting with the new settings…', 'Перезапуск с новыми настройками…'), fg=GOLD)
                    self.append(item)
        except queue.Empty:
            pass
        self.root.after(100, self.drain_output)

    def stop(self):
        if self.installing:  # Stop also ends a package installation
            self.install_cancel.set()
            if self.install_proc and self.install_proc.poll() is None:
                self.install_proc.kill()
        elif self.job:
            self.run_stopped = True
            self.job.terminate()

    def say_start_crash(self, code):
        """A game that closed by itself before its window was ready: the overlay and capture tools still
        hooked into it are named (Discord: Bandicam, HudSight, FPS Monitor... closed the game on every start
        and nothing told the player which tool to close)."""
        suspects = bbport_support.start_crash_suspects(
            code, getattr(self, 'run_started', False), getattr(self, 'run_up', True),
            getattr(self, 'run_stopped', False), bbport_support.vulkan_layers(),
            getattr(self, 'run_layers_disabled', ''), getattr(self, 'run_reshade', False))
        if not suspects:
            return
        text = _('The game closed while starting. These overlay or capture tools were hooked into it and may '
                 'be the cause: {}. Close them or turn them off, then press Play again.',
                 'Игра закрылась при запуске. К ней были подключены эти оверлеи или программы записи, причина '
                 'может быть в них: {}. Закройте или отключите их и нажмите «Играть» ещё раз.'
                 ).format(', '.join(suspects))
        self.append(text + '\n')
        self.root.after_idle(lambda: self.messagebox.showwarning('Bloodborne', text))

    def append(self, text):
        self.log.write(text)

    def set_log(self, text):
        self.log.clear()
        self.log.write(text)

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.log.get())

    def make_support_bundle(self):
        """Support bundle (Kaniel 2026-10-25): the logs, reports, settings and a network check in one zip
        on the Desktop, made off the window's thread at background priority, while the game runs too."""
        if getattr(self, 'support_busy', False):
            return
        self.support_busy = True
        user = PORT_DIR / 'user' if COOP_INSTALL else Path(self.app.get('user_dir') or DATA_DIR / 'user')
        settings = dict(self.coop) if COOP_INSTALL and getattr(self, 'coop', None) else None
        versions = {'Launcher': VERSION, 'Release': coop_release_version() or 'dev',
                    'Install': str(PORT_DIR), 'Co-op install': 'yes' if COOP_INSTALL else 'no',
                    'Game running': 'yes' if self.process is not None else 'no'}
        texts = {'launcher-log.txt': self.log.get()}
        target = bbport_support.default_folder() / bbport_support.bundle_name()
        self.status.configure(text=_('Making the support bundle…', 'Собираем пакет для поддержки…'), fg=GOLD)
        threading.Thread(target=self.support_bundle_worker, args=(target, user, settings, versions, texts),
                         daemon=True).start()

    def support_bundle_worker(self, target, user, settings, versions, texts):
        bbport_support.worker_priority()
        try:
            texts['system.txt'] = bbport_support.system_report(versions)
            if settings is not None:
                texts['network.txt'] = bbport_support.network_report(settings)
            extra = [(ini_path(), 'bbport.ini'), (CONFIG_FILE, 'launcher-settings.json'),
                     (DATA_DIR / 'last_run.log', 'last_run.log')]
            failed = bbport_support.make_bundle(target, user, settings=settings, extra_files=extra, texts=texts)
            error = None
        except OSError as problem:
            failed, error = [], problem
        self.ui_calls.put(lambda: self.support_bundle_done(target, failed, error))

    def support_bundle_done(self, target, failed, error):
        self.support_busy = False
        if error is not None:
            self.status.configure(text=_('Could not make the support bundle: {}',
                                         'Не удалось собрать пакет для поддержки: {}').format(error), fg=BAD)
            return
        text = _('Support bundle saved: {}. Send it with your bug report.',
                 'Пакет для поддержки сохранён: {}. Отправьте его вместе с описанием ошибки.').format(target.name)
        if failed:
            text += ' ' + _('{} files could not be read (listed in missing.txt).',
                            'Не удалось прочитать файлов: {} (список в missing.txt).').format(len(failed))
        self.status.configure(text=text, fg=GOLD)
        if os.name == 'nt':
            windows = os.environ.get('SystemRoot', r'C:\Windows')
            try:
                subprocess.Popen(bbport_support.reveal_command(target, windows))
            except OSError:
                pass

    def open_path(self, path, key=None):
        if key == 'user_dir' and not path:
            path = DATA_DIR / 'user'
        elif key == 'mods_dir' and not path:
            path = DATA_DIR / 'mods'
        elif key == 'patches_dir' and not path:
            path = DATA_DIR / 'patches'
        path = Path(path or DATA_DIR)
        if path.suffix == '.ini':
            self.collect()
        elif not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        os.startfile(str(path))

    # ---- install from PKG ------------------------------------------------------------------------
    def pkg_button(self, parent):
        return self.button(parent, _('Install from PKG…', 'Установить из PKG…'), self.install_from_pkg)

    def dlc_field(self, parent):
        """The DLC entitlement label that goes to the game as BB_ADDCONT, and a button to forget it."""
        holder = Frame(parent)
        var = self.var('addcont', 'app')
        text = self.label(holder, '')
        text.pack(side='left')
        clear = self.button(holder, _('Clear', 'Сбросить'), lambda: var.set(''))
        clear.pack(side='left', padx=(14, 0))

        def show(*_args):
            label = var.get().strip()
            game = self.coop_game_folder() if COOP_INSTALL else self.var('game_dir', 'app').get()
            said, installed = dlc_text(game, label)
            text.configure(text=said, fg=GOLD if installed else DIM)
            clear.configure(state='normal' if label else 'disabled')
        var.trace_add('write', show)
        self.dlc_show = show  # the game folder changed (refresh_status)
        show()
        return holder

    def add_addcont(self, label):
        var = self.var('addcont', 'app')
        labels = [item for item in var.get().replace(' ', '').split(',') if item]
        if label not in labels:
            var.set(','.join([*labels, label][:8]))  # the game reads at most 8 labels

    def install_from_pkg(self):
        """The button: opens the install window (choose files or scan a folder, pick the destination, Install)."""
        if self.installing:
            self.messagebox.showinfo('Bloodborne', _('An installation is already running.',
                                                     'Установка уже выполняется.'))
            return
        if self.process:
            self.messagebox.showinfo('Bloodborne', _('Close the game before installing.', 'Закройте игру перед установкой.'))
            return
        if self.pkg_dialog and self.pkg_dialog.winfo_exists():
            self.pkg_dialog.lift()
            return
        self.build_pkg_dialog()

    def pkg_start_dir(self):
        """Where the file and folder dialogs open: the last folder used, else Downloads, else the home folder."""
        for folder in (self.app.get('pkg_src'), Path.home() / 'Downloads', Path.home()):
            if folder and Path(folder).is_dir():
                return str(folder)

    def build_pkg_dialog(self):
        """One window for the whole flow: choose files or scan a folder, see what each file is (ticked: the
        best game, the highest update, every DLC), pick the destination, Install."""
        win = self.pkg_dialog = Toplevel(self.root)
        body = Frame(win)
        body.pack(fill='both', expand=True, padx=26, pady=22)
        self.label(body, _('Install from PKG', 'Установка из PKG'), 'h2').pack(anchor='w')
        self.label(body, _('Choose the game .pkg, the update and the DLC, or scan a folder. The best files are ticked '
                           'for you.', 'Выберите .pkg игры, обновление и DLC или просканируйте папку. Лучшие файлы '
                           'отмечаются сами.'), 'small', MUTED, wraplength=620).pack(
            anchor='w', pady=(4, 14))
        buttons = Frame(body)
        buttons.pack(anchor='w')
        listing = Frame(body, look='box')  # shown once there is a file in it
        note = self.label(body, '', 'small', MUTED, wraplength=620)
        note.pack(anchor='w', pady=(10, 0))
        where = Frame(body)
        where.pack(fill='x', pady=(14, 0))
        self.label(where, _('Install into', 'Установить в'), 'body', MUTED).pack(side='left', padx=(0, 12))
        dest = StringVar(value=str(Path(self.app.get('pkg_dir') or PORT_DIR / 'game')))
        Entry(where, textvariable=dest, width=48).pack(side='left', fill='x', expand=True)
        rows, ticks = [], {}

        def selected():
            return [row['info'] for row in rows if row['info'] and ticks[row['path']].get()]

        def refresh(*_args):
            chosen, text, colour, ready = selected(), '', MUTED, False
            if rows and not any(row['info'] for row in rows):
                text, colour = _('Tick the packages to install.', 'Отметьте пакеты для установки.'), BAD
            elif rows and not chosen:
                text = _('Tick the packages to install.', 'Отметьте пакеты для установки.')
            elif chosen:
                try:
                    _sorted, warnings = check_pkgs(chosen)
                    lines = []
                    if any(info['category'] != 'ac' for info in chosen):
                        need = int(sum(info['size'] for info in chosen) * PKG_SPACE_FACTOR)
                        if not dest.get().strip():
                            raise PkgError(_('Choose where to install the game', 'Выберите, куда установить игру'))
                        free = free_space(dest.get())
                        if free is not None and free < need:
                            raise PkgError(_('Not enough free space on {}: about {} needed, {} free.',
                                             'Недостаточно места на {}: нужно около {}, свободно {}.').format(
                                Path(dest.get()).anchor or dest.get(), size_text(need), size_text(free)))
                        lines.append(_('Needs about {} free; {} is free. The game takes 15 to 30 minutes to extract and '
                                       'the launcher stays usable.', 'Нужно около {} свободного места, свободно {}. '
                                       'Распаковка игры занимает 15–30 минут, лаунчер остаётся доступным.').format(
                            size_text(need), size_text(free or 0)))
                    text, ready = '\n'.join(lines + [f'⚠ {warning}' for warning in warnings]), True
                    colour = CAUTION if warnings else MUTED
                except PkgError as problem:
                    text, colour = f'✗ {problem}', BAD
            note.configure(text=text, fg=colour)
            install.configure(state='normal' if ready else 'disabled')

        def fill(found, where_from=None):
            rows[:] = read_candidates(found)
            for widget in listing.winfo_children():
                widget.destroy()
            ticks.clear()
            first = preselect(rows)
            if rows:
                listing.pack(fill='x', pady=(14, 0), before=note)
            else:
                listing.pack_forget()
            for row in rows:
                ticks[row['path']] = var = BooleanVar(value=row['path'] in first)
                var.trace_add('write', refresh)
            for row in rows[:10]:
                line = Frame(listing)
                line.pack(fill='x', padx=14, pady=6)
                if row['info']:
                    Switch(line, ticks[row['path']]).pack(side='left')
                else:
                    self.label(line, '✗', 'body_bold', BAD).pack(side='left', padx=(6, 8))
                text = Frame(line)
                text.pack(side='left', padx=(12, 0), fill='x', expand=True)
                self.label(text, row['path'].name, 'body').pack(anchor='w')
                detail = (f"{pkg_description(row['info'])}  ·  {size_text(row['info']['size'])}" if row['info']
                          else row['error'])
                if where_from and row['path'].parent != where_from:
                    detail += f"  ·  {short_path(row['path'].parent, 60)}"
                self.label(text, detail, 'small', MUTED if row['info'] else BAD, wraplength=520).pack(
                    anchor='w')
            if len(rows) > 10:
                self.label(listing, _('{} more files are not shown.', 'Ещё файлов не показано: {}.').format(len(rows) - 10),
                           'small', MUTED).pack(anchor='w', padx=14, pady=(0, 8))
            refresh()

        def choose():
            picked = self.filedialog.askopenfilenames(
                parent=win, title=_('Choose the Bloodborne .pkg files', 'Выберите .pkg файлы Bloodborne'),
                initialdir=self.pkg_start_dir(),
                filetypes=[(_('PlayStation 4 packages', 'Пакеты PlayStation 4'), '*.pkg'), (_('All files', 'Все файлы'), '*.*')])
            if picked:
                self.app['pkg_src'] = str(Path(picked[0]).parent)
                fill([Path(path) for path in picked])

        def scan():
            folder = self.filedialog.askdirectory(parent=win, initialdir=self.pkg_start_dir(), title=_(
                'Choose the folder to scan for .pkg files', 'Выберите папку для поиска .pkg файлов'))
            if not folder:
                return
            self.app['pkg_src'] = str(Path(folder))
            found = scan_pkg_files(folder)
            fill(found, Path(folder))
            if not found:
                note.configure(text=_('No .pkg files found in {}.', 'В {} нет .pkg файлов.').format(Path(folder)), fg=BAD)

        def browse():
            start = Path(dest.get() or PORT_DIR)
            while not start.is_dir() and start != start.parent:
                start = start.parent
            chosen = self.filedialog.askdirectory(parent=win, initialdir=str(start), title=_(
                'Choose where to install the game', 'Выберите, куда установить игру'))
            if chosen:
                dest.set(str(Path(chosen)))

        def go():
            infos, _warnings = check_pkgs(selected())
            folder = Path(dest.get().strip()) if any(info['category'] != 'ac' for info in infos) else None
            win.destroy()
            self.start_install(infos, folder)

        self.button(where, _('Browse…', 'Обзор…'), browse).pack(side='left', padx=(8, 0))
        dest.trace_add('write', refresh)
        choose_button = self.button(buttons, _('Choose PKG files…', 'Выбрать файлы PKG…'), choose, 'primary')
        choose_button.pack(side='left')
        scan_button = self.button(buttons, _('Scan a folder…', 'Найти в папке…'), scan)
        scan_button.pack(side='left', padx=(8, 0))
        foot = Frame(body)
        foot.pack(fill='x', pady=(18, 0))
        install = self.button(foot, _('Install', 'Установить'), go, 'primary')
        install.pack(side='right')
        install.configure(state='disabled')
        self.button(foot, _('Cancel', 'Отмена'), win.destroy).pack(side='right', padx=(0, 8))
        win.parts = {'choose': choose_button, 'scan': scan_button, 'install': install, 'rows': rows, 'ticks': ticks, 'dest': dest}

    def start_install(self, infos, dest):
        """Checks PkgTool and the free space, then extracts on a helper thread."""
        steps = [info for info in infos if info['category'] != 'ac']
        tool = None
        if steps:
            tool = pkgtool_path()
            if not tool:
                self.messagebox.showerror('Bloodborne', _('PkgTool.exe was not found. Unpack the whole package again.',
                                                          'PkgTool.exe не найден. Распакуйте архив целиком заново.'))
                return
            need = int(sum(info['size'] for info in infos) * PKG_SPACE_FACTOR)
            try:
                dest = Path(dest)
                dest.mkdir(parents=True, exist_ok=True)
                free = shutil.disk_usage(dest).free
            except OSError as failure:
                self.messagebox.showerror('Bloodborne', str(failure))
                return
            if free < need:
                self.messagebox.showerror('Bloodborne', _('Not enough free space on {}: about {} needed, {} free.',
                                                          'Недостаточно места на {}: нужно около {}, свободно {}.').format(
                    dest.anchor or dest, size_text(need), size_text(free)))
                return
        self.installing = True
        self.install_cancel.clear()
        if steps:
            self.app['pkg_dir'] = str(dest)
        self.set_running(True, preparing=True)
        self.status.configure(text=_('Installing from PKG… {}%', 'Установка из PKG… {}%').format(0), fg=GOLD)
        self.show_install_card(_('Installing from PKG', 'Установка из PKG'))
        threading.Thread(target=self.install_work, args=(infos, dest, tool), daemon=True).start()

    def install_work(self, infos, dest, tool):
        """Helper thread: PkgTool for the game and then the update (into the same folder, the update over the
        game), the package's param.sfo, and the DLC labels. Everything the window shows goes through ui_calls."""
        ui = self.ui_calls.put
        steps = [info for info in infos if info['category'] != 'ac']
        game, error, number = None, None, 0
        try:
            if steps:
                total, free_at_start = max(1, sum(info['size'] for info in steps)), shutil.disk_usage(dest).free

                def progress(name):
                    done = max(0.0, min(0.99, (free_at_start - shutil.disk_usage(dest).free) / total))
                    ui(lambda: self.install_progress(done, name))
            for info in infos:
                name = info['path'].name
                if info['category'] == 'ac':
                    ui(lambda label=info['label']: (self.add_addcont(label), self.append(
                        _('DLC license {} saved.', 'Лицензия DLC {} сохранена.').format(label) + '\n')))
                    continue
                number += 1
                ui(lambda n=name, i=number: self.install_step(
                    _('Extracting {} ({} of {})…', 'Распаковка {} ({} из {})…').format(n, i, len(steps)),
                    _('Extracting {} to {}', 'Распаковка {} в {}').format(n, dest)))
                code, tail = self.run_pkgtool(tool, info['path'], dest, progress)
                if self.install_cancel.is_set():
                    raise PkgError(_('Installation stopped.', 'Установка остановлена.'))
                if code != 0:
                    text = error_lines(tail)
                    lines = [_('PkgTool stopped (code {}).', 'PkgTool остановился (код {}).').format(code)]
                    if re.search(r'passcode|\bkeys?\b|superblock|magic|crypt|signature', '\n'.join(tail), re.I):
                        lines.append(_('This package looks encrypted or is not supported by PkgTool, so it cannot be '
                                       'installed here. Try another copy of the game or an already extracted game folder.',
                                       'Пакет похож на зашифрованный или не поддерживается PkgTool, поэтому установить '
                                       'его здесь нельзя. Попробуйте другую копию игры или уже распакованную папку игры.'))
                    raise PkgError('\n'.join(lines + [text]))
                game = find_game_folder(dest)
                if not game:
                    raise PkgError(_('Extraction finished, but there is no eboot.bin in {}.',
                                     'Распаковка завершена, но в {} нет eboot.bin.').format(dest))
                if write_param_sfo(game, info):
                    ui(lambda v=info['app_ver'], g=game: self.append(
                        _('param.sfo (version {}) written to {}', 'param.sfo (версия {}) записан в {}').format(v, g) + '\n'))
        except (PkgError, OSError) as failure:
            error = str(failure)
        ui(lambda: self.install_done(game, error))

    def run_pkgtool(self, tool, pkg, dest, progress):
        """PkgTool pkg_extract; returns (exit code, its last lines that are not file names). Calls
        progress(current file) twice a second while it runs; kills it when the installation is cancelled."""
        process = subprocess.Popen([str(tool), 'pkg_extract', '--verbose', str(pkg), str(dest)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        self.install_proc = process
        tail, current, encoding = collections.deque(maxlen=40), [''], console_encoding()

        def pump():
            for raw in iter(process.stdout.readline, b''):
                line = raw.decode(encoding, errors='replace').rstrip()
                if ' -> ' in line:  # --verbose prints "<path in the package> -> <extracted file>"
                    current[0] = line.split(' -> ')[0]
                elif line:
                    tail.append(line)
                    self.ui_calls.put(lambda text=line: self.append(f'  {text}\n'))
        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        while process.poll() is None:
            if self.install_cancel.is_set():
                process.kill()
                break
            progress(current[0])
            time.sleep(0.5)
        code = process.wait()
        reader.join(5)
        return code, list(tail)

    def show_install_card(self, title, detail=''):
        """The card above the footer that follows the installation (it also shows how it ended)."""
        if self.install_hide:
            self.root.after_cancel(self.install_hide)
            self.install_hide = None
        if not self.install_card:
            self.install_card = Frame(self.root, look='card')
            body = Frame(self.install_card)
            body.pack(padx=20, pady=14)
            head = Frame(body)
            head.pack(fill='x')
            self.install_title = self.label(head, '', 'body_bold')
            self.install_title.pack(side='left')
            self.install_spin = Spinner(head, size=16)
            self.install_detail = self.label(body, '', 'small', MUTED, wraplength=520)
            self.install_detail.pack(fill='x', pady=(6, 10))
            self.install_bar = Bar(body, width=520)
            self.install_close = self.button(body, _('Close', 'Закрыть'), self.hide_install_card)
        self.install_close.pack_forget()
        self.install_card.configure(line='gold')
        self.install_title.configure(text=title, fg=TEXT)
        self.install_detail.configure(text=detail)
        self.install_spin.pack(side='right', padx=(16, 0))
        self.install_bar.set(0.0)
        self.install_bar.pack(anchor='w')
        self.install_card.place(relx=0.5, rely=1.0, y=-104, anchor='s')
        self.install_card.lift()

    def hide_install_card(self):
        if self.install_card:
            self.install_card.place_forget()

    def install_step(self, text, log):
        self.install_step_text = text
        self.install_detail.configure(text=text)
        self.append(log + '\n')

    def install_progress(self, fraction, name):
        if not self.installing:
            return
        self.install_bar.set(fraction)
        self.install_detail.configure(text=f'{self.install_step_text}\n{name[-70:]}' if name else self.install_step_text)
        self.status.configure(text=_('Installing from PKG… {}%', 'Установка из PKG… {}%').format(int(fraction * 100)), fg=GOLD)

    def install_done(self, game, error):
        """On the window's thread when the helper thread ends: the game folder is set (and the ready check
        refreshed) after a success; a failure keeps PkgTool's last lines in the card and the log."""
        self.installing, self.install_proc = False, None
        self.set_running(False)
        if error:
            title, detail, ok = _('Installation failed', 'Установка не удалась'), error, False
            self.append(f'{title}: {error}\n')
        else:
            if game:
                self.var('game_dir', 'app').set(str(game))
                title, detail = _('Game ready', 'Игра готова'), _('{} is now the game folder.', '{} теперь папка игры.').format(game)
            else:
                title = _('Installation finished', 'Установка завершена')
                detail = _('DLC license {} saved.', 'Лицензия DLC {} сохранена.').format(self.var('addcont', 'app').get())
            ok = True
            self.append(f'{title}: {detail}\n')
            self.collect()
        if ok:
            self.install_bar.set(1.0)
        self.install_spin.pack_forget()
        self.install_bar.pack_forget()
        self.install_title.configure(text=('✓ ' if ok else '✗ ') + title, fg=OK if ok else BAD)
        self.install_detail.configure(text=detail)
        self.install_card.configure(line=OK if ok else BAD)
        self.install_close.pack(anchor='e', pady=(10, 0))
        if ok:
            self.install_hide = self.root.after(15000, self.hide_install_card)
        self.refresh_status()

    # ---- updates -------------------------------------------------------------------------------
    # --- updates of the co-op release (Kaniel 2026-10-16) ----------------------------------------

    def coop_check_now(self):
        """The side column's Check for updates: says on the status line what it found."""
        if self.updating:
            return
        self.side.set_checking(True)
        self.status.configure(text=_('Checking for updates…'), fg=MUTED)
        threading.Thread(target=self.coop_check_update, args=(True,), daemon=True).start()

    def coop_check_update(self, manual=False, auto=False):
        """Helper thread: the newest release of this repository (every release, pre-releases too); a newer
        one shows the Update button, and with the automatic update switch on (at the start: AUTO) installs."""
        current = coop_release_version()
        try:
            release = bbport_coop.update_offer(current, bbport_coop.fetch_newest_release())
            failure = None
        except (OSError, ValueError) as error:
            release, failure = None, error

        def show():
            self.side.set_checking(False)
            if failure:
                if manual:
                    text = _('Could not check for updates: {}', 'Не удалось проверить обновления: {}').format(failure)
                    self.update_line.configure(text=text, fg=BAD)
                    self.status.configure(text=text, fg=BAD)
                return
            if not release:
                if manual:
                    text = (_('You have the latest version.', 'У вас последняя версия.') if current else
                            _('This build has no release version.', 'У этой сборки нет версии релиза.'))
                    self.update_line.configure(text=text, fg=MUTED)
                    self.status.configure(text=text, fg=MUTED)
                return
            self.update_release = release
            text = _('Update to v{}', 'Обновить до v{}').format(release['version'])
            self.update_button.configure(text=text)
            self.show_update_button()
            self.update_line.configure(text=_('Version {} is available.', 'Доступна версия {}.').format(
                release['version']), fg=GOLD)
            if manual:
                self.status.configure(text=self.update_line.cget('text'), fg=GOLD)
            if auto and self.var('auto_update', 'app').get() and not self.process:
                self.coop_install_update()
        self.ui_calls.put(show)

    def coop_install_update(self):
        """Downloads the release's setup, checks its SHA-256, stops this install's servers, runs the setup
        silently into this folder (it keeps user\\ and starts the launcher again) and closes the launcher."""
        release = getattr(self, 'update_release', None)
        if not release or self.updating:
            return
        if self.process:
            self.status.configure(text=_('Close the game first: the update replaces its files.',
                                         'Сначала закройте игру: обновление заменяет её файлы.'), fg=CAUTION)
            return
        self.updating = True
        self.update_button.configure(state='disabled')
        self.play_button.configure(state='disabled')
        self.set_running(False, preparing=True)
        self.status.configure(text=_('Downloading v{}…', 'Загрузка v{}…').format(release['version']), fg=GOLD)
        # The card says what is going on until the setup's own window takes over (Kaniel 2026-10-20: the
        # launcher seemed gone during an update).
        self.show_install_card(_('Updating to v{}', 'Обновление до v{}').format(release['version']),
                               update_download_note())

        def progress(fraction):
            def show():
                self.install_bar.set(fraction)
                self.status.configure(text=_('Downloading v{}… {}%', 'Загрузка v{}… {}%').format(
                    release['version'], int(fraction * 100)))
            self.ui_calls.put(show)

        def work():
            try:
                setup = bbport_coop.download_update(release, Path(tempfile.gettempdir()) / 'bloodborne-coop-update',
                                                    progress)
                bbport_coop.stop_servers(PORT_DIR)
            except (OSError, ValueError) as error:
                self.ui_calls.put(lambda failure=error: self.coop_update_failed(failure))
                return
            # the saves as they are, in the Restore saves list, before a setup writes over the install
            # (red, 2026-11-06: "I updated with the installer and lost our save files"); a backup that
            # cannot be written (a full disk) does not stop the update, which leaves the saves alone
            try:
                bbport_coop.back_up_saves(PORT_DIR, 'before an update', prune=False)
            except OSError:
                pass
            self.ui_calls.put(lambda: self.coop_run_setup(setup))
        threading.Thread(target=work, daemon=True).start()

    def coop_update_failed(self, error):
        self.updating = False
        self.set_running(False)
        self.hide_install_card()
        self.update_button.configure(state='normal')
        self.play_button.configure(state='normal')
        self.status.configure(text=_('The update failed: {}', 'Обновление не удалось: {}').format(error), fg=BAD)

    def coop_run_setup(self, setup):
        try:
            subprocess.Popen(bbport_coop.setup_command(setup, PORT_DIR), cwd=str(Path(setup).parent),
                             creationflags=bbport_coop.DETACHED)
        except OSError as error:
            self.coop_update_failed(error)
            return
        self.status.configure(text=_('Installing the update; the launcher opens again when it is done…',
                                     'Установка обновления; лаунчер откроется снова, когда она закончится…'), fg=GOLD)
        self.install_bar.set(1.0)
        self.install_detail.configure(text=update_install_note())
        # the setup's window (bbport_coop.setup_command: /SILENT shows its progress) is up before this one goes
        self.root.after(UPDATE_HANDOVER_MS, self.close)

    def check_update(self, manual=False, beta=None):
        """Helper thread: asks GitHub for the newest release (a pre-release only with the Beta versions
        switch on; BETA is its value, read on the window's thread) and offers it when it is newer."""
        if COOP_TEST:  # a release would replace this build with one the other players don't run
            if manual:
                self.ui_calls.put(lambda: self.messagebox.showinfo('Bloodborne', _(
                    'This is a co-op test build: updates come with the co-op kit, not from GitHub.',
                    'Это тестовая сборка для кооператива: обновления приходят с комплектом, а не с GitHub.')))
            return
        try:
            release = fetch_update_release(self.app.get('beta_versions', False) if beta is None else beta)
        except (OSError, ValueError, KeyError) as failure:
            if manual:
                self.ui_calls.put(lambda error=failure: self.messagebox.showerror(
                    'Bloodborne', _('Could not check for updates: {}', 'Не удалось проверить обновления: {}').format(error)))
            return

        def show():
            if release and version_tuple(release[0]) > version_tuple(VERSION):
                self.offer_update(*release)
            elif manual:
                self.messagebox.showinfo('Bloodborne', _('You have the latest version ({}).',
                                                         'У вас последняя версия ({}).').format(VERSION))
        self.ui_calls.put(show)

    def offer_update(self, version, url, page):
        """A card that slides down into the top right corner of the page, offering the new release."""
        if self.update_box:
            return
        text = _('Version {} is available.', 'Доступна версия {}.').format(version)
        box = Frame(self.content, look='card', line='gold')
        row = Frame(box)
        row.pack(padx=14, pady=8)
        self.update_label = self.label(row, text, 'body_bold')
        self.update_label.pack(side='left')
        self.update_bar = Bar(row, width=120)
        self.update_button = self.button(row, _('Update', 'Обновить'), lambda: self.install_update(version, url, page),
                                         'primary')
        self.update_button.pack(side='left', padx=(14, 0))
        self.button(row, _("What's new", 'Что нового'), lambda: webbrowser.open(page)).pack(side='left', padx=(8, 0))
        box.place(relx=1.0, x=-24, y=16, anchor='ne')
        self.update_box = box
        if not self.process:
            self.status.configure(text=text, fg=GOLD)

    def install_update(self, version, url, page):
        if self.process:
            self.messagebox.showinfo('Bloodborne', _('Close the game before updating.', 'Закройте игру перед обновлением.'))
            return
        if not FROZEN or not url:  # a source tree updates with git
            webbrowser.open(page)
            return
        if not self.messagebox.askyesno('Bloodborne', _(
                'Install version {} now? The launcher closes, installs it and opens again. Saves and settings are kept.',
                'Установить версию {} сейчас? Лаунчер закроется, установит её и откроется снова. Сохранения и '
                'настройки останутся.').format(version)):
            return
        self.update_button.configure(state='disabled')
        self.update_bar.pack(side='left', padx=(12, 0), before=self.update_button)

        def progress(percent):
            self.update_label.configure(text=_('Downloading version {}… {}%', 'Загрузка версии {}… {}%').format(
                version, percent))
            self.update_bar.set(percent / 100)

        def work():
            try:
                shutil.rmtree(UPDATE_DIR, ignore_errors=True)
                UPDATE_DIR.mkdir(parents=True, exist_ok=True)
                archive = UPDATE_DIR / 'update.zip'
                request = urllib.request.Request(url, headers={'User-Agent': 'bbport-launcher'})
                with urllib.request.urlopen(request, timeout=60) as response, open(archive, 'wb') as out:
                    total, done, shown = int(response.headers.get('Content-Length') or 0), 0, -1
                    while chunk := response.read(1 << 20):
                        out.write(chunk)
                        done += len(chunk)
                        percent = done * 100 // total if total else 0
                        if percent != shown:
                            shown = percent
                            self.ui_calls.put(lambda p=percent: progress(p))
                with zipfile.ZipFile(archive) as package:
                    package.extractall(UPDATE_DIR / 'new')
                archive.unlink()
                new = next((p.parent for p in (UPDATE_DIR / 'new').rglob('BLauncher.exe')), None)
                if not new:
                    raise OSError('BLauncher.exe is missing from the download')
                # The new launcher copies itself over this installation once this one has closed.
                subprocess.Popen([str(new / 'BLauncher.exe'), '--install-update', str(PORT_DIR), str(os.getpid())],
                                 cwd=str(new), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                self.ui_calls.put(self.root.destroy)
            except (OSError, zipfile.BadZipFile) as failure:
                def failed(error=failure):
                    self.update_button.configure(state='normal')
                    self.update_bar.pack_forget()
                    self.update_label.configure(text=_('Version {} is available.', 'Доступна версия {}.').format(version))
                    self.messagebox.showerror('Bloodborne', _('Update failed: {}', 'Не удалось обновить: {}').format(error))
                self.ui_calls.put(failed)
        threading.Thread(target=work, daemon=True).start()

    def clear_cache(self):
        """Shader and pipeline caches; they are rebuilt while playing."""
        if self.process:
            return
        import shutil
        cache = Path(self.app['user_dir'] or DATA_DIR / 'user') / 'cache'
        shutil.rmtree(cache, ignore_errors=True)
        self.messagebox.showinfo('Bloodborne', _('Shader cache cleared. The next start stutters for a few minutes while '
                                                 'it is rebuilt.', 'Кэш шейдеров очищен. Следующий запуск несколько '
                                                 'минут будет подтормаживать, пока кэш собирается заново.'))

    def shortcut(self):
        """Bloodborne.lnk on the desktop: Bloodborne.exe, which starts the game (or this launcher
        while no game folder is chosen)."""
        if FROZEN:
            target, arguments, icon = str(PORT_DIR / 'Bloodborne.exe'), '', f"{PORT_DIR / 'BLauncher.exe'},0"
        else:  # a source tree: the launcher script with the windowless Python
            pythonw = Path(sys.executable).with_name('pythonw.exe')
            target = str(pythonw if pythonw.exists() else sys.executable)
            arguments, icon = Path(__file__).resolve(), PORT_DIR / 'launcher' / 'bloodborne.ico'
        script = ('$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath("Desktop")'
                  '+"\\Bloodborne.lnk");'
                  f'$s.TargetPath="{target}";$s.WorkingDirectory="{PORT_DIR}";$s.IconLocation="{icon}";'
                  + (f"$s.Arguments='\"{arguments}\"';" if arguments else '') + '$s.Save()')
        result = subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True,
                                creationflags=NO_WINDOW)
        if result.returncode == 0:
            self.messagebox.showinfo('Bloodborne', _('Shortcut created on the desktop.', 'Ярлык создан на рабочем столе.'))
        else:
            self.messagebox.showerror('Bloodborne', result.stderr.decode(errors='replace')[:400])

    def add_to_steam(self):
        """Bloodborne in the Steam library: a non-Steam game that starts Bloodborne.exe (in a source
        tree, this script with --play). Steam rewrites shortcuts.vdf as it exits, so nothing is written
        while it runs; the player closes it and presses the button again."""
        steam = bbport_steam.steam_folder()
        if not steam or not bbport_steam.user_configs(steam):
            self.messagebox.showerror('Bloodborne', _('Steam was not found on this PC, or nobody has signed in to it yet.',
                                                      'Steam не найден на этом ПК или в нём ещё никто не входил.'))
            return
        running = bbport_steam.steam_running()
        if running is None:  # not knowing is not a yes: a running Steam would undo what is written
            self.messagebox.showerror('Bloodborne', _('Could not check whether Steam is running, so nothing was written. '
                                                      'Close Steam completely and press Add to Steam again.',
                                                      'Не удалось проверить, запущен ли Steam, поэтому ничего не записано. '
                                                      'Закройте Steam полностью и нажмите «Добавить в Steam» снова.'))
            return
        if running:
            self.messagebox.showerror('Bloodborne', _('Steam is running. Close Steam completely, also from its tray '
                                                      'icon, and press Add to Steam again.',
                                                      'Steam запущен. Закройте Steam полностью, в том числе в области '
                                                      'уведомлений, и нажмите «Добавить в Steam» снова.'))
            return
        if FROZEN:
            exe, options = PORT_DIR / 'Bloodborne.exe', ''
        else:
            pythonw = Path(sys.executable).with_name('pythonw.exe')
            exe, options = pythonw if pythonw.exists() else Path(sys.executable), f'"{Path(__file__).resolve()}" --play'
        self.collect()  # Bloodborne.exe starts the game with the saved settings
        done, failed = bbport_steam.add_to_accounts(steam, 'Bloodborne', str(exe), str(PORT_DIR), str(exe), options)
        if failed:
            text = _('Could not add the game to Steam: {}', 'Не удалось добавить игру в Steam: {}').format(
                '; '.join(f'{path}: {error}' for path, error in failed))
            if done:  # the other accounts were written: say so, and where
                text += '\n\n' + _('It was added or updated in: {}. An earlier shortcuts.vdf is kept as shortcuts.vdf.bak.',
                                   'Добавлено или обновлено в: {}. Прежний shortcuts.vdf сохранён как shortcuts.vdf.bak.'
                                   ).format('; '.join(str(path) for path, _result in done))
            self.messagebox.showerror('Bloodborne', text)
            return
        added = sum(result == 'added' for _path, result in done)
        self.messagebox.showinfo('Bloodborne', _('Bloodborne is in your Steam library: {} added, {} updated (one shortcut per Steam '
                             'account on this PC). It starts with the settings saved in this launcher. An existing '
                             'shortcuts.vdf is kept as shortcuts.vdf.bak.',
                             'Bloodborne в библиотеке Steam: добавлено {}, обновлено {} (по ярлыку на каждый аккаунт '
                             'Steam на этом ПК). Игра запускается с настройками, сохранёнными в лаунчере. Прежний '
                             'shortcuts.vdf сохранён как shortcuts.vdf.bak.').format(added, len(done) - added))

    def coop_release_server(self):
        """The host's server goes with the launcher (Provi 2026-10-21, Omegadash 2026-10-30: it kept running
        after the launcher was closed), or with the game when that outlives the launcher."""
        if not COOP_INSTALL:
            return
        try:
            bbport_coop.stop_servers_later(PORT_DIR, stop_servers_command())
        except Exception:  # never keep the window open over it
            pass

    def close(self):
        self.coop_release_server()
        try:
            self.coop_flush()
        except Exception:  # never keep the window open over a settings problem
            pass
        try:
            self.collect()
        except Exception:  # never keep the window open over a settings problem
            pass
        if self.installing:
            self.stop()
        self.root.destroy()


# What the update card says while the setup downloads, then while it installs: the launcher closes
# for the setup (it replaces the launcher's files) and the setup's own window shows the rest.
def update_download_note():
    return _("Downloading the update. Don't close the launcher or start the game: the installer opens next, "
             "then the launcher opens again by itself.",
             'Загружается обновление. Не закрывайте лаунчер и не запускайте игру: дальше откроется установщик, '
             'затем лаунчер откроется сам.')


def update_install_note():
    return _("The installer window shows the progress. Don't close it or start the game: the launcher "
             "opens again when it is done.",
             'Окно установщика показывает ход установки. Не закрывайте его и не запускайте игру: лаунчер '
             'откроется снова, когда она закончится.')


# How often the server line checks this PC's co-op server.
SERVER_CHECK_MS = 5000

# How long the launcher stays after it starts the setup, so the setup's window is up before it goes.
UPDATE_HANDOVER_MS = 2000


# Lines of the game's output that say the window exists and the preparation (mods, patches,
# shaders) is over. "Close the launcher when the game starts" waits for the first of them; a game that
# never prints one (or exits first) leaves the launcher open, which is safer than closing it too early.
GAME_UP_LINES = ('GPU: window and Vulkan presenter ready', 'Entering original x86-64 code')
# The window line is printed as the game window is created, not when it is on screen and has the focus.
# This pause keeps the launcher window from vanishing before the game window has taken over, and gives the
# reader thread time to pass on the lines written just after it. A margin, not a measured value.
CLOSE_AFTER_UP_MS = 1500


def game_is_up(text):
    return any(line in text for line in GAME_UP_LINES)


def start_game(command, env, log_path):
    """Starts the game with its output going straight to LOG_PATH (stdout and stderr). A pipe to the
    launcher would break when the launcher closes: the preparation fails with Errno 22 on its next
    message and the game's log is lost. A file keeps filling, in-game restarts included."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, 'wb') as log:
        # Kaniel 2026-11-01: an overlay was said to stop players joining; the log now says which run.
        try:
            log.write(bbport_support.overlay_log_line(bbport_support.vulkan_layers(),
                                                      env.get('VK_LOADER_LAYERS_DISABLE', '')).encode('utf-8'))
            log.flush()
        except (OSError, ValueError):
            pass
        # Linux: a session of its own, which every process of the game stays in (GameJob), the in-game
        # restart's run.py too.
        return subprocess.Popen(command, cwd=PORT_DIR, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                start_new_session=sys.platform != 'win32')


def follow_log(path, finished, emit, interval=0.05, retries=5):
    """Calls EMIT(text) for each complete line added to PATH, and for a last unfinished one, until
    FINISHED() is true and the file is read to its end. A file that cannot be opened or read (antivirus
    holding it, not created yet, removed) is retried with a growing pause, from where it stopped; after
    RETRIES failures in a row the OSError is raised."""
    pending, position, failures, log = b'', 0, 0, None
    try:
        while True:
            over = finished()  # asked first: what was written before it returned is still read below
            try:
                if log is None:
                    log = open(path, 'rb')
                    log.seek(position)
                data = log.read(1 << 16)
                failures = 0
            except OSError:
                if log is not None:
                    log.close()
                    log = None
                failures += 1
                if failures > retries:
                    raise
                time.sleep(interval * 2 ** failures)
                continue
            position += len(data)
            if data:
                pending += data
                cut = pending.rfind(b'\n') + 1
                if cut:
                    emit(pending[:cut].decode('utf-8', errors='replace'))
                    pending = pending[cut:]
            elif over:
                if pending:
                    emit(pending.decode('utf-8', errors='replace'))
                return
            else:
                time.sleep(interval)
    finally:
        if log is not None:
            log.close()


FALLBACK_GRACE_S = 10  # how long the log is still followed after run.py ends, when no job object tells more


def game_over(process, job):
    """True when run.py and everything it started (the in-game restart's launch too) has ended.
    Without a usable job object only run.py is known, and the in-game restart ends it while the new
    launch goes on writing the log: then the end is reported FALLBACK_GRACE_S seconds after run.py's,
    and job.say (when set) is told once that this fallback is in use."""
    alive = job.running() if job else None
    if alive is not None:
        return not alive
    if job is not None and not job.fallback_said:
        job.fallback_said = True
        if job.say:
            job.say('\n' + _('— the launcher could not watch the game processes; after an in-game restart it may '
                             'notice the end up to {} s late —',
                             '— лаунчер не смог отслеживать процессы игры; после перезапуска из игры он может '
                             'заметить завершение с задержкой до {} с —').format(FALLBACK_GRACE_S) + '\n')
    if process.poll() is None:
        return False
    if job is None:
        return True
    if job.ended_at is None:
        job.ended_at = time.monotonic()
    return time.monotonic() - job.ended_at >= FALLBACK_GRACE_S


class JobAccounting(ctypes.Structure):
    """JOBOBJECT_BASIC_ACCOUNTING_INFORMATION."""
    _fields_ = [('TotalUserTime', ctypes.c_int64), ('TotalKernelTime', ctypes.c_int64),
                ('ThisPeriodTotalUserTime', ctypes.c_int64), ('ThisPeriodTotalKernelTime', ctypes.c_int64),
                ('TotalPageFaultCount', ctypes.c_uint32), ('TotalProcesses', ctypes.c_uint32),
                ('ActiveProcesses', ctypes.c_uint32), ('TotalTerminatedProcesses', ctypes.c_uint32)]


def session_processes(session, proc='/proc'):
    """The live processes (not zombies) of a Linux session, by its id: [pid]."""
    found = []
    try:
        entries = os.listdir(proc)
    except OSError:
        return found
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc, entry, 'stat'), 'rb') as file:
                stat = file.read()
        except OSError:
            continue  # gone
        fields = stat[stat.rfind(b')') + 2:].split()  # after "pid (name) ": state, ppid, pgrp, session
        if len(fields) > 3 and fields[0] not in (b'Z', b'X') and fields[3] == str(session).encode():
            found.append(int(entry))
    return found


class GameJob:
    """A Windows job holding run.py and everything it starts: bb-probe.exe and the launches made
    by the in-game restart (no longer descendants of the first process). On Linux the game's own
    session (start_game) holds them the same way."""

    def __init__(self, process):
        self.handle, self.assigned = None, False
        self.say = None  # called with a line for the log when game_over has to do without the job
        self.fallback_said, self.ended_at = False, None
        self.session = None
        if not hasattr(ctypes, 'windll'):
            try:
                if os.getsid(process.pid) == process.pid:  # start_game made it a session leader
                    self.session = process.pid
            except (OSError, AttributeError):
                pass  # already gone, or no sessions here: game_over goes by the process itself
            return
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        self.handle = kernel32.CreateJobObjectW(None, None)
        if self.handle:
            self.assigned = bool(kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(self.handle), ctypes.c_void_p(int(process._handle))))

    def running(self):
        """Whether a process of the job is alive; None when the job could not be used."""
        if self.session is not None:
            return bool(session_processes(self.session))
        if not (self.handle and self.assigned):
            return None
        info = JobAccounting()
        if not ctypes.windll.kernel32.QueryInformationJobObject(ctypes.c_void_p(self.handle), 1,
                                                                ctypes.byref(info), ctypes.sizeof(info), None):
            return None
        return info.ActiveProcesses > 0

    def terminate(self):
        if self.session is not None:
            for pid in session_processes(self.session):
                try:
                    os.kill(pid, signal.SIGKILL)  # as TerminateJobObject: at once, every one
                except OSError:
                    pass
        if self.handle:
            ctypes.windll.kernel32.TerminateJobObject(ctypes.c_void_p(self.handle), 1)

    def close(self):
        if self.handle:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None


def play_without_window(settings):
    """--play: the game with the saved settings (shortcuts, Steam). Output goes to the console
    when there is one and to <saves folder>/last_run.log."""
    attach_stdio()
    log_dir = Path(settings.get('user_dir') or DATA_DIR / 'user')
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / 'last_run.log', 'w', encoding='utf-8', buffering=1) as log:
        process = subprocess.Popen(run_command(), cwd=PORT_DIR, env=game_environment(settings),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        for raw in iter(process.stdout.readline, b''):
            text = raw.decode('utf-8', errors='replace')
            log.write(text)
            try:
                sys.stdout.write(text)
            except (OSError, ValueError):
                pass
        return process.wait()


def play_coop_without_window(app):
    """--play in the co-op release: what PLAY does (bbport_coop.launch_settings), with the saved co-op
    settings and no window. A start that cannot be made says why in a message box. The host's server is
    not started here either: Start server in the launcher starts it."""
    coop = bbport_coop.load_settings(PORT_DIR)

    def prepared(key):
        coop['prepared'] = key
        bbport_coop.save_settings(PORT_DIR, coop)
    try:
        try:
            bbport_coop.back_up_saves(PORT_DIR, 'before PLAY')
        except OSError:
            pass  # a full disk or a locked file costs this one copy, not the game
        settings, root, _note = bbport_coop.launch_settings(PORT_DIR, bbport_coop.played_settings(coop),
                                                            say=lambda _text: None, on_prepared=prepared)
    except bbport_coop.UnknownServer as error:
        show_error_box(_(bbport_coop.UNKNOWN_SERVER_TEXT).format(error.host))
        return 1
    except (RuntimeError, OSError, ValueError) as error:
        show_error_box(str(error))
        return 1
    log_path = bbport_coop.rotate_logs(PORT_DIR)
    threading.Thread(target=bbport_coop.send_reports, args=(PORT_DIR, dict(settings)), daemon=True).start()
    settings = dict(settings, unlocked_fps='1' if bbport_coop.unlocked_fps(app.get('fps_mode')) else '')
    env = bbport_coop.game_environment(game_environment(app), settings, PORT_DIR, root)
    return start_game(run_command(), env, log_path).wait()


def update_ignore(target):
    """What copying an update over TARGET skips: USER_FILES everywhere and, in bin/reshade, what is
    already installed of ReShade.ini and the presets (players edit them; new presets still arrive)."""
    plain = shutil.ignore_patterns(*USER_FILES)

    def ignore(folder, names):
        skipped = set(plain(folder, names))
        relative = Path(folder).relative_to(PORT_DIR).as_posix()
        if relative in ('bin/reshade', 'bin/reshade/presets'):
            kept = ('ReShade.ini',) if relative == 'bin/reshade' else names
            skipped |= {name for name in kept if name in names and (Path(target) / relative / name).exists()}
        return skipped
    return ignore


def install_update(target, wait_pid):
    """--install-update TARGET PID, run by the downloaded version from its temporary folder:
    waits for the old launcher to close, copies this version over TARGET (never the saves,
    settings, mods or ReShade presets) and starts it."""
    target = Path(target)
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x00100000, False, int(wait_pid))  # SYNCHRONIZE
    if handle:
        kernel.WaitForSingleObject(handle, 60000)
        kernel.CloseHandle(handle)
    ignore = update_ignore(target)
    for attempt in range(30):
        try:
            shutil.copytree(PORT_DIR, target, dirs_exist_ok=True, ignore=ignore)
            break
        except OSError:  # a file still in use: the old launcher is closing
            time.sleep(1)
    else:
        ctypes.windll.user32.MessageBoxW(None, _(
            'Could not install the update. Download it from the releases page.',
            'Не удалось установить обновление. Скачайте его со страницы релизов.'), 'Bloodborne', 0x10)
        webbrowser.open(RELEASES_PAGE)
        return 1
    subprocess.Popen([str(target / 'BLauncher.exe')], cwd=str(target))
    return 0


# PROCESS_MITIGATION_POLICY's ProcessRedirectionTrustPolicy (Windows 11 RedirectionGuard).
REDIRECTION_TRUST_POLICY = 16


def redirection_guarded():
    """Whether Windows refuses this process any path through a folder link a user made (the
    RedirectionGuard mitigation: WinError 448). Kaniel 2026-10-14: the launcher the installer's last
    page started inherited it from the installer, and PLAY could not read the game view (links to the
    player's own copy)."""
    kernel = ctypes.windll.kernel32
    query = getattr(kernel, 'GetProcessMitigationPolicy', None)
    if query is None:
        return False
    query.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t]
    query.restype = ctypes.c_int
    value = ctypes.c_uint32(0)
    current = ctypes.c_void_p(-1)  # GetCurrentProcess's pseudo handle
    if not query(current, REDIRECTION_TRUST_POLICY, ctypes.byref(value), ctypes.sizeof(value)):
        return False
    return bool(value.value & 1)


def restart_without_redirection_guard():
    """Starts this launcher again through Explorer, whose children have no such rule. Once a minute
    at most (a marker file), so a launcher Explorer starts guarded all the same never loops. True
    when it was started."""
    marker = DATA_DIR / 'relaunched.txt'
    try:
        if marker.is_file() and time.time() - marker.stat().st_mtime < 60:
            return False
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("the launcher started again without the installer's RedirectionGuard\n",
                          encoding='utf-8')
    except OSError:
        return False
    windows = os.environ.get('SystemRoot', r'C:\Windows')
    subprocess.Popen([str(Path(windows) / 'explorer.exe'), str(PORT_DIR / 'BLauncher.exe')])
    return True


def main():
    """start_launcher, with any failure (a window that cannot open, --play, the uninstaller, an update) written to
    user/log/launcher-errors.txt and shown: frozen and windowed, an uncaught error was only PyInstaller's popup,
    and before the window no log was kept at all (Kaniel 2026-10-27: "writes 0 logs")."""
    try:
        start_launcher()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        details = traceback.format_exc()
        log = record_startup_failure(details)
        where = str(log) if log else _('no log could be written', 'журнал записать не удалось')
        show_error_box(_('The launcher could not start. The details are in:\n{}\n\n{}',
                         'Лаунчер не смог запуститься. Подробности в файле:\n{}\n\n{}').format(where, details[-1500:]))
        sys.exit(1)


def record_startup_failure(text):
    """Adds TEXT to user/log/launcher-errors.txt, or to %TEMP% when that folder cannot be written (an install
    under Program Files, a read-only drive). Returns the file written, None when neither could be."""
    stamp = f'--- launcher failed {time.strftime("%Y-%m-%d %H:%M:%S")} (arguments: {sys.argv[1:]})\n'
    for log in (DATA_DIR / 'user' / 'log' / 'launcher-errors.txt',
                Path(tempfile.gettempdir()) / 'BLauncher-errors.txt'):
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, 'a', encoding='utf-8') as file:
                file.write(stamp + text + ('' if text.endswith('\n') else '\n'))
            return log
        except OSError:
            continue
    return None


def show_error_box(text):
    try:
        ctypes.windll.user32.MessageBoxW(None, text, COOP_NAME if COOP_INSTALL else 'Bloodborne', 0x10)  # MB_ICONERROR
    except (AttributeError, OSError):
        pass


def start_launcher():
    global LANG
    args = sys.argv[1:]
    bbport_coop.use_system_certificates()
    if args and args[0] in ('--run', '--script'):
        sys.exit(run_role(args))
    if args == ['--relaunch']:  # BLauncher.exe asks before it opens a window
        sys.exit(0 if redirection_guarded() and restart_without_redirection_guard() else 1)
    if args[:1] == ['--coop-uninstall']:
        # The uninstaller: the host's servers stop, the game view goes as links, never the game behind
        # them, and what the launcher made goes with it (bbport_coop.uninstall).
        try:
            bbport_coop.uninstall(PORT_DIR)
        except Exception:  # an uninstall never stops for it: Inno removes its own files after this
            import traceback
            record_startup_failure(traceback.format_exc())
        sys.exit(0)
    if args[:1] == [bbport_coop.STOP_WHEN_UNUSED]:
        # Left behind by a launcher that closed while a co-op server ran: the server stops once no game and
        # no launcher window of this install is left.
        try:
            bbport_coop.stop_servers_when_unused(PORT_DIR)
        except Exception:  # no window to say it in: the log keeps it
            import traceback
            record_startup_failure(traceback.format_exc())
        sys.exit(0)
    settings = load_app_settings()
    LANG = settings.get('ui_language') or windows_language()
    if args[:1] == ['--install-update'] and len(args) == 3:
        sys.exit(install_update(args[1], args[2]))
    if FROZEN and UPDATE_DIR not in PORT_DIR.parents:
        shutil.rmtree(UPDATE_DIR, ignore_errors=True)  # what a finished update left behind
    # Without a usable game folder there is nothing to play yet: open the launcher instead. The co-op
    # release plays co-op from Bloodborne.exe and Steam too (LeWhiske 2026-11-05: it started the plain
    # game, which could not reach the server); unfinished co-op settings open the launcher.
    if '--play' in args and COOP_INSTALL:
        if bbport_coop.can_play_unattended(bbport_coop.load_settings(PORT_DIR)):
            sys.exit(play_coop_without_window(settings))
    elif '--play' in args and (Path(settings['game_dir'] or '.') / 'eboot.bin').is_file():
        sys.exit(play_without_window(settings))
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    except (AttributeError, OSError):
        pass
    log = open_launcher_errors()  # before the window: a crash on the way to it leaves its trace too
    try:
        root = bbport_window.Window(bbport_window.parent_link() or bbport_window.child_link(
            bbport_window.window_program(PORT_DIR)))
        keep_launcher_errors(root, log)
        messagebox, filedialog = bbport_window.modules(root)
        messagebox.words = lambda: (_('OK'), _('Cancel', 'Отмена'), _('Yes', 'Да'), _('No', 'Нет'))
        Launcher(root, messagebox, filedialog)
        root.mainloop()
    finally:
        if log is not None:  # main() appends what went wrong to the same file
            import faulthandler
            faulthandler.disable()
            log.close()


def open_launcher_errors():
    """user/log/launcher-errors.txt, open for the window's life with faulthandler writing to it; None when it
    cannot be opened."""
    import faulthandler
    try:
        folder = DATA_DIR / 'user' / 'log'
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / 'launcher-errors.txt', 'a', encoding='utf-8', buffering=1)
    except OSError:
        return None
    log.write(f'--- launcher started {time.strftime("%Y-%m-%d %H:%M:%S")}\n')
    faulthandler.enable(log)
    return log


def keep_launcher_errors(root, log):
    """The windowed launcher has no console: a fault of the process and an error in a window callback go
    to user/log/launcher-errors.txt, so a crash leaves its cause behind (Kaniel 2026-10-17)."""
    import traceback
    if log is None:
        return

    def report(kind, value, trace):
        log.write(''.join(traceback.format_exception(kind, value, trace)))
    root.report_callback_exception = report
    root.launcher_errors = log  # kept open for faulthandler while the window lives


if __name__ == '__main__':
    main()
