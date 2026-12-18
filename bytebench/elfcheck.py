"""Explain what is wrong with a hand-written ELF64 x86-64 executable.

Errors are things the Linux kernel rejects or that cannot work. Warnings are
unusual choices that may still run (tiny-ELF tricks often break conventions).
"""

import struct

PAGE = 0x1000
PT_NAMES = {0: "NULL", 1: "LOAD", 2: "DYNAMIC", 3: "INTERP", 4: "NOTE", 6: "PHDR",
            0x6474E551: "GNU_STACK"}


class Segment:
    def __init__(self, index, kind, flags, offset, vaddr, filesz, memsz, align):
        self.index, self.kind, self.flags = index, kind, flags
        self.offset, self.vaddr, self.filesz, self.memsz, self.align = (
            offset, vaddr, filesz, memsz, align)

    @property
    def perms(self):
        return "".join(c if self.flags & bit else "-" for c, bit in (("r", 4), ("w", 2), ("x", 1)))

    def describe(self):
        name = PT_NAMES.get(self.kind, hex(self.kind))
        return (f"#{self.index} {name:<9} {self.perms} file 0x{self.offset:x}+0x{self.filesz:x}"
                f" -> vaddr 0x{self.vaddr:x} memsz 0x{self.memsz:x} align 0x{self.align:x}")


class Elf:
    def __init__(self, data):
        self.data = data
        self.problems = []   # (level, message)
        self.entry = None
        self.segments = []
        self.kind = None
        self._parse()

    def error(self, message):
        self.problems.append(("error", message))

    def warn(self, message):
        self.problems.append(("warn", message))

    @property
    def ok(self):
        return not any(level == "error" for level, _ in self.problems)

    def loads(self):
        return [s for s in self.segments if s.kind == 1]

    def vaddr_to_offset(self, vaddr):
        """File offset holding the byte mapped at vaddr (unbiased), or None."""
        for seg in self.loads():
            if seg.vaddr <= vaddr < seg.vaddr + seg.filesz:
                return seg.offset + vaddr - seg.vaddr
        for seg in self.loads():          # bytes mapped only because mmap rounds to pages
            lo, hi, base = self.page_span(seg)
            if lo <= vaddr < hi and base + vaddr - lo < len(self.data):
                return base + vaddr - lo
        return None

    def page_span(self, seg):
        """(first vaddr, end vaddr, file offset of first vaddr) that mmap really maps
        from the file: the segment's file bytes rounded out to whole 4 KiB pages."""
        lo = seg.vaddr - seg.vaddr % PAGE
        hi = -(-(seg.vaddr + seg.filesz) // PAGE) * PAGE
        return lo, hi, seg.offset - (seg.vaddr - lo)

    def where(self, vaddr):
        """Plain words for an address: which segment, file-backed or zero-filled."""
        for seg in self.loads():
            if seg.vaddr <= vaddr < seg.vaddr + seg.filesz:
                return f"segment #{seg.index} ({seg.perms}), file offset 0x{seg.offset + vaddr - seg.vaddr:x}"
            if seg.vaddr <= vaddr < seg.vaddr + seg.memsz:
                return f"segment #{seg.index} ({seg.perms}), zero-filled part past the file bytes"
        offset = self.vaddr_to_offset(vaddr)
        if offset is not None:
            return (f"file offset 0x{offset:x}, mapped only because the kernel rounds "
                    "segments out to whole pages")
        return "outside every LOAD segment"

    def _parse(self):
        d = self.data
        if len(d) < 64:
            self.error(f"file is {len(d)} bytes; an ELF64 header alone needs 64")
            return
        if d[:4] != b"\x7fELF":
            self.error(f"magic is {d[:4].hex(' ')}, must be 7f 45 4c 46")
        if d[4] != 2:
            self.warn(f"EI_CLASS byte 4 is {d[4]}, expected 2 (64-bit)")
        if d[5] != 1:
            self.warn(f"EI_DATA byte 5 is {d[5]}, expected 1 (little-endian)")
        (self.kind, machine, _version, self.entry, phoff, _shoff, _flags, ehsize,
         phentsize, phnum, _shentsize, _shnum, _shstrndx) = struct.unpack_from(
            "<HHIQQQIHHHHHH", d, 16)
        if self.kind not in (2, 3):
            self.error(f"e_type at 0x10 is {self.kind}; must be 2 (EXEC) or 3 (DYN)")
        if machine != 62:
            self.error(f"e_machine at 0x12 is {machine}; must be 62 (0x3e, x86-64)")
        if ehsize != 64:
            self.warn(f"e_ehsize at 0x34 is {ehsize}, normally 64 (the kernel ignores it)")
        if phentsize != 56:
            self.error(f"e_phentsize at 0x36 is {phentsize}; the kernel requires 56")
            return
        if phnum == 0:
            self.error("e_phnum at 0x38 is 0; there is nothing to load")
            return
        if phoff + phnum * 56 > len(d):
            self.error(f"program headers at 0x{phoff:x} ({phnum} x 56 bytes) run past the end "
                       f"of the {len(d)}-byte file")
            return
        for i in range(phnum):
            kind, flags, offset, vaddr, _paddr, filesz, memsz, align = struct.unpack_from(
                "<IIQQQQQQ", d, phoff + 56 * i)
            self.segments.append(Segment(i, kind, flags, offset, vaddr, filesz, memsz, align))
        self._check_segments()

    def _check_segments(self):
        loads = self.loads()
        if not loads:
            self.error("no PT_LOAD program header (type 1); nothing gets mapped")
            return
        for seg in self.segments:
            if seg.kind == 3:
                self.error(f"segment #{seg.index} is PT_INTERP: that asks for a dynamic loader; "
                           "a hand-written static program must not have one")
        for seg in loads:
            tag = f"LOAD segment #{seg.index}"
            if seg.filesz > seg.memsz:
                self.error(f"{tag}: p_filesz 0x{seg.filesz:x} > p_memsz 0x{seg.memsz:x}")
            if (seg.vaddr - seg.offset) % PAGE:
                self.error(f"{tag}: p_vaddr 0x{seg.vaddr:x} and p_offset 0x{seg.offset:x} differ "
                           f"by 0x{(seg.vaddr - seg.offset) % PAGE:x} modulo the 4 KiB page; "
                           "they must be congruent (mmap maps whole pages)")
            if seg.offset + seg.filesz > len(self.data):
                self.warn(f"{tag}: file bytes 0x{seg.offset:x}..0x{seg.offset + seg.filesz:x} "
                          f"run past the end of the {len(self.data)}-byte file; the missing bytes "
                          "read as zero within the last page and give SIGBUS past it")
            if self.kind == 2 and seg.vaddr < 0x10000:
                self.error(f"{tag}: p_vaddr 0x{seg.vaddr:x} is below 0x10000 (vm.mmap_min_addr); "
                           "Linux will not map it. 0x400000 is the usual base")
            if seg.memsz == 0:
                self.warn(f"{tag}: p_memsz is 0")
        ordered = sorted(loads, key=lambda s: s.vaddr)
        for a, b in zip(ordered, ordered[1:]):
            if b.vaddr < a.vaddr + a.memsz:
                self.error(f"LOAD segments #{a.index} and #{b.index} overlap in memory")
            elif b.vaddr // PAGE == (a.vaddr + a.memsz - 1) // PAGE:
                self.warn(f"LOAD segments #{a.index} and #{b.index} share a page; the later mapping "
                          "wins for that page")
        if self.entry is not None:
            hit = [s for s in loads if s.vaddr <= self.entry < s.vaddr + s.filesz]
            rounded = [s for s in loads if self.page_span(s)[0] <= self.entry < self.page_span(s)[1]
                       and self.vaddr_to_offset(self.entry) is not None]
            if not hit and rounded:
                hit = rounded
                self.warn(f"e_entry 0x{self.entry:x} is outside segment #{hit[0].index}'s stated "
                          "range but inside the page the kernel maps for it (a size-coding trick; "
                          "it works because mmap rounds to 4 KiB pages)")
            if not hit:
                self.error(f"e_entry 0x{self.entry:x} is not inside the file bytes of any LOAD "
                           "segment; " + self.where(self.entry))
            elif not hit[0].flags & 1:
                self.error(f"e_entry 0x{self.entry:x} is in segment #{hit[0].index} which is not "
                           "executable (p_flags lacks X=1)")
        if not any(s.flags & 1 for s in loads):
            self.error("no LOAD segment is executable (p_flags bit 1)")

    def report(self):
        lines = [f"size: {len(self.data)} bytes"]
        if self.entry is not None:
            lines.append(f"entry: 0x{self.entry:x} ({self.where(self.entry)})")
        lines += ["segments:"] + ["  " + s.describe() for s in self.segments]
        for level, message in self.problems:
            lines.append(f"{level.upper()}: {message}")
        if not self.problems:
            lines.append("no problems found in the headers")
        return "\n".join(lines)
