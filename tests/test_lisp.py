"""Run in Linux (WSL): python3 -m unittest discover -s tests -p test_lisp.py"""

import unittest

from bytebench import lisptask as L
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
    with open(os.path.join(root, "bytebench", "lisptask.py"), encoding="utf-8") as handle:
        source = base64.b64encode(zlib.compress(handle.read().encode(), 9))   # fits the size limit
    return ("#!/usr/bin/python3\nimport base64, sys, types, zlib\n"
            f"L = types.ModuleType('lisptask')\nexec(zlib.decompress(base64.b64decode({source!r})), L.__dict__)\n"
            f"{patch}\n"
            "for line in L.answers(sys.stdin.read()): print(line)\n").encode()


_SPECIAL = "orig = L.Machine.special\n"
_BUILTIN = ("init = L.Machine.__init__\n"
            "def __init__(self):\n"
            "    init(self)\n"
            "    self.globals.vars[L.Sym.of(NAME)] = L.Builtin(NAME, 2, FN)\n"
            "L.Machine.__init__ = __init__\n")

BUGS = {
    "() is false": _SPECIAL + (
        "def special(self, name, args, env):\n"
        "    if name == 'if':\n"
        "        c = self.eval(args[0], env)\n"
        "        return self.eval(args[2] if c is L.FALSE or c is L.NIL else args[1], env)\n"
        "    return orig(self, name, args, env)\n"
        "L.Machine.special = special\n"),
    "let binds in order (let*)": _SPECIAL + (
        "def special(self, name, args, env):\n"
        "    if name == 'let':\n"
        "        for p in L.to_list(args[0]):\n"
        "            n, e = L.to_list(p)\n"
        "            env = L.Env({n: self.eval(e, env)}, env)\n"
        "        return self.body(args[1:], L.Env({}, env))\n"
        "    return orig(self, name, args, env)\n"
        "L.Machine.special = special\n"),
    "prints 'x for (quote x)": (
        "show = L.show\n"
        "def short(v):\n"
        "    if isinstance(v, L.Pair) and v.car is L.Sym.of('quote') and isinstance(v.cdr, L.Pair) "
        "and v.cdr.cdr is L.NIL:\n"
        "        return \"'\" + short(v.cdr.car)\n"
        "    if isinstance(v, L.Pair):\n"
        "        parts = []\n"
        "        while isinstance(v, L.Pair):\n"
        "            parts.append(short(v.car)); v = v.cdr\n"
        "        return '(' + ' '.join(parts) + ('' if v is L.NIL else ' . ' + short(v)) + ')'\n"
        "    return show(v)\n"
        "L.show = short\n"),
    "floor remainder": _BUILTIN.replace("NAME", "'remainder'").replace(
        "FN", "lambda a, b: a % b if b else 1 // 0"),
    "eq? compares contents": _BUILTIN.replace("NAME", "'eq?'").replace(
        "FN", "lambda a, b: L.TRUE if L.show(a) == L.show(b) else L.FALSE"),
    "no list shorthand when printing": (
        "show = L.show\n"
        "def plain(v):\n"
        "    if isinstance(v, L.Pair):\n"
        "        return '(' + plain(v.car) + ' . ' + plain(v.cdr) + ')'\n"
        "    return show(v)\n"
        "L.show = plain\n"),
    "stops at the first error": (
        "answers = L.answers\n"
        "def first(program):\n"
        "    out = answers(program)\n"
        "    return out[:out.index('error') + 1] if 'error' in out else out\n"
        "L.answers = first\n"),
    "define prints its name": (
        "run = L.run\n"
        "def noisy(text):\n"
        "    out = []\n"
        "    m = L.Machine()\n"
        "    for form in L.read_all(text):\n"
        "        try:\n"
        "            v = m.eval(form, m.globals)\n"
        "            out.append(L.show(v) if v is not None else L.show(form.cdr.car if not "
        "isinstance(form.cdr.car, L.Pair) else form.cdr.car.car))\n"
        "        except L.LispError:\n"
        "            out.append('error')\n"
        "    return out, m\n"
        "L.run = noisy\n"),
}


class LispTask(unittest.TestCase):
    def test_examples(self):
        program = ("(define (square x) (* x x))\n(square 12)\n'(a 'b . c)\n(car '())\n"
                   "(let ((a 1) (b 2)) (list b a))\n(if '() 'yes 'no)\ncar\n")
        self.assertEqual(L.answers(program), ["144", "(a (quote b) . c)", "error", "(2 1)", "yes",
                                              "#<procedure>"])

    def test_semantics(self):
        cases = [("(quotient -7 2) (remainder -7 2) (remainder 7 -2)", ["-3", "-1", "1"]),
                 ("(define x 1) (let ((x 2) (y x)) y)", ["1"]),
                 ("(and) (or) (and 1 2) (or #f 3) (not '())", ["#t", "#f", "2", "3", "#f"]),
                 ("(define z (car '())) z", ["error", "error"]),
                 ("(eq? '() '()) (eq? 'a 'a) (eq? (list 1) (list 1))", ["#t", "#t", "#f"]),
                 ("(cons 1 (cons 2 3)) '(1 . (2 . ()))", ["(1 2 . 3)", "(1 2)"]),
                 ("(define c (let ((n 0)) (lambda () (set! n (+ n 1)) n))) (c) (c)", ["1", "2"]),
                 ("(- 5) (-) ((lambda (x) x)) (1 2)", ["-5", "error", "error", "error"]),
                 ("'-5 '- '+x (symbol? '-5)", ["-5", "-", "+x", "#f"])]
        for program, want in cases:
            self.assertEqual(L.answers(program), want, program)

    def test_programs_stay_within_the_limits(self):
        for seed in (L.PUBLIC_SEED, L.HIDDEN_SEED):
            for name, (program,) in L.cases(seed):
                out, m = L.run(program)
                self.assertLessEqual(len(program), L.MAX_INPUT)
                self.assertLessEqual(m.calls, L.MAX_CALLS)
                self.assertLessEqual(m.pairs, L.MAX_PAIRS)
                self.assertLessEqual(m.max_depth, L.MAX_DEPTH)
                self.assertGreaterEqual(len(out), 20, name)
                if name != "errors":
                    self.assertNotIn("error", out, name)

    def test_correct_program_passes_and_bugs_fail(self):
        from bytebench.__main__ import evaluate
        for seed in (L.PUBLIC_SEED, L.HIDDEN_SEED):
            self.assertTrue(evaluate(_python_program(""), "lisp", seed=seed)[0]["passed"])
            for name, patch in BUGS.items():
                report = evaluate(_python_program(patch), "lisp", seed=seed)[0]
                self.assertFalse(report["passed"], name)
                self.assertLess(report["mean_score"], 1.0, name)

    def test_silent_program_scores_zero(self):
        from bytebench.__main__ import evaluate
        self.assertEqual(evaluate(tiny_elf(EXIT0), "lisp")[0]["mean_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
