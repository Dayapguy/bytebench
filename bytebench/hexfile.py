"""Read a program written as hex bytes.

The format is deliberately not an assembler: it accepts hex digits, whitespace
and comments, nothing else. No labels, no mnemonics, no expressions.

    7f 45 4c 46        # comment
    31ff               ; tokens may hold several bytes, e.g. 31ff = 31 ff

Every byte remembers the line it came from and that line's comment, so tools
can show the author's intent next to what the CPU will actually decode.
"""

import re

_TOKEN = re.compile(r"(?:[0-9a-fA-F]{2})+")


class HexError(ValueError):
    pass


def parse(text):
    """Return (bytes, sources) where sources[i] = (line_number, comment)."""
    data = bytearray()
    sources = []
    for number, line in enumerate(text.splitlines(), 1):
        cut = len(line)
        for mark in ("#", ";"):
            position = line.find(mark)
            if position != -1:
                cut = min(cut, position)
        code, comment = line[:cut], line[cut + 1:].strip()
        for token in code.split():
            if not _TOKEN.fullmatch(token):
                raise HexError(
                    f"line {number}: {token!r} is not hex bytes "
                    "(only pairs of hex digits, whitespace and #/; comments are allowed)")
            for i in range(0, len(token), 2):
                data.append(int(token[i:i + 2], 16))
                sources.append((number, comment))
    return bytes(data), sources


def load(path):
    """Load a .hex file, or any other file as raw bytes (then without sources)."""
    if str(path).endswith(".hex"):
        with open(path, encoding="utf-8") as handle:
            return parse(handle.read())
    with open(path, "rb") as handle:
        data = handle.read()
    return data, None
