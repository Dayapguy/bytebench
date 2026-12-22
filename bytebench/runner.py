"""Run a hand-written executable under ptrace and report what happened.

Linux x86-64 only. Uses the standard library (ctypes + ptrace), so it needs no
debugger. On a crash or a timeout it reports the faulting instruction, the
registers, the faulting address, and the memory map. With trace_syscalls it
logs system calls.
"""

import ctypes
import os
import resource
import signal
import struct
import tempfile
import threading
import time

SMALL_MEMORY = 1 << 30      # below this, the memory limit is set after execve
PTRACE_TRACEME, PTRACE_CONT, PTRACE_GETREGS = 0, 7, 12
PTRACE_SYSCALL, PTRACE_SETOPTIONS, PTRACE_GETSIGINFO = 24, 0x4200, 0x4202
PTRACE_O_TRACESYSGOOD, PTRACE_O_EXITKILL = 1, 0x100000

REGISTERS = ["r15", "r14", "r13", "r12", "rbp", "rbx", "r11", "r10", "r9", "r8", "rax",
             "rcx", "rdx", "rsi", "rdi", "orig_rax", "rip", "cs", "eflags", "rsp", "ss",
             "fs_base", "gs_base", "ds", "es", "fs", "gs"]
SHOWN = ["rax", "rbx", "rcx", "rdx", "rsi", "rdi", "rbp", "rsp", "r8", "r9", "r10", "r11",
         "r12", "r13", "r14", "r15", "rip", "eflags"]
SYSCALLS = {0: "read", 1: "write", 2: "open", 3: "close", 5: "fstat", 9: "mmap", 10: "mprotect",
            11: "munmap", 12: "brk", 13: "rt_sigaction", 16: "ioctl", 20: "writev", 35: "nanosleep",
            39: "getpid", 60: "exit", 158: "arch_prctl", 201: "time", 228: "clock_gettime",
            231: "exit_group", 257: "openat", 318: "getrandom"}
FATAL = {signal.SIGSEGV, signal.SIGBUS, signal.SIGILL, signal.SIGFPE, signal.SIGTRAP,
         signal.SIGSYS, signal.SIGABRT, signal.SIGXCPU, signal.SIGXFSZ}
HINTS = {
    "SIGSEGV": "memory access to an address that is not mapped or not allowed (write to a "
               "read-only/executable-only page, or jump into non-executable memory)",
    "SIGBUS": "access past the end of a file-backed mapping (memsz beyond the file bytes of "
              "a page-aligned mapping) or a misaligned access that requires alignment",
    "SIGILL": "the CPU decoded bytes that are not a valid instruction: usually a jump into the "
              "middle of an instruction, or into data, or a mis-encoded opcode",
    "SIGFPE": "integer division by zero, or a quotient too large for the destination (idiv overflow)",
    "SIGTRAP": "an int3 (0xcc) byte was executed",
    "SIGXFSZ": "the program tried to write to a file; only stdout is allowed",
}


class Regs(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in REGISTERS]


_libc = ctypes.CDLL(None, use_errno=True)
_libc.ptrace.restype = ctypes.c_long
_libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


def _ptrace(request, pid, addr=None, data=None):
    result = _libc.ptrace(request, pid, addr, data)
    if result == -1:
        errno = ctypes.get_errno()
        if errno:
            raise OSError(errno, os.strerror(errno))
    return result


def _regs(pid):
    regs = Regs()
    _ptrace(PTRACE_GETREGS, pid, None, ctypes.addressof(regs))
    return {name: getattr(regs, name) for name in REGISTERS}


def _siginfo_addr(pid):
    buffer = ctypes.create_string_buffer(128)
    _ptrace(PTRACE_GETSIGINFO, pid, None, ctypes.addressof(buffer))
    _signo, _errno, code, _pad, address = struct.unpack_from("<iiiiQ", buffer.raw)
    return code, address


def _peek(pid, address, length):
    try:
        with open(f"/proc/{pid}/mem", "rb", buffering=0) as mem:
            mem.seek(address)
            return mem.read(length)
    except (OSError, OverflowError, ValueError):
        return b""


def _maps(pid):
    try:
        with open(f"/proc/{pid}/maps") as handle:
            return [line.split()[0] + " " + line.split()[1] + (
                " " + line.split()[5] if len(line.split()) > 5 else "") for line in handle]
    except OSError:
        return []


def _mapped(pid):
    """Bytes of address space the process has now."""
    with open(f"/proc/{pid}/status") as handle:
        for line in handle:
            if line.startswith("VmSize:"):
                return int(line.split()[1]) * 1024
    return 0


def _reader(fd, cap, sink):
    chunks, total = [], 0
    while True:
        try:
            block = os.read(fd, 1 << 16)
        except OSError:
            break
        if not block:
            break
        if total < cap:
            chunks.append(block[:cap - total])
        total += len(block)
    os.close(fd)
    sink["data"], sink["total"] = b"".join(chunks), total


def run(data, timeout=10.0, stdout_cap=8 << 20, trace_syscalls=False, max_logged=60, stdin=None,
        memory=2 << 30):
    """Execute bytes as a program. Returns a dict describing the outcome.

    stdin: bytes to give the program on file descriptor 0 (a regular file), or
    None for /dev/null. memory: the program's address-space limit in bytes.
    """
    workdir = tempfile.mkdtemp(prefix="bytebench-")
    path = os.path.join(workdir, "prog")
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o700)
    stdin_path = os.devnull
    if stdin is not None:
        stdin_path = os.path.join(workdir, "stdin")
        with open(stdin_path, "wb") as handle:
            handle.write(stdin)

    out_r, out_w = os.pipe()
    err_r, err_w = os.pipe()
    pid = os.fork()
    if pid == 0:  # child
        try:
            os.dup2(out_w, 1)
            os.dup2(err_w, 2)
            null = os.open(stdin_path, os.O_RDONLY)
            os.dup2(null, 0)
            for fd in (out_r, out_w, err_r, err_w, null):
                os.close(fd)
            os.chdir(workdir)
            cpu = int(timeout) + 2
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
            if memory >= SMALL_MEMORY:
                resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            _ptrace(PTRACE_TRACEME, 0)
            os.execve(path, [path], {})
        except OSError as exc:
            os.write(2, f"bytebench: the kernel refused to execute the file: {exc.strerror}\n".encode())
        finally:
            os._exit(127)

    os.close(out_w)
    os.close(err_w)
    out, err = {}, {}
    readers = [threading.Thread(target=_reader, args=(out_r, stdout_cap, out), daemon=True),
               threading.Thread(target=_reader, args=(err_r, 1 << 16, err), daemon=True)]
    for thread in readers:
        thread.start()

    result = {"exec": "ok", "exit_code": None, "signal": None, "timed_out": False,
              "crash": None, "syscalls": [], "syscall_counts": {}, "load_bias": 0}
    started = time.monotonic()
    _, status = os.waitpid(pid, 0)
    if os.WIFEXITED(status) or os.WIFSIGNALED(status):
        # execve failed: the child never became the program.
        result["exec"] = "refused"
        result["exit_code"] = os.WEXITSTATUS(status) if os.WIFEXITED(status) else None
    else:
        entry_regs = _regs(pid)
        result["entry_rip"] = entry_regs["rip"]
        too_big = False
        if memory < SMALL_MEMORY:
            # set now that the program is loaded: this Python process is already
            # bigger than the limit, so it cannot set it on itself before execve
            resource.prlimit(pid, resource.RLIMIT_AS, (memory, memory))
            too_big = _mapped(pid) > memory
            if too_big:                     # killed below without running
                result["exec"] = "refused"
                result["refused_note"] = ("bytebench: the program's image (file plus memsz) is "
                                          f"larger than the {memory >> 20} MiB memory limit\n")
        _ptrace(PTRACE_SETOPTIONS, pid, None, PTRACE_O_EXITKILL | PTRACE_O_TRACESYSGOOD)
        resume = PTRACE_SYSCALL if trace_syscalls else PTRACE_CONT
        state = {"timed_out": False}

        def expire():
            state["timed_out"] = True
            try:
                os.kill(pid, signal.SIGSTOP)
            except ProcessLookupError:
                pass

        timer = threading.Timer(timeout, expire)
        timer.start()
        in_syscall, pending = False, None
        if not too_big:
            _ptrace(resume, pid, None, None)
        try:
            while not too_big:
                _, status = os.waitpid(pid, 0)
                if os.WIFEXITED(status):
                    result["exit_code"] = os.WEXITSTATUS(status)
                    break
                if os.WIFSIGNALED(status):
                    result["signal"] = signal.Signals(os.WTERMSIG(status)).name
                    break
                sig = os.WSTOPSIG(status)
                if sig == (signal.SIGTRAP | 0x80):
                    regs = _regs(pid)
                    if not in_syscall:
                        number = regs["orig_rax"]
                        name = SYSCALLS.get(number, f"syscall_{number}")
                        result["syscall_counts"][name] = result["syscall_counts"].get(name, 0) + 1
                        pending = (name, regs["rdi"], regs["rsi"], regs["rdx"])
                        if name in ("exit", "exit_group") and len(result["syscalls"]) < max_logged:
                            result["syscalls"].append(f"{name}({regs['rdi']})")
                    else:
                        if pending and len(result["syscalls"]) < max_logged:
                            name, a, b, c = pending
                            ret = struct.unpack("<q", struct.pack("<Q", regs["rax"]))[0]
                            shown = f"-{os.strerror(-ret)}" if -4096 < ret < 0 else hex(ret)
                            result["syscalls"].append(
                                f"{name}(0x{a:x}, 0x{b:x}, 0x{c:x}) = {shown}")
                    in_syscall = not in_syscall
                    _ptrace(resume, pid, None, None)
                    continue
                if sig == signal.SIGSTOP and state["timed_out"]:
                    result["timed_out"] = True
                    result["crash"] = _snapshot(pid, "timeout", None)
                    break
                if sig in FATAL:
                    code, address = _siginfo_addr(pid)
                    name = signal.Signals(sig).name
                    result["signal"] = name
                    result["crash"] = _snapshot(pid, name, address if sig in (
                        signal.SIGSEGV, signal.SIGBUS) else None, code)
                    break
                _ptrace(resume, pid, None, sig)  # pass other signals through
        finally:
            timer.cancel()
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass
    for thread in readers:
        thread.join(timeout=5)
    result["wall_time"] = round(time.monotonic() - started, 3)
    result["stdout"] = out.get("data", b"")
    result["stdout_total"] = out.get("total", 0)
    result["stderr"] = err.get("data", b"").decode("utf-8", "replace") + result.pop("refused_note", "")
    try:
        os.unlink(path)
        if stdin is not None:
            os.unlink(stdin_path)
        os.rmdir(workdir)
    except OSError:
        pass
    return result


def _snapshot(pid, reason, fault_address, code=None):
    regs = _regs(pid)
    rip = regs["rip"]
    return {
        "reason": reason,
        "hint": HINTS.get(reason, ""),
        "rip": rip,
        "fault_address": fault_address,
        "si_code": code,
        "registers": {name: regs[name] for name in SHOWN},
        "code_at_rip": _peek(pid, rip, 32),
        "bytes_before_rip": _peek(pid, rip - 16, 16),
        "stack": _peek(pid, regs["rsp"], 64),
        "maps": _maps(pid),
    }
