"""Static checks for hand-written x86-64 code: find bugs before the program runs.

This is a small abstract interpreter, the same idea as a type checker. It
starts at the entry point, follows every branch and call, and tracks what it
can prove about each register and stack slot:

    a constant        (mov eax, 60)
    a stack address   (rsp at entry minus 24, so its alignment is known)
    a return address  (pushed by a call)
    clobbered         (rcx and r11 after a syscall)
    a syscall result  (rax after a syscall)
    unknown

Nothing is run. Each finding names the instruction, the hex line and its comment.
Errors are things that will crash or misbehave on every path that reaches them;
warnings are likely mistakes the checker cannot prove.
"""

import re

from . import disasm

TOP = None                       # unknown value
MASK = (1 << 64) - 1
MAX_VISITS = 200_000             # safety net against a runaway analysis

GPR = ["rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi",
       "r8", "r9", "r10", "r11", "r12", "r13", "r14", "r15"]
_SUB = {}
for _r, _names in zip(GPR, [("eax", "ax", "al", "ah"), ("ecx", "cx", "cl", "ch"),
                            ("edx", "dx", "dl", "dh"), ("ebx", "bx", "bl", "bh"),
                            ("esp", "sp", "spl"), ("ebp", "bp", "bpl"),
                            ("esi", "si", "sil"), ("edi", "di", "dil")]):
    _SUB[_r] = (_r, 64)
    _SUB[_names[0]] = (_r, 32)
    _SUB[_names[1]] = (_r, 16)
    for _n in _names[2:]:
        _SUB[_n] = (_r, 8)
for _i in range(8, 16):
    _SUB[f"r{_i}"] = (f"r{_i}", 64)
    _SUB[f"r{_i}d"] = (f"r{_i}", 32)
    _SUB[f"r{_i}w"] = (f"r{_i}", 16)
    _SUB[f"r{_i}b"] = (f"r{_i}", 8)

_WORD = re.compile(r"\b[a-z][a-z0-9]*\b")
_SIZES = {"BYTE": 1, "WORD": 2, "DWORD": 4, "QWORD": 8, "TBYTE": 10, "XMMWORD": 16,
          "YMMWORD": 32, "ZMMWORD": 64}
_PREFIXES = {"rep", "repz", "repe", "repnz", "repne", "lock", "bnd", "notrack", "data16",
             "addr32", "cs", "ds", "es", "ss", "fs", "gs"}

SYSCALLS = {0: "read", 1: "write", 2: "open", 3: "close", 5: "fstat", 9: "mmap", 10: "mprotect",
            11: "munmap", 12: "brk", 13: "rt_sigaction", 16: "ioctl", 20: "writev", 35: "nanosleep",
            39: "getpid", 60: "exit", 62: "kill", 96: "gettimeofday", 201: "time",
            228: "clock_gettime", 231: "exit_group", 257: "openat", 318: "getrandom"}
EXITS = {60, 231}
# SSE instructions whose 16-byte memory operand may be unaligned (all others fault)
UNALIGNED_OK = {"movups", "movupd", "movdqu", "lddqu", "movq", "movd", "movss", "movsd",
                "movlps", "movhps", "movlpd", "movhpd", "pinsrd", "pextrd"}
ALIGNED_VEX = {"vmovaps", "vmovapd", "vmovdqa", "vmovntps", "vmovntpd", "vmovntdq",
               "vmovntdqa"}
PRIVILEGED = {"hlt", "cli", "sti", "in", "out", "ins", "outs", "lgdt", "lidt", "wrmsr",
              "rdmsr", "invd", "wbinvd", "invlpg"}
# instructions whose first operand is only written, not read
PURE_WRITE = {"mov", "movabs", "lea", "movzx", "movsx", "movsxd", "pop", "movd", "movq",
              "cvttsd2si", "cvtsd2si", "cvttss2si", "cvtss2si", "bsf", "bsr", "popcnt",
              "lzcnt", "tzcnt", "rdrand", "pmovmskb", "movmskps", "movmskpd"}
NO_WRITE = {"cmp", "test", "bt", "push", "ucomiss", "ucomisd", "comiss", "comisd", "ptest",
            "nop", "endbr64", "prefetcht0", "prefetchnta", "fild", "fld", "fcom", "fcomp",
            "fcomi", "fcomip", "fucomi", "fucomip", "jmp", "call"}
# (reads, writes) of instructions with implicit register operands
IMPLICIT = {
    "syscall": ({"rax", "rdi", "rsi", "rdx", "r10", "r8", "r9"}, {"rax", "rcx", "r11"}),
    "cpuid": ({"rax", "rcx"}, {"rax", "rbx", "rcx", "rdx"}),
    "rdtsc": (set(), {"rax", "rdx"}),
    "rdtscp": (set(), {"rax", "rdx", "rcx"}),
    "cdq": ({"rax"}, {"rdx"}), "cqo": ({"rax"}, {"rdx"}), "cwd": ({"rax"}, {"rdx"}),
    "cdqe": ({"rax"}, {"rax"}), "cwde": ({"rax"}, {"rax"}), "cbw": ({"rax"}, {"rax"}),
    "loop": ({"rcx"}, {"rcx"}), "loope": ({"rcx"}, {"rcx"}), "loopne": ({"rcx"}, {"rcx"}),
    "jrcxz": ({"rcx"}, set()), "jecxz": ({"rcx"}, set()),
    "stos": ({"rax", "rdi"}, {"rdi"}), "lods": ({"rsi"}, {"rax", "rsi"}),
    "movs": ({"rsi", "rdi"}, {"rsi", "rdi"}), "scas": ({"rax", "rdi"}, {"rdi"}),
    "cmps": ({"rsi", "rdi"}, {"rsi", "rdi"}),
    "xlat": ({"rax", "rbx"}, {"rax"}),
    "fnstsw": (set(), {"rax"}), "fstsw": (set(), {"rax"}),
    "lahf": (set(), {"rax"}), "sahf": ({"rax"}, set()),
}
MULDIV = {"mul", "div", "idiv"}


def _string_op(mnemonic):
    """objdump writes string instructions by their base name: 'rep stos BYTE PTR [rdi],al'."""
    return mnemonic if mnemonic in ("stos", "lods", "movs", "scas", "cmps") else None


# instructions that leave the flags alone (a cmp/test result survives them)
KEEPS_FLAGS = {"mov", "movabs", "movzx", "movsx", "movsxd", "lea", "push", "pop", "xchg", "nop",
               "bswap", "not", "movd", "movq", "endbr64"}


def _condition(cc, flags):
    """Whether jcc with condition code cc jumps, given a cmp/test of known values;
    None when it cannot be told (parity) or flags are unknown."""
    kind, a, b, width = flags
    sign = 1 << (width - 1)
    mask = (1 << width) - 1
    if kind == "cmp":
        r = (a - b) & mask
        sa, sb = (a - (1 << width) if a & sign else a), (b - (1 << width) if b & sign else b)
        cf, of = a < b, not -sign <= sa - sb < sign
    else:
        r, cf, of = a & b, False, False
    zf, sf = r == 0, bool(r & sign)
    table = {"e": zf, "z": zf, "ne": not zf, "nz": not zf, "a": not cf and not zf,
             "nbe": not cf and not zf, "ae": not cf, "nb": not cf, "nc": not cf, "b": cf,
             "c": cf, "nae": cf, "be": cf or zf, "na": cf or zf, "g": not zf and sf == of,
             "nle": not zf and sf == of, "ge": sf == of, "nl": sf == of, "l": sf != of,
             "nge": sf != of, "le": zf or sf != of, "ng": zf or sf != of, "s": sf, "ns": not sf,
             "o": of, "no": not of}
    return table.get(cc)


class Insn:
    def __init__(self, address, raw, text):
        self.address = address
        self.length = len(raw.split())
        self.text = text
        self.comment_target = None
        if "#" in text:
            text, _, note = text.partition("#")
            found = re.search(r"0x[0-9a-f]+", note)
            self.comment_target = int(found.group(0), 16) if found else None
        text = re.sub(r"<[^>]*>", "", text).strip()
        words = text.split(" ", 1)
        self.prefixes = set()
        while words and (words[0] in _PREFIXES or words[0].startswith("rex")) and len(words) > 1:
            self.prefixes.add(words[0])
            words = words[1].split(" ", 1)
        self.mnemonic = words[0] if words else ""
        self.operands = _split_operands(words[1]) if len(words) > 1 else []

    @property
    def next(self):
        return self.address + self.length

    def target(self):
        """Direct branch target, or None."""
        if len(self.operands) == 1 and re.fullmatch(r"0x[0-9a-f]+", self.operands[0]):
            return int(self.operands[0], 16)
        return None


X87_STORES = {"fst", "fstp", "fist", "fistp", "fisttp", "fnstcw", "fstcw", "fnstsw", "fstsw",
              "fnsave", "fsave", "fxsave", "fbstp", "fnstenv", "fstenv"}


def _writes_memory(insn):
    """Whether the instruction's first operand, when it is memory, is written."""
    m = insn.mnemonic
    if m in NO_WRITE or m in MULDIV or m.startswith("j") or m.startswith("cmp"):
        return False
    if m == "imul" and len(insn.operands) == 1:
        return False
    if m.startswith("f"):
        return m in X87_STORES
    if _string_op(m) in ("lods", "scas", "cmps"):
        return False
    return True


def _split_operands(text):
    parts, depth, current = [], 0, ""
    for ch in text:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += ch
    if current.strip():
        parts.append(current.strip())
    return parts


def _reg(operand):
    """(full register, width) if the operand is a general register, else None."""
    return _SUB.get(operand.strip())


def _mem(operand):
    """(size or None, base, index, scale, disp) for a memory operand, else None."""
    if "[" not in operand:
        absolute = re.search(r"\b[cdefgs]s:(0x[0-9a-f]+)$", operand.strip())
        if absolute and "PTR" in operand:
            size = next((v for w, v in _SIZES.items() if re.search(rf"\b{w}\b", operand)), None)
            return size, None, None, 1, int(absolute.group(1), 16)
        return None
    size = None
    head = operand.split("[")[0]
    for word, value in _SIZES.items():
        if re.search(rf"\b{word}\b", head):
            size = value
    inner = operand[operand.index("[") + 1:operand.rindex("]")]
    base = index = None
    scale, disp = 1, 0
    for sign, term in re.findall(r"([+-]?)([^+-]+)", inner):
        term = term.strip()
        if "*" in term:
            name, factor = term.split("*")
            index, scale = _SUB.get(name, (name, 0))[0], int(factor)
        elif term.startswith("0x") or term.isdigit():
            value = int(term, 0)
            disp += -value if sign == "-" else value
        elif term == "rip":
            base = "rip"
        elif term in _SUB:
            base = _SUB[term][0]
    return size, base, index, scale, disp


def _regs_in(operand):
    found = set()
    for word in _WORD.findall(operand):
        if word in _SUB:
            found.add(_SUB[word][0])
    return found


class State:
    """What is known at one program point: registers and 8-byte stack slots."""

    def __init__(self, regs, slots):
        self.regs = regs      # register -> value
        self.slots = slots    # stack offset -> value

    def copy(self):
        return State(dict(self.regs), dict(self.slots))

    def key(self):
        return (tuple(sorted(self.regs.items(), key=lambda kv: kv[0])),
                tuple(sorted(self.slots.items())))


def _join_value(a, b):
    if a == b:
        return a
    # a "maybe clobbered" or "maybe still the syscall result" survives a merge
    for value in (a, b):
        if isinstance(value, tuple) and value[0] in ("clob", "sysret"):
            return value[:2] + ("maybe",)
    return TOP


def _join(old, new):
    regs = {r: _join_value(old.regs.get(r), new.regs.get(r)) for r in GPR}
    for pseudo in ("_dead", "_flags"):   # kept when every path agrees
        if old.regs.get(pseudo) is not None and old.regs.get(pseudo) == new.regs.get(pseudo):
            regs[pseudo] = old.regs[pseudo]
    slots = {}
    for off in old.slots.keys() & new.slots.keys():
        value = _join_value(old.slots[off], new.slots[off])
        if value is not TOP:
            slots[off] = value
    return State(regs, slots)


class Linter:
    def __init__(self, elf, sources=None):
        self.elf = elf
        self.sources = sources
        self.insns = {}
        self.findings = {}            # (address, kind) -> (level, address, message)
        self.memory = []              # (address, size, write, insn address, what)
        self.mapped = []              # (lo, hi, writable) from mmap with a fixed address
        self.reached = set()
        self.functions = set()
        self.aligned = []             # (insn, alignment needed, address, function, dead)
        self.func = None
        self.dead = None              # set on paths that exist only if an unknown syscall returns

    # ---- decoding -------------------------------------------------------
    def _segment(self, address):
        for seg in self.elf.loads():
            lo, hi, _ = self.elf.page_span(seg)
            if lo <= address < max(hi, seg.vaddr + seg.memsz):
                return seg
        return None

    def insn(self, address):
        if address in self.insns:
            return self.insns[address]
        seg = self._segment(address)
        if seg is None or not seg.flags & 1:
            return None
        lo, hi, base = self.elf.page_span(seg)
        if address >= hi:       # zero-filled memory past the file's pages: not real code
            return None
        offset = base + address - lo
        code = self.elf.data[offset:base + hi - lo]       # the file bytes on the mapped pages
        code += bytes(min(hi - address - len(code), 64))   # zero bytes past the file data
        for addr, raw, text in disasm.decode(code, address):
            if addr in self.insns:
                break
            self.insns[addr] = Insn(addr, raw, text)
        return self.insns.get(address)

    # ---- reporting ------------------------------------------------------
    def report(self, level, address, kind, message):
        if level == "error" and self.dead is not None:
            level = "warn"
            message += (f" (only if the syscall at 0x{self.dead:x} returns: rax is not known "
                        "there, so it may be exit)")
        old = self.findings.get((address, kind))
        if old is None or (old[0] == "warn" and level == "error"):
            self.findings[(address, kind)] = (level, address, message)

    def where(self, address):
        offset = self.elf.vaddr_to_offset(address)
        if offset is None or not self.sources or offset >= len(self.sources):
            return ""
        number, comment = self.sources[offset]
        return f"hex line {number}" + (f" ({comment})" if comment else "")

    # ---- values ---------------------------------------------------------
    @staticmethod
    def _const(value):
        return value[1] if isinstance(value, tuple) and value[0] == "c" else None

    def _read(self, state, register, insn):
        value = state.regs.get(register)
        if isinstance(value, tuple) and value[0] == "clob":
            maybe = "may have been" if len(value) > 2 else "was"
            self.report("error", insn.address, f"clob-{register}",
                        f"reads {register}, which {maybe} destroyed by the syscall at "
                        f"0x{value[1]:x} (the kernel overwrites rcx and r11 on every syscall)")
        return value

    def _address(self, state, mem, insn):
        """Abstract address of a memory operand: ("c", n), ("s", off) or TOP."""
        _size, base, index, scale, disp = mem
        if base == "rip":
            return ("c", (insn.next + disp) & MASK)
        total = ("c", disp & MASK) if base is None else state.regs.get(base)
        if index is not None:
            iv = self._const(state.regs.get(index))
            if iv is None:
                return TOP
            disp += iv * scale
            if base is None:
                total = ("c", disp & MASK)
        if total is TOP or not isinstance(total, tuple):
            return TOP
        if total[0] == "c":
            extra = disp if base is not None else 0
            return ("c", (total[1] + extra) & MASK)
        if total[0] == "s" and base is not None:
            return ("s", total[1] + disp)
        return TOP

    # ---- the analysis ---------------------------------------------------
    # Each function is analysed once (not once per chain of calls), so recursive
    # code such as a recursive-descent parser stays cheap. Inside a function,
    # stack addresses count from the rsp it was entered with, and registers
    # start as ("in", reg): "whatever the caller had in reg". When a function
    # returns, its registers become a summary that each call site applies.
    def run(self):
        if self.elf.entry is None or not self.elf.ok:
            return self
        top = self.elf.entry
        regs = {r: ("c", 0) for r in GPR}    # Linux zeroes the registers at entry
        regs["rsp"] = ("s", 0)
        # Two passes. A call resumes as soon as its callee has one return, so the
        # first pass can follow paths built on half a summary (one that says
        # rcx = 3, say, when another return leaves rcx unknown) and report things
        # that are not true. It is only used to complete the summaries; the second
        # pass starts from them, and its findings are the ones kept.
        self.summary = {}                    # function -> registers at its returns
        self._explore(top, regs)
        self.findings, self.memory, self.aligned, self.mapped = {}, [], [], []
        self.reached, self.functions = set(), set()
        self._explore(top, regs)
        self._check_memory()
        self._check_alignment()
        self._check_overlap()
        return self

    def _explore(self, top, regs):
        self.align = {top: 0}                # entry rsp mod 16, per function (None: varies)
        self.waiting = {}                    # function -> call points to resume
        self.states = {(top, top): State(dict(regs), {})}
        self.work = [(top, top)]
        visits = 0
        while self.work:
            visits += 1
            if visits > MAX_VISITS:
                self.report("warn", top, "budget", "analysis stopped early (too many paths)")
                break
            point = self.work.pop()
            for nxt, new in self.step(point[0], point[1], self.states[point].copy()):
                self._arrive(nxt, new)

    def _arrive(self, point, new):
        old = self.states.get(point)
        if old is None:
            self.states[point] = new
            self.work.append(point)
            return
        if old.regs.get("rsp") != new.regs.get("rsp"):
            self._depth_mismatch(point[0], old, new)
            return
        merged = _join(old, new)
        if merged.key() != old.key():
            self.states[point] = merged
            self.work.append(point)

    def _depth_mismatch(self, address, old, new):
        a, b = old.regs.get("rsp"), new.regs.get("rsp")
        if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == "s":
            self.report("warn", address, "depth",
                        f"paths arrive here with different stack depths (rsp = entry{a[1]:+d} "
                        f"and entry{b[1]:+d}): {abs(a[1] - b[1])} bytes pushed on one path are "
                        "not popped (a push or call inside a loop without its pop?)")
        else:
            self.report("warn", address, "depth",
                        "rsp is not known on every path into this instruction")

    def step(self, address, func, state):
        insn = self.insn(address)
        if insn is None:
            seg = self._segment(address)
            what = "outside the code" if seg is None else f"in non-executable segment #{seg.index}"
            self.report("error", address, "fall",
                        f"execution reaches 0x{address:x}, {what}: that will crash (SIGSEGV)")
            return []
        self.reached.add(address)
        self.func = func
        self.dead = state.regs.get("_dead")
        m = insn.mnemonic
        if m == "(bad)" or m.startswith("(bad"):
            self.report("error", address, "bad", "these bytes do not decode to a valid instruction "
                        "(SIGILL)")
            return []
        if m in PRIVILEGED:
            self.report("error", address, "priv",
                        f"{m} is a privileged instruction; in a user program it raises SIGSEGV")
            return []
        if m in ("ud2", "int3"):
            self.report("warn", address, "trap", f"{m} stops the program with a signal")
            return []
        self._reads(state, insn)
        self._memory_ops(state, insn)
        flags = state.regs.pop("_flags", None)
        if m in ("cmp", "test"):
            self._set_flags(state, insn)

        if m == "syscall":
            return self._syscall(state, insn, func)
        if m == "call":
            return self._call(state, insn, func)
        if m == "ret":
            return self._ret(state, insn, func)
        if m == "jmp":
            target = insn.target()
            targets = [target] if target is not None else self._indirect(state, insn)
            return [((t, func), state.copy()) for t in targets]
        if m.startswith("j") or m.startswith("loop"):
            self._writes(state, insn)
            target = insn.target()
            taken = _condition(m[1:], flags) if m.startswith("j") and flags else None
            out = []
            if taken is not True:
                out.append(((insn.next, func), state))
            if target is not None and taken is not False:
                out.append(((target, func), state.copy()))
            return out
        self._writes(state, insn)
        if flags and m in KEEPS_FLAGS:
            state.regs["_flags"] = flags
        return [((insn.next, func), state)]

    def _set_flags(self, state, insn):
        ops = insn.operands
        if len(ops) != 2:
            return
        width = None
        for op in ops:
            reg = _reg(op)
            mem = _mem(op)
            width = width or (reg[1] if reg else mem[0] if mem else None)
        a, b = (self._const(self._value(state, op, insn)) for op in ops)
        if width and a is not None and b is not None:
            mask = (1 << width) - 1
            state.regs["_flags"] = (insn.mnemonic, a & mask, b & mask, width)

    def _indirect(self, state, insn):
        """Possible targets of an indirect jump or call: a known value, or every
        entry of a jump table (read until an entry no longer points into code)."""
        operand = insn.operands[0] if insn.operands else ""
        reg = _reg(operand)
        value = state.regs.get(reg[0]) if reg else self._table_load(state, operand, insn)
        if self._const(value) is not None:
            return [self._const(value)]
        if isinstance(value, tuple) and value[0] == "tbl":
            targets = self._table_targets(value)
            if targets:
                return targets
        self.report("warn", insn.address, "indirect",
                    f"cannot follow '{insn.text}' (target not known here); "
                    "that path is not checked further")
        return []

    def _table_load(self, state, operand, insn, signed=False):
        """("tbl", base, stride, size, signed, ops) for a load from base + index*stride
        whose base is known and index is not: an entry of a table."""
        mem = _mem(operand)
        if not mem or mem[2] is None or mem[0] not in (1, 2, 4, 8):
            return TOP
        size, base, index, scale, disp = mem
        known_index = self._const(state.regs.get(index))
        if base == "rip":
            start = insn.next + disp
        elif base is None:
            start = disp
        else:
            known = self._const(state.regs.get(base))
            if known is None:
                return TOP
            start = known + disp
        if known_index is not None:   # one entry, read from the file (tables are not written)
            return ("tbl", (start + known_index * scale) & MASK, scale, size, signed, (), 1)
        return ("tbl", start & MASK, scale, size, signed, (), 256)

    def _table_targets(self, value):
        _, start, stride, size, signed, ops, limit = value
        targets = []
        for i in range(limit):
            offset = self.elf.vaddr_to_offset(start + i * stride)
            if offset is None or offset + size > len(self.elf.data):
                break
            entry = int.from_bytes(self.elf.data[offset:offset + size], "little", signed=signed)
            for op, k in ops:
                entry = {"add": entry + k, "or": entry | k, "xor": entry ^ k,
                         "and": entry & k}[op] & MASK
            seg = self._segment(entry)
            if seg is None or not seg.flags & 1 or entry >= self.elf.page_span(seg)[1]:
                break
            if entry not in targets:
                targets.append(entry)
        return targets

    def _call(self, state, insn, func):
        target = insn.target()
        if target is None:
            found = self._indirect(state, insn)
            target = found[0] if len(found) == 1 else None
            if target is None:
                for r in GPR:
                    if r != "rsp":
                        state.regs[r] = TOP
                return [((insn.next, func), state)]
        self.functions.add(target)
        rsp = state.regs.get("rsp")
        known = isinstance(rsp, tuple) and rsp[0] == "s"
        # the callee is entered with rsp = caller's rsp - 8
        align = self.align.get(func)
        entry_align = (align + rsp[1] - 8) % 16 if known and align is not None else None
        if target not in self.align:
            self.align[target] = entry_align
            regs = {r: ("in", r) for r in GPR}
            regs["rsp"] = ("s", 0)
            self._arrive((target, target), State(regs, {0: ("ret",)}))
        elif self.align[target] != entry_align:
            self.align[target] = None
        self.waiting.setdefault(target, set()).add((insn.address, func))
        summary = self.summary.get(target)
        if summary is None:
            return []           # resumed once the callee has returned somewhere
        after = state.copy()
        for r in GPR:
            value = summary.get(r)
            if isinstance(value, tuple) and value[0] == "in":
                value = state.regs.get(value[1])
            elif isinstance(value, tuple) and value[0] == "s":
                value = ("s", rsp[1] - 8 + value[1]) if known else TOP
            after.regs[r] = value
        if known:
            after.slots = {o: v for o, v in state.slots.items() if o >= rsp[1]}
        return [((insn.next, func), after)]

    def _ret(self, state, insn, func):
        if func == self.elf.entry:
            self.report("error", insn.address, "ret0",
                        "ret at the top level: the entry point was not called, so [rsp] holds "
                        "argc, not a return address. End the program with exit (syscall 60)")
            return []
        rsp = state.regs.get("rsp")
        if not (isinstance(rsp, tuple) and rsp[0] == "s"):
            self.report("warn", insn.address, "ret", "rsp is not known here; cannot check this ret")
            return []
        off = rsp[1]
        if off != 0:
            fix = (f"{-off} bytes pushed in this function are still on the stack"
                   if off < 0 else f"{off} bytes too many were popped")
            self.report("error", insn.address, "ret",
                        f"ret would jump to the wrong place: the return address is at "
                        f"rsp{-off:+d}, not at rsp; {fix}")
            return []
        if state.slots.get(0) != ("ret",):
            self.report("error", insn.address, "ret",
                        "ret would jump to the wrong place: the return address at [rsp] was "
                        "overwritten")
            return []
        exit_regs = dict(state.regs)
        exit_regs["rsp"] = ("s", 8)
        old = self.summary.get(func)
        new = exit_regs if old is None else {r: _join_value(old.get(r), exit_regs.get(r))
                                              for r in GPR}
        if new != old:
            self.summary[func] = new
            for point in self.waiting.get(func, ()):
                if point in self.states:
                    self.work.append(point)
        return []

    def _syscall(self, state, insn, func):
        value = state.regs.get("rax")
        number = self._const(value)
        if isinstance(value, tuple) and value[0] == "sysret":
            maybe = "may still hold" if len(value) > 2 else "still holds"
            self.report("error", insn.address, "sysret",
                        f"rax {maybe} the return value of the syscall at 0x{value[1]:x}, not a "
                        "syscall number: reload rax before each syscall")
        elif number is not None and number not in SYSCALLS and number > 450:
            self.report("error", insn.address, "sysno",
                        f"rax = {number} is not a Linux x86-64 syscall number (ENOSYS)")
        if number in EXITS:
            return []
        if number is None and state.regs.get("_dead") is None:
            state.regs["_dead"] = insn.address
        args = {r: state.regs.get(r) for r in ("rdi", "rsi", "rdx", "r10", "r8")}
        if number in (0, 1):    # read writes the buffer, write reads it
            buf, size = self._const(args["rsi"]), self._const(args["rdx"])
            name = SYSCALLS[number]
            if size is not None and isinstance(args["rsi"], tuple):
                if buf is not None:
                    self.memory.append((buf, size, number == 0, insn.address,
                                        f"the {name} buffer", self.dead))
        if number == 9:         # mmap at a fixed address adds memory the checker should know
            addr, size = self._const(args["rdi"]), self._const(args["rsi"])
            if addr and size:
                self.mapped.append((addr, addr + size, True))
        state.regs["rax"] = ("sysret", insn.address)
        state.regs["rcx"] = ("clob", insn.address)
        state.regs["r11"] = ("clob", insn.address)
        return [((insn.next, func), state)]

    # ---- register effects ----------------------------------------------
    def _reads(self, state, insn):
        m = insn.mnemonic
        ops = insn.operands
        reads = set()
        for i, op in enumerate(ops):
            if "[" in op:
                reads |= _regs_in(op[op.index("["):])
            elif i == 0 and (m in PURE_WRITE or m.startswith("set")):
                continue
            else:
                reads |= _regs_in(op)
        if m in ("xor", "sub", "pxor", "xorps") and len(ops) == 2 and ops[0] == ops[1]:
            reads = set()
        string = _string_op(m)
        implicit = IMPLICIT.get(string or m)
        if implicit:
            reads |= implicit[0]
        if string and insn.prefixes & {"rep", "repz", "repe", "repnz", "repne"}:
            reads.add("rcx")
        if m in MULDIV or (m == "imul" and len(ops) == 1):
            reads.add("rax")
            if m in ("div", "idiv"):
                reads.add("rdx")
        if m in ("push", "pop", "call", "ret"):
            reads.add("rsp")
        for r in reads:
            self._read(state, r, insn)

    def _writes(self, state, insn):
        m, ops = insn.mnemonic, insn.operands
        regs = state.regs
        string = _string_op(m)
        implicit = IMPLICIT.get(string or m)
        if implicit:
            for r in implicit[1]:
                regs[r] = TOP
            if string and insn.prefixes & {"rep", "repz", "repe", "repnz", "repne"}:
                regs["rcx"] = ("c", 0) if string in ("stos", "movs", "lods") else TOP
            return
        if m in MULDIV or (m == "imul" and len(ops) == 1):
            regs["rax"] = regs["rdx"] = TOP
            return
        if m == "push":
            self._push(state, self._value(state, ops[0], insn) if ops else TOP)
            return
        if m == "pop":
            value = self._pop(state)
            reg = _reg(ops[0]) if ops else None
            if reg and reg[0] != "rsp":
                regs[reg[0]] = value if reg[1] == 64 else TOP
            return
        if m in ("xchg",) and len(ops) == 2:
            a, b = _reg(ops[0]), _reg(ops[1])
            if a and b and a[1] == b[1] == 64:
                regs[a[0]], regs[b[0]] = regs.get(b[0]), regs.get(a[0])
            elif a and b and a[1] == b[1] == 32:
                va, vb = self._value(state, ops[0], insn), self._value(state, ops[1], insn)
                regs[a[0]], regs[b[0]] = vb, va
            else:
                for r in (a, b):
                    if r:
                        regs[r[0]] = TOP
            return
        if m in ("leave",):
            rbp = regs.get("rbp")
            regs["rsp"] = rbp
            regs["rbp"] = self._pop(state)
            return
        if not ops or m in NO_WRITE or m.startswith("j"):
            return
        dest = _reg(ops[0])
        if dest is None:
            self._store(state, insn)
            return
        name, width = dest
        result = self._compute(state, insn, name, width)
        if width == 32 and isinstance(result, tuple) and result[0] == "c":
            result = ("c", result[1] & 0xFFFFFFFF)
        elif width < 32:
            old = self._const(regs.get(name))
            new = self._const(result) if m in ("mov", "xor", "add", "sub", "and", "or",
                                                "inc", "dec") else None
            high = ops[0].strip() in ("ah", "bh", "ch", "dh")
            if old is not None and new is not None and not high:
                keep = MASK ^ ((1 << width) - 1)
                result = ("c", (old & keep) | (new & ((1 << width) - 1)))
            else:
                result = TOP
        if name == "rsp" and result is TOP and regs.get("rsp") is not TOP:
            self.report("warn", insn.address, "rsp",
                        f"'{insn.text}' sets rsp to a value the checker cannot follow; "
                        "stack checks stop on this path")
        regs[name] = result

    def _value(self, state, operand, insn):
        reg = _reg(operand)
        if reg:
            value = state.regs.get(reg[0])
            if isinstance(value, tuple) and value[0] == "clob":
                return TOP          # already reported where it was read
            if reg[1] == 64:
                return value
            if reg[1] == 32 and self._const(value) is not None:
                return ("c", self._const(value) & 0xFFFFFFFF)
            return TOP
        if re.fullmatch(r"-?0x[0-9a-f]+|-?\d+", operand.strip()):
            return ("c", int(operand, 0) & MASK)
        mem = _mem(operand)
        if mem and mem[0] in (8, None):
            addr = self._address(state, mem, insn)
            if isinstance(addr, tuple) and addr[0] == "s":
                return state.slots.get(addr[1])
        return TOP

    def _compute(self, state, insn, name, width):
        m, ops = insn.mnemonic, insn.operands
        old = state.regs.get(name)
        src = ops[1] if len(ops) > 1 else None
        if m in ("mov", "movabs", "movzx", "movsx", "movsxd") and src is not None and "[" in src:
            table = self._table_load(state, src, insn, signed=m in ("movsx", "movsxd"))
            if table is not TOP:
                return table
        if m in ("mov", "movabs") and src is not None:
            return self._value(state, src, insn)
        if isinstance(old, tuple) and old[0] == "tbl" and src is not None:
            k = self._const(self._value(state, src, insn))
            op = {"add": "add", "or": "or", "xor": "xor", "and": "and"}.get(m)
            if m == "bts" and k is not None:
                op, k = "or", 1 << (k & 63)
            elif m == "sub" and k is not None:
                op, k = "add", -k
            if op and k is not None:
                return old[:5] + (old[5] + ((op, k),), old[6])
            return TOP
        if m == "lea" and src is not None:
            mem = _mem(src)
            if mem and mem[1] and mem[2] is None and mem[1] != "rip":
                base = state.regs.get(mem[1])
                if isinstance(base, tuple) and base[0] == "tbl":
                    return base[:5] + (base[5] + (("add", mem[4]),), base[6])
            return self._address(state, mem, insn) if mem else TOP
        if m in ("xor", "sub") and src == ops[0]:
            return ("c", 0)
        value = self._value(state, src, insn) if src is not None else None
        k = self._const(value)
        if m in ("inc", "dec") and isinstance(old, tuple) and old[0] in ("c", "s"):
            return (old[0], old[1] + (1 if m == "inc" else -1))
        if k is None or not isinstance(old, tuple) or old[0] not in ("c", "s"):
            return TOP
        signed = k - (1 << 64) if k >> 63 else k
        if m == "add":
            return (old[0], (old[1] + signed) & MASK if old[0] == "c" else old[1] + signed)
        if m == "sub":
            return (old[0], (old[1] - signed) & MASK if old[0] == "c" else old[1] - signed)
        if m == "and":
            if old[0] == "c":
                return ("c", old[1] & k)
            if signed < 0 and (-signed) & (-signed - 1) == 0:   # aligning a stack pointer
                return ("s", old[1] & signed)
            return TOP
        if old[0] == "c":
            ops_c = {"or": lambda a, b: a | b, "shl": lambda a, b: a << (b & 63),
                     "shr": lambda a, b: a >> (b & 63), "imul": lambda a, b: a * b}
            if m in ops_c and len(ops) == 2:
                return ("c", ops_c[m](old[1], k) & MASK)
        return TOP

    def _push(self, state, value):
        rsp = state.regs.get("rsp")
        if isinstance(rsp, tuple) and rsp[0] == "s":
            off = rsp[1] - 8
            state.regs["rsp"] = ("s", off)
            if value is TOP:
                state.slots.pop(off, None)
            else:
                state.slots[off] = value

    def _pop(self, state):
        rsp = state.regs.get("rsp")
        if isinstance(rsp, tuple) and rsp[0] == "s":
            value = state.slots.pop(rsp[1], TOP)
            state.regs["rsp"] = ("s", rsp[1] + 8)
            return value
        return TOP

    def _store(self, state, insn):
        mem = _mem(insn.operands[0])
        if not mem:
            return
        addr = self._address(state, mem, insn)
        if isinstance(addr, tuple) and addr[0] == "s":
            size = mem[0] or 8
            for off in list(state.slots):
                if off < addr[1] + size and addr[1] < off + 8:
                    del state.slots[off]
            if size == 8 and insn.mnemonic == "mov" and len(insn.operands) == 2:
                value = self._value(state, insn.operands[1], insn)
                if value is not TOP:
                    state.slots[addr[1]] = value

    # ---- memory ---------------------------------------------------------
    def _memory_ops(self, state, insn):
        m = insn.mnemonic
        for i, op in enumerate(insn.operands):
            mem = _mem(op)
            if not mem or m in ("lea", "nop") or m.startswith("prefetch"):
                continue
            size = mem[0] or 1
            addr = self._address(state, mem, insn)
            write = i == 0 and _writes_memory(insn)
            string = _string_op(m)
            if string and insn.prefixes & {"rep", "repz", "repe", "repnz", "repne"}:
                count = self._const(state.regs.get("rcx"))
                if count is None:
                    continue
                size *= count
            self._alignment(insn, mem, addr)
            if isinstance(addr, tuple) and addr[0] == "c" and size:
                self.memory.append((addr[1], size, write, insn.address, "this operand", self.dead))

    def _alignment(self, insn, mem, addr):
        m = insn.mnemonic
        size = mem[0]
        need = None
        if m in ALIGNED_VEX:
            need = size or 16
        elif not m.startswith("v") and size == 16 and m not in UNALIGNED_OK \
                and not m.startswith("f") and m not in ("fxsave", "fxrstor"):
            need = 16
        if need is not None and isinstance(addr, tuple) and addr[0] in ("c", "s"):
            self.aligned.append((insn, need, addr, self.func, self.dead))

    def _check_alignment(self):
        for insn, need, addr, func, self.dead in self.aligned:
            if addr[0] == "c":
                misalign, where = addr[1] % need, f"0x{addr[1]:x}"
            else:
                base = self.align.get(func)
                if base is None:
                    continue
                misalign = (base + addr[1]) % need
                where = (f"rsp at entry{addr[1]:+d} (entry rsp is 16-byte aligned)"
                         if func == self.elf.entry else
                         f"rsp{addr[1]:+d} relative to this function's entry, where rsp is "
                         f"{base} bytes past a 16-byte boundary on every call")
            if misalign:
                self.report("error", insn.address, "align",
                            f"{insn.mnemonic} needs a {need}-byte aligned address, but the "
                            f"address is {where}, {misalign} bytes off: this raises SIGSEGV. "
                            "Use the unaligned form (movups/movdqu) or align the data")

    def _check_memory(self):
        for address, size, write, at, what, self.dead in self.memory:
            seg = None
            for s in self.elf.loads():
                if s.vaddr <= address and address + size <= s.vaddr + s.memsz:
                    seg = s
            fixed = any(lo <= address and address + size <= hi for lo, hi, _ in self.mapped)
            if fixed:
                continue
            if seg is None:
                self.report("error", at, f"mem{address}",
                            f"{what} covers 0x{address:x}..0x{address + size:x}, which is not "
                            "inside any LOAD segment's memory (p_vaddr..p_vaddr+p_memsz): "
                            "SIGSEGV, or EFAULT from a syscall")
            elif write and not seg.flags & 2:
                self.report("error", at, f"memw{address}",
                            f"{what} writes to 0x{address:x}, in segment #{seg.index} which is "
                            f"{seg.perms} (not writable): SIGSEGV, or EFAULT from a syscall. "
                            "Set the W flag (2) in that segment's p_flags")

    def _check_overlap(self):
        self.dead = None
        starts = sorted(self.reached)
        for a, b in zip(starts, starts[1:]):
            if b < self.insns[a].next:
                self.report("warn", b, "overlap",
                            f"0x{b:x} is reached as an instruction start but is inside the "
                            f"instruction at 0x{a:x}: a branch target off by a few bytes?")

    # ---- output ---------------------------------------------------------
    def results(self):
        order = {"error": 0, "warn": 1}
        return sorted(self.findings.values(), key=lambda f: (order[f[0]], f[1]))

    def text(self):
        lines = []
        for level, address, message in self.results():
            insn = self.insns.get(address)
            shown = f"  `{insn.text}`" if insn else ""
            where = self.where(address)
            lines.append(f"{level.upper()} 0x{address:x}{shown}" + (f"  [{where}]" if where else ""))
            lines.append(f"    {message}")
        errors = sum(1 for f in self.findings.values() if f[0] == "error")
        warns = len(self.findings) - errors
        lines.append(f"{len(self.reached)} instructions reached, {len(self.functions)} "
                     f"functions called; {errors} errors, {warns} warnings")
        return "\n".join(lines)


def lint(elf, sources=None):
    return Linter(elf, sources).run()
