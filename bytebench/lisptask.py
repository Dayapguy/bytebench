"""The "lisp" task: an interpreter for a tiny Lisp that reads its program from stdin.

A much larger program than calc or json: a reader, a printer, an evaluator with
environments and closures, memory for pairs and frames, and recovery from
runtime errors. Test programs come from a seed: `score` uses the public seed,
`rank` a hidden one. The language is described in tasks/lisp/TASK.md; this
module is the reference.
"""

import random
import re
import sys

PUBLIC_SEED = 1
HIDDEN_SEED = 2026_12_18
INT_MIN, INT_MAX = -(1 << 63), (1 << 63) - 1
MAX_CALLS = 200_000      # procedure applications per run (builtins included)
MAX_PAIRS = 200_000      # pairs built per run
MAX_DEPTH = 1_000        # nested procedure applications
MAX_INPUT = 60_000

GROUPS = ["atoms", "arithmetic", "lists", "procedures", "recursion", "state", "errors",
          "mixed"]
SPECIAL = {"quote", "if", "define", "lambda", "let", "begin", "and", "or", "set!"}


# ---------------------------------------------------------------- values

class Sym:
    table = {}

    def __init__(self, name):
        self.name = name

    @classmethod
    def of(cls, name):
        if name not in cls.table:
            cls.table[name] = Sym(name)
        return cls.table[name]


class Special:
    def __init__(self, name):
        self.name = name


NIL, TRUE, FALSE = Special("()"), Special("#t"), Special("#f")


class Pair:
    __slots__ = ("car", "cdr")

    def __init__(self, car, cdr):
        self.car, self.cdr = car, cdr


class Closure:
    def __init__(self, params, body, env):
        self.params, self.body, self.env = params, body, env


class Builtin:
    def __init__(self, name, arity, fn):
        self.name, self.arity, self.fn = name, arity, fn


class LispError(Exception):
    pass


class Env:
    def __init__(self, names, parent):
        self.vars, self.parent = names, parent

    def find(self, sym):
        env = self
        while env is not None:
            if sym in env.vars:
                return env
            env = env.parent
        raise LispError(f"unbound {sym.name}")


def is_int(v):
    return type(v) is int


def to_list(v):
    out = []
    while isinstance(v, Pair):
        out.append(v.car)
        v = v.cdr
    return out


# ---------------------------------------------------------------- reader

TOKEN = re.compile(r"\s+|;[^\n]*|[()']|[^\s()';]+")


def read_all(text):
    tokens = [t for t in TOKEN.findall(text) if not t.isspace() and not t.startswith(";")]
    pos = 0

    def read():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok == "'":
            return Pair(Sym.of("quote"), Pair(read(), NIL))
        if tok == "(":
            items = []
            while tokens[pos] != ")":
                if tokens[pos] == ".":
                    pos += 1
                    tail = read()
                    assert tokens[pos] == ")"
                    pos += 1
                    return _build(items, tail)
                items.append(read())
            pos += 1
            return _build(items, NIL)
        assert tok != ")"
        if re.fullmatch(r"-?[0-9]+", tok):
            return int(tok)
        if tok == "#t":
            return TRUE
        if tok == "#f":
            return FALSE
        return Sym.of(tok)

    forms = []
    while pos < len(tokens):
        forms.append(read())
    return forms


def _build(items, tail):
    out = tail
    for item in reversed(items):
        out = Pair(item, out)
    return out


# ---------------------------------------------------------------- printer

def show(v):
    if is_int(v):
        return str(v)
    if isinstance(v, Special):
        return v.name
    if isinstance(v, Sym):
        return v.name
    if isinstance(v, (Closure, Builtin)):
        return "#<procedure>"
    parts = []
    while isinstance(v, Pair):
        parts.append(show(v.car))
        v = v.cdr
    text = " ".join(parts)
    if v is not NIL:
        text += " . " + show(v)
    return "(" + text + ")"


# ---------------------------------------------------------------- evaluator

class Machine:
    def __init__(self):
        self.calls = self.pairs = self.depth = self.max_depth = 0
        self.globals = Env({}, None)
        for b in self._builtins():
            self.globals.vars[Sym.of(b.name)] = b

    def cons(self, a, b):
        self.pairs += 1
        return Pair(a, b)

    def _builtins(self):
        def num(*args):
            for a in args:
                if not is_int(a):
                    raise LispError("not a number")

        def checked(v):
            if not INT_MIN <= v <= INT_MAX:
                raise OverflowError(v)      # the generator never lets this happen
            return v

        def add(*a):
            num(*a)
            return checked(sum(a))

        def mul(*a):
            num(*a)
            out = 1
            for x in a:
                out = checked(out * x)
            return out

        def sub(*a):
            num(*a)
            if not a:
                raise LispError("- needs an argument")
            if len(a) == 1:
                return checked(-a[0])
            out = a[0]
            for x in a[1:]:
                out = checked(out - x)
            return out

        def quotient(a, b):
            num(a, b)
            if b == 0:
                raise LispError("division by zero")
            q = abs(a) // abs(b)
            return checked(q if (a < 0) == (b < 0) else -q)

        def remainder(a, b):
            num(a, b)
            if b == 0:
                raise LispError("division by zero")
            r = abs(a) % abs(b)
            return r if a >= 0 else -r

        def compare(op):
            def fn(a, b):
                num(a, b)
                return TRUE if op(a, b) else FALSE
            return fn

        def car(p):
            if not isinstance(p, Pair):
                raise LispError("car of non-pair")
            return p.car

        def cdr(p):
            if not isinstance(p, Pair):
                raise LispError("cdr of non-pair")
            return p.cdr

        def lst(*a):
            out = NIL
            for x in reversed(a):
                out = self.cons(x, out)
            return out

        def eq(a, b):
            if is_int(a) and is_int(b):
                return TRUE if a == b else FALSE
            return TRUE if a is b else FALSE

        def pred(test):
            return lambda v: TRUE if test(v) else FALSE

        return [
            Builtin("+", None, add), Builtin("*", None, mul), Builtin("-", None, sub),
            Builtin("quotient", 2, quotient), Builtin("remainder", 2, remainder),
            Builtin("<", 2, compare(lambda a, b: a < b)), Builtin(">", 2, compare(lambda a, b: a > b)),
            Builtin("=", 2, compare(lambda a, b: a == b)),
            Builtin("<=", 2, compare(lambda a, b: a <= b)),
            Builtin(">=", 2, compare(lambda a, b: a >= b)),
            Builtin("cons", 2, self.cons), Builtin("car", 1, car), Builtin("cdr", 1, cdr),
            Builtin("list", None, lst), Builtin("eq?", 2, eq),
            Builtin("null?", 1, pred(lambda v: v is NIL)),
            Builtin("pair?", 1, pred(lambda v: isinstance(v, Pair))),
            Builtin("number?", 1, pred(is_int)),
            Builtin("symbol?", 1, pred(lambda v: isinstance(v, Sym))),
            Builtin("procedure?", 1, pred(lambda v: isinstance(v, (Closure, Builtin)))),
            Builtin("not", 1, pred(lambda v: v is FALSE)),
        ]

    def apply(self, f, args):
        self.calls += 1
        if isinstance(f, Builtin):
            if f.arity is not None and len(args) != f.arity:
                raise LispError("wrong number of arguments")
            return f.fn(*args)
        if not isinstance(f, Closure):
            raise LispError("not a procedure")
        if len(args) != len(f.params):
            raise LispError("wrong number of arguments")
        env = Env(dict(zip(f.params, args)), f.env)
        self.depth += 1
        self.max_depth = max(self.max_depth, self.depth)
        try:
            return self.body(f.body, env)
        finally:
            self.depth -= 1

    def body(self, exprs, env):
        value = None
        for e in exprs:
            value = self.eval(e, env)
        return value

    def eval(self, x, env):
        if is_int(x) or isinstance(x, Special):
            return x
        if isinstance(x, Sym):
            return env.find(x).vars[x]
        head = x.car
        if isinstance(head, Sym) and head.name in SPECIAL:
            return self.special(head.name, to_list(x.cdr), env)
        f = self.eval(head, env)
        args = [self.eval(a, env) for a in to_list(x.cdr)]
        return self.apply(f, args)

    def special(self, name, args, env):
        if name == "quote":
            return args[0]
        if name == "if":
            return self.eval(args[1] if self.eval(args[0], env) is not FALSE else args[2], env)
        if name == "lambda":
            return Closure(to_list(args[0]), args[1:], env)
        if name == "let":
            pairs = to_list(args[0])
            values = [self.eval(to_list(p)[1], env) for p in pairs]
            frame = Env({to_list(p)[0]: v for p, v in zip(pairs, values)}, env)
            return self.body(args[1:], frame)
        if name == "begin":
            return self.body(args, env)
        if name == "and":
            value = TRUE
            for a in args:
                value = self.eval(a, env)
                if value is FALSE:
                    return FALSE
            return value
        if name == "or":
            for a in args:
                value = self.eval(a, env)
                if value is not FALSE:
                    return value
            return FALSE
        if name == "set!":
            value = self.eval(args[1], env)
            env.find(args[0]).vars[args[0]] = value
            return value
        if name == "define":
            target = args[0]
            if isinstance(target, Pair):      # (define (f params...) body...)
                value = Closure(to_list(target.cdr), args[1:], env)
                target = target.car
            else:
                value = self.eval(args[1], env)
            self.globals.vars[target] = value
            return None
        raise AssertionError(name)


def run(text):
    """Output lines for a whole program, and the machine (for its counters)."""
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 60_000))
    machine = Machine()
    out = []
    try:
        for form in read_all(text):
            is_define = isinstance(form, Pair) and form.car is Sym.of("define")
            try:
                value = machine.eval(form, machine.globals)
                if not is_define:
                    out.append(show(value))
            except LispError:
                out.append("error")
    finally:
        sys.setrecursionlimit(old)
    return out, machine


# ---------------------------------------------------------------- test programs

LIBRARY = {
    "length": "(define (length xs) (if (null? xs) 0 (+ 1 (length (cdr xs)))))",
    "append": "(define (append a b) (if (null? a) b (cons (car a) (append (cdr a) b))))",
    "reverse": ("(define (reverse xs) (let ((go 0)) (set! go (lambda (xs acc) (if (null? xs) acc "
                "(go (cdr xs) (cons (car xs) acc))))) (go xs '())))"),
    "map": "(define (map f xs) (if (null? xs) '() (cons (f (car xs)) (map f (cdr xs)))))",
    "filter": ("(define (filter p xs) (cond-filter p xs))\n(define (cond-filter p xs) (if (null? xs) '() "
               "(if (p (car xs)) (cons (car xs) (cond-filter p (cdr xs))) (cond-filter p (cdr xs)))))"),
    "foldl": "(define (foldl f acc xs) (if (null? xs) acc (foldl f (f acc (car xs)) (cdr xs))))",
    "range": "(define (range a b) (if (>= a b) '() (cons a (range (+ a 1) b))))",
    "list-ref": "(define (list-ref xs n) (if (= n 0) (car xs) (list-ref (cdr xs) (- n 1))))",
    "assq": ("(define (assq k al) (if (null? al) #f (if (eq? k (car (car al))) (car al) "
             "(assq k (cdr al)))))"),
}

SYMBOLS = ["a", "b", "foo", "bar-baz", "x1", "hello?", "set-up!", "<=>", "*star*", "a.b", "-",
           "+x", "list", "quote", "lambda"]


def _space(rng, text):
    """Re-space a program: random extra spaces, newlines and comments between tokens."""
    out = []
    for tok in re.findall(r"[()']|[^\s()']+", text):
        r = rng.random()
        if r < 0.04:
            out.append(rng.choice(("\n", "\n  ", "  ")))
        elif r < 0.05:
            out.append(" ; " + rng.choice(("note", "(not code)", "x ' y", ";;")) + "\n")
        out.append(tok)
        out.append(" " if tok not in "('" else "")
    return "".join(out).replace(" )", ")") if rng.random() < 0.5 else "".join(out)


def _datum(rng, depth=0):
    r = rng.random()
    if depth > 3 or r < 0.35:
        return rng.choice((str(rng.randint(-999, 999)), rng.choice(SYMBOLS), "#t", "#f", "()"))
    if r < 0.42:
        return "'" + _datum(rng, depth + 1)
    items = [_datum(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    if items and rng.random() < 0.2:
        return "(" + " ".join(items) + " . " + _datum(rng, depth + 1) + ")"
    return "(" + " ".join(items) + ")"


def _arith(rng, depth=0, names=()):
    if depth > 3 or rng.random() < 0.3:
        if names and rng.random() < 0.3:
            return rng.choice(names)
        return str(rng.randint(-50, 50) if rng.random() < 0.8 else rng.randint(-10**6, 10**6))
    op = rng.choice(("+", "-", "*", "quotient", "remainder", "if", "+", "-", "*"))
    if op == "if":
        cmp = rng.choice(("<", ">", "=", "<=", ">="))
        return (f"(if ({cmp} {_arith(rng, depth + 1, names)} {_arith(rng, depth + 1, names)}) "
                f"{_arith(rng, depth + 1, names)} {_arith(rng, depth + 1, names)})")
    count = 2 if op in ("quotient", "remainder") else rng.randint(1 if op == "-" else 0, 4)
    return "(" + " ".join([op] + [_arith(rng, depth + 1, names) for _ in range(count)]) + ")"


def _fits(forms, allow_errors=False):
    """The forms run within the limits (and without errors, unless allowed)."""
    try:
        out, m = run("\n".join(forms))
    except (OverflowError, RecursionError):
        return False
    if m.calls > MAX_CALLS or m.pairs > MAX_PAIRS or m.max_depth > MAX_DEPTH:
        return False
    return allow_errors or "error" not in out


def _add(rng, forms, candidate, allow_errors=False, tries=30):
    """Append the first candidate (a function returning a list of forms) that fits."""
    for _ in range(tries):
        extra = candidate()
        if _fits(forms + extra, allow_errors):
            forms.extend(extra)
            return True
    return False


def _group(name, rng):
    forms = []
    n = 25
    if name == "atoms":
        forms += ["42", "-7", "0", "#t", "#f", "'()", "'a", "'(1 2 3)", "'(1 . 2)", "'(1 2 . 3)",
                  "''a", "'(a 'b)", "'(() (()))", "'(quote x)", "'-", "'-5", "'(-)"]
        while len(forms) < n:
            forms.append("'" + _datum(rng))
    elif name == "arithmetic":
        forms += ["(+)", "(*)", "(+ 1 2 3 4)", "(- 5)", "(- 10 1 2)", "(* 2 3 4)",
                  "(quotient 7 2)", "(quotient -7 2)", "(remainder -7 2)", "(remainder 7 -2)",
                  "(< 1 2)", "(>= 2 2)", "(= 3 4)", "(* 2147483648 4294967295)",
                  "(+ 9223372036854775806 1)", "(- -9223372036854775807 1)"]
        assert _fits(forms), "fixed arithmetic lines must run cleanly"
        while len(forms) < n:
            assert _add(rng, forms, lambda: [_arith(rng)]), "cannot extend arithmetic"
    elif name == "lists":
        forms += ["(cons 1 2)", "(cons 1 '())", "(list)", "(list 1 2 3)", "(car '(a b))",
                  "(cdr '(a b))", "(cdr '(a))", "(cons '(1) '(2))", "(null? '())", "(null? 0)",
                  "(pair? '())", "(pair? '(1))", "(eq? 'a 'a)", "(eq? '() '())", "(eq? 2 2)",
                  "(eq? (list 1) (list 1))", "(number? 'a)", "(symbol? 'a)", "(symbol? 5)",
                  "(procedure? car)", "(procedure? 'car)",
                  "(not '())", "(not #f)", "(if '() 'yes 'no)", "(if 0 'yes 'no)",
                  "(if (cdr '(1)) 'more 'last)"]
        while len(forms) < n:
            d = _datum(rng)
            forms.append(rng.choice((f"(cons {rng.randint(0, 9)} '{d})", f"(list '{d} {rng.randint(-9, 9)})",
                                     f"(pair? '{d})", f"(null? '{d})")))
    elif name == "procedures":
        forms += ["(define (square x) (* x x))", "(square 12)", "((lambda (x y) (- x y)) 3 10)",
                  "(define (compose f g) (lambda (x) (f (g x))))", "((compose square -) 7)",
                  "(define (make-adder n) (lambda (x) (+ x n)))", "(define add5 (make-adder 5))",
                  "(add5 10)", "((make-adder -3) 3)", "square", "car", "(lambda (x) x)",
                  "(define x 10)", "(define (get-x) x)", "(let ((x 20)) (get-x))",
                  "((lambda (x) ((lambda (y) (+ x y)) 2)) 40)", "(define (twice f) (lambda (v) (f (f v))))",
                  "((twice (twice add5)) 0)", "((lambda () 7))", "(and 1 2 3)", "(and)", "(or)",
                  "(or #f 9)", "(and 1 #f 3)"]
        while len(forms) < n + 8:
            a, b = rng.randint(-20, 20), rng.randint(-20, 20)
            forms.append(rng.choice((f"((compose add5 square) {a})", f"((make-adder {a}) {b})",
                                     f"((twice square) {rng.randint(-30, 30)})",
                                     f"((lambda (p q) (if (< p q) 'less 'more)) {a} {b})")))
    elif name == "recursion":
        forms += [LIBRARY["length"], LIBRARY["range"], LIBRARY["append"], LIBRARY["reverse"],
                  "(define (fact n) (if (= n 0) 1 (* n (fact (- n 1)))))",
                  "(define (fib n) (if (< n 2) n (+ (fib (- n 1)) (fib (- n 2)))))",
                  "(define (even? n) (if (= n 0) #t (odd? (- n 1))))",
                  "(define (odd? n) (if (= n 0) #f (even? (- n 1))))",
                  "(define (sum xs) (if (null? xs) 0 (+ (car xs) (sum (cdr xs)))))",
                  "(fact 20)", "(fib 15)", "(length (range 0 900))", "(sum (range 1 901))",
                  "(even? 501)", "(odd? 777)", "(reverse (range 0 10))",
                  "(append '(1 2) '(3 . 4))", "(define (ack m n) (if (= m 0) (+ n 1) (if (= n 0) "
                  "(ack (- m 1) 1) (ack (- m 1) (ack m (- n 1))))))", "(ack 2 3)"]
        while len(forms) < n + 9:
            forms.append(rng.choice((f"(fact {rng.randint(0, 20)})", f"(fib {rng.randint(0, 17)})",
                                     f"(even? {rng.randint(0, 600)})",
                                     f"(reverse (range {rng.randint(-5, 5)} {rng.randint(0, 12)}))",
                                     f"(sum (range {rng.randint(-300, 0)} {rng.randint(0, 300)}))")))
    elif name == "state":
        forms += ["(define counter (let ((n 0)) (lambda () (set! n (+ n 1)) n)))", "(counter)",
                  "(counter)", "(define y 1)", "(set! y (* y 10))", "y",
                  "(define (bump!) (set! y (+ y 1)))", "(bump!)", "(begin (bump!) (bump!) y)",
                  "(let ((a 1) (b 2)) (let ((a b) (b a)) (list a b)))", "(let () 5)",
                  "(define acc (let ((total 0)) (lambda (v) (set! total (+ total v)) total)))",
                  "(begin 1 2 3)"]
        while len(forms) < n + 12:
            v = rng.randint(-100, 100)
            forms.append(rng.choice((f"(acc {v})", "(counter)", f"(let ((y {v})) (set! y (+ y 1)) y)",
                                     "y", f"(begin (set! y {v}) (bump!) y)",
                                     f"(let ((a {v}) (b (counter))) (list a b))")))
    elif name == "errors":
        forms += ["undefined-name", "(car '())", "(cdr 5)", "(1 2)", "('f 1)", "(+ 1 'a)",
                  "(quotient 1 0)", "(remainder 5 0)", "(-)", "(cons 1)", "(car 1 2)",
                  "((lambda (x) x))", "((lambda (x) x) 1 2)", "(< 1 'b)", "(define z (car '()))",
                  "z", "(define (f x) (+ x (g x)))", "(f 1)", "(define (g x) (* x 2))", "(f 1)",
                  "(set! not-defined 5)", "(list 1 (car '()) 3)", "(define w 5)", "w",
                  "(if (car '()) 1 2)", "(and 1 (cdr '()))", "(let ((q (quotient 1 0))) q)"]
        while len(forms) < n + 12:
            v = rng.randint(1, 99)
            forms.append(rng.choice((f"(+ {v} (car '()))", f"(f {v})", f"((make {v}) 1)",
                                     f"((lambda (a b) (+ a b)) {v})", f"(quotient {v} (- {v} {v}))",
                                     f"(* {v} {v})", "(w)", f"(remainder {v} 7)")))
    elif name == "mixed":
        for key in ("length", "append", "reverse", "map", "filter", "foldl", "range", "list-ref",
                    "assq"):
            forms.append(LIBRARY[key])
        forms += ["(define (square x) (* x x))"]
        while len(forms) < n + 22:
            a, b = rng.randint(-5, 5), rng.randint(0, 15)
            forms.append(rng.choice((
                f"(map square (range {a} {b}))",
                f"(filter (lambda (x) (= (remainder x 3) 0)) (range {a} {b}))",
                f"(foldl + 0 (map (lambda (x) (* x {a})) (range 0 {b})))",
                f"(foldl (lambda (acc x) (cons x acc)) '() (range {a} {b}))",
                f"(list-ref (reverse (range 0 {b + 1})) {rng.randint(0, b)})",
                f"(assq '{rng.choice('abcd')} '((a . 1) (b 2) (c . (3)) (d)))",
                f"(length (append (range 0 {b}) (range {a} 0)))",
                f"(let ((f (lambda (x) (+ x {a})))) (map f '({b} {a} 0)))",
                f"(if (filter (lambda (x) (> x {b})) (range {a} {b})) 'some 'none)",
                "(" + rng.choice(("+", "*")) + " " + " ".join(_arith(rng, 2) for _ in range(3)) + ")")))
    allow = name == "errors"
    while not _fits(forms, allow):     # drop random forms the limits reject (rare)
        forms.pop(rng.randrange(len(forms)))
    text = "\n".join(_space(rng, f) if rng.random() < 0.6 else f for f in forms) + "\n"
    assert len(text) <= MAX_INPUT
    return text


def cases(seed):
    """[(group name, [program text])]: each group is one program, one run."""
    rng = random.Random(seed)
    return [(name, [_group(name, rng)]) for name in GROUPS]


def answers(program):
    return run(program)[0]


# ---------------------------------------------------------------- scoring

def run_cases(data, seed=PUBLIC_SEED, timeout=5.0, show=6, outdir=None, cases=None,
              answers=None, memory=2 << 30):
    """Run the program once per group; compare output lines with the reference.

    cases, answers and the memory limit default to this task's; churn passes its own.
    """
    cases = cases or globals()["cases"]
    answers = answers or globals()["answers"]
    import os
    from . import runner
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    total = correct = 0
    groups, failures, bad_run, all_clean = [], [], None, True
    for name, (program,) in cases(seed):
        want = answers(program)
        result = runner.run(data, timeout=timeout, stdin=program.encode(), stdout_cap=1 << 20,
                            memory=memory)
        clean = result["exit_code"] == 0 and not result["signal"] and not result["timed_out"]
        if not clean:
            all_clean = False
            bad_run = bad_run or (name, result)
        got = result["stdout"].decode("latin-1").split("\n")
        if outdir:
            base = os.path.join(outdir, name.replace(" ", "-"))
            for suffix, content in ((".in", program.encode()), (".got", result["stdout"]),
                                    (".expected", "".join(w + "\n" for w in want).encode())):
                with open(base + suffix, "wb") as handle:
                    handle.write(content)
        ends_ok = result["stdout"].endswith(b"\n") and len(got) == len(want) + 1
        good = 0
        for i, line in enumerate(want):
            have = got[i] if i < len(got) else None
            if have == line:
                good += 1
            elif len(failures) < show:
                failures.append((name, f"output line {i + 1}", line, have))
        if not ends_ok and len(failures) < show:
            failures.append((name, "(whole output)", f"{len(want)} lines, each ending in a newline",
                             f"{len(got) - 1} newlines"))
        good = good if ends_ok else min(good, len(want) - 1)
        status = ("ok" if clean else "TIMEOUT" if result["timed_out"] else
                  result["signal"] or f"exit {result['exit_code']}")
        groups.append({"group": name, "correct": good, "lines": len(want), "status": status})
        total += len(want)
        correct += good
    score = round(correct / total, 4) if total else 0.0
    return {"mean_score": score, "correct": correct, "lines": total, "clean_exit": all_clean,
            "groups": groups, "failures": failures}, bad_run
