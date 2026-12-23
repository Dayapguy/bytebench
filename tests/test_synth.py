"""The instrument tables, the sound recipe and its checks (they need numpy)."""

import sys
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:                                   # the rest of bytebench needs no numpy
    np = None

ROOT = Path(__file__).resolve().parent.parent
if np is not None:
    sys.path.insert(0, str(ROOT / "experiments"))
    import instrument
    import soundchecks
    import synth


def string(midi, seconds=2.0):
    """A made-up struck string: known partials, each dying at its own speed."""
    t = np.arange(int(seconds * instrument.RATE)) / instrument.RATE
    f0 = instrument.hz(midi)
    x = sum(0.2 / n * np.exp(-t * (0.8 + 0.4 * n)) * np.sin(2 * np.pi * n * f0 * t + n)
            for n in range(1, 8))
    x[:48] *= np.linspace(0, 1, 48)
    return np.stack([x, x])


@unittest.skipIf(np is None, "numpy is not installed")
class Instrument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.at, cls.edges = instrument.time_points(12), instrument.band_edges(9)
        cls.x = string(62)
        table = instrument.measure(cls.x, np.zeros((2, 4800)), 62, cls.at, cls.edges)
        cls.data = instrument.pack([table], [1], cls.at, cls.edges)
        cls.table = instrument.unpack(cls.data)[0][62, "mf"]

    def note(self, midi):
        return instrument.render_note(self.table, self.at, self.edges, midi,
                                      self.x.shape[1], np.random.default_rng(0))

    def test_rebuilt_note_is_close_and_a_semitone_off_is_not(self):
        same = instrument.distance(self.x, self.note(62))
        off = instrument.distance(self.x, self.note(63))
        self.assertLess(same, 4.0)
        self.assertGreater(off, same + 3.0)
        self.assertEqual(instrument.distance(self.x, self.x), 0.0)

    def test_table_keeps_the_partials_and_is_small(self):
        f0 = instrument.hz(62)
        found = self.table["frequency"]
        self.assertEqual(len(found), 7)
        for n, f in enumerate(found, 1):
            self.assertAlmostEqual(f, n * f0, delta=0.7)
        self.assertLess(len(self.data), 320)

    def test_a_note_starts_without_a_step(self):
        self.assertLess(np.abs(self.note(62)[:, 0]).max(), 1e-6)


@unittest.skipIf(np is None, "numpy is not installed")
class Checks(unittest.TestCase):
    def test_grit_passes_the_recipe_and_fails_the_wrong_ones(self):
        limit = soundchecks.GRIT_LIMIT
        self.assertLess(soundchecks.grit(*soundchecks.chord("recipe")), limit - 10)
        for kind in ("naive saw", "overdriven", "8-bit"):
            with self.subTest(kind=kind):
                self.assertGreater(soundchecks.grit(*soundchecks.chord(kind)), limit)

    def test_rooms(self):
        rooms = soundchecks.calibration()["rooms"]
        for name, (ringing, density) in rooms.items():
            good = name in ("recipe", "noise tail (the accepted clip)")
            with self.subTest(name=name):
                self.assertEqual(ringing < soundchecks.RINGING_LIMIT, good, ringing)
                self.assertEqual(density > soundchecks.DENSITY_LIMIT, good, density)


@unittest.skipIf(np is None, "numpy is not installed")
class Scores(unittest.TestCase):
    def test_every_piano_note_has_a_table_within_two_semitones(self):
        tables = instrument.unpack((ROOT / "experiments" / "piano.inst").read_bytes())[0]
        scores = sorted((ROOT / "experiments" / "scores").glob("*.score"))
        self.assertEqual(len(scores), 3)
        for path in scores:
            _, events = synth.read_score(path.read_text(encoding="utf-8"))
            for _, name, loud, _, notes in events:
                if name != "piano":
                    continue
                touch = "pp" if loud < 0.5 else "mf"
                for midi in notes:
                    with self.subTest(score=path.stem, midi=midi):
                        self.assertTrue(any((midi + d, touch) in tables for d in range(-2, 3)))

    def test_bad_lines_are_named(self):
        for text in ("0 piano 0.4 1 C4", "tempo 0 60\n0 drum 0.4 1 C4",
                     "tempo 0 60\n0 pad 0.4 1", "tempo 0 60\n0 pad 0.4 1 H4"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                synth.read_score(text)

    def test_tempo_changes_move_later_beats(self):
        tempos = [(0.0, 60.0), (4.0, 120.0)]
        self.assertEqual(synth.seconds_at(tempos, 6.0), 5.0)


if __name__ == "__main__":
    unittest.main()
