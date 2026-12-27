# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for glitch_draws.py on a small hand-made report.

Run: py -3.12 -m unittest discover -s tools\\re\\tests
"""
import pathlib
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import glitch_draws as tool  # noqa: E402

VB, IB, BONES = 0x1000, 0x9000, 0xA000


class GlitchDraws(unittest.TestCase):
    def check(self, bones=(1.0,) * 12, vertices=None, indices=None):
        vertices = vertices or [(i % 10 * 0.1, i // 10 * 0.1, 0.0) for i in range(100)]
        indices = indices or list(range(100))
        records = {VB: b''.join(struct.pack('<3f', *v) for v in vertices), IB: struct.pack(f'<{len(indices)}H', *indices),
                   BONES: struct.pack(f'<{len(bones)}f', *bones), 1: struct.pack('<4f', 1, 2, 3, 4)}
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / 'draws.bin').write_bytes(b''.join(struct.pack('<QQ', a, len(d)) + d for a, d in records.items()))
            (folder / 'draws.txt').write_text(
                f'draw 0 pass 2 vs 000000004519e09d ps 00000000a0e88f56 indices {len(indices)} instances 1\n'
                f'  buf 000000004519e09d slot 0 0x0 size 16 #1\n'
                f'  buf 000000004519e09d slot 1 {BONES:#x} size {len(bones) * 4}\n'
                f'  vb 0 {VB:#x} stride 12 records {len(vertices)}\n'
                f'  ib {IB:#x} count {len(indices)} bytes 2\n')
            draws = tool.parse(folder / 'draws.txt')
            return tool.check(draws[0], tool.Memory(folder / 'draws.bin'))

    def test_an_empty_buffer_many_draws_share(self):
        draw = {'buf': [{'stage': 'a', 'slot': 1, 'at': 0x1000, 'size': 8}], 'vb': [], 'ib': None}
        with tempfile.TemporaryDirectory() as folder:
            (path := pathlib.Path(folder) / 'draws.bin').write_bytes(struct.pack('<QQ', 0x1000, 8) + bytes(8))
            memory = tool.Memory(path)
        self.assertEqual(tool.shared([draw] * 8), set())
        self.assertEqual(tool.shared([draw] * 9), {0x1000})
        self.assertEqual(len(tool.check(draw, memory)), 1)
        self.assertEqual(tool.check(draw, memory, memory, {0x1000}), [])

    def test_three_frames(self):
        record = lambda at, *values: struct.pack('<QQ', at, len(values) * 4) + struct.pack(f'<{len(values)}f', *values)
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            for name in ('draws.txt', 'draws-2.txt', 'draws-3.txt'):
                (folder / name).write_text('')
            (folder / 'draws.bin').write_bytes(record(0x1000, 1, 2) + record(0x2000, 3))
            (folder / 'draws-2.bin').write_bytes(record(0x2000, 4))
            (folder / 'draws-3.bin').write_bytes(b'')
            (folder / 'gpu-3.bin').write_bytes(record(0x1000, 9, 9))
            self.assertEqual(tool.frames(folder), [1, 2, 3])
            seen = [[struct.unpack('<f', memory.read(at, 4))[0] for memory in tool.load(folder, frame) for at in (0x1000, 0x2000)]
                    for frame in (1, 2, 3)]
        self.assertEqual(seen, [[1, 3, 1, 3], [1, 4, 1, 4], [1, 4, 9, 4]])

    def test_a_sound_model(self):
        self.assertEqual(self.check(), [])

    def test_bones(self):
        self.assertIn('2 bad', self.check(bones=(1.0, float('nan'), 1e9, 0.0))[0])
        self.assertIn('all zero', self.check(bones=(0.0,) * 12)[0])

    def test_a_vertex_far_away(self):
        vertices = [(i % 10 * 0.1, i // 10 * 0.1, 0.0) for i in range(99)] + [(500.0, 0.0, 0.0)]
        self.assertIn('499.5 from the middle', self.check(vertices=vertices)[0])

    def test_indices_past_the_vertices(self):
        self.assertIn('up to 700', self.check(indices=[0, 1, 700])[0])

    def test_the_usual_is_the_same_kind_in_another_frame(self):
        draw = {'vs': 'a'}
        self.assertEqual(tool.kind(draw, 'constants slot 1 at 0x10 (16 bytes): 2 bad, first [1]=nan'),
                         tool.kind(draw, 'constants slot 1 at 0x90 (16 bytes): 7 bad, first [0]=nan'))
        self.assertNotEqual(tool.kind(draw, 'constants slot 1 at 0x10 (16 bytes): 2 bad'),
                            tool.kind(draw, 'constants slot 2 at 0x10 (16 bytes): 2 bad'))
        self.assertNotEqual(tool.kind(draw, '3 vertices with bad positions, first 0: nan 0 0'),
                            tool.kind(draw, 'a vertex 499.5 from the middle, 90% within 0.50'))

    def test_memory_joins_records(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'draws.bin'
            path.write_bytes(struct.pack('<QQ', 0x1000, 4) + b'abcd' + struct.pack('<QQ', 0x1004, 4) + b'efgh')
            memory = tool.Memory(path)
            self.assertEqual(memory.read(0x1002, 4), b'cdef')
            self.assertIsNone(memory.read(0x1006, 4))

    def test_the_gpu_has_the_word_and_its_ranges_overlap(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / 'draws.bin').write_bytes(struct.pack('<QQ', 0x1000, 8) + b'oldstale')
            (folder / 'gpu.bin').write_bytes(struct.pack('<QQ', 0x1000, 6) + b'abcdef' + struct.pack('<QQ', 0x1002, 2)
                                             + b'cd' + struct.pack('<QQ', 0x1000, 2) + b'ab')
            memory, gpu = tool.load(folder)
            self.assertEqual(memory.read(0x1000, 4), b'olds')
            self.assertEqual(gpu.read(0x1003, 3), b'def')
            self.assertEqual(gpu.read(0x1004, 4), b'tale')  # not all of it on the GPU's side


if __name__ == '__main__':
    unittest.main()
