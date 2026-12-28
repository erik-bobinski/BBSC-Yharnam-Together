# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
"""A release built, tested and published from a PC, for when GitHub's build would take too long.

  from_pc.py --trial     everything but the last step: nothing is published
  from_pc.py --publish   the same, then the release on GitHub, which the players' launchers offer at once

--publish takes only a clean checkout of what is on main now. GitHub's own build of that commit then
publishes nothing (windows.yml looks for a release first).

The server, the DLSS files and FSR 4's shaders come from the newest release when their sources have not
changed since; changed, they need GitHub's build. A build without a file that release has is refused. Settings: BB_ROOT (the build folder), MSYS2_ROOT, QT_ROOT (Qt 6.8.3
msvc2022_64: its DLLs go beside the server). Needs gh, Inno Setup 6 and Python 3.12.
"""
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import zipfile

import next_release

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPOSITORY = 'erik-bobinski/syans-Better-Co-op'
SERVER = {'server/shadnet.exe': 'release-server/shadnet.exe',
          'server/clientsample/shadnet-sample.exe': 'release-clientsample/shadnet-sample.exe'}
DLSS = {'bin/bbport_dlss.dll': 'bbport_dlss.dll', 'bin/nvngx_dlss.dll': 'nvngx_dlss.dll',
        'bin/nvngx_dlssg.dll': 'nvngx_dlssg.dll', 'licenses/NVIDIA-DLSS-LICENSE.txt': 'NVIDIA-DLSS-LICENSE.txt'}
# What those files are made from.
SOURCES = {'the server': ['server', 'tools/build-server.ps1', 'tools/env.ps1'],
           'the DLSS bridge': ['bbport/packaging/windows/build_dlss.sh', 'bbport/gpu/dlss_bridge'],
           'FSR 4': ['bbport/tools/fetch_fsr4_assets.sh']}
FSR4 = 'fsr4_shaders/'
# The Vulkan loader: a PC with a graphics driver has the driver's, GitHub's has none and packs MSYS2's
# (bbport/packaging/windows/package.sh).
DRIVERS_OWN = {'bin/vulkan-1.dll'}


class Stop(Exception):
    """Why there is no release from here."""


def run(*command, **settings):
    print('  >', ' '.join(map(str, command)), flush=True)
    done = subprocess.run([str(part) for part in command], cwd=ROOT, **settings)
    if done.returncode != 0:
        raise Stop(f'failed ({done.returncode}): {command[0]} {command[1] if len(command) > 1 else ""}')


def git(*arguments):
    done = subprocess.run(['git', *arguments], cwd=ROOT, capture_output=True, encoding='utf-8')
    if done.returncode != 0:
        raise Stop(f'git {arguments[0]}: {done.stderr.strip()}')
    return done.stdout.splitlines()


def same_git(line_ends):
    """For MSYS2's git, which names the port's revision: files as Windows' git wrote them, and the patched
    FSR submodule is no change. Without this the port calls itself "-dirty"."""
    settings = {'core.autocrlf': line_ends or 'false', 'diff.ignoreSubmodules': 'dirty'}
    return {'GIT_CONFIG_COUNT': str(len(settings)),
            **{f'GIT_CONFIG_{part}_{number}': text for number, pair in enumerate(settings.items())
               for part, text in zip(('KEY', 'VALUE'), pair)}}


def check_source(head, main, status, tags_here, publish):
    """Whether this checkout may be released."""
    if status:
        raise Stop('the checkout has changes that are not committed: ' + ', '.join(line[3:] for line in status[:5]))
    released = [tag for tag in tags_here if tag.startswith('v')]
    if released and publish:
        raise Stop(f'this commit is released already: {released[0]}')
    if publish and head != main:
        raise Stop('this is not what is on main now: merge it first, then check out main')


def changed_sources(changed):
    """What of SOURCES has a changed file, by name."""
    return [name for name, paths in SOURCES.items()
            if any(file == path or file.startswith(path + '/') for file in changed for path in paths)]


def newest(tags):
    plain = [tag for tag in tags if re.fullmatch(r'v\d+\.\d+\.\d+', tag)]
    if not plain:
        raise Stop('no release yet to take the server from')
    return max(plain, key=lambda tag: tuple(map(int, tag[1:].split('.'))))


def files_in(portable):
    """A release's files as its folder has them: {'server/shadnet.exe': its name in the zip}."""
    with zipfile.ZipFile(portable) as archive:
        return {name.split('/', 1)[1]: name for name in archive.namelist() if '/' in name and not name.endswith('/')}


def take_from(portable, checksum, out, port):
    """The server and the DLSS files out of a release's zip into `out`, FSR 4's into `port`, once its checksum fits."""
    digest = hashlib.sha256(portable.read_bytes()).hexdigest()
    if checksum.split()[0].lower() != digest:
        raise Stop(f'{portable.name} is not what its checksum says')
    inside = files_in(portable)
    targets = {name: out / target for name, target in SERVER.items()}
    targets |= {name: out / 'release-dlss' / file for name, file in DLSS.items()}
    targets |= {name: port / name for name in inside if name.startswith(FSR4)}
    with zipfile.ZipFile(portable) as archive:
        for wanted, path in targets.items():
            if wanted not in inside:
                raise Stop(f'{portable.name} has no {wanted}')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(inside[wanted]))


def missing(before, now):
    """The files the last release has and this one does not."""
    return sorted(set(before) - set(now) - DRIVERS_OWN)


def other_python(environment):
    """Whether the launcher's build environment (bbport/out/pyenv) is of another Python than this one: the
    launcher carries its Python along, and package.sh keeps an environment that is there."""
    settings = environment / 'pyvenv.cfg'
    if not settings.is_file():
        return False
    found = re.search(r'^version\s*=\s*(\d+)\.(\d+)', settings.read_text(encoding='utf-8'), re.M)
    return found is None or tuple(map(int, found.groups())) != sys.version_info[:2]


def msys2(command):
    """`command` in MSYS2's CLANG64 shell, in the checkout, without another compiler's settings."""
    shell = pathlib.Path(os.environ.get('MSYS2_ROOT', r'C:\msys64')) / 'usr' / 'bin' / 'bash.exe'
    if not shell.exists():
        raise Stop(f'no MSYS2 at {shell.parents[2]} (MSYS2_ROOT)')
    environment = {name: value for name, value in os.environ.items()
                   if name not in ('INCLUDE', 'LIB', 'LIBPATH', 'CMAKE_PREFIX_PATH', 'CC', 'CXX')}
    run(shell, '-lc', command, env={**environment, 'MSYSTEM': 'CLANG64', 'CHERE_INVOKING': '1'})


def main(argv):
    if argv not in (['--trial'], ['--publish']):
        print(__doc__, file=sys.stderr)
        return 2
    if sys.version_info[:2] != (3, 12):
        raise Stop('start it with Python 3.12 (py -3.12), which GitHub builds the launcher with')
    publish, begin = argv == ['--publish'], time.time()
    build = pathlib.Path(os.environ.get('BB_ROOT', r'C:\bb'))
    if not (pathlib.Path(os.environ.get('QT_ROOT', '')) / 'bin' / 'windeployqt6.exe').is_file():
        raise Stop('no Qt: QT_ROOT is the folder with bin\\windeployqt6.exe')

    def step(text):
        print(f'== {text} ({(time.time() - begin) / 60:.1f} min)', flush=True)

    step('Source')
    git('fetch', '--quiet', '--tags', 'origin', 'main')
    head = git('rev-parse', 'HEAD')[0]
    check_source(head, git('rev-parse', 'FETCH_HEAD')[0],
                 git('status', '--porcelain', '--ignore-submodules=dirty'), git('tag', '--points-at', 'HEAD'), publish)
    tags = git('tag', '--list', 'v*', '--merged', 'HEAD')
    version, before = next_release.next_version(tags), newest(tags)
    if not publish:
        version += '-trial'
    if changed := changed_sources(git('diff', '--name-only', before, 'HEAD')):
        raise Stop(f"{' and '.join(changed)} changed since {before}: GitHub's build is needed for this one")

    step(f'The server and DLSS as in {before}')
    kept = build / 'cache' / 'releases' / before
    kept.mkdir(parents=True, exist_ok=True)
    name = f'syans-Better-Co-op-{before}-portable.zip'
    if not (kept / name).is_file() or not (kept / f'{name}.sha256').is_file():
        run('gh', 'release', 'download', before, '-R', REPOSITORY, '-p', name, '-p', f'{name}.sha256', '-D', kept, '--clobber')
    take_from(kept / name, (kept / f'{name}.sha256').read_text(encoding='utf-8'), build / 'out',
              ROOT / 'bbport')

    step('Tests')
    run(sys.executable, '-m', 'unittest', 'discover', '-s', 'tools/release/tests')
    msys2('bash tools/ci/coop-unit-tests.sh')

    step(f'Build v{version}')
    out = build / 'release-from-pc'
    if other_python(ROOT / 'bbport' / 'out' / 'pyenv'):
        shutil.rmtree(ROOT / 'bbport' / 'out' / 'pyenv')
    line_ends = subprocess.run(['git', 'config', 'core.autocrlf'], cwd=ROOT, capture_output=True, encoding='utf-8')
    environment = {**os.environ, 'BB_ROOT': str(build), **same_git(line_ends.stdout.strip()),
                   'WINPYTHON': '/' + sys.executable.replace(':', '', 1).replace('\\', '/')}  # frozen into the launcher
    run('powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'tools\\make-release.ps1', '-Version', version,
        '-SkipServerBuild', '-DlssDir', build / 'out' / 'release-dlss', '-GameDir', 'none', '-Out', out, env=environment)
    files = [out / f'syans-Better-Co-op-v{version}-{end}' for end in
             ('setup.exe', 'setup.exe.sha256', 'portable.zip', 'portable.zip.sha256')]
    if absent := [file.name for file in files if not file.is_file()]:
        raise Stop(f'the build has no {absent[0]}')
    if lost := missing(files_in(kept / name), files_in(files[2])):
        raise Stop(f'{len(lost)} files of {before} are missing: ' + ', '.join(lost[:8]))

    step('Tests of the port')
    tests = 'record-chunk-test coop-hooks-test guest-hooks-test log-production-test settings-test texture-gc-test'
    msys2(f'cd bbport && ninja -C out/gpu {tests} && for test in {tests}; do out/gpu/$test.exe || exit 1; done')

    notes = out / 'notes.md'
    if next_release.main(['notes', version.removesuffix('-trial'), str(notes)]) != 0:
        raise Stop('no list of what is new')
    if not publish:
        step(f'Ready. A trial: nothing was published. The files are in {out}')
        return 0
    step('Publish')
    git('fetch', '--quiet', '--tags', 'origin', 'main')
    check_source(head, git('rev-parse', 'FETCH_HEAD')[0], [], git('tag', '--points-at', 'HEAD'), True)
    run('gh', 'release', 'create', f'v{version}', *files, '-R', REPOSITORY, '--target', head,
        '--title', f"syan's Better Co-op v{version}", '--notes-file', notes)
    step(f'v{version} is out')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Stop as stop:
        print(f'No release: {stop}', file=sys.stderr)
        raise SystemExit(1)
