"""The "json" task: validate and canonicalise one JSON document per input line.

A larger program than calc: a tokenizer, string escapes with \\u hex, the
number grammar, nesting, and exact error positions. Like calc, test lines come
from a seed: `score` uses the public seed and `rank` a hidden one.

For each line the program prints either the document in canonical form (no
whitespace, numbers and literals copied, strings re-escaped by fixed rules) or
`error N`. N is the 0-based offset of the first byte at which the line stops
being the beginning of some valid JSON document, or the line's length if the
whole line is such a beginning but the document is incomplete.
"""

import json
import random

PUBLIC_SEED = 1
HIDDEN_SEED = 2026_12_18
LINES_PER_GROUP = 25
MAX_LINE = 2000
MAX_DEPTH = 64

GROUPS = ["literals", "strings", "unicode", "nesting", "whitespace", "syntax errors",
          "token errors", "mixed"]

WS = " \t"
SHORT = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
HEX = "0123456789abcdefABCDEF"


# ---------------------------------------------------------------- reference

class Invalid(Exception):
    def __init__(self, offset):
        super().__init__(offset)
        self.offset = offset


def _escape(unit):
    """Canonical text for one UTF-16 code unit inside a string."""
    if unit == 0x22:
        return '\\"'
    if unit == 0x5C:
        return "\\\\"
    short = {0x08: "\\b", 0x0C: "\\f", 0x0A: "\\n", 0x0D: "\\r", 0x09: "\\t"}
    if unit in short:
        return short[unit]
    if 0x20 <= unit <= 0x7E:
        return chr(unit)
    return f"\\u{unit:04x}"


def canonical(line):
    """The expected output line for one input line."""
    out = []
    n = len(line)
    i = 0

    def peek():
        return line[i] if i < n else ""

    def fail(at):
        raise Invalid(at)

    def ws():
        nonlocal i
        while i < n and line[i] in WS:
            i += 1

    def expect(ch):
        nonlocal i
        if peek() != ch:
            fail(i)
        i += 1

    def string():
        nonlocal i
        expect('"')
        out.append('"')
        while True:
            c = peek()
            if c == "":
                fail(n)
            if c == '"':
                i += 1
                out.append('"')
                return
            if c == "\\":
                i += 1
                e = peek()
                if e == "":
                    fail(n)
                if e in SHORT:
                    out.append(_escape(ord(SHORT[e])))
                    i += 1
                elif e == "u":
                    i += 1
                    digits = ""
                    for _ in range(4):
                        d = peek()
                        if d == "":
                            fail(n)
                        if d not in HEX:
                            fail(i)
                        digits += d
                        i += 1
                    out.append(_escape(int(digits, 16)))
                else:
                    fail(i)
            elif ord(c) < 0x20:
                fail(i)
            else:
                out.append(_escape(ord(c)))
                i += 1

    def digits(required):
        nonlocal i
        if required and not peek().isdigit():
            fail(i if i < n else n)
        while peek().isdigit():
            i += 1

    def number():
        nonlocal i
        start = i
        if peek() == "-":
            i += 1
        if peek() == "0":
            i += 1
        elif peek() and peek() in "123456789":
            digits(False)
        else:
            fail(i)
        if peek() == ".":
            i += 1
            digits(True)
        if peek() and peek() in "eE":
            i += 1
            if peek() and peek() in "+-":
                i += 1
            digits(True)
        out.append(line[start:i])

    def literal(word):
        nonlocal i
        for ch in word:
            if i >= n:
                fail(n)
            if line[i] != ch:
                fail(i)
            i += 1
        out.append(word)

    def value(depth):
        nonlocal i
        ws()
        c = peek()
        if c == "":
            fail(n)
        if c == "{":
            if depth >= MAX_DEPTH:
                fail(i)
            i += 1
            out.append("{")
            ws()
            if peek() == "}":
                i += 1
                out.append("}")
                return
            while True:
                ws()
                string()
                ws()
                expect(":")
                out.append(":")
                value(depth + 1)
                ws()
                if peek() == ",":
                    i += 1
                    out.append(",")
                    continue
                expect("}")
                out.append("}")
                return
        if c == "[":
            if depth >= MAX_DEPTH:
                fail(i)
            i += 1
            out.append("[")
            ws()
            if peek() == "]":
                i += 1
                out.append("]")
                return
            while True:
                value(depth + 1)
                ws()
                if peek() == ",":
                    i += 1
                    out.append(",")
                    continue
                expect("]")
                out.append("]")
                return
        if c == '"':
            string()
        elif c == "-" or c.isdigit():
            number()
        elif c in "tfn":
            literal({"t": "true", "f": "false", "n": "null"}[c])
        else:
            fail(i)

    try:
        value(0)
        ws()
        if i != n:
            fail(i)
    except Invalid as exc:
        return f"error {exc.offset}"
    return "".join(out)


def answer(line):
    return canonical(line)


# ---------------------------------------------------------------- test lines

PRINTABLE = [chr(c) for c in range(0x20, 0x7F) if chr(c) not in '"\\']


def _string(rng, length, escapes=0.0, unicode=0.0):
    parts = []
    for _ in range(length):
        r = rng.random()
        if r < unicode:
            unit = rng.choice((rng.randint(0, 0x1F), rng.randint(0x20, 0x7E), 0x22, 0x5C, 0x7F,
                               rng.randint(0x80, 0xFFFF), rng.randint(0xD800, 0xDFFF)))
            text = f"{unit:04x}"
            text = "".join(ch.upper() if rng.random() < 0.4 else ch for ch in text)
            parts.append("\\u" + text)
        elif r < unicode + escapes:
            parts.append("\\" + rng.choice('"\\/bfnrt'))
        else:
            parts.append(rng.choice(PRINTABLE))
    return '"' + "".join(parts) + '"'


def _number(rng):
    text = rng.choice(("", "", "-")) + rng.choice((
        "0", str(rng.randint(1, 9)), str(rng.randint(10, 10 ** rng.randint(2, 25)))))
    if rng.random() < 0.35:
        text += "." + str(rng.randint(0, 10 ** rng.randint(1, 8))).zfill(rng.randint(1, 3))
    if rng.random() < 0.3:
        text += rng.choice("eE") + rng.choice(("", "+", "-")) + str(rng.randint(0, 400))
    return text


def _scalar(rng, strings=(0.15, 0.05)):
    kind = rng.random()
    if kind < 0.35:
        return _number(rng)
    if kind < 0.75:
        return _string(rng, rng.randint(0, 12), *strings)
    return rng.choice(("true", "false", "null"))


def _space(rng, amount):
    if rng.random() >= amount:
        return ""
    return "".join(rng.choice(" \t ") for _ in range(rng.randint(1, 3)))


def _doc(rng, size, depth=0, ws=0.0, strings=(0.15, 0.05)):
    """A random valid document with about `size` scalars."""
    if size <= 1 or depth >= 12 or rng.random() < 0.15:
        if size <= 1 and rng.random() < 0.08:
            return rng.choice(("[]", "{}"))
        return _scalar(rng, strings)
    parts, left = [], size
    count = rng.randint(1, min(6, size))
    obj = rng.random() < 0.5
    for k in range(count):
        share = left if k == count - 1 else rng.randint(1, max(1, left - (count - k - 1)))
        left -= share
        child = _doc(rng, share, depth + 1, ws, strings)
        if obj:
            key = _string(rng, rng.randint(0, 8), *strings)
            child = key + _space(rng, ws) + ":" + _space(rng, ws) + child
        parts.append(_space(rng, ws) + child + _space(rng, ws))
    body = ",".join(parts)
    return ("{" + body + "}") if obj else ("[" + body + "]")


def _nested(rng, depth):
    inner = _scalar(rng)
    for _ in range(depth):
        if rng.random() < 0.5:
            inner = "[" + inner + "]" if rng.random() < 0.7 else "[" + _scalar(rng) + "," + inner + "]"
        else:
            inner = "{" + _string(rng, rng.randint(0, 4)) + ":" + inner + "}"
    return inner


def _mutate(rng, text):
    """Corrupt a document: delete, insert or replace one byte (it may stay valid)."""
    i = rng.randrange(len(text) + 1)
    junk = rng.choice(list('{}[],:"\\ 0123456789.eE+-tfnulx') + ["\t"])
    kind = rng.choice(("delete", "insert", "replace"))
    if kind == "delete" and text:
        i = min(i, len(text) - 1)
        return text[:i] + text[i + 1:]
    if kind == "replace" and text:
        i = min(i, len(text) - 1)
        return text[:i] + junk + text[i + 1:]
    return text[:i] + junk + text[i:]


def _group(name, rng):
    n = LINES_PER_GROUP
    if name == "literals":
        lines = ["true", "false", "null", "0", "-0", "1", "-1", "123456789012345678901234567890",
                 "0.5", "-0.000", "1e5", "1E+5", "2.5e-10", "1.0E400", "[]", "{}"]
        while len(lines) < n:
            lines.append("[" + ",".join(rng.choice((_number(rng), "true", "false", "null"))
                                        for _ in range(rng.randint(1, 8))) + "]")
    elif name == "strings":
        lines = ['""', '"a"', '"hello world"', '"\\""', '"\\\\"', '"\\/"', '"\\b\\f\\n\\r\\t"',
                 '"a\\"b\\\\c"', '["\\n",""]', '{"":""}', '"~!@#$%^&*()_+-={}[]|:;<>?,./`\'"']
        while len(lines) < n:
            lines.append(_string(rng, rng.randint(1, 40), 0.3, 0))
    elif name == "unicode":
        lines = ['"\\u0041"', '"\\u0022"', '"\\u005c"', '"\\u005C"', '"\\u000a"', '"\\u001f"',
                 '"\\u0000"', '"\\u007f"', '"\\u00e9"', '"\\u00E9"', '"\\uD83D\\uDE00"',
                 '"\\uFFFF"', '"\\u002F"', '"\\u0020"', '["\\u0009","\\u0008"]']
        while len(lines) < n:
            lines.append(_string(rng, rng.randint(1, 20), 0.1, 0.5))
    elif name == "nesting":
        lines = ["[[]]", "{\"a\":{}}", "[[],[[]],{}]", "[" * 64 + "]" * 64,
                 "{\"a\":" * 30 + "1" + "}" * 30, "[{\"a\":[{\"b\":[{}]}]}]"]
        while len(lines) < n:
            lines.append(_nested(rng, rng.randint(3, 60)))
    elif name == "whitespace":
        lines = [" 1", "1 ", "\t1\t", "  [  ]  ", "{ }", "[ 1 , 2 ]", '{ "a" : 1 , "b" : [ ] }',
                 '\t"x"\t', "[\ttrue\t,\tnull\t]"]
        while len(lines) < n:
            lines.append(_space(rng, 1) + _doc(rng, rng.randint(2, 15), ws=0.6) + _space(rng, 0.7))
    elif name == "syntax errors":
        lines = ["", "   ", "[1,]", "[,1]", "[1 2]", "{\"a\" 1}", "{\"a\":}", "{a:1}", "{\"a\":1,}",
                 "[1]]", "[[1]", "{\"a\":1", "]", "}", "[1] x", "1 2", "tru", "trux", "nul",
                 "NaN", "[\"a\":1]", "{\"a\",1}", "{1:2}", "\"a\" \"b\"", "[" * 65 + "]" * 65]
    elif name == "token errors":
        lines = ["01", "-", "--1", "+1", ".5", "1.", "1.e5", "1e", "1e+", "-a", "0x10",
                 "\"abc", "\"\\x\"", "\"\\u12G4\"", "\"\\u12\"", "\"a\tb\"", "\"\\", "\"\\u",
                 "[\"a\",\"b]", "1.5.5", "1e5e5", "-01", "[01]", "\"\\U0041\"", "{\"a\\q\":1}"]
    elif name == "mixed":
        lines = []
        while len(lines) < n:
            doc = _doc(rng, rng.randint(5, 60), ws=0.2, strings=(0.1, 0.05))
            if len(doc) >= MAX_LINE:
                continue
            if rng.random() < 0.4:
                doc = _mutate(rng, doc)
            lines.append(doc)
    return lines[:n]


def cases(seed):
    rng = random.Random(seed)
    out = []
    for name in GROUPS:
        lines = _group(name, rng)
        for line in lines:
            assert "\n" not in line and len(line) <= MAX_LINE, line
            assert all(ch == "\t" or 0x20 <= ord(ch) < 0x7F for ch in line), line
        out.append((name, lines))
    return out


def python_agrees(line):
    """Cross-check with Python's json module where its rules match the task's.

    Returns None when the check does not apply (numbers Python rewrites, duplicate
    keys it merges, NaN it accepts), else True or False.
    """
    mine = canonical(line)
    try:
        hooks = {"parse_constant": lambda name: (_ for _ in ()).throw(ValueError(name))}
        pairs = []

        def keep(items):
            pairs.append(items)
            return dict(items)
        value = json.loads(line, object_pairs_hook=keep, **hooks)
    except (ValueError, RecursionError):
        return mine.startswith("error ")
    if mine.startswith("error "):
        # Python allows deeper nesting than MAX_DEPTH
        return line.count("[") + line.count("{") > MAX_DEPTH or None
    if any(len({k for k, _ in p}) != len(p) for p in pairs):
        return None
    try:
        again = json.dumps(value, separators=(",", ":"), ensure_ascii=True)
    except ValueError:
        return None
    if any(ch in line for ch in ".eE") or "-0" in line:
        return None
    return again == mine


# ---------------------------------------------------------------- scoring

def run_cases(data, seed=PUBLIC_SEED, timeout=5.0, show=6, outdir=None):
    from . import calc
    return calc.run_cases(data, seed, timeout, show, outdir, cases=cases, answer=answer)
