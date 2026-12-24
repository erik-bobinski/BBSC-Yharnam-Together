"""No LOG_INFO/LOG_DEBUG/LOG_TRACE does its work in its arguments: a release build never runs them.

bbport's log.h asks for the level before it formats a line, and a release build keeps warnings and
worse only. Up to 1.5.0 seven steps were called inside a LOG_INFO, so they ran in every dev and rig
build and in no player's: a friend's altar kept the old dungeon's lamps (2026-12-23), a guest's
trips and its own world missed the session's changes, save backups were never pruned.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ('emulator/src/core', 'bbport/gpu/shim', 'bbport/src')
# How the names of functions that change something begin. A new reader that starts with one of
# these: read it into a variable before the line.
ACTS = re.compile(r'(?:Add|Apply|Begin|Change|Clear|Close|Delete|Drop|Empty|End|Erase|Forget|Give|Install|Join|Keep|'
                  r'Kill|Leave|Make|Move|Open|Post|Prune|Put|Queue|Release|Reload|Remove|Repair|Reset|Restore|Save|'
                  r'Send|Set|Share|Start|Stop|Swap|Take|Warp|Write)(?=[A-Z]|$)')
LINE = re.compile(r'\bLOG_(?:INFO|DEBUG|TRACE)\s*\(')
CALL = re.compile(r'([A-Za-z_]\w*)\s*\(')


def log_arguments(text):
    """(line number, the arguments with their string literals emptied) of each skippable log line."""
    for match in LINE.finditer(text):
        start = text.rfind('\n', 0, match.start()) + 1
        if text[start:match.start()].lstrip().startswith(('//', '#define')):
            continue
        at, depth, quote, kept = match.end(), 1, '', []
        while depth and at < len(text):
            char = text[at]
            if quote:
                if char == '\\':
                    at += 1
                elif char == quote:
                    quote = ''
            elif char == '"':
                quote = char
            else:
                depth += (char == '(') - (char == ')')
                kept.append(char)
            at += 1
        yield text.count('\n', 0, match.start()) + 1, ''.join(kept)


def acts_in_logs(text):
    return [(line, name) for line, arguments in log_arguments(text)
            for name in CALL.findall(arguments) if ACTS.match(name)]


class LogSideEffects(unittest.TestCase):
    def test_a_call_inside_the_line_is_found(self):
        self.assertEqual(acts_in_logs('x;\nLOG_INFO(Debug, "a) {}",\n         ClearAltar(b(1)));'), [(2, 'ClearAltar')])
        self.assertEqual(acts_in_logs('LOG_INFO(Debug, "SendIt() {}", SettledFor(), size());'), [])
        self.assertEqual(acts_in_logs('LOG_WARNING(Debug, "{}", ClearAltar(1));'), [], 'a release build runs these')

    def test_no_line_does_work(self):
        files = [file for folder in SOURCES for file in sorted((ROOT / folder).rglob('*'))
                 if file.suffix in ('.cpp', '.h')]
        self.assertGreater(len(files), 50)
        found = [f'{file.relative_to(ROOT).as_posix()}:{line}: {name}' for file in files
                 for line, name in acts_in_logs(file.read_text(encoding='utf-8', errors='replace'))]
        self.assertEqual(found, [], 'called inside a log line a release build skips')


if __name__ == '__main__':
    unittest.main()
