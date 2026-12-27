"""Regression tests for shaded cube rasterization and grayscale scoring."""

import math
import unittest

from bytebench import score, tasks


def fill_by_pixel(frame, size, polygon, value):
    """Original inclusive cross-product test, independent of span rounding."""
    xs, ys = zip(*polygon)
    edges = list(zip(polygon, polygon[1:] + polygon[:1]))
    for y in range(max(0, math.floor(min(ys))), min(size, math.ceil(max(ys)) + 1)):
        for x in range(max(0, math.floor(min(xs))), min(size, math.ceil(max(xs)) + 1)):
            signs = set()
            for (x0, y0), (x1, y1) in edges:
                cross = (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)
                if cross:
                    signs.add(cross > 0)
            if len(signs) < 2:
                frame[y * size + x] = value


class ShadedReference(unittest.TestCase):
    def test_all_frames(self):
        for count, size in [(64, 128), (7, 17), (19, 65)]:
            for f, actual in enumerate(tasks.shaded_reference(count, size)):
                expected = bytearray(size * size)
                for value, polygon in tasks.visible_faces(f, count, size):
                    fill_by_pixel(expected, size, polygon, value)
                with self.subTest(count=count, size=size, frame=f):
                    self.assertEqual(bytes(expected), actual)

    def test_inclusive_edges_and_clipping(self):
        for x in (math.nextafter(3, 0), 3, math.nextafter(3, 4)):
            face = [(-1, 1), (x, 1), (x, 4), (-1, 4)]
            for polygon in (face, face[::-1]):
                expected = bytearray(25)
                actual = bytearray(25)
                fill_by_pixel(expected, 5, polygon, 42)
                tasks._fill_face(actual, 5, polygon, 42)
                self.assertEqual(expected, actual)


class CompareGray(unittest.TestCase):
    def test_exact(self):
        for frame, lit in [(bytes(3), 0), (bytes([0, 1, 255]), 2)]:
            self.assertEqual(score.compare_gray(frame, bytearray(frame), 3, 1, 0),
                             {"score": float(bool(lit)), "wrong_pixels": 0, "lit": lit, "bad": {}})

    def test_negative_tolerance(self):
        self.assertEqual(score.compare_gray(b"x", b"x", 1, 1, -1),
                         {"score": 0.0, "wrong_pixels": 1, "lit": 1, "bad": {0: "extra"}})

    def test_nonexact(self):
        frame = bytes([0, 100, 52, 200, 0])
        reference = bytes([100, 0, 40, 0, 150])
        self.assertEqual(score.compare_gray(frame, reference, 5, 1),
                         {"score": 0.6, "wrong_pixels": 2, "lit": 3,
                          "bad": {3: "extra", 4: "missing"}})
