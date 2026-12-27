# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2] / 'bbport' / 'launcher')]
import bbport_coop  # noqa: E402
import event_reference  # noqa: E402
import next_release  # noqa: E402


class NextRelease(unittest.TestCase):
    def test_versions_count_up_from_the_forks_first(self):
        self.assertEqual(next_release.next_version([]), '1.6.0')
        self.assertEqual(next_release.next_version(['v1.5.0', 'v0.3.4-local']), '1.6.0')
        self.assertEqual(next_release.next_version(['v1.6.0', 'v1.6.9', 'v1.6.10', 'v1.7.0-pr8.3']), '1.6.11')
        self.assertEqual(next_release.next_version(['v2.0.3', 'v1.9.9']), '2.0.4')

    def test_a_launcher_offers_the_next_version_over_what_it_runs(self):
        for old in ('1.5.0', '1.6.0-pr8.3'):
            self.assertTrue(bbport_coop.update_offer(old, {'version': next_release.next_version([])}), old)
        self.assertTrue(bbport_coop.update_offer('1.6.9', {'version': '1.6.10'}))
        self.assertIsNone(bbport_coop.update_offer('1.6.10', {'version': '1.6.10-pr9.1'}))

    def test_a_release_with_the_published_files_is_found(self):
        stem = 'syans-Better-Co-op-v1.6.0'
        files = [f'{stem}-portable.zip', f'{stem}-portable.zip.sha256', f'{stem}-setup.exe', f'{stem}-setup.exe.sha256']
        found = bbport_coop.newest_release([{'tag_name': 'v1.6.0', 'assets': [
            {'name': name, 'browser_download_url': f'https://example.invalid/{name}'} for name in files]}])
        self.assertEqual((found['version'], found['name']), ('1.6.0', f'{stem}-setup.exe'))

    def test_the_list_is_what_players_notice(self):
        points = next_release.changes(['fix(coop): the Doll remembers the players', 'docs: a line', 'ci: build',
                                       'feat(bbport)!: F9 saves a report.', 'fix(coop): the Doll remembers the players'])
        self.assertEqual(points, ['The Doll remembers the players.', 'F9 saves a report.'])
        text = next_release.notes('1.6.1', points, 'a-setup.exe', 'a-portable.zip')
        shown = bbport_coop.release_notes([{'tag_name': 'v1.6.1', 'body': text, 'published_at': '2026-12-26T00:00:00Z'}])
        self.assertEqual(shown[0]['notes'], points)

    def test_the_first_release_has_its_list(self):
        written = next_release.WRITTEN / f'v{next_release.next_version([])}.md'
        self.assertIn('\n- ', written.read_text(encoding='utf-8'))


class EventReference(unittest.TestCase):
    def test_the_kept_list_fits_the_patcher(self):
        with tempfile.TemporaryDirectory() as folder:
            target = pathlib.Path(folder) / 'event-reference.json'
            self.assertEqual(event_reference.main(['write', str(target)]), 0)
            made = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(list(made), ['files'])
        self.assertEqual(len(made['files']), 18)
        self.assertTrue(all(set(entry) == {'input_sha256', 'output_sha256'} for entry in made['files'].values()))

    def test_another_patchers_list_is_refused(self):
        kept = {'patcher_sha256': 'a' * 64, 'files': {'common.emevd.dcx': {}}}
        self.assertEqual(event_reference.for_release(kept, 'a' * 64), {'files': kept['files']})
        with self.assertRaises(event_reference.OldReference):
            event_reference.for_release(kept, 'b' * 64)


if __name__ == '__main__':
    unittest.main()
