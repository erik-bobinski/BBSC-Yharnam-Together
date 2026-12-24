#!/usr/bin/env python3
"""What a bug report (F9, docs/BBPORT.md) says, but for its draws (glitch_draws.py): the state of the
game, what went wrong before the press, and how two players' games differ.

    python tools/re/glitch_state.py REPORT [OTHER] [--seconds 60] [--log] [--sheet pictures.jpg]

REPORT and OTHER: a glitch-<time> folder, its small.zip, or a support bundle (its newest report).
With OTHER, the teammate's report, the event flags only one of the two has are listed: most co-op
bugs are two games that disagree.
"""
import argparse
import collections
import io
import math
import pathlib
import re
import struct
import sys
import zipfile


class Report:
    """A report's files, from a folder or a zip."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.zip = None
        if self.path.is_file():
            self.zip = zipfile.ZipFile(self.path)
            inner = sorted(name for name in self.zip.namelist() if re.search(r'glitch-\d+-\d+\.zip$', name))
            if inner:
                self.zip = zipfile.ZipFile(io.BytesIO(self.zip.read(inner[-1])))

    def bytes(self, name):
        try:
            return self.zip.read(name) if self.zip else (self.path / name).read_bytes()
        except (KeyError, OSError):
            return b''

    def text(self, name):
        return self.bytes(name).decode('utf-8', 'replace').replace('\r\n', '\n')

    def names(self, folder):
        if self.zip:
            return sorted(name for name in self.zip.namelist() if name.startswith(folder + '/'))
        return sorted(f'{folder}/{path.name}' for path in (self.path / folder).glob('*.jpg'))


def flags_on(data):
    """flags.bin's flags that are on, and the blocks it has (bbport_report_flags.h)."""
    if data[:8] != b'BBFLAGS1':
        return set(), set(), 1
    per_block, size, count = struct.unpack_from('<III', data, 8)
    on, blocks = set(), set()
    for i in range(count):
        at = 20 + i * (4 + size)
        block, = struct.unpack_from('<I', data, at)
        blocks.add(block)
        for byte, value in enumerate(data[at + 4:at + 4 + size]):
            for bit in range(8):
                if value & 0x80 >> bit and byte * 8 + bit < per_block:
                    on.add(block * per_block + byte * 8 + bit)
    return on, blocks, per_block


def about(flag):
    """What a flag belongs to, as far as the co-op code knows (emulator/src/core/bloodborne_altar.h)."""
    group, rest = divmod(flag, 100_000)
    for first, what in ((940, "altar {}'s record"), (140, "altar {}'s dungeon"), (540, "altar {}'s items"),
                        (740, "altar {}'s lantern requests")):
        if first <= group < first + 7:
            what = what.format(group - first + 1)
            return what + (', lanterns' if first == 140 and 7810 <= rest < 8192 else '')
    if group == 129 or group == 929:
        return 'the current dungeon (each player its own)'
    if 10_000_000 <= flag < 100_000_000:
        return f'area {flag // 1_000_000}, block {flag // 100_000 % 10}'
    return f'flags {flag // 1000 * 1000}'


def grouped(flags, most=12):
    groups = collections.defaultdict(list)
    for flag in sorted(flags):
        groups[about(flag)].append(flag)
    return [f'  {what}: {len(some)}: {" ".join(map(str, some[:most]))}{" ..." if len(some) > most else ""}'
            for what, some in groups.items()]


def compare(mine, theirs):
    (a, a_blocks, size), (b, b_blocks, _) = flags_on(mine.bytes('flags.bin')), flags_on(theirs.bytes('flags.bin'))
    if not a_blocks or not b_blocks:
        return ['one of the reports has no event flags']
    both = a_blocks & b_blocks
    out = []
    for title, only in (('on here only', a - b), ('on there only', b - a)):
        only = {flag for flag in only if flag // size in both}
        out += [f'{title}: {len(only)}'] + grouped(only)
    return out


def behind_server(report):
    team = {int(line) for line in report.text('team-flags.txt').split()}
    on, blocks, size = flags_on(report.bytes('flags.bin'))
    return {flag for flag in team - on if flag // size in blocks}


def slowest(report):
    rows = [line.split(',') for line in report.text('flight.csv').splitlines()[1:] if line]
    worst = sorted(rows, key=lambda row: float(row[3]), reverse=True)[:3]
    return [f'  {row[0]} {float(row[3]):.0f} ms, {float(row[2]):.0f} FPS, map {row[1]}' for row in worst if float(row[3]) > 100]


def moved(report, seconds):
    """How far each player went in moves.txt's last `seconds`, and whether this one's stick did it."""
    tracks = collections.defaultdict(list)
    for line in report.text('moves.txt').splitlines():
        when, _, rest = line.partition(' ')
        if float(when) < -seconds:
            continue
        for i, place in enumerate(rest.split('; ')):
            words = place.split()
            if len(words) == 4:
                tracks[i].append((float(when), words[0], [float(w) for w in words[1:]]))
    out = []
    for i, track in tracks.items():
        way = sum(math.dist(a[2], b[2]) for a, b in zip(track, track[1:]) if a[1] == b[1])
        out.append(f"  {'this player' if i == 0 else f'teammate {i}'}: {way:.1f} m, "
                   + ' -> '.join(f'({", ".join(f"{v:.2f}" for v in at[2])})' for at in (track[0], track[-1])))
    if out:
        # ms, buttons, then the left stick: 128 is its middle.
        sticks = [[int(w) for w in line.split()] for line in report.text('input.txt').splitlines()]
        end = 120_000 - seconds * 1000
        # A stick held since before then has its line there.
        used = any(max(abs(s[2] - 128), abs(s[3] - 128)) > 20
                   for s, after in zip(sticks, sticks[1:] + [[math.inf]]) if after[0] > end)
        out.append(f"  this player's left stick: {'used' if used else 'not touched'}")
    return out


def troubles(report, seconds, everything):
    """detail.txt's warnings and worse of the last `seconds`, repeats counted."""
    lines, last = [], {}
    for line in report.text('detail.txt').splitlines():
        when, _, rest = line.partition(' ')
        try:
            if float(when) < -seconds:
                continue
        except ValueError:
            continue
        if not everything and '<Info>' in rest:
            continue
        what = re.sub(r'0x[0-9a-fA-F]+|\d+', '#', rest)
        if not everything and what in last:
            last[what][1] += 1
            continue
        last[what] = [line, 1]
        lines.append(last[what])
    return ['  ' + line + (f'  (x{count})' if count > 1 else '') for line, count in lines]


def sheet(report, path):
    from PIL import Image, ImageDraw
    names = report.names('before') + report.names('after')
    names.sort(key=lambda name: float(re.search(r'([+-][\d.]+)s\.jpg', name).group(1)))
    if not names:
        return 'no pictures in the report'
    columns, width, height = 8, 320, 180
    out = Image.new('RGB', (columns * width, -(-len(names) // columns) * height))
    for i, name in enumerate(names):
        with Image.open(io.BytesIO(report.bytes(name))) as picture:
            picture = picture.convert('RGB')
            picture.thumbnail((width, height))
        at = (i % columns * width, i // columns * height)
        out.paste(picture, at)
        ImageDraw.Draw(out).text((at[0] + 4, at[1] + 2), name.split('/')[1][:-4], fill=(255, 255, 0))
    out.save(path)
    return f'{len(names)} pictures in {path}'


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('report')
    a.add_argument('other', nargs='?')
    a.add_argument('--seconds', type=float, default=60)
    a.add_argument('--log', action='store_true', help='every line of the log, not only warnings and worse')
    a.add_argument('--sheet', type=pathlib.Path, help='writes the small pictures on one sheet (needs Pillow)')
    args = a.parse_args()
    report = Report(args.report)
    print(report.text('state.txt'))
    if freeze := report.text('freeze.txt'):
        print('the game was stuck\n  ' + freeze.replace('\n', '\n  '))
    missing = behind_server(report)
    if missing:
        print(f"on in the server's world, off here: {len(missing)}", *grouped(missing), sep='\n')
    if way := moved(report, args.seconds):
        print(f'moved in the last {args.seconds:g} s', *way, sep='\n')
    if slow := slowest(report):
        print('longest frames of the last ten minutes', *slow, sep='\n')
    print(f'log, the last {args.seconds:g} s', *troubles(report, args.seconds, args.log), sep='\n')
    if args.other:
        other = Report(args.other)
        print('\n' + other.text('state.txt'))
        moments = [re.search(r'^moment (\w+)', r.text('state.txt'), re.M) for r in (report, other)]
        if all(moments) and moments[0].group(1) != moments[1].group(1):
            print('NOT the same moment: each of the two players pressed for itself')
        print(*compare(report, other), sep='\n')
    if args.sheet:
        print(sheet(report, args.sheet))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
