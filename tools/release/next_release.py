# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""The next release's version and what's-new list, for the build on GitHub (windows.yml).

  next_release.py version                 one patch above the newest v<x.y.z> tag, at least FIRST
  next_release.py notes <version> <file>  a release's text: the list in docs/release-notes/v<version>.md,
                                          or the commits since that tag that players notice (feat, fix,
                                          perf), newest first
"""
import pathlib
import re
import subprocess
import sys

FIRST = (1, 6, 0)  # the fork started from the project's 1.5.0, whose own next ones are 1.5.x
WRITTEN = pathlib.Path(__file__).resolve().parents[2] / 'docs' / 'release-notes'
SUBJECT = re.compile(r'^(feat|fix|perf)(?:\([^)]*\))?!?: (.+)$')


def next_version(tags):
    found = [tuple(map(int, match.groups())) for tag in tags
             if (match := re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)', tag.strip()))]
    newest = max(found, default=None)
    if newest is None or newest < FIRST:
        return '.'.join(map(str, FIRST))
    return f'{newest[0]}.{newest[1]}.{newest[2] + 1}'


def changes(subjects):
    """The players' part of the commits' first lines, as sentences."""
    points = []
    for subject in subjects:
        match = SUBJECT.match(subject.strip())
        if match:
            point = match[2].strip().rstrip('.')
            point = point[0].upper() + point[1:] + '.'
            if point not in points:
                points.append(point)
    return points


def notes(version, points, setup, portable):
    listed = '\n'.join(f'- {point}' for point in points) or '- Maintenance only: nothing changes in the game.'
    return f"""**What's new in v{version}**

{listed}

**Already installed?** Open syan's Better Co-op and press **Update** next to PLAY. Saves, settings and mods are kept. Everyone in a team needs the same version.

**New players**: run `{setup}`, or unpack `{portable}` anywhere and start `BLauncher.exe`. You need your own Bloodborne 1.09; no game files are included.

A fork of [Yharnam Together](https://github.com/Amanises-Yharnam-Together/BBSC-Yharnam-Together). Its versions do not play with this one's.
"""


def git(*arguments):
    return subprocess.run(['git', *arguments], check=True, capture_output=True, encoding='utf-8').stdout.splitlines()


def main(argv):
    tags = git('tag', '--list', 'v*', '--merged', 'HEAD')
    if argv == ['version']:
        print(next_version(tags))
        return 0
    if len(argv) == 3 and argv[0] == 'notes':
        written = WRITTEN / f'v{argv[1]}.md'
        if written.is_file():
            points = [line[2:].strip() for line in written.read_text(encoding='utf-8').splitlines()
                      if line.startswith('- ')]
        else:
            plain = [tag for tag in tags if re.fullmatch(r'v\d+\.\d+\.\d+', tag)]
            if not plain:
                print(f'next release: no release yet, so its list is written by hand: {written}', file=sys.stderr)
                return 1
            newest = max(plain, key=lambda tag: tuple(map(int, tag[1:].split('.'))))
            points = changes(git('log', '--no-merges', '--format=%s', f'{newest}..HEAD'))
        stem = f'syans-Better-Co-op-v{argv[1]}'
        pathlib.Path(argv[2]).write_text(notes(argv[1], points, f'{stem}-setup.exe', f'{stem}-portable.zip'),
                                         encoding='utf-8', newline='\n')
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
