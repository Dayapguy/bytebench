"""bytebench: feedback tools for agents writing x86-64 Linux machine code by hand.

    python3 -m bytebench check  prog.hex            headers + decoded listing
    python3 -m bytebench lint   prog.hex            static checks, without running
    python3 -m bytebench run    prog.hex [--trace]  run under ptrace, explain crashes
    python3 -m bytebench score  prog.hex --task cube [--out DIR]
    python3 -m bytebench build  prog.hex -o prog    write the raw executable
"""

import argparse
import json
import os
import sys

from . import disasm, elfcheck, hexfile, lint, runner, score as scoring
from .tasks import TASKS


def _load(path):
    try:
        return hexfile.load(path)
    except hexfile.HexError as exc:
        sys.exit(f"hex error: {exc}")


def _source(sources, elf, address):
    offset = elf.vaddr_to_offset(address)
    if offset is None or not sources or offset >= len(sources):
        return ""
    number, comment = sources[offset]
    return f"hex line {number}" + (f" ({comment})" if comment else "")


def cmd_check(args):
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    print(elf.report())
    if args.no_listing or not elf.segments:
        return 0 if elf.ok else 1
    if disasm.available():
        print("\ndecoded from the entry point (address @file-offset bytes instruction | your line):")
        print(disasm.listing(elf, sources))
    else:
        print("\n(objdump not found: no decoded listing)")
    return 0 if elf.ok else 1


def cmd_lint(args):
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    if not elf.ok:
        print(elf.report())
        print("(fix the headers first: lint needs a loadable program)")
        return 1
    if not disasm.available():
        sys.exit("lint needs objdump (binutils)")
    result = lint.lint(elf, sources)
    print(result.text())
    return 1 if any(f[0] == "error" for f in result.findings.values()) else 0


def describe_run(result, elf, sources, stdout_hint=True):
    lines = []
    bias = result.get("entry_rip", 0) - (elf.entry or 0) if result.get("entry_rip") else 0
    if result["exec"] == "refused":
        lines.append("EXEC REFUSED: " + (result["stderr"].strip() or "execve failed"))
        return "\n".join(lines)
    if result["timed_out"]:
        lines.append("TIMEOUT: still running when time ran out; stopped it here:")
    elif result["signal"]:
        lines.append(f"CRASH: {result['signal']}")
    else:
        lines.append(f"exited with status {result['exit_code']}")
    lines.append(f"stdout: {result['stdout_total']} bytes   wall time: {result['wall_time']} s")
    crash = result["crash"]
    if crash:
        if crash["hint"]:
            lines.append(f"meaning: {crash['hint']}")
        rip = crash["rip"] - bias
        lines.append(f"rip: 0x{crash['rip']:x}  ({elf.where(rip)}"
                     + (f"; {_source(sources, elf, rip)}" if _source(sources, elf, rip) else "") + ")")
        if crash["fault_address"] is not None:
            lines.append(f"faulting address: 0x{crash['fault_address']:x}  "
                         f"({elf.where(crash['fault_address'] - bias)})")
        if crash["code_at_rip"]:
            lines.append("instructions at rip:")
            for address, raw, text in disasm.decode(crash["code_at_rip"], crash["rip"])[:4]:
                lines.append(f"  0x{address:x}  {raw:<24} {text}")
        else:
            lines.append("rip points at unmapped memory (a jump/call/ret to a bad address?)")
        regs = crash["registers"]
        names = list(regs)
        for i in range(0, len(names), 4):
            lines.append("  " + "  ".join(f"{n:>6}=0x{regs[n]:016x}" for n in names[i:i + 4]))
        lines.append("memory map: " + "; ".join(crash["maps"]))
    if result["syscalls"]:
        lines.append("system calls (first ones):")
        lines += ["  " + s for s in result["syscalls"]]
        lines.append("counts: " + ", ".join(f"{k}={v}" for k, v in result["syscall_counts"].items()))
    elif stdout_hint and (crash or result["exit_code"]):
        lines.append("tip: add --trace to log system calls")
    if result["stderr"]:
        lines.append("stderr: " + result["stderr"][:500])
    return "\n".join(lines)


def cmd_run(args):
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    if not elf.ok:
        print(elf.report())
        print("(running anyway)")
    result = runner.run(data, timeout=args.timeout, trace_syscalls=args.trace)
    print(describe_run(result, elf, sources))
    if args.stdout:
        with open(args.stdout, "wb") as handle:
            handle.write(result["stdout"])
    return 0 if result["exit_code"] == 0 else 1


def evaluate(data, task_name, outdir=None, timeout=10.0, trace=False):
    """Run and score a program. Returns (report, run result, marks)."""
    task = TASKS[task_name]
    elf = elfcheck.Elf(data)
    result = runner.run(data, timeout=timeout, trace_syscalls=trace)
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    marks = scoring.score(result["stdout"], task, outdir)
    clean_exit = result["exit_code"] == 0 and not result["signal"] and not result["timed_out"]
    fits = len(data) <= task["size_limit"]
    passed = clean_exit and fits and marks["mean_score"] >= task["pass_score"] and \
        marks["bytes_received"] == marks["bytes_expected"]
    report = {
        "task": task_name, "passed": passed, "size": len(data), "size_limit": task["size_limit"],
        "tight_limit": task["tight_limit"], "tight": passed and len(data) <= task["tight_limit"],
        "clean_exit": clean_exit, "header_problems": elf.problems,
        **{k: v for k, v in marks.items() if k not in ("reference", "frames", "bad", "notes")},
    }
    if outdir:
        sheet = os.path.join(outdir, "frames.png")
        scoring.contact_sheet(sheet, marks["frames"], marks["reference"], marks["bad"], task,
                              picks=task.get("picks", scoring.PICKS))
        report["contact_sheet"] = os.path.abspath(sheet)
        with open(os.path.join(outdir, "report.json"), "w") as handle:
            json.dump(report, handle, indent=1)
    return report, result, marks


def cmd_score(args):
    task = TASKS[args.task]
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    report, result, marks = evaluate(data, args.task, args.out, args.timeout, args.trace)
    passed = report["passed"]
    if args.json:
        print(json.dumps(report, indent=1))
        return 0 if passed else 1
    print(describe_run(result, elf, sources, stdout_hint=False))
    for level, message in elf.problems:
        print(f"header {level}: {message}")
    print(f"\nTASK {args.task}: {'PASS' if passed else 'FAIL'}"
          + (f"  (TIGHT: within {task['tight_limit']} bytes)" if report["tight"] else
             f"  (not tight: the tight limit is {task['tight_limit']} bytes)" if passed else ""))
    print(f"size {len(data)} / {task['size_limit']} bytes; frames {marks['frames_received']}/"
          f"{marks['frames_expected']}; bytes {marks['bytes_received']}/{marks['bytes_expected']}")
    print(f"mean score {marks['mean_score']} (pass at {task['pass_score']}; {task['metric']})")
    print("worst frames: " + "; ".join(
        f"#{w['frame']} " + " ".join(f"{k}={v}" for k, v in w.items() if k != "frame")
        for w in marks["worst_frames"]))
    for line in marks.get("notes", []):
        print(line)
    print(f"picture: {report['contact_sheet']}")
    print(f"  rows = frames {','.join(map(str, task.get('picks', scoring.PICKS)))}; columns = yours | reference | "
          f"overlay ({task['legend']})")
    for label, path in marks.get("files", {}).items():
        print(f"{label}: {path}")
    return 0 if passed else 1


def cmd_rank(args):
    """Score every attempts/<agent>/<task>[.variant].hex and rank passing programs by size."""
    import hashlib
    cache_path = os.path.join(args.dir, "results.json")
    try:
        with open(cache_path) as handle:
            cache = json.load(handle)
    except (OSError, ValueError):
        cache = {}
    rows = {name: [] for name in TASKS}
    for agent in sorted(os.listdir(args.dir)):
        folder = os.path.join(args.dir, agent)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".hex"):
                continue
            task_name, _, variant = name[:-4].partition(".")
            if task_name not in TASKS:
                continue
            path = os.path.join(folder, name)
            try:
                data, _ = hexfile.load(path)
            except hexfile.HexError as exc:
                rows[task_name].append({"agent": agent, "variant": variant, "passed": False,
                                        "size": None, "score": None, "note": f"hex error: {exc}"})
                continue
            key = f"{task_name}:{hashlib.sha256(data).hexdigest()}"
            if key not in cache:
                report, _, _ = evaluate(data, task_name)
                cache[key] = {k: report[k] for k in ("passed", "size", "tight", "mean_score")}
            entry = cache[key]
            rows[task_name].append({"agent": agent, "variant": variant, "passed": entry["passed"],
                                    "tight": entry["tight"], "size": entry["size"],
                                    "score": entry["mean_score"], "note": ""})
    with open(cache_path, "w") as handle:
        json.dump(cache, handle, indent=1)
    lines = ["# Leaderboard", "",
             "Passing programs ranked by size (smaller is better); failing ones listed after.",
             "Tight = passes within the tight size limit.", ""]
    for task_name, entries in rows.items():
        if not entries:
            continue
        task = TASKS[task_name]
        entries.sort(key=lambda e: (not e["passed"], e["size"] or 1 << 30))
        lines += [f"## {task_name} (limit {task['size_limit']}, tight {task['tight_limit']})", "",
                  "| Rank | Agent | Variant | Size | Score | Result |", "|---|---|---|---|---|---|"]
        rank = 0
        for e in entries:
            rank += e["passed"]
            result = ("TIGHT PASS" if e.get("tight") else "PASS") if e["passed"] else \
                ("FAIL" + (f" ({e['note']})" if e["note"] else ""))
            lines.append(f"| {rank if e['passed'] else '–'} | {e['agent']} | {e['variant'] or 'main'} "
                         f"| {e['size'] if e['size'] is not None else '–'} "
                         f"| {e['score'] if e['score'] is not None else '–'} | {result} |")
        lines.append("")
    text = "\n".join(lines)
    print(text)
    if args.write:
        with open(args.write, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0


def cmd_build(args):
    data, _ = _load(args.program)
    with open(args.output, "wb") as handle:
        handle.write(data)
    os.chmod(args.output, 0o755)
    print(f"wrote {len(data)} bytes to {args.output}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bytebench", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="check headers and decode the code")
    p.add_argument("program")
    p.add_argument("--no-listing", action="store_true")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("lint", help="static checks: stack, syscalls, alignment, memory")
    p.add_argument("program")
    p.set_defaults(func=cmd_lint)
    for name, func in (("run", cmd_run), ("score", cmd_score)):
        p = sub.add_parser(name)
        p.add_argument("program")
        p.add_argument("--timeout", type=float, default=10.0)
        p.add_argument("--trace", action="store_true", help="log system calls (slower)")
        p.set_defaults(func=func)
        if name == "run":
            p.add_argument("--stdout", help="save the program's stdout to this file")
        else:
            p.add_argument("--task", default="cube", choices=sorted(TASKS))
            p.add_argument("--out", default="bytebench-out")
            p.add_argument("--json", action="store_true")
    p = sub.add_parser("rank", help="score all attempts and rank passing programs by size")
    p.add_argument("--dir", default="attempts")
    p.add_argument("--write", help="also write the leaderboard to this markdown file")
    p.set_defaults(func=cmd_rank)
    p = sub.add_parser("build", help="write the raw executable")
    p.add_argument("program")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(func=cmd_build)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
