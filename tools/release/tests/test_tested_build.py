# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""A merged pull request's own build is published only when it is exactly what main has now."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import tested_build as tool  # noqa: E402

OURS = 'someone/game'
MERGE, HEAD = 'a' * 40, 'b' * 40


def pull(**changes):
    return {'number': 7, 'merged_at': '2026-12-27T20:00:00Z', 'merge_commit_sha': MERGE,
            'head': {'sha': HEAD, 'repo': {'full_name': OURS}}, **changes}


def a_run(number, **changes):
    return {'id': number, 'run_number': number, 'head_sha': HEAD, 'event': 'pull_request', 'conclusion': 'success', **changes}


def artifact(name, expired=False):
    return {'name': name, 'expired': expired}


class TestedBuild(unittest.TestCase):
    def test_the_pull_request_this_commit_merged(self):
        other = pull(number=6, merge_commit_sha='c' * 40)
        self.assertEqual(tool.merged_pull([other, pull()], MERGE, OURS)['number'], 7)

    def test_a_commit_without_a_merged_pull_request(self):
        for pulls in ([], [pull(merged_at=None)], [pull(merge_commit_sha='c' * 40)]):
            with self.assertRaises(tool.NoBuild):
                tool.merged_pull(pulls, MERGE, OURS)

    def test_a_forks_build_is_never_published(self):
        for repo in ({'full_name': 'stranger/game'}, None):  # None: the fork is gone
            with self.assertRaises(tool.NoBuild):
                tool.merged_pull([pull(head={'sha': HEAD, 'repo': repo})], MERGE, OURS)

    def test_the_newest_run_that_passed(self):
        runs = [a_run(3), a_run(5), a_run(4), a_run(6, conclusion='failure'), a_run(7, conclusion=None),
                a_run(8, event='push'), a_run(9, head_sha='d' * 40)]
        self.assertEqual(tool.tested_run(runs, HEAD)['id'], 5)

    def test_no_run_that_passed(self):
        with self.assertRaises(tool.NoBuild):
            tool.tested_run([a_run(3, conclusion='failure')], HEAD)

    def test_the_build_with_its_version(self):
        found = tool.release_artifact([artifact('server'), artifact('built-from'), artifact('syans-Better-Co-op-1.6.7')])
        self.assertEqual(found, ('syans-Better-Co-op-1.6.7', '1.6.7'))

    def test_builds_that_are_no_release(self):
        for artifacts in ([artifact('syans-Better-Co-op-1.6.7')],  # from before `note`
                          [artifact('built-from'), artifact('syans-Better-Co-op-1.6.7-pr21.4')],  # a fork's
                          [artifact('built-from'), artifact('syans-Better-Co-op-1.6.7', expired=True)]):
            with self.assertRaises(tool.NoBuild):
                tool.release_artifact(artifacts)

    def test_only_the_same_files(self):
        tool.same_files('commit=x\ntree=123\n', '123')
        for note in ('commit=x\ntree=456\n', ''):
            with self.assertRaises(tool.NoBuild):
                tool.same_files(note, '123')

    def test_note_names_the_files_and_not_only_the_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*arguments):
                subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *arguments], cwd=folder, check=True,
                               capture_output=True)
            git('init', '-q')
            notes = []
            for message in ('one', 'two'):  # two commits of the same files, as a branch and its merge
                git('commit', '-q', '--allow-empty', '-m', message)
                subprocess.run([sys.executable, str(TOOLS / 'tested_build.py'), 'note', 'note.txt'], cwd=folder, check=True)
                notes.append(dict(line.split('=') for line in (pathlib.Path(folder) / 'note.txt').read_text().splitlines()))
            self.assertEqual(notes[0]['tree'], notes[1]['tree'])
            self.assertNotEqual(notes[0]['commit'], notes[1]['commit'])


if __name__ == '__main__':
    unittest.main()
