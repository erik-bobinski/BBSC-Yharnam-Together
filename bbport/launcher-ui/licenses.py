#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Writes the licenses of everything compiled into the launcher's window: licenses.py OUTPUT [CARGO]

GPUI and the other crates want their license texts passed on with the program. cargo knows the crates of the
Windows build; each crate's folder has its texts."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = 'x86_64-pc-windows-msvc'
NAMES = ('license', 'licence', 'copying', 'notice', 'copyright', 'unlicense')


def crates(cargo):
    """The packages the window is built from, by name; not ours, and not what only builds them."""
    data = json.loads(subprocess.run([cargo, 'metadata', '--format-version', '1', '--locked', '--filter-platform', TARGET],
                                     cwd=HERE, capture_output=True, check=True).stdout)
    nodes = {node['id']: node for node in data['resolve']['nodes']}
    wanted, waiting = set(), [data['resolve']['root']]
    while waiting:
        crate = waiting.pop()
        if crate not in wanted:
            wanted.add(crate)
            waiting += [dep['pkg'] for dep in nodes[crate]['deps'] if any(kind['kind'] is None for kind in dep['dep_kinds'])]
    wanted.discard(data['resolve']['root'])
    return sorted((package for package in data['packages'] if package['id'] in wanted),
                  key=lambda package: (package['name'], package['version']))


def texts(package):
    folder = Path(package['manifest_path']).parent
    return [path.read_text(encoding='utf-8', errors='replace').strip() for path in sorted(folder.iterdir())
            if path.is_file() and path.name.lower().startswith(NAMES)]


def document(packages):
    """Each text once, under the crates that carry it."""
    carried = {}
    for package in packages:
        name = f'{package["name"]} {package["version"]} ({package["license"] or "see its file"})'
        for text in texts(package) or [f'No text in the package. Its page: {package["repository"] or package["homepage"]}']:
            carried.setdefault(text, []).append(name)
    parts = ['The launcher\'s window (BLauncher.exe) is built from these Rust crates. Each keeps its own license.']
    parts += ['\n'.join(names) + '\n\n' + text for text, names in carried.items()]
    return ('\n\n' + '=' * 100 + '\n\n').join(parts) + '\n'


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__.splitlines()[0])
    found = crates(sys.argv[2] if len(sys.argv) == 3 else 'cargo')
    Path(sys.argv[1]).write_text(document(found), encoding='utf-8', newline='\n')
    print(f'{len(found)} crates')
