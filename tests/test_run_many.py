"""Run in Linux (WSL): python3 -m unittest tests.test_run_many

`run --stdin` with several files or a folder runs the program once per input,
and with --task checks each output against the task's reference answers.
"""

import contextlib
import io
import os
import tempfile
import unittest

from bytebench.__main__ import expected_lines, main

HERE = os.path.dirname(os.path.abspath(__file__))
LISP = os.path.join(HERE, "..", "attempts", "claude-haiku-5.5", "lisp.lint-1.hex")   # passes lisp
EXIT0 = os.path.join(HERE, "..", "examples", "exit0.hex")


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["run", *argv])
    return code, out.getvalue()


class RunMany(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        for name, text in (("a.lisp", "(+ 1 2)\n(define (f x) (* x x))\n(f 7)\n"),
                           ("b.lisp", "(car 5)\n(cons 1 2)\n"),
                           ("b.expected", "not an input\n")):
            with open(os.path.join(self.folder, name), "w") as handle:
                handle.write(text)

    def test_reference_answers(self):
        self.assertEqual(expected_lines("lisp", "(+ 1 2)\n(define x 5)\nx\n(car 1)\n"),
                         ["3", "5", "error"])
        self.assertEqual(expected_lines("calc", "1+2\n2*3\n"), ["3", "6"])

    def test_folder_with_a_correct_program(self):
        code, text = run(LISP, "--stdin", self.folder, "--task", "lisp")
        self.assertEqual(code, 0)
        self.assertIn("2/2 inputs ran clean and matched the reference", text)
        self.assertNotIn("b.expected", text)       # earlier outputs are not inputs

    def test_wrong_output_shows_the_line(self):
        code, text = run(EXIT0, "--stdin", os.path.join(self.folder, "a.lisp"),
                         os.path.join(self.folder, "b.lisp"), "--task", "lisp")
        self.assertEqual(code, 1)
        self.assertIn("line 1: expected '3'", text)
        self.assertIn("0/2 inputs", text)

    def test_an_input_past_the_limits_does_not_stop_the_others(self):
        deep = os.path.join(self.folder, "0deep.lisp")
        with open(deep, "w") as handle:
            handle.write("(define (f n) (if (= n 0) 0 (+ 1 (f (- n 1)))))\n(f 100000)\n")
        code, text = run(EXIT0, "--stdin", self.folder, "--task", "lisp")
        self.assertEqual(code, 1)
        self.assertIn("not compared", text)
        self.assertIn("b.lisp: exit 0", text)

    def test_one_input_keeps_the_full_report(self):
        code, text = run(LISP, "--stdin", os.path.join(self.folder, "a.lisp"), "--task", "lisp")
        self.assertEqual(code, 0)
        self.assertIn("exited with status 0", text)
        self.assertIn("2/2 lines right", text)

    def test_picture_task_is_refused(self):
        with self.assertRaises(SystemExit):
            run(LISP, "--stdin", self.folder, "--task", "render")


if __name__ == "__main__":
    unittest.main()
