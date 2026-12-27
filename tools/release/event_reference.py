# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""The co-op event files a release is tested with, as hashes (event-reference.json).

They come from the game, which a build on GitHub does not have, so tools/release holds the list. It
fits one event patcher: a changed tools/re/party_boss_events.py needs a new one.

  event_reference.py make <game event dir>   make the list again, on a PC with the game (1.09)
  event_reference.py write <file>            the list as a release carries it; stops when it is old
"""
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
KEPT = HERE / 'event-reference.json'
PATCHER = HERE.parent / 're' / 'party_boss_events.py'


class OldReference(Exception):
    pass


def patcher_sum(patcher=PATCHER):
    """The patcher's SHA-256 with plain line ends: a Windows checkout has others."""
    return hashlib.sha256(pathlib.Path(patcher).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def hashes(manifest):
    """The patcher's manifest without its edits."""
    return {name: {'input_sha256': entry['input_sha256'], 'output_sha256': entry['output_sha256']}
            for name, entry in sorted(manifest['files'].items())}


def for_release(kept, patcher):
    """What a release carries, or OldReference when the list is from another patcher."""
    if kept.get('patcher_sha256') != patcher:
        raise OldReference('tools/release/event-reference.json is from another party_boss_events.py: '
                              'run event_reference.py make <game event dir> where the game is')
    if not kept.get('files'):
        raise OldReference('tools/release/event-reference.json names no files')
    return {'files': kept['files']}


def text(value):
    return json.dumps(value, indent=2) + '\n'


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == 'make':
            with tempfile.TemporaryDirectory() as folder:
                made = pathlib.Path(folder) / 'event'
                subprocess.run([sys.executable, str(PATCHER), str(made), argv[1]], check=True,
                               stdout=subprocess.DEVNULL)
                manifest = json.loads((made / 'manifest.json').read_text(encoding='utf-8'))
            KEPT.write_text(text({'patcher_sha256': patcher_sum(), 'files': hashes(manifest)}),
                            encoding='utf-8', newline='\n')
        elif len(argv) == 2 and argv[0] == 'write':
            kept = json.loads(KEPT.read_text(encoding='utf-8'))
            pathlib.Path(argv[1]).write_text(text(for_release(kept, patcher_sum())), encoding='utf-8', newline='\n')
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (OldReference, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f'event reference: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
