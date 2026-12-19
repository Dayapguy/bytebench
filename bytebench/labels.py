"""Check jump targets and addresses against labels written in comments.

The .hex format stays a list of bytes: labels live only in comments and never
produce or change a byte. They let a tool *check* the offsets the author typed.

    # @loop:                     defines label "loop" at the next byte
    48 ff c9        # dec rcx
    75 fb           # jnz @loop          says: this jump must land on @loop
    48 8d 35 10 00 00 00   # lea rsi,[rip+0x10]  @table+4   (an offset is allowed)

A definition `@name:` marks the address of the first byte of its line, or of
the next byte if its line has none. A reference `@name` (or `@name+N`,
`@name-N`, N decimal or 0x hex) on a line with bytes says that an instruction
starting on that line jumps or calls there, or addresses it (RIP-relative or
as an absolute number). `labels` decodes each such line and reports every
reference the bytes do not meet, with where the bytes really go. It never
says which bytes to type.
"""

import re

from . import disasm, hexfile

DEFINE = re.compile(r"@([A-Za-z_]\w*):")
REFER = re.compile(r"@([A-Za-z_]\w*)(?![\w:])(?:\s*([+-])\s*(0x[0-9a-fA-F]+|\d+))?")
BRANCH = re.compile(r"^(?:bnd\s+|notrack\s+)?(j[a-z]+|call|loop[a-z]*|xbegin)\s+(?:0x)?([0-9a-f]+)\b")
RIP = re.compile(r"#\s*0x([0-9a-f]+)")
NUMBER = re.compile(r"0x([0-9a-f]+)")
# --infer: the plain style many authors write anyway ("# loop: dec ecx", "# jnz loop")
PLAIN_DEFINE = re.compile(r"^\s*(?:-+\s*)?([A-Za-z_]\w*):(?!\S)")
PLAIN_REFER = re.compile(r"^\s*(j[a-z]{1,4}|call|loop[a-z]*)\s+([A-Za-z_]\w*)\b(?!\s*[\[(+*])")
NOT_LABELS = {"short", "near", "far", "qword", "dword", "word", "byte", "ptr", "rel"}


def scan(text):
    """[(line number, offset of the line's first byte, byte count, comment)] for every line."""
    rows, offset = [], 0
    for number, line in enumerate(text.splitlines(), 1):
        cut = len(line)
        for mark in ("#", ";"):
            position = line.find(mark)
            if position != -1:
                cut = min(cut, position)
        count = 0
        for token in line[:cut].split():
            if not hexfile._TOKEN.fullmatch(token):
                raise hexfile.HexError(f"line {number}: {token!r} is not hex bytes")
            count += len(token) // 2
        rows.append((number, offset, count, line[cut + 1:]))
        offset += count
    return rows


def file_to_vaddr(elf, offset):
    """The address a file offset is loaded at, or None if no segment maps it."""
    for seg in elf.loads():
        if seg.offset <= offset < seg.offset + seg.filesz:
            return seg.vaddr + offset - seg.offset
    for seg in elf.loads():
        lo, hi, base = elf.page_span(seg)
        if base <= offset < base + (hi - lo):
            return lo + offset - base
    return None


def _targets(text):
    """(kind, address) pairs an instruction's text points at, most specific first."""
    out = []
    match = BRANCH.match(text)
    if match:
        out.append((match.group(1), int(match.group(2), 16)))
    rip = RIP.search(text)
    if rip and "rip" in text:
        out.append(("rip", int(rip.group(1), 16)))
    if not out:
        # absolute addresses only: small numbers (sizes, syscall numbers) are not
        out += [("number", int(n, 16)) for n in NUMBER.findall(text) if int(n, 16) >= 0x10000]
    return out


class Report:
    def __init__(self):
        self.labels = {}        # name -> (address or None, line) (first definition)
        self.problems = []      # (line, message)
        self.checked = 0
        self.unresolved = {}    # --infer: names used but never defined -> count

    def text(self, table=False):
        lines = []
        if table:
            lines.append("labels (address  line  name):")
            for name, (address, line) in sorted(self.labels.items(),
                                                key=lambda kv: (kv[1][0] or 0, kv[0])):
                where = f"0x{address:x}" if address is not None else "(not loaded)"
                lines.append(f"  {where:>10}  L{line:<5} @{name}")
            lines.append("")
        lines += [f"line {line}: {message}" for line, message in sorted(self.problems)]
        if self.unresolved:
            names = ", ".join(f"{n}" + (f" x{c}" if c > 1 else "")
                              for n, c in sorted(self.unresolved.items()))
            lines.append(f"not checked, no definition found: {names}")
        lines.append(f"{len(self.labels)} labels, {self.checked} references checked, "
                     f"{len(self.problems)} problems")
        return "\n".join(lines)


def _is_register(name):
    return bool(re.fullmatch(r"[re]?[abcd]x|[re]?(?:si|di|sp|bp)|r\d+[dwb]?|[abcd][lh]|"
                             r"[sd]il|[sb]pl|[re]ip|xmm\d+", name.lower()))


def check(elf, text, infer=False):
    """Report on every label definition and reference in a .hex file's text.

    infer=True also reads plain comments: "name:" at the start of a comment
    defines a label (names may repeat; a reference uses the nearest one) and
    "jcc name" / "call name" at the start of a comment refers to one. Names
    that are never defined are listed, not reported as problems.
    """
    report = Report()
    rows = scan(text)
    defs = {}                   # name -> [(line, address)]
    for number, offset, count, comment in rows:
        found = [(n, True) for n in DEFINE.findall(comment)]
        if infer:
            match = PLAIN_DEFINE.match(comment)
            if match and not any(n == match.group(1) for n, _ in found):
                found.append((match.group(1), False))
        for name, strict in found:
            address = file_to_vaddr(elf, offset)
            if name in defs and strict and not infer:
                report.problems.append(
                    (number, f"@{name}: defined twice (first on line {defs[name][0][0]})"))
                continue
            defs.setdefault(name, []).append((number, address))
            report.labels.setdefault(name, (address, number))
            if address is None:
                report.problems.append((number, f"@{name}: no loaded segment covers file "
                                                f"offset 0x{offset:x}"))
    data = elf.data
    for number, offset, count, comment in rows:
        refs = [(n, sign, amount, True) for n, sign, amount in REFER.findall(comment)]
        if infer:
            match = PLAIN_REFER.match(comment)
            name = match.group(2) if match else None
            if name and name.lower() not in NOT_LABELS and not _is_register(name) and \
                    not any(r[0] == name for r in refs):
                refs.append((name, "", "", False))
        if not refs:
            continue
        if count == 0:
            if any(strict for *_, strict in refs):
                report.problems.append((number, "a label reference on a line with no bytes "
                                                "(put it on the instruction's line)"))
            continue
        start = file_to_vaddr(elf, offset)
        if start is None:
            report.problems.append((number, f"no loaded segment covers file offset 0x{offset:x}"))
            continue
        decoded = [row for row in disasm.decode(data[offset:offset + count + 15], start)
                   if row[0] < start + count]
        for name, sign, amount, strict in refs:
            ref = ("@" if strict else "") + name + (f"{sign}{amount}" if sign else "")
            if name not in defs:
                if strict:
                    report.checked += 1
                    report.problems.append((number, f"{ref}: no such label (define it with "
                                                    f"@{name}:)"))
                else:
                    report.unresolved[name] = report.unresolved.get(name, 0) + 1
                continue
            report.checked += 1
            # the nearest definition (names may repeat in --infer mode)
            _, address = min(defs[name], key=lambda d: abs(d[0] - number))
            if address is None:
                continue
            want = address + (int(amount, 0) * (1 if sign == "+" else -1) if sign else 0)
            found = [(text, kind, target) for _, _, text in decoded
                     for kind, target in _targets(text)]
            if any(target == want for _, _, target in found):
                continue
            if not found:
                shown = "; ".join(text for _, _, text in decoded) or "nothing"
                report.problems.append((number, f"{ref}: the bytes here decode to `{shown}`, "
                                                "which has no jump, call or address"))
                continue
            text, kind, target = found[0]
            gap = target - want
            address_like = kind in ("rip", "number")
            how = "points" if address_like else "lands"
            side = (("too high" if address_like else "too late") if gap > 0 else
                    ("too low" if address_like else "too early"))
            report.problems.append(
                (number, f"`{text}` {how} at 0x{target:x}, but {ref} is 0x{want:x}: "
                         f"{abs(gap)} bytes {side}"))
    return report
