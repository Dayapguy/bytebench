"""The render task: scene format, generator limits and scoring calibration.

Run in Linux (WSL): python3 -m unittest tests.test_render
"""

import os
import unittest

from bytebench import render

HERE = os.path.dirname(os.path.abspath(__file__))


def standin(mode):
    """The calibration renderer as program bytes (a python3 script run by its #! line)."""
    with open(os.path.join(HERE, "render_standin.py"), "rb") as handle:
        source = handle.read()
    assert b'MODE = "correct"' in source
    return source.replace(b'MODE = "correct"', f'MODE = "{mode}"'.encode())


class RenderScenes(unittest.TestCase):
    def test_numbers_and_records(self):
        scene = render.parse("size 20 16\n# comment\n\tcamera 0 0 -5  0 0 0 60 # aim\n"
                             "ambient 007.50\nlight -1 2 3 1\nf 1 2 3\nv 0 0 0\n"
                             "v 1 0 0\nv -0.25 1 0\n")
        self.assertEqual(scene["ambient"], 7.5)
        self.assertEqual(scene["vertices"][2], (-0.25, 1.0, 0.0))
        self.assertEqual(scene["faces"], [(False, (0, 1, 2))])
        for bad in ("ambient 1e3", "ambient +1", "ambient 2.", "ambient .5", "f 1 2",
                    "size 10 10.5", "wobble 1"):
            with self.assertRaises(render.SceneError, msg=bad):
                render.parse("size 20 16\ncamera 0 0 -5 0 0 0 60\nambient 0\n" + bad + "\n")

    def test_cases_reproducible_and_within_limits(self):
        for seed in (render.PUBLIC_SEED, render.HIDDEN_SEED):
            first = render.cases(seed)      # cases() checks each scene against the task limits
            self.assertEqual(first, render.cases(seed))
            self.assertEqual([g for g, _ in first], render.GROUPS)
            self.assertTrue(all(len(s) == render.SCENES_PER_GROUP for _, s in first))
        self.assertNotEqual(render.cases(render.PUBLIC_SEED), render.cases(render.HIDDEN_SEED))

    def test_near_plane_and_two_sided(self):
        # one big triangle reaching behind the camera, seen from its back side
        text = ("size 32 32\ncamera 0 0 0 0 0 1 90\nambient 0.2\nlight 0 0 -1 0.5\n"
                "v -50 -50 -10\nv 50 -50 -10\nv 0 50 20\nf 1 2 3\n")
        pixels = render.render(render.parse(text))
        self.assertGreater(sum(1 for p in pixels if p), 32 * 32 // 2)
        # seen from behind, so the normal is flipped towards the light:
        # 255 * (0.2 + 0.5 * 10000 / |(0, -3000, 10000)|) = 173.2
        self.assertEqual({p for p in pixels if p}, {173})


class RenderScoring(unittest.TestCase):
    """About 25 seconds per stand-in run: the stand-ins are python, not machine code."""

    def run_standin(self, mode, seed=render.PUBLIC_SEED):
        marks, _ = render.run_cases(standin(mode), seed, timeout=120)
        return marks

    def test_correct_standin_passes_both_seeds(self):
        for seed in (render.PUBLIC_SEED, render.HIDDEN_SEED):
            marks = self.run_standin("correct", seed)
            self.assertEqual(marks["correct"], marks["lines"], marks["failures"])
            self.assertTrue(marks["clean_exit"])

    def test_bugs_fail(self):
        for mode in ("gouraud", "noclip", "unweighted"):
            marks = self.run_standin(mode)
            self.assertLess(marks["mean_score"], 1.0, mode)

    def test_silent_program_scores_zero(self):
        from bytebench.__main__ import evaluate
        silent = b"#!/usr/bin/python3\n"
        report = evaluate(silent, "render")[0]
        self.assertFalse(report["passed"])
        self.assertEqual(report["mean_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
