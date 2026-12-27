import random
import unittest

from bytebench import score


class LineScoring(unittest.TestCase):
    def test_random_frames_match_scalar(self):
        rng = random.Random(137)
        for _ in range(100):
            width, height = rng.randint(1, 24), rng.randint(1, 24)
            pixels = [bytes(rng.choice((0, 0, 0, 1, 128, 255))
                            for _ in range(width * height)) for _ in range(2)]
            expected = score._compare_lines_scalar(*pixels, width, height)
            result = score.compare_lines(*pixels, width, height)
            self.assertEqual(result, expected)
            self.assertEqual(list(result["bad"]), list(expected["bad"]))

    def test_line_neighbours(self):
        for width, height in ((1, 5), (5, 1), (4, 3)):
            size = width * height
            for i in range(size):
                for j in range(size):
                    frame, reference = bytearray(size), bytearray(size)
                    frame[i], reference[j] = 2, 255
                    result = score.compare_lines(frame, reference, width, height)
                    near = (abs(i % width - j % width) <= 1 and
                            abs(i // width - j // width) <= 1)
                    self.assertEqual(result["score"], float(near))
                    self.assertEqual(list(result["bad"].items()),
                                     [] if near else [(i, "extra"), (j, "missing")])

    def test_line_empty_and_dense(self):
        empty, full = bytes(128), b"\xff" * 128
        for frame in (empty, full):
            for reference in (empty, full):
                result = score.compare_lines(frame, reference, 16, 8)
                self.assertEqual(result["lit"], 128 if any(frame) else 0)
                self.assertEqual(result["score"], float(any(frame) and any(reference)))
                missing = any(reference) and not any(frame)
                self.assertEqual(result["bad"], {i: "missing" for i in range(128)}
                                 if missing else {})
