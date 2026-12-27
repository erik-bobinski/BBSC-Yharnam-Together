# SPDX-License-Identifier: GPL-2.0-or-later
"""The bug report's JPEGs (gpu/shim/bbport_jpeg.h) as another decoder reads them: bug-report-test
writes a few, Pillow opens them. Skipped without Pillow or the built test.

Run: python tests/test_bug_report.py"""
from paths import ROOT
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None
PROGRAM = ROOT / 'out' / 'gpu' / 'bug-report-test.exe'


@unittest.skipUnless(Image and PROGRAM.is_file(), 'needs Pillow and ninja -C out/gpu bug-report-test')
class Pictures(unittest.TestCase):
    def test_another_decoder_reads_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.pathsep.join([str(Path(os.environ.get('MSYS2_ROOT', r'C:\msys64')) / 'clang64' / 'bin'), os.environ['PATH']])
            code = subprocess.run([PROGRAM, folder], env={**os.environ, 'PATH': path}, stdout=subprocess.DEVNULL).returncode
            if code & 0xFFFFFFFF == 0xC0000135:
                self.skipTest('needs MSYS2_ROOT: the compiler\'s own DLLs')
            self.assertEqual(code, 0)
            for name, size, most in (('smooth', (61, 37), 3), ('smooth-bgr', (480, 270), 4), ('noise', (64, 64), 20),
                                     ('one', (1, 1), 6)):
                with Image.open(Path(folder) / f'{name}.jpg') as opened:
                    picture = opened.convert('RGB')
                self.assertEqual(picture.size, size)
                width, height = size
                seed, off = 1, 0
                for y in range(height):
                    for x in range(width):
                        wanted = [x * 255 // width, y * 255 // height, 128]
                        if name == 'noise':
                            for i in range(3):
                                seed = (seed * 1103515245 + 12345) & 0xFFFFFFFF
                                wanted[i] = seed >> 16 & 255
                        off += sum(abs(a - b) for a, b in zip(picture.getpixel((x, y)), wanted))
                self.assertLess(off / (width * height * 3), most, name)


if __name__ == '__main__':
    unittest.main()
