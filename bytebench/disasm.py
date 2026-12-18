"""Decode bytes back into instructions with objdump, for checking, not writing.

Each decoded instruction is shown next to the hex-file line it came from and
that line's comment, so a slip such as a wrong ModRM byte or a branch landing
mid-instruction is visible side by side with what the author meant.
"""

import os
import re
import shutil
import subprocess
import tempfile

_LINE = re.compile(r"^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )+)\s*(.*)$")


def available():
    return shutil.which("objdump") is not None


def decode(code, address):
    """Return [(address, bytes_hex, text)] for code placed at address."""
    if not code:
        return []
    with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as handle:
        handle.write(code)
        name = handle.name
    try:
        out = subprocess.run(
            ["objdump", "-D", "-z", "-b", "binary", "-m", "i386:x86-64", "-M", "intel",
             "--insn-width=15", f"--adjust-vma=0x{address:x}", name],
            capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(name)
    rows = []
    for line in out.splitlines():
        match = _LINE.match(line)
        if match:
            text = " ".join(match.group(3).split())
            rows.append((int(match.group(1), 16), match.group(2).strip(), text))
    return rows


def listing(elf, sources, start=None, end=None, bias=0, mark=None):
    """Decode the executable part of a program from the entry point onward.

    start/end are virtual addresses (unbiased). mark highlights one address.
    """
    lines = []
    for seg in elf.loads():
        if not seg.flags & 1:
            continue
        lo, hi = seg.vaddr, seg.vaddr + seg.filesz
        target = start if start is not None else elf.entry
        plo, phi, pbase = elf.page_span(seg)
        phi = min(phi, plo + len(elf.data) - pbase)
        if target is not None and not lo <= target < hi and plo <= target < phi:
            lo, hi = plo, phi          # code the kernel maps only through page rounding
        if start is None and elf.entry is not None and lo <= elf.entry < hi:
            lo = elf.entry
        elif start is not None:
            if not lo <= start < hi:
                continue
            lo = start
        if end is not None:
            hi = min(hi, end)
        offset = seg.offset + lo - seg.vaddr
        code = elf.data[offset:offset + hi - lo]
        for address, raw, text in decode(code, lo):
            file_offset = seg.offset + address - seg.vaddr
            note = ""
            if sources and file_offset < len(sources):
                number, comment = sources[file_offset]
                note = f"L{number}" + (f": {comment}" if comment else "")
            arrow = "=>" if mark is not None and address == mark else "  "
            lines.append(f"{arrow} 0x{address + bias:x} @0x{file_offset:04x}  {raw:<24} "
                         f"{text:<34} | {note}")
    return "\n".join(lines)
