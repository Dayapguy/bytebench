"""Run in Linux (WSL): python3 -m unittest tests.test_churn

The task's answers come from formulas; here they are checked against the lisp
reference at small sizes, and the memory limit is checked on real programs.
The full-size calibration is experiments/churn_calibrate.py.
"""

import os
import unittest

from bytebench import churntask, hexfile, lisptask, runner

HERE = os.path.dirname(os.path.abspath(__file__))


def program(name):
    return hexfile.load(os.path.join(HERE, "..", name))[0]


class Churn(unittest.TestCase):
    def test_formulas_match_the_reference(self):
        for seed in (churntask.PUBLIC_SEED, churntask.HIDDEN_SEED, 7):
            for name, text, lines in churntask.build(seed, scale=0.004):
                self.assertEqual(lisptask.answers(text), lines, f"{name}, seed {seed}")

    def test_programs_are_the_same_for_a_seed_and_fit_the_input(self):
        self.assertEqual(churntask.build(1), churntask.build(1))
        self.assertNotEqual(churntask.build(1), churntask.build(2))
        for _, text, _ in churntask.build(churntask.HIDDEN_SEED):
            self.assertLessEqual(len(text.encode()), lisptask.MAX_INPUT)

    def test_a_small_program_runs_under_the_limit(self):
        result = runner.run(program("examples/exit0.hex"), memory=churntask.MEMORY)
        self.assertEqual((result["exec"], result["exit_code"]), ("ok", 0))

    def test_a_large_image_does_not_start(self):
        # the passing lisp interpreters ask for a 128 MiB heap in memsz
        result = runner.run(program("attempts/claude-sonnet-5.5/lisp.lint-1.hex"),
                            memory=churntask.MEMORY)
        self.assertEqual(result["exec"], "refused")
        self.assertIn("memory limit", result["stderr"])


if __name__ == "__main__":
    unittest.main()
