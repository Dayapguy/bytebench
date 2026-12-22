"""churn: the lisp language again, but the programs must reclaim memory to finish.

The interpreter runs with a small address-space limit (MEMORY) and each test
program builds millions of pairs while keeping few of them alive, so one that
only ever allocates runs out. The answers come from formulas, because the
Python reference is far too slow at full size; tests check the formulas against
the reference at small sizes (`scale`).
"""

import random

from . import lisptask

PUBLIC_SEED = 1
HIDDEN_SEED = 2026_12_21
MEMORY = 4 << 20           # bytes of address space: code, data, stack and heap together
LIVE_PAIRS = 20_000        # most pairs any program keeps alive at once
GROUPS = ["lists", "closures", "window", "trees", "errors", "symbols", "survivors", "mixed"]

TIMES = ("(define (times n f) (if (< n 2) (if (= n 1) (begin (f) 0) 0)\n"
         "  (begin (times (quotient n 2) f) (times (- n (quotient n 2)) f))))")
RANGE = "(define (range a b) (if (>= a b) '() (cons a (range (+ a 1) b))))"
SUM = "(define (sum xs) (if (null? xs) 0 (+ (car xs) (sum (cdr xs)))))"


def _span(start, length):
    """start + (start+1) + ... over `length` numbers."""
    return start * length + length * (length - 1) // 2


def _group(name, rng, scale):
    """(program, expected output lines) for one group."""
    def count(n):
        return max(2, int(n * scale))

    start = rng.randrange(1, 1000)
    if name == "lists":
        n, size = count(8_000) + rng.randrange(8), 100
        program = [RANGE, SUM, TIMES, "(define total 0)",
                   f"(define (work) (set! total (+ total (sum (range {start} {start + size})))))",
                   f"(times {n} work)", "total"]
        return program, ["0", str(n * _span(start, size))]

    if name == "closures":
        n, size = count(5_000) + rng.randrange(8), 100
        program = [TIMES, "(define acc 0)",
                   "(define (make-adder k) (lambda (x) (+ x k)))",
                   "(define (adders n) (if (= n 0) '() (cons (make-adder n) (adders (- n 1)))))",
                   "(define (run fs x) (if (null? fs) x (run (cdr fs) ((car fs) x))))",
                   f"(define (work) (set! acc (+ acc (run (adders {size}) {start}))))",
                   f"(times {n} work)", "acc"]
        return program, ["0", str(n * (start + size * (size + 1) // 2))]

    if name == "window":
        n, size, keep = count(6_000) + rng.randrange(8), 100, 40
        keep = min(keep, n - 1)
        program = [RANGE, SUM, TIMES, "(define window '())", "(define i 0)",
                   "(define (take n xs) (if (= n 0) '() (if (null? xs) '() "
                   "(cons (car xs) (take (- n 1) (cdr xs))))))",
                   "(define (sums w) (if (null? w) 0 (+ (sum (car w)) (sums (cdr w)))))",
                   f"(define (step) (begin (set! i (+ i 1)) (set! window "
                   f"(take {keep} (cons (range (+ i {start}) (+ i {start + size})) window)))))",
                   f"(times {n} step)", "i", "(car (car window))", "(car (car (cdr window)))",
                   "(sums window)"]
        total = sum(_span(start + j, size) for j in range(n - keep + 1, n + 1))
        return program, ["0", str(n), str(n + start), str(n - 1 + start), str(total)]

    if name == "trees":
        depth, n = 10, count(500) + rng.randrange(8)
        kept = rng.randrange(1, 1000)

        def leaves(v):
            return 2 ** depth * v + depth * 2 ** (depth - 1)

        program = [TIMES,
                   "(define (tree d v) (if (= d 0) v (cons (tree (- d 1) v) (tree (- d 1) (+ v 1)))))",
                   "(define (leaves t) (if (pair? t) (+ (leaves (car t)) (leaves (cdr t))) t))",
                   f"(define kept (tree {depth} {kept}))", "(define acc 0)",
                   f"(define (work) (set! acc (+ acc (leaves (tree {depth} {start})))))",
                   f"(times {n} work)", "acc", "(leaves kept)"]
        return program, ["0", str(n * leaves(start)), str(leaves(kept))]

    if name == "errors":
        # many top-level forms, each building pairs and then failing deep inside
        forms, each = count(60), 100
        program = [RANGE, SUM, TIMES, f"(define kept (range {start} {start + 200}))",
                   "(define (waste) (range 0 200))",
                   "(define (deep n) (if (= n 0) (car '()) (cons n (deep (- n 1)))))",
                   "(define (burn) (begin (times " + str(each) + " waste) (deep 300)))"]
        lines = []
        for i in range(forms):
            program.append("(burn)")
            lines.append("error")
            if i % 12 == 11:
                program.append("(sum kept)")
                lines.append(str(_span(start, 200)))
        program.append("(sum kept)")
        lines.append(str(_span(start, 200)))
        return program, lines

    if name == "symbols":
        n, a, b = count(5_000) + rng.randrange(8), 60, 60
        word = rng.choice(["apple", "x1", "hello?", "<=>", "a.b"])
        program = [TIMES, "(define hits 0)",
                   "(define (fill n x) (if (= n 0) '() (cons x (fill (- n 1) x))))",
                   "(define (join a b) (if (null? a) b (cons (car a) (join (cdr a) b))))",
                   "(define (occurs x xs) (if (null? xs) 0 "
                   "(+ (if (eq? (car xs) x) 1 0) (occurs x (cdr xs)))))",
                   f"(define (work) (set! hits (+ hits (occurs '{word} "
                   f"(join (fill {a} '{word}) (fill {b} 'other))))))",
                   f"(times {n} work)", "hits", f"(occurs 'other (fill 3 '{word}))"]
        return program, ["0", str(n * a), "0"]

    if name == "survivors":
        rows, size, n = 100, 100, count(9_000) + rng.randrange(8)
        program = [RANGE, SUM, TIMES,
                   f"(define (rows r) (if (= r 0) '() (cons (range r (+ r {size})) (rows (- r 1)))))",
                   f"(define big (rows {rows}))",
                   "(define (sums w) (if (null? w) 0 (+ (sum (car w)) (sums (cdr w)))))",
                   "(define acc 0)",
                   f"(define (work) (set! acc (+ acc (sum (range {start} {start + 100})))))",
                   "(sums big)", f"(times {n} work)", "acc", "(sums big)"]
        big = sum(_span(r, size) for r in range(1, rows + 1))
        return program, [str(big), "0", str(n * _span(start, 100)), str(big)]

    if name == "mixed":
        n, size, m = count(4_000) + rng.randrange(8), 100, rng.randrange(3, 8)
        program = [RANGE,
                   "(define (map f xs) (if (null? xs) '() (cons (f (car xs)) (map f (cdr xs)))))",
                   "(define (filter p xs) (if (null? xs) '() (if (p (car xs)) "
                   "(cons (car xs) (filter p (cdr xs))) (filter p (cdr xs)))))",
                   "(define (fold f a xs) (if (null? xs) a (fold f (f a (car xs)) (cdr xs))))",
                   f"(define (work k) (fold (lambda (a x) (+ a x)) 0 (filter (lambda (x) "
                   f"(= 0 (remainder x {m}))) (map (lambda (x) (+ x k)) (range 0 {size})))))",
                   "(define (loop lo hi) (if (= (- hi lo) 1) (work lo) (let ((mid (quotient "
                   "(+ lo hi) 2))) (+ (loop lo mid) (loop mid hi)))))",
                   f"(loop 0 {n})"]
        total = sum(v for k in range(n) for v in range(k, k + size) if v % m == 0)
        return program, [str(total)]
    raise ValueError(name)


def build(seed, scale=1.0):
    """[(group, program text, expected lines)] for a seed."""
    out = []
    for index, name in enumerate(GROUPS):
        program, lines = _group(name, random.Random(seed * 100 + index), scale)
        out.append((name, "".join(form + "\n" for form in program), lines))
    return out


def cases(seed):
    """[(group, [program])], the shape `speed` and the lisp scorer use."""
    return [(name, [program]) for name, program, _ in build(seed)]


def answers(program):
    """Expected output of any program: by formula for a test program, else the reference."""
    for seed in (PUBLIC_SEED, HIDDEN_SEED):
        for _, text, lines in build(seed):
            if program == text:
                return lines
    return lisptask.answers(program)


def run_cases(data, seed=PUBLIC_SEED, timeout=10.0, show=6, outdir=None):
    known = {program: lines for _, program, lines in build(seed)}
    return lisptask.run_cases(data, seed, timeout, show, outdir, cases=cases,
                              answers=known.__getitem__, memory=MEMORY)
