"""The "calc" task: a big-integer expression calculator that reads stdin.

Unlike the picture tasks, the expected output depends on inputs the program
has never seen. Test lines are generated from a seed: `score` uses a public
seed, so agents can see their failures; `rank` uses a hidden seed with the same
distribution, so a program that only fits the public lines does not pass.

Grammar (one expression per line, spaces allowed before and after any token):

    expr   := term (('+' | '-') term)*        left-associative
    term   := factor ('*' factor)*
    factor := '-' factor | '(' expr ')' | number
    number := one or more decimal digits (leading zeros allowed)
"""

import random

PUBLIC_SEED = 1
HIDDEN_SEED = 2026_12_18
MAX_DIGITS = 50          # digits in one number literal
MAX_RESULT_DIGITS = 300  # digits in any intermediate value or result
LINES_PER_GROUP = 25

GROUPS = ["basics", "carries", "signs", "precedence", "nesting", "big products",
          "spacing", "mixed"]


# ---------------------------------------------------------------- reference

class ParseError(ValueError):
    pass


def evaluate_line(line):
    """Evaluate one line with the task grammar. Raises ParseError if invalid."""
    tokens, i = [], 0
    while i < len(line):
        ch = line[i]
        if ch == " ":
            i += 1
        elif ch.isdigit():
            j = i
            while j < len(line) and line[j].isdigit():
                j += 1
            tokens.append(int(line[i:j]))
            i = j
        elif ch in "+-*()":
            tokens.append(ch)
            i += 1
        else:
            raise ParseError(f"bad character {ch!r}")
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        if pos >= len(tokens):
            raise ParseError("line ends too early")
        pos += 1
        return tokens[pos - 1]

    def factor():
        tok = peek()
        if tok == "-":
            take()
            return -factor()
        if tok == "(":
            take()
            value = expr()
            if take() != ")":
                raise ParseError("missing )")
            return value
        if isinstance(tok, int):
            return take()
        raise ParseError(f"unexpected {tok!r}")

    def term():
        value = factor()
        while peek() == "*":
            take()
            value *= factor()
        return value

    def expr():
        value = term()
        while peek() in ("+", "-"):
            value = value + term() if take() == "+" else value - term()
        return value

    value = expr()
    if pos != len(tokens):
        raise ParseError("trailing tokens")
    return value


def answer(line):
    return str(evaluate_line(line))


# ---------------------------------------------------------------- test lines

PREC = {"num": 3, "neg": 3, "mul": 2, "add": 1, "sub": 1}


def _value(node):
    kind = node[0]
    if kind == "num":
        return int(node[1])
    if kind == "neg":
        return -_value(node[1])
    a, b = _value(node[1]), _value(node[2])
    return a * b if kind == "mul" else a + b if kind == "add" else a - b


def _render(node, rng, extra_parens):
    kind = node[0]
    if kind == "num":
        text = node[1]
    elif kind == "neg":
        child = node[1]
        inner = _render(child, rng, extra_parens)
        text = "-" + (f"({inner})" if PREC[child[0]] < 3 else inner)
    else:
        op = {"mul": "*", "add": "+", "sub": "-"}[kind]
        left, right = node[1], node[2]
        need_left = PREC[left[0]] < PREC[kind]
        need_right = PREC[right[0]] < PREC[kind] or (kind == "sub" and PREC[right[0]] == 1)
        lt, rt = _render(left, rng, extra_parens), _render(right, rng, extra_parens)
        text = (f"({lt})" if need_left else lt) + op + (f"({rt})" if need_right else rt)
    if extra_parens and rng.random() < extra_parens:
        text = f"({text})"
    return text


def _tokens(text):
    out, i = [], 0
    while i < len(text):
        j = i + 1
        if text[i].isdigit():
            while j < len(text) and text[j].isdigit():
                j += 1
        out.append(text[i:j])
        i = j
    return out


def _space(text, rng, style):
    """Re-space a line: "none", "single" (one space around binary operators)
    or "random" (0 to 3 spaces before and after any token)."""
    tokens = _tokens(text)
    if style == "none":
        return "".join(tokens)
    out = []
    for i, tok in enumerate(tokens):
        binary = tok in "+*" or (tok == "-" and i > 0 and (tokens[i - 1][0].isdigit()
                                                            or tokens[i - 1] == ")"))
        if style == "single":
            out.append(f" {tok} " if binary else tok)
        else:
            out.append(" " * rng.choice((0, 0, 0, 1, 1, 2, 3)) + tok)
    if style == "random":
        out.append(" " * rng.choice((0, 0, 1, 2)))
    return "".join(out).replace("  ", " ") if style == "single" else "".join(out)


def _number(rng, max_digits, zeros=0.0):
    digits = rng.randint(1, max_digits)
    text = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(digits - 1))
    if rng.random() < 0.08:
        text = "0"
    if zeros and rng.random() < zeros:
        text = "0" * rng.randint(1, 4) + text
    return text


def _tree(rng, size, max_digits, ops=("add", "sub", "mul"), neg=0.15, zeros=0.0):
    if size <= 1:
        node = ("num", _number(rng, max_digits, zeros))
    else:
        left = rng.randint(1, size - 1)
        node = (rng.choice(ops), _tree(rng, left, max_digits, ops, neg, zeros),
                _tree(rng, size - left, max_digits, ops, neg, zeros))
    if rng.random() < neg:
        node = ("neg", node)
    return node


def _fits(node):
    """Every intermediate value stays within MAX_RESULT_DIGITS digits."""
    if node[0] == "num":
        return len(node[1].lstrip("0")) <= MAX_RESULT_DIGITS
    children = node[1:]
    return all(_fits(c) for c in children) and len(str(abs(_value(node)))) <= MAX_RESULT_DIGITS


def _nest(rng, depth):
    node = ("num", _number(rng, 6))
    for _ in range(depth):
        kind = rng.choice(("add", "sub", "mul", "neg"))
        if kind == "neg":
            node = ("neg", node)
        else:
            other = ("num", _number(rng, 4))
            node = (kind, node, other) if rng.random() < 0.5 else (kind, other, node)
    return node


def _group(name, rng):
    lines = []
    n = LINES_PER_GROUP
    if name == "basics":
        lines = ["0", "1", "1+1", "2*3", "10-3", "000", "007", "123456789", "5*0", "0*0"]
        while len(lines) < n:
            lines.append(_render(_tree(rng, rng.randint(1, 3), 4, neg=0), rng, 0))
    elif name == "carries":
        for k in (1, 9, 19, 20, 21, 39, 40, 49):
            lines.append("9" * k + "+1")
            lines.append("1" + "0" * k + "-1")
        lines += ["99999999999999999999*99999999999999999999", "18446744073709551615+1",
                  "18446744073709551616-1", "4294967295*4294967297"]
        while len(lines) < n:
            k = rng.randint(1, 50)
            lines.append(rng.choice(("9" * k + "+" + "9" * rng.randint(1, 50),
                                     "1" + "0" * k + "-" + "9" * rng.randint(1, k))))
    elif name == "signs":
        lines = ["-0", "0-0", "-5", "--5", "---5", "3-5", "5-3", "1-10000000000000000000000",
                 "-(2)", "-(0)", "-3*-4", "-3*4", "3*-4", "2--3", "2- -3", "-2-3", "0-1"]
        while len(lines) < n:
            lines.append(_render(_tree(rng, rng.randint(2, 5), 30, neg=0.35), rng, 0.1))
    elif name == "precedence":
        lines = ["1+2*3", "2*3+1", "10-2-3", "10-2+3", "10-(2-3)", "2*3*4-5*6",
                 "1-2*3-4", "100-10-1", "1+2*3+4*5*6-7"]
        while len(lines) < n:
            lines.append(_render(_tree(rng, rng.randint(4, 9), 12, neg=0.1), rng, 0))
    elif name == "nesting":
        lines = ["(((((((((((((((((((((((((((((7)))))))))))))))))))))))))))))",
                 "-(-(-(-(-(1)))))", "(1)", "((2)*(3))", "(1-(2-(3-(4-(5-(6-(7-8)))))))"]
        while len(lines) < n:
            lines.append(_render(_nest(rng, rng.randint(5, 28)), rng, 0.05))
    elif name == "big products":
        while len(lines) < n:
            factors = rng.randint(2, 6)
            node = ("num", _number(rng, MAX_DIGITS))
            for _ in range(factors - 1):
                node = ("mul", node, ("num", _number(rng, MAX_DIGITS)))
            if rng.random() < 0.4:
                node = (rng.choice(("add", "sub")), node, ("num", _number(rng, MAX_DIGITS)))
            if rng.random() < 0.3:
                node = ("neg", node)
            if _fits(node):
                lines.append(_render(node, rng, 0))
    elif name == "spacing":
        lines = [" 1", "1 ", "  1  +  2  ", "( 3 )", "- 4", "2 * - 3", "1 - - 1"]
        while len(lines) < n:
            node = _tree(rng, rng.randint(2, 7), 15, neg=0.2, zeros=0.1)
            lines.append(_space(_render(node, rng, 0.1), rng, rng.choice(("single", "random"))))
    elif name == "mixed":
        while len(lines) < n:
            node = _tree(rng, rng.randint(3, 14), 40, neg=0.2, zeros=0.05)
            if _fits(node):
                text = _render(node, rng, 0.1)
                lines.append(_space(text, rng, rng.choice(("none", "single", "random"))))
    return lines[:n]


def cases(seed):
    """[(group name, [lines])] for one seed. Every line is checked to parse."""
    rng = random.Random(seed)
    out = []
    for name in GROUPS:
        lines = _group(name, rng)
        for line in lines:
            evaluate_line(line)  # raises if the generator made a bad line
        out.append((name, lines))
    return out


# ---------------------------------------------------------------- scoring

def run_cases(data, seed=PUBLIC_SEED, timeout=5.0, show=6, outdir=None, cases=None,
              answer=None):
    """Run the program once per group. Returns a report dict and the first bad run.

    With outdir, writes <group>.in, <group>.expected and <group>.got there.
    cases and answer default to this task's; other stdin tasks pass their own.
    """
    cases = cases or globals()["cases"]
    answer = answer or globals()["answer"]
    import os
    from . import runner
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    total = correct = 0
    groups, failures, bad_run, all_clean = [], [], None, True
    for name, lines in cases(seed):
        stdin = "".join(line + "\n" for line in lines).encode()
        result = runner.run(data, timeout=timeout, stdin=stdin, stdout_cap=1 << 20)
        clean = result["exit_code"] == 0 and not result["signal"] and not result["timed_out"]
        if not clean:
            all_clean = False
            bad_run = bad_run or (name, result)
        got = result["stdout"].decode("latin-1").split("\n")
        if outdir:
            base = os.path.join(outdir, name.replace(" ", "-"))
            for suffix, content in ((".in", stdin), (".got", result["stdout"]),
                                    (".expected", "".join(answer(x) + "\n" for x in lines).encode())):
                with open(base + suffix, "wb") as handle:
                    handle.write(content)
        ends_ok = result["stdout"].endswith(b"\n") and len(got) == len(lines) + 1
        good = 0
        for i, line in enumerate(lines):
            want = answer(line)
            have = got[i] if i < len(got) else None
            if have == want:
                good += 1
            elif len(failures) < show:
                failures.append((name, line, want, have))
        if not ends_ok and len(failures) < show:
            failures.append((name, "(whole output)",
                             f"{len(lines)} lines, each ending in a newline",
                             f"{len(got) - 1} newlines" + ("" if result["stdout"].endswith(b"\n")
                                                          else ", last line unterminated")))
        good = good if ends_ok else min(good, len(lines) - 1)
        status = ("ok" if clean else "TIMEOUT" if result["timed_out"] else
                  result["signal"] or f"exit {result['exit_code']}")
        groups.append({"group": name, "correct": good, "lines": len(lines), "status": status})
        total += len(lines)
        correct += good
    score = round(correct / total, 4) if total else 0.0
    return {"mean_score": score, "correct": correct, "lines": total, "clean_exit": all_clean,
            "groups": groups, "failures": failures}, bad_run
