"""Run in Linux (WSL): python3 -m unittest tests.test_film

The film runner is fed by small scripts that stand for programs. The renderer
itself is calibrated with tests/film_standin.rs (experiments/film_calibrate.py).
"""

import os
import struct
import tempfile
import unittest
import wave

from bytebench import film, hexfile

HERE = os.path.dirname(os.path.abspath(__file__))

SCRIPT = """#!/usr/bin/python3
import struct, sys
values = struct.unpack("<12f2I", sys.stdin.buffer.read(56))
start, step = values[12], values[13]
for frame in range(start, {total}, step):
    sys.stdout.buffer.write(bytes([frame % 256]) * {video})
    sys.stdout.buffer.write(struct.pack("<h", 1000) * 4000)
sys.stdout.buffer.write(b"x" * {extra})
"""


def script(total=720, extra=0):
    return SCRIPT.format(total=total, video=film.VIDEO, extra=extra).encode()


class Film(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="filmtest-")

    def test_the_input_is_56_bytes(self):
        data = film.stdin_bytes(film.CARDS["hidden"], 100, 48)
        self.assertEqual(len(data), 56)
        self.assertEqual(struct.unpack("<2I", data[48:]), (100, 48))

    def test_a_preview_gets_the_frames_it_asked_for(self):
        report = film.film(script(), self.out, start=700, step=5)
        self.assertEqual(report["status"], "exited with status 0")
        self.assertEqual(report["chunks"], 4)                  # 700, 705, 710, 715
        self.assertEqual(report["thumbs"], [700, 705, 710, 715])
        self.assertIsNone(report["card"])
        self.assertFalse(report["passed"])
        for name in ("sheet.png", "frame-0700.png", "audio.wav", "spectrogram.png", "card.bin"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        with wave.open(os.path.join(self.out, "audio.wav")) as sound:
            self.assertEqual((sound.getnchannels(), sound.getnframes()), (2, 4 * 2000))

    def test_stopping_after_some_frames_scores_the_card(self):
        report = film.film(script(), self.out, frames=1)
        self.assertTrue(report["ok"], report["status"])
        self.assertLess(report["card"]["share"], 0.5)          # a black card
        self.assertTrue(os.path.exists(os.path.join(self.out, "card.png")))

    def test_a_short_film_and_left_over_bytes_are_reported(self):
        report = film.film(script(total=30, extra=7), self.out)
        text = film.describe(report)
        self.assertIn("30 frames", text)
        self.assertIn("7 bytes left over", text)

    def test_the_right_card_scores_full_marks(self):
        reference = film.card_reference("public")
        width = film.WIDTH // film.CARD_BLOCK
        frame = bytearray()
        for y in range(film.HEIGHT):
            for x in range(film.WIDTH):
                block = reference[(y // 10) * width + x // 10]
                frame += bytes(int(round(v)) for v in block)
        share, wrong, worst = film.score_card(bytes(frame), reference)
        self.assertEqual((share, wrong), (1.0, []))
        self.assertLess(worst, 1.0)

    def test_a_program_that_writes_nothing(self):
        data = hexfile.load(os.path.join(HERE, "..", "examples", "exit0.hex"))[0]
        report = film.film(data, self.out)
        self.assertEqual((report["chunks"], report["passed"]), (0, False))

    def test_a_program_that_never_ends_is_stopped(self):
        data = b"#!/usr/bin/python3\nwhile True: pass\n"
        report = film.film(data, self.out, timeout=1.0)
        self.assertIn("still running", report["status"])


if __name__ == "__main__":
    unittest.main()
