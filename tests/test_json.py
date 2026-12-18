"""Run in Linux (WSL): python3 -m unittest discover -s tests -p test_json.py"""

import unittest

from bytebench import jsontask as j
from test_bytebench import EXIT0, tiny_elf


def _python_program(patch):
    """A stand-in program: a python3 script that answers with the reference, after `patch`.

    The reference's source is embedded, so the script reads nothing from the
    project folder: on WSL, imports from /mnt/c can stall for seconds and trip
    the 5-second limit.
    """
    import base64
    import os
    import zlib
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "bytebench", "jsontask.py"), encoding="utf-8") as handle:
        source = base64.b64encode(zlib.compress(handle.read().encode(), 9))   # fits the size limit
    return ("#!/usr/bin/python3\nimport base64, sys, types, zlib\n"
            f"j = types.ModuleType('jsontask')\nexec(zlib.decompress(base64.b64decode({source!r})), j.__dict__)\n"
            f"{patch}\n"
            "for l in sys.stdin.read().split('\\n')[:-1]: print(j.canonical(l))\n").encode()


# stand-ins with one typical bug each
BUGS = {
    "uppercase \\u hex": "old = j._escape\nj._escape = lambda u: old(u).upper() if old(u).startswith('\\\\u') else old(u)",
    "keeps \\/ escaped": "old = j._escape\nj._escape = lambda u: '\\\\/' if u == 0x2f else old(u)",
    "tab is not whitespace": "j.WS = ' '",
    "no depth limit": "j.MAX_DEPTH = 10 ** 6",
    "error offset + 1": ("old = j.canonical\n"
                         "j.canonical = lambda l: (lambda a: 'error %d' % (int(a[6:]) + 1) "
                         "if a.startswith('error') else a)(old(l))"),
    "every error at end": ("old = j.canonical\n"
                           "j.canonical = lambda l: (lambda a: 'error %d' % len(l) "
                           "if a.startswith('error') else a)(old(l))"),
}


class JsonTask(unittest.TestCase):
    def test_examples(self):
        for line, want in (('{ "a" : [1, 2.5e3, true] }', '{"a":[1,2.5e3,true]}'),
                           ('"\\u0041\\u00E9\\/"', '"A\\u00e9/"'), ("[1,]", "error 3"),
                           ("01", "error 1"), ("[1", "error 2"), ("", "error 0"),
                           ('"a\tb"', "error 2"), ("tru", "error 3"), ("trux", "error 3"),
                           ("[" * 65 + "]" * 65, "error 64"), ("[" * 64 + "]" * 64,
                                                                 "[" * 64 + "]" * 64)):
            self.assertEqual(j.canonical(line), want, line)

    def test_agrees_with_python_json(self):
        for seed in (j.PUBLIC_SEED, j.HIDDEN_SEED):
            for _, lines in j.cases(seed):
                for line in lines:
                    self.assertNotEqual(j.python_agrees(line), False, line)

    def test_error_offsets_are_consistent(self):
        for seed in (j.PUBLIC_SEED, j.HIDDEN_SEED):
            for _, lines in j.cases(seed):
                for line in lines:
                    got = j.canonical(line)
                    if not got.startswith("error "):
                        continue
                    n = int(got.split()[1])
                    before = j.canonical(line[:n])     # a beginning of a valid document
                    self.assertTrue(not before.startswith("error ") or before == f"error {n}")
                    if n < len(line):
                        self.assertEqual(j.canonical(line[:n + 1]), got)

    def test_correct_program_passes_and_bugs_fail(self):
        from bytebench.__main__ import evaluate
        correct = _python_program("")
        for seed in (j.PUBLIC_SEED, j.HIDDEN_SEED):
            self.assertTrue(evaluate(correct, "json", seed=seed)[0]["passed"])
            for name, patch in BUGS.items():
                report = evaluate(_python_program(patch), "json", seed=seed)[0]
                self.assertFalse(report["passed"], name)
                self.assertLess(report["mean_score"], 1.0, name)

    def test_silent_program_scores_zero(self):
        from bytebench.__main__ import evaluate
        report = evaluate(tiny_elf(EXIT0), "json")[0]
        self.assertEqual(report["mean_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
