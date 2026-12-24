#!/usr/bin/env python3
"""Lists the draws of a glitch report (F9, docs/BBPORT.md) whose data would tear a model apart:
NaN or huge numbers in constants (bones among them), vertices far from the rest of their model,
and indices past the vertex buffer.

    python tools/re/glitch_draws.py <user/log/glitch-...> [--than <a healthy report>] [--all] [--vs HASH]

A report has three frames in a row (draws.txt, draws-2.txt, draws-3.txt): a picture that flickers is
broken in some of them only.

Constants may hold integers or nothing, and not every shader has its positions first, so a healthy
frame has odd draws too: --than leaves out what another report has for the same shader.
"""
import argparse
import bisect
import collections
import math
import pathlib
import re
import struct
import sys

HUGE = 1e6  # an area is a few thousand metres across


class Memory:
    """draws.bin, gpu.bin or memory.bin: records of address, size and bytes."""

    def __init__(self, path, instead=None):
        self.instead = instead  # where to look for what is not here
        self.data = path.read_bytes()
        self.at = {}
        offset = 0
        while offset + 16 <= len(self.data):
            address, size = struct.unpack_from('<QQ', self.data, offset)
            if size > self.at.get(address, (0, 0))[1]:
                self.at[address] = (offset + 16, size)
            offset += 16 + size
        self.starts = sorted(self.at)
        self.longest = max((size for _, size in self.at.values()), default=0)

    def read(self, address, size):
        """The bytes at `address`, or None when they are not all in the file."""
        data = self.find(address, size)
        return self.instead.read(address, size) if data is None and self.instead else data

    def find(self, address, size):
        out = bytearray()
        while len(out) < size:
            here = address + len(out)
            i = bisect.bisect_right(self.starts, here) - 1
            while i >= 0 and self.starts[i] + self.at[self.starts[i]][1] <= here:  # ranges overlap in gpu.bin
                i = i - 1 if here - self.starts[i] < self.longest else -1
            if i < 0:
                return None
            start = self.starts[i]
            offset, length = self.at[start]
            skip = here - start
            out += self.data[offset + skip:offset + min(length, skip + size - len(out))]
        return bytes(out)


def parse(path):
    draws = []
    for line in path.read_text(errors='replace').splitlines():
        w = line.split()
        if line.startswith('draw '):
            draws.append({'n': int(w[1]), 'pass': int(w[3]), 'vs': w[5], 'ps': w[7], 'indices': int(w[9]),
                          'instances': int(w[11]), 'buf': [], 'vb': [], 'ib': None, 'tex': []})
        elif line.startswith('  buf '):
            own = int(w[7][1:]) if len(w) > 7 and w[7].startswith('#') else None
            draws[-1]['buf'].append({'stage': w[1], 'slot': int(w[3]), 'at': own or int(w[4], 16), 'size': int(w[6])})
        elif line.startswith('  vb '):
            draws[-1]['vb'].append({'slot': int(w[1]), 'at': int(w[2], 16), 'stride': int(w[4]), 'records': int(w[6])})
        elif line.startswith('  ib '):
            draws[-1]['ib'] = {'at': int(w[1], 16), 'count': int(w[3]), 'bytes': int(w[5])}
        elif line.startswith('  tex '):
            draws[-1]['tex'].append(line[6:])
    return draws


def bad_floats(data):
    """(index, value) of the numbers no matrix or colour holds. Integers read as floats are tiny."""
    values = struct.unpack(f'<{len(data) // 4}f', data[:len(data) & ~3])
    return [(i, v) for i, v in enumerate(values) if not math.isfinite(v) or abs(v) > HUGE]


def named(name, frame, end):
    return f'{name}{end}' if frame == 1 else f'{name}-{frame}{end}'


def frames(folder):
    return [frame for frame in range(1, 10) if (folder / named('draws', frame, '.txt')).exists()]


def load(folder, frame=1):
    """The game's memory as the frame's draws saw it (draws-2.bin on: only what changed since the
    frame before), and over it what the GPU had (animated vertices and bones, which the game's
    memory never gets)."""
    memory = None
    for i in range(1, frame + 1):
        if (path := folder / named('draws', i, '.bin')).exists():
            memory = Memory(path, memory)
    gpu = folder / named('gpu', frame, '.bin')
    return memory, Memory(gpu, memory) if gpu.exists() else memory


def shared(draws, most=8):
    """The constants many draws share: one that is all zero is the engine's own empty one, no loss."""
    used = collections.Counter(b['at'] for draw in draws for b in draw['buf'])
    return {at for at, times in used.items() if times > most}


def check(draw, memory, gpu=None, common=()):
    gpu = gpu or memory
    out = []
    for b in draw['buf']:
        size = min(b['size'], 64 << 10)
        data = gpu.read(b['at'], size)
        if data is None:
            out.append(f"constants slot {b['slot']} ({b['size']} bytes) not in the report")
            continue
        bad = bad_floats(data)
        if bad:
            out.append(f"constants slot {b['slot']} at {b['at']:#x} ({b['size']} bytes): {len(bad)} bad, first "
                       + ', '.join(f'[{i}]={v:g}' for i, v in bad[:4]))
        if not any(data) and b['at'] not in common:
            out.append(f"constants slot {b['slot']} all zero, at {b['at']:#x} ({b['size']} bytes)")
    ib, vb = draw['ib'], next((v for v in draw['vb'] if v['slot'] == 0), None)
    if not ib or not vb or vb['stride'] < 12:
        return out
    raw = gpu.read(ib['at'], ib['count'] * ib['bytes'])
    if raw is None:
        return out + ['indices not in the report']
    indices = set(struct.unpack(f"<{ib['count']}{'H' if ib['bytes'] == 2 else 'I'}", raw))
    indices.discard(0xffff if ib['bytes'] == 2 else 0xffffffff)
    past = [i for i in indices if i >= vb['records']]
    if past:
        out.append(f"{len(past)} indices past the {vb['records']} vertices, up to {max(past)}")
    points, missing = [], 0
    for i in indices.difference(past):
        data = gpu.read(vb['at'] + i * vb['stride'], 12)
        if data is None:
            missing += 1
        else:
            points.append((i, struct.unpack('<3f', data)))
    if missing:
        out.append(f'{missing} vertices not in the report')
    bad = [(i, p) for i, p in points if not all(math.isfinite(c) and abs(c) < HUGE for c in p)]
    if bad:
        out.append(f'{len(bad)} vertices with bad positions, first {bad[0][0]}: ' + ' '.join(f'{c:g}' for c in bad[0][1]))
    good = [p for i, p in points if all(math.isfinite(c) and abs(c) < HUGE for c in p)]
    if len(good) >= 50:
        middle = [sorted(p[a] for p in good)[len(good) // 2] for a in range(3)]
        far = sorted(max(abs(p[a] - middle[a]) for a in range(3)) for p in good)
        if far[-1] > 20 * max(far[len(far) * 9 // 10], 0.05):
            out.append(f'a vertex {far[-1]:.1f} from the middle, 90% within {far[len(far) * 9 // 10]:.2f}')
    return out


def kind(draw, note):
    """What a note is about, without its numbers: the same for a shader's draws in every frame."""
    return draw['vs'], ' '.join(note.split()[:3] if note.startswith('constants') else re.findall('[a-z]{3,}', note)[:3])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('folder', type=pathlib.Path)
    a.add_argument('--than', type=pathlib.Path, help='a report of a healthy frame, in the same place if possible')
    a.add_argument('--all', action='store_true', help='every draw, not only the suspicious ones')
    a.add_argument('--vs', default='', help='only draws of this vertex shader')
    args = a.parse_args()
    print((args.folder / 'state.txt').read_text(errors='replace') if (args.folder / 'state.txt').exists() else '')
    usual = set()
    if args.than:
        healthy = load(args.than)
        theirs = parse(args.than / 'draws.txt')
        usual = {kind(draw, note) for draw in theirs for note in check(draw, *healthy, shared(theirs))}
    for frame in frames(args.folder):
        show(args, frame, usual)


def show(args, frame, usual):
    draws, memory = parse(args.folder / named('draws', frame, '.txt')), load(args.folder, frame)
    common = shared(draws)
    found = 0
    for draw in draws:
        if args.vs not in draw['vs']:
            continue
        notes = [note for note in check(draw, *memory, common) if kind(draw, note) not in usual]
        found += bool(notes)
        if notes or args.all:
            print(f"draw {draw['n']} pass {draw['pass']} vs {draw['vs'][-8:]} ps {draw['ps'][-8:]} "
                  f"{draw['indices']} indices x{draw['instances']}")
            for note in notes:
                print('   ', note)
            for texture in draw['tex'][:2]:
                print('    tex', texture)
    print(f'frame {frame}: {len(draws)} draws, {found} with something odd')


if __name__ == '__main__':
    sys.exit(main())
