# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for glitch_state.py on small hand-made reports.

Run: py -3.12 -m unittest discover -s tools\\re\\tests
"""
import io
import pathlib
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import glitch_state as tool  # noqa: E402


def flags(*on, blocks=(12, 94000, 14007)):
    out = b'BBFLAGS1' + struct.pack('<III', 1000, 125, len(blocks))
    for block in blocks:
        data = bytearray(125)
        for flag in on:
            if flag // 1000 == block:
                data[flag % 1000 // 8] |= 0x80 >> flag % 1000 % 8
        out += struct.pack('<I', block) + data
    return out


class GlitchState(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name)

    def folder(self, name, **files):
        folder = self.root / name
        folder.mkdir()
        for file, data in files.items():
            (folder / file.replace('_', '.', 1)).write_bytes(data if isinstance(data, bytes) else data.encode())
        return folder

    def test_flags(self):
        on, blocks, size = tool.flags_on(flags(12999, 94000000, 14007810))
        self.assertEqual((on, blocks, size), ({12999, 94000000, 14007810}, {12, 94000, 14007}, 1000))
        self.assertEqual(tool.flags_on(b''), (set(), set(), 1))

    def test_two_players(self):
        mine = tool.Report(self.folder('mine', flags_bin=flags(12001, 14007810)))
        theirs = tool.Report(self.folder('theirs', flags_bin=flags(12001, 94000003, 5000, blocks=(12, 94000, 14007, 5))))
        self.assertEqual(tool.compare(mine, theirs),
                         ['on here only: 1', "  altar 1's dungeon, lanterns: 1: 14007810", 'on there only: 1',
                          "  altar 1's record: 1: 94000003"], 'a block one game has not loaded tells nothing')

    def test_behind_the_server(self):
        report = tool.Report(self.folder('behind', flags_bin=flags(12001)))
        (report.path / 'team-flags.txt').write_text('12001\n12002\n99000000\n')
        self.assertEqual(tool.behind_server(report), {12002})

    def test_who_moved(self):
        report = tool.Report(self.folder('moves', moves_txt='-90.000 0x1 0.00 0.00 0.00; 0x1 -\n-9.000 0x1 0.00 0.00 0.00; 0x1 -\n'
                                         '-5.000 0x1 3.00 4.00 0.00; 0x1 1.00 0.00 0.00\n',
                                         input_txt='0 0 128 0 128 128 0 0\n10000 0 128 128 128 128 0 0\n'))
        self.assertEqual(tool.moved(report, 60),
                         ['  this player: 5.0 m, (0.00, 0.00, 0.00) -> (3.00, 4.00, 0.00)',
                          '  teammate 1: 0.0 m, (1.00, 0.00, 0.00) -> (1.00, 0.00, 0.00)', "  this player's left stick: not touched"])

    def test_the_log(self):
        report = tool.Report(self.folder('log', detail_txt='-90.000 [A] <Error> old\n-3.000 [A] <Info> fine\n'
                                         '-2.000 [A] <Warning> lost 5 of 0x1f\n-1.000 [A] <Warning> lost 6 of 0x2f\n'))
        self.assertEqual(tool.troubles(report, 60, False), ['  -2.000 [A] <Warning> lost 5 of 0x1f  (x2)'])
        self.assertEqual(len(tool.troubles(report, 60, True)), 3)

    def test_a_support_bundle(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as made:
            made.writestr('state.txt', 'the newest')
            made.writestr('before/-01.000s.jpg', 'x')
        with zipfile.ZipFile(self.root / 'bundle.zip', 'w') as bundle:
            bundle.writestr('bug-reports/glitch-20261224-010000.zip', b'')
            bundle.writestr('bug-reports/glitch-20261224-020000.zip', inner.getvalue())
            bundle.writestr('bug-reports/glitch-20261224-020000-save.zip', b'')
        report = tool.Report(self.root / 'bundle.zip')
        self.assertEqual((report.text('state.txt'), report.names('before'), report.bytes('none')),
                         ('the newest', ['before/-01.000s.jpg'], b''))


if __name__ == '__main__':
    unittest.main()
