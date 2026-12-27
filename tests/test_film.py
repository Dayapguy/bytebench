"""Run in Linux (WSL): python3 -m unittest tests.test_film

The film runner is fed by small scripts that stand for programs. The renderer
itself is calibrated with tests/film_standin.rs (experiments/film_calibrate.py).
"""

import io
import math
import os
import random
import struct
import tempfile
import unittest
import wave

from bytebench import film, hexfile, sound

HERE = os.path.dirname(os.path.abspath(__file__))

SCRIPT = """#!/usr/bin/python3
import struct, sys
values = struct.unpack("<12f2I", sys.stdin.buffer.read(56))
start, step = values[12], values[13] & 0x7fffffff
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
        for name in ("sheet.png", "frame-0700.png", "audio.wav", "card.bin"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        with wave.open(os.path.join(self.out, "audio.wav")) as sound:
            self.assertEqual((sound.getnchannels(), sound.getnframes()), (2, 4 * 2000))

    def test_sound_only_sets_the_top_bit_and_measures_the_sound(self):
        report = film.film(script(), self.out, start=24, frames=12, sound_only=True)
        with open(os.path.join(self.out, "card.bin"), "rb") as handle:
            self.assertEqual(struct.unpack("<2I", handle.read()[48:]), (24, 1 | film.SOUND_ONLY))
        self.assertTrue(report["ok"], report["status"])
        self.assertAlmostEqual(report["sound"]["seconds"], 0.5)
        self.assertEqual(report["sound"]["clicks"], [])
        self.assertIn("a sound-only run", report["problems"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "sheet.png")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "spectrogram.png")))

    def test_fragmented_stream_keeps_only_requested_frames(self):
        black, white = bytes(film.VIDEO), b"\xff" * film.VIDEO
        audio = struct.pack("<h", 123) * 4000
        data = black + audio + white + audio + b"tail"
        for sound_only in (True, False):
            raw = io.BytesIO()
            stream = film._Stream(5, 2, raw, sound_only=sound_only)
            stream.feed(data[:57])
            stream.feed(data[57:])
            self.assertEqual(raw.getvalue(), black + white)
            self.assertEqual(stream.audio.tobytes(), audio * 2)
            self.assertEqual(stream.pending, b"tail")
            self.assertEqual([row[:2] for row in stream.stats], [(0, 0), (255, 255)])
            self.assertEqual(stream.first_frame, None if sound_only else black)
            self.assertEqual(stream.kept, [] if sound_only else [(0, 5, black), (1, 7, white)])

    def test_a_note_cut_off_is_a_step_and_noise_is_not(self):
        rate = 48_000
        tone = [6000 * math.sin(2 * math.pi * 200 * i / rate) for i in range(rate)]
        self.assertEqual(sound.clicks(tone), [])
        cut = tone[:12_060] + [0.0] * 1000                      # stops mid-wave
        self.assertEqual([round(t, 3) for t in sound.clicks(cut)], [0.251])
        hiss = random.Random(1)
        self.assertEqual(sound.clicks([hiss.uniform(-9000, 9000) for _ in range(rate)]), [])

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

    def test_larger_frames(self):
        big = SCRIPT.format(total=720, video=film.VIDEO * 16, extra=0).encode()
        report = film.film(big, self.out, start=360, step=180, scale=4)
        self.assertEqual((report["status"], report["chunks"], report["leftover"]),
                         ("exited with status 0", 2, 0))
        self.assertEqual(report["limit"], 16 * film.TIME_LIMIT)
        with open(os.path.join(self.out, "frame-0360.png"), "rb") as handle:
            self.assertEqual(struct.unpack(">2I", handle.read(24)[16:]), (1280, 720))

    def test_the_card_is_checked_at_any_size(self):
        reference = film.card_reference("public")
        across = film.WIDTH // film.CARD_BLOCK
        frame = bytearray()
        for y in range(film.HEIGHT * 4):
            for x in range(film.WIDTH * 4):
                block = reference[(y // 40) * across + x // 40]
                frame += bytes(int(round(v)) for v in block)
        share, wrong, _ = film.score_card(bytes(frame), reference, 4)
        self.assertEqual((share, wrong), (1.0, []))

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
