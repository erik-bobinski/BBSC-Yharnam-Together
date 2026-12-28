# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""The build a pull request was tested with, to publish as it is once it is merged (windows.yml).

  tested_build.py note <file>             what this checkout is: its commit and its files' tree
  tested_build.py fetch <commit> <folder>  the setup, the zip and their checksums of the pull request that
                                          <commit> on main merged, into <folder>

Before, main built the same files a second time after every merge: 12 to 21 minutes more until players
had the update. `fetch` prints the version, or why there is no such build (then main builds its own):
only a build of our own repository's branch, of exactly the files main has now, whose version is the
next one. Needs `gh` and GITHUB_REPOSITORY.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

import next_release

WORKFLOW = 'windows.yml'
RELEASE = re.compile(r'syans-Better-Co-op-(\d+\.\d+\.\d+)')
NOTE = 'built-from'  # the artifact with `note`'s file


class NoBuild(Exception):
    """Why the tested build cannot be published."""


def merged_pull(pulls, commit, repository):
    """The pull request whose merge `commit` is. One from a fork never counts: its workflow is not ours."""
    for pull in pulls:
        if pull['merged_at'] and pull['merge_commit_sha'] == commit:
            if (pull['head']['repo'] or {}).get('full_name') != repository:
                raise NoBuild(f"pull request {pull['number']} is from a fork")
            return pull
    raise NoBuild('no pull request was merged with this commit')


def tested_run(runs, head):
    """The newest run in which everything passed for the pull request's last commit."""
    passed = [run for run in runs if run['head_sha'] == head and run['event'] == 'pull_request'
              and run['conclusion'] == 'success']
    if not passed:
        raise NoBuild(f'no run passed for {head[:8]}')
    return max(passed, key=lambda run: run['run_number'])


def release_artifact(artifacts):
    """(name, version) of the run's setup and zip."""
    names = {artifact['name'] for artifact in artifacts if not artifact['expired']}
    if NOTE not in names:
        raise NoBuild('the run does not say what it was built from')
    for name in names:
        if match := RELEASE.fullmatch(name):
            return name, match[1]
    raise NoBuild('the run has no build with a release version')


def same_files(note, tree):
    built = dict(line.split('=', 1) for line in note.splitlines() if '=' in line)
    if built.get('tree') != tree:
        raise NoBuild('main has other files than the build')


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, encoding='utf-8').stdout


def api(path):
    return json.loads(run('gh', 'api', path))


def tree_of(commit):
    return run('git', 'rev-parse', f'{commit}^{{tree}}').strip()


def fetch(commit, folder):
    repository = os.environ['GITHUB_REPOSITORY']
    pull = merged_pull(api(f'repos/{repository}/commits/{commit}/pulls'), commit, repository)
    head = pull['head']['sha']
    runs = api(f'repos/{repository}/actions/workflows/{WORKFLOW}/runs?head_sha={head}&per_page=50')['workflow_runs']
    tested = tested_run(runs, head)
    name, version = release_artifact(api(f"repos/{repository}/actions/runs/{tested['id']}/artifacts")['artifacts'])
    wanted = next_release.next_version(next_release.git('tag', '--list', 'v*', '--merged', commit))
    if version != wanted:
        raise NoBuild(f'the build is {version}, the next release is {wanted}')
    with tempfile.TemporaryDirectory() as notes:
        run('gh', 'run', 'download', str(tested['id']), '-R', repository, '-n', NOTE, '-D', notes)
        same_files((pathlib.Path(notes) / f'{NOTE}.txt').read_text(encoding='utf-8'), tree_of(commit))
    run('gh', 'run', 'download', str(tested['id']), '-R', repository, '-n', name, '-D', folder)
    return version, tested['html_url']


def main(argv):
    if len(argv) == 2 and argv[0] == 'note':
        commit = run('git', 'rev-parse', 'HEAD').strip()
        pathlib.Path(argv[1]).write_text(f'commit={commit}\ntree={tree_of("HEAD")}\n', encoding='utf-8', newline='\n')
        return 0
    if len(argv) == 3 and argv[0] == 'fetch':
        try:
            version, url = fetch(argv[1], argv[2])
        except (NoBuild, subprocess.CalledProcessError) as problem:
            why = getattr(problem, 'stderr', None) or problem
            print(f'main builds its own release: {why}', file=sys.stderr)
            return 0
        print(f'publishing the build of {url}', file=sys.stderr)
        print(version)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
