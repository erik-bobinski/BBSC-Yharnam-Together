# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""The branch rules of main wait for three jobs of windows.yml by their names. 2026-12-27: with paths-ignore they never
came for a pull request of texts alone, which then could not be merged."""
import pathlib
import re
import unittest

WORKFLOW = pathlib.Path(__file__).resolve().parents[3] / '.github' / 'workflows' / 'windows.yml'
REQUIRED = ('Rules, launcher and tools', 'Co-op server', 'Game, launcher and setup')


class RequiredChecks(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding='utf-8')
        self.jobs = re.split(r'(?m)^  (?=[a-z]+:$)', self.text.split('\njobs:\n', 1)[1])

    def test_every_pull_request_starts_the_workflow(self):
        self.assertNotIn('paths-ignore', self.text.split('  pull_request:', 1)[1].split('\npermissions:', 1)[0])

    def test_each_required_job_is_there_and_skipped_only_for_texts(self):
        for name in REQUIRED:
            job, = [job for job in self.jobs if f'\n    name: {name}\n' in job]
            # skipped counts as passed: only a clear "no code changed" may do that, never a failed look
            self.assertIn("if: ${{ !cancelled() && needs.changes.outputs.code != 'false' }}", job, name)

    def test_what_needs_no_build(self):
        pattern = re.compile(re.search(r"grep -qvE '([^']+)'", self.text).group(1))
        for path in ('README.md', 'docs/KNOWN-BUGS.md', 'website/src/a.ts', 'deploy/chart/values.yaml'):
            self.assertTrue(pattern.search(path), path)
        for path in ('bbport/run.py', 'server/src/main.cpp', '.github/workflows/windows.yml', 'tools/website/a.py', 'a.md.py',
                     'tools/release/kit/READ ME FIRST.txt'):
            self.assertFalse(pattern.search(path), path)


if __name__ == '__main__':
    unittest.main()
