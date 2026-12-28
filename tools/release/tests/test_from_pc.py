# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""The release from a PC (tools/release/from_pc.py): what it refuses, and what it takes from the last one."""
import contextlib
import hashlib
import io
import pathlib
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import from_pc  # noqa: E402


class Source(unittest.TestCase):
    def test_only_what_is_on_main_and_not_released_is_published(self):
        from_pc.check_source('aaa', 'aaa', [], [], publish=True)
        for case in ((['aaa', 'bbb', [], []], 'on main'), (['aaa', 'aaa', [' M a.c'], []], 'a.c'),
                     (['aaa', 'aaa', [], ['v1.6.7']], 'v1.6.7')):
            with self.assertRaisesRegex(from_pc.Stop, case[1]):
                from_pc.check_source(*case[0], publish=True)

    def test_a_trial_may_be_any_commit_but_not_a_changed_checkout(self):
        from_pc.check_source('aaa', 'bbb', [], ['v1.6.7'], publish=False)
        with self.assertRaises(from_pc.Stop):
            from_pc.check_source('aaa', 'aaa', ['?? new.c'], [], publish=False)

    def test_a_changed_server_needs_githubs_build(self):
        self.assertEqual(from_pc.changed_sources(['server/coop/team.cpp', 'docs/a.md']), ['the server'])
        self.assertEqual(from_pc.changed_sources(['bbport/gpu/dlss_bridge/a.cpp']), ['the DLSS bridge'])
        self.assertEqual(from_pc.changed_sources(['server.md', 'emulator/src/a.cpp', 'backend/app.py']), [])

    def test_msys2s_git_sees_the_files_as_windows_git_does(self):
        self.assertEqual(from_pc.same_git('true'), {
            'GIT_CONFIG_COUNT': '2', 'GIT_CONFIG_KEY_0': 'core.autocrlf', 'GIT_CONFIG_VALUE_0': 'true',
            'GIT_CONFIG_KEY_1': 'diff.ignoreSubmodules', 'GIT_CONFIG_VALUE_1': 'dirty'})
        self.assertEqual(from_pc.same_git('')['GIT_CONFIG_VALUE_0'], 'false')

    def test_its_sources_are_there(self):
        for paths in from_pc.SOURCES.values():
            for path in paths:
                self.assertTrue((from_pc.ROOT / path).exists(), path)

    def test_the_newest_release_by_number(self):
        self.assertEqual(from_pc.newest(['v1.6.9', 'v1.6.10', 'v1.7.0-test.1', 'other']), 'v1.6.10')
        with self.assertRaises(from_pc.Stop):
            from_pc.newest(['v1.7.0-test.1'])


class LastRelease(unittest.TestCase):
    def make(self, folder, leave_out=''):
        path = pathlib.Path(folder) / 'portable.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name in (*from_pc.SERVER, *from_pc.DLSS, 'fsr4_shaders/opt/a.spv'):
                if name != leave_out:
                    archive.writestr(f'syans Better Co-op/{name}', name)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_the_server_and_dlss_come_out_where_the_build_looks(self):
        with tempfile.TemporaryDirectory() as folder:
            path, digest = self.make(folder)
            out = pathlib.Path(folder) / 'out'
            from_pc.take_from(path, f'{digest} *portable.zip\n', out, out / 'port')
            self.assertEqual((out / 'release-server' / 'shadnet.exe').read_text(), 'server/shadnet.exe')
            self.assertEqual((out / 'release-dlss' / 'nvngx_dlss.dll').read_text(), 'bin/nvngx_dlss.dll')
            self.assertTrue((out / 'port' / 'fsr4_shaders' / 'opt' / 'a.spv').is_file())
            self.assertIn('server/shadnet.exe', from_pc.files_in(path))

    def test_another_file_than_the_checksums_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path, digest = self.make(folder)
            with self.assertRaisesRegex(from_pc.Stop, 'checksum'):
                from_pc.take_from(path, '0' * 64 + ' *portable.zip', pathlib.Path(folder), pathlib.Path(folder))
            path, digest = self.make(folder, leave_out='server/shadnet.exe')
            with self.assertRaisesRegex(from_pc.Stop, 'server/shadnet.exe'):
                from_pc.take_from(path, digest, pathlib.Path(folder), pathlib.Path(folder))


    def test_a_file_the_last_release_had_may_not_be_gone(self):
        self.assertEqual(from_pc.missing(['a', 'bin/b.dll'], ['a', 'new']), ['bin/b.dll'])
        self.assertEqual(from_pc.missing(['a', 'bin/vulkan-1.dll'], ['a', 'new']), [])

    def test_the_launcher_is_not_built_with_an_older_environments_python(self):
        with tempfile.TemporaryDirectory() as folder:
            environment = pathlib.Path(folder)
            self.assertFalse(from_pc.other_python(environment))
            (environment / 'pyvenv.cfg').write_text('home = x\nversion = 2.7.1\n', encoding='utf-8')
            self.assertTrue(from_pc.other_python(environment))
            (environment / 'pyvenv.cfg').write_text('version = %d.%d.6\n' % sys.version_info[:2], encoding='utf-8')
            self.assertFalse(from_pc.other_python(environment))


class Command(unittest.TestCase):
    def test_it_does_nothing_without_being_told_which(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(from_pc.main([]), 2)
            self.assertEqual(from_pc.main(['--publish', '--trial']), 2)


if __name__ == '__main__':
    unittest.main()
