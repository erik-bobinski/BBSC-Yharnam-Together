"""The co-op rules on maps whose event files a mod replaces (scripts/coop_events.py, mods.py)."""
from paths import ROOT
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import coop_events
import mods

sys.path.insert(0, str(ROOT.parent / 'tools' / 're' / 'tests'))
from test_party_boss_events import (DCX_HEADER, build_emevd, host_fog_event,  # noqa: E402
                                    phantom_fog_event, tool)

MAP = 'm24_01_00_00.emevd.dcx'
FOG = tool.save_dcx(DCX_HEADER, build_emevd({12414730: host_fog_event(), 12414731: phantom_fog_event()}))
PLAIN = tool.save_dcx(DCX_HEADER, build_emevd({7: [(2003, 2, bytes(8))]}))


class CoopEventsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / 'CUSA03173'
        self.files('CUSA03173', {MAP: b'the game', 'm22_00_00_00.emevd.dcx': b'the game'})
        self.files('CUSA03173-mods', {MAP: b'co-op', 'm22_00_00_00.emevd.dcx': b'co-op',
                                      'manifest.json': json.dumps({'tool': 'party_boss_events.py'}).encode()})

    def files(self, name, files):
        folder = self.root / name / 'dvdroot_ps4' / 'event'
        folder.mkdir(parents=True, exist_ok=True)
        for file, data in files.items():
            (folder / file).write_bytes(data)
        return folder

    def view(self):
        """What the game reads from its event folder, started through mods.py, and what mods.py said."""
        said, out = io.StringIO(), io.StringIO()
        arguments = ['mods.py', str(self.game), '--out', str(self.root / 'out'), '--mods-dir', str(self.root / 'mods')]
        with mock.patch.object(sys, 'argv', arguments), contextlib.redirect_stderr(said), \
                contextlib.redirect_stdout(out):
            mods.main()
        folder = Path(out.getvalue().strip()) / 'dvdroot_ps4' / 'event'
        return {path.name: path.read_bytes() for path in folder.iterdir()}, said.getvalue()

    def test_a_mods_event_file_gets_the_co_op_rules(self):
        self.files('mods/Randomizer', {'M24_01_00_00.emevd.dcx': FOG})
        seen, said = self.view()
        self.assertEqual(seen[MAP], tool.patch_file(MAP, FOG)[0])
        self.assertNotEqual(seen[MAP], FOG)
        self.assertEqual(seen['m22_00_00_00.emevd.dcx'], b'co-op')      # no mod has it: as the launcher made it
        self.assertIn('co-op rules added to 1 event files of Randomizer', said)
        self.assertEqual((self.root / 'mods/Randomizer/dvdroot_ps4/event/M24_01_00_00.emevd.dcx').read_bytes(), FOG)

    def test_the_last_mods_file_is_the_one_changed(self):
        self.files('mods/A', {MAP: b'replaced by B, so never read'})
        self.files('mods/B', {MAP: FOG})
        seen, said = self.view()
        self.assertEqual(seen[MAP], tool.patch_file(MAP, FOG)[0])
        self.assertIn('event files of B', said)

    def test_a_file_without_such_rules_stays_the_mods(self):
        self.files('mods/A', {MAP: PLAIN})
        seen, said = self.view()
        self.assertEqual(seen[MAP], PLAIN)
        self.assertNotIn('co-op rules', said)

    def test_a_file_that_cannot_be_changed_stays_the_mods_and_is_named(self):
        self.files('mods/A', {MAP: b'DCX\0 not an event file', 'm22_00_00_00.emevd.dcx': FOG})
        for _ in range(2):      # the second start uses what the first one made, and still says it
            seen, said = self.view()
            self.assertEqual(seen[MAP], b'DCX\0 not an event file')
            self.assertEqual(seen['m22_00_00_00.emevd.dcx'], tool.patch_file('m22_00_00_00.emevd.dcx', FOG)[0])
            self.assertIn('A: co-op rules are missing on m24_01_00_00', said)

    def test_made_once_and_again_when_the_mods_change(self):
        folder = self.files('mods/A', {MAP: FOG})
        self.view()
        home = self.root / 'out' / 'coop-events'
        first, = home.iterdir()
        with mock.patch.object(coop_events, 'patch_events', side_effect=AssertionError('made again')):
            self.view()
        (folder / MAP).write_bytes(tool.save_dcx(DCX_HEADER, build_emevd({12414730: host_fog_event()})))
        self.view()
        second, = home.iterdir()
        self.assertNotEqual(first.name, second.name)

    def test_nothing_happens_without_co_op_event_files_or_the_patcher(self):
        self.files('mods/A', {MAP: FOG})
        with mock.patch.object(coop_events, 'find_patcher', return_value=None):
            self.assertEqual(self.view()[0][MAP], FOG)
        (self.root / 'CUSA03173-mods/dvdroot_ps4/event/manifest.json').unlink()
        self.assertEqual(self.view()[0][MAP], FOG)
        self.assertFalse((self.root / 'out' / 'coop-events').exists())

    def test_the_game_starts_when_the_files_cannot_be_kept(self):
        self.files('mods/A', {MAP: FOG})
        (self.root / 'out').mkdir()
        (self.root / 'out' / 'coop-events').write_bytes(b'a file is in the way')
        seen, said = self.view()
        self.assertEqual(seen[MAP], FOG)
        self.assertIn('co-op rules are missing on the maps the mods change', said)


if __name__ == '__main__':
    unittest.main()
