"""bytebench: feedback tools for agents writing x86-64 Linux machine code by hand.

    python3 -m bytebench check  prog.hex            headers + decoded listing
    python3 -m bytebench lint   prog.hex            static checks, without running
    python3 -m bytebench run    prog.hex [--trace]  run under ptrace, explain crashes
    python3 -m bytebench run    prog.hex --stdin tests/ --task lisp   run every input, check answers
    python3 -m bytebench score  prog.hex --task cube [--out DIR]
    python3 -m bytebench score  prog.hex --task calc   (stdin task: public test lines)
    python3 -m bytebench film   prog.hex --out DIR     (the film task: frames, sound, card check)
    python3 -m bytebench build  prog.hex -o prog    write the raw executable
"""

import argparse
import json
import os
import struct
import sys

from . import disasm, elfcheck, hexfile, lint, runner, score as scoring, speed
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


def cmd_film(args):
    from . import film
    data, _ = _load(args.program)
    elf = elfcheck.Elf(data)
    if not elf.ok:
        print(elf.report())
        print("(running anyway)")
    if args.card in film.CARDS:
        card = args.card
    else:
        with open(args.card, "rb") as handle:
            card = struct.unpack("<12f", handle.read(48))
    report = film.film(data, args.out, card=card, start=args.start, step=max(1, args.step),
                       frames=args.frames, timeout=args.timeout, raw_path=args.raw,
                       sound_only=args.sound, scale=args.scale, video_path=args.video)
    print(film.describe(report))
    return 0 if report["passed"] else 1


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
    if args.task:
        module = io_module(args.task)
        if not (hasattr(module, "answers") or hasattr(module, "answer")):
            sys.exit(f"--task {args.task}: this task's output is not checked line by line "
                     "(use score)")
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    if not elf.ok:
        print(elf.report())
        print("(running anyway)")
    inputs = _inputs(args.stdin or [])
    if len(inputs) > 1:
        return _run_many(data, inputs, args)
    stdin = None
    if inputs:
        with open(inputs[0], "rb") as handle:
            stdin = handle.read()
    result = runner.run(data, timeout=args.timeout, trace_syscalls=args.trace, stdin=stdin,
                        memory=_memory(args.task))
    print(describe_run(result, elf, sources))
    out = result["stdout"]
    if out and result["stdout_total"] <= 4096 and all(b in b"\n\t\r" or 32 <= b < 127 for b in out):
        print("stdout:\n" + out.decode("ascii").rstrip("\n"))
    if args.stdout:
        with open(args.stdout, "wb") as handle:
            handle.write(result["stdout"])
    right = True
    if args.task and stdin is not None:
        right = _compare(args.task, stdin, result["stdout"], args.show)[0]
    return 0 if result["exit_code"] == 0 and right else 1


# files that are outputs of earlier runs or scores, not inputs
_NOT_INPUT = (".expected", ".got", ".json", ".hex", ".out")


def _inputs(paths):
    """Expand folders into the input files they hold (sorted), keep files as given."""
    found = []
    for path in paths:
        if os.path.isdir(path):
            found += sorted(os.path.join(path, name) for name in os.listdir(path)
                            if os.path.isfile(os.path.join(path, name))
                            and not name.endswith(_NOT_INPUT) and not name.startswith("."))
        else:
            found.append(path)
    return found


def _memory(task_name):
    """The address-space limit a task runs its programs with."""
    return TASKS.get(task_name, {}).get("memory", 2 << 30)


def expected_lines(task_name, text):
    """The reference answers for one stdin input of a line-based task."""
    module = io_module(task_name)
    if hasattr(module, "answers"):          # whole-program tasks (lisp)
        return module.answers(text)
    return [module.answer(line) for line in text.splitlines()]


def _compare(task_name, stdin, stdout, show):
    """Print where the output differs from the reference; returns (all right, right, total)."""
    try:
        want = expected_lines(task_name, stdin.decode("utf-8", "replace"))
    except RecursionError:
        print("  not compared: this input recurses too deeply for the reference "
              "(it is past the task's limits)")
        return False, 0, 0
    got = stdout.decode("utf-8", "replace").split("\n")
    if got and got[-1] == "":
        got.pop()
    right = sum(1 for i, line in enumerate(want) if i < len(got) and got[i] == line)
    extra = max(0, len(got) - len(want))
    shown = 0
    for i in range(max(len(want), len(got))):
        w = want[i] if i < len(want) else "(no line)"
        g = got[i] if i < len(got) else "(no line)"
        if w != g and shown < show:
            print(f"  line {i + 1}: expected {w!r}\n  {' ' * len(str(i + 1))}       got      {g!r}")
            shown += 1
    note = f", {extra} extra lines" if extra else ""
    print(f"  {right}/{len(want)} lines right{note}")
    return right == len(want) and not extra, right, len(want)


def _run_many(data, inputs, args):
    """Run every input once; one short report per input, then a summary."""
    ok = 0
    for path in inputs:
        with open(path, "rb") as handle:
            stdin = handle.read()
        result = runner.run(data, timeout=args.timeout, stdin=stdin, memory=_memory(args.task))
        if result["timed_out"]:
            status = f"timed out after {args.timeout:g} s"
        elif result["signal"]:
            status = f"crashed: {result['signal']}"
        else:
            status = f"exit {result['exit_code']}"
        print(f"== {path}: {status}, {result['stdout_total']} bytes out")
        good = result["exit_code"] == 0
        if args.task:
            good = _compare(args.task, stdin, result["stdout"], args.show)[0] and good
        else:
            out = result["stdout"][:600].decode("utf-8", "replace").rstrip("\n")
            if out:
                print("  " + out.replace("\n", "\n  "))
        ok += good
    print(f"{ok}/{len(inputs)} inputs ran clean" + (" and matched the reference" if args.task else ""))
    return 0 if ok == len(inputs) else 1


def io_module(task_name):
    """The module that generates and answers a stdin task's test lines."""
    import importlib
    return importlib.import_module("." + TASKS[task_name].get("module", task_name), __package__)


def evaluate_io(data, task_name, outdir=None, timeout=5.0, seed=None):
    """Score a stdin/stdout task. Returns (report, first bad run or None, marks)."""
    task = TASKS[task_name]
    module = io_module(task_name)
    elf = elfcheck.Elf(data)
    marks, bad_run = module.run_cases(data, module.PUBLIC_SEED if seed is None else seed, timeout,
                                      outdir=outdir)
    fits = len(data) <= task["size_limit"]
    passed = marks["clean_exit"] and fits and marks["mean_score"] >= task["pass_score"]
    report = {"task": task_name, "passed": passed, "size": len(data),
              "size_limit": task["size_limit"], "tight_limit": task["tight_limit"],
              "tight": passed and len(data) <= task["tight_limit"],
              "header_problems": elf.problems, **marks}
    if outdir:
        with open(os.path.join(outdir, "report.json"), "w") as handle:
            json.dump(report, handle, indent=1)
    return report, bad_run, marks


def evaluate(data, task_name, outdir=None, timeout=10.0, trace=False, seed=None):
    """Run and score a program. Returns (report, run result, marks)."""
    task = TASKS[task_name]
    if task.get("kind") == "io":
        return evaluate_io(data, task_name, outdir, min(timeout, task.get("timeout", 5.0)),
                           seed)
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


def print_io_score(args, task, data, sources, elf, report, bad_run):
    if bad_run:
        name, result = bad_run
        kind = "scene" if task.get("unit") == "scenes" else "group"
        print(f"{kind} '{name}': " + describe_run(result, elf, sources, stdout_hint=False))
        print(f"(rerun it: python3 -m bytebench run prog.hex --trace --stdin "
              f"{os.path.join(args.out, name.replace(' ', '-') + '.in')})\n")
    for level, message in elf.problems:
        print(f"header {level}: {message}")
    passed = report["passed"]
    print(f"TASK {args.task}: {'PASS' if passed else 'FAIL'}"
          + (f"  (TIGHT: within {task['tight_limit']} bytes)" if report["tight"] else
             f"  (not tight: the tight limit is {task['tight_limit']} bytes)" if passed else ""))
    unit = task.get("unit", "lines")
    print(f"size {len(data)} / {task['size_limit']} bytes; {unit} right {report['correct']}/"
          f"{report['lines']} (score {report['mean_score']}; pass needs all of them)"
          + (f"; mean pixel score {report['pixel_score']}" if "pixel_score" in report else ""))
    print("groups: " + "; ".join(f"{g['group']} {g['correct']}/{g['lines']}"
                                 + ("" if g["status"] == "ok" else f" [{g['status']}]")
                                 for g in report["groups"]))
    for group, line, want, have in report["failures"]:
        print(f"  [{group}] {'scene:   ' if unit == 'scenes' else 'input:   '} {line[:200]}")
        print(f"  {' ' * (len(group) + 2)} expected: {want[:200]}")
        print(f"  {' ' * (len(group) + 2)} got:      {'(no line)' if have is None else have[:200]}")
    if unit == "scenes":
        print(f"each scene's input, the reference, your picture and a comparison: "
              f"{args.out}/<scene>.in .expected.pgm .got.pgm .png")
    else:
        print(f"each group's input, expected answers and your output: {args.out}/<group>.in "
              f".expected .got")
    return 0 if passed else 1


def cmd_score(args):
    task = TASKS[args.task]
    data, sources = _load(args.program)
    elf = elfcheck.Elf(data)
    report, result, marks = evaluate(data, args.task, args.out, args.timeout, args.trace,
                                     getattr(args, "seed", None))
    passed = report["passed"]
    if args.json:
        print(json.dumps(report, indent=1))
        return 0 if passed else 1
    if task.get("kind") == "io":
        return print_io_score(args, task, data, sources, elf, report, result)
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


def collect_rows(folder_of_attempts):
    """Score every <agent>/<task>[.variant].hex (cached in results.json). task -> entries."""
    import hashlib
    cache_path = os.path.join(folder_of_attempts, "results.json")
    try:
        with open(cache_path) as handle:
            cache = json.load(handle)
    except (OSError, ValueError):
        cache = {}
    rows = {name: [] for name in TASKS}
    for agent in sorted(os.listdir(folder_of_attempts)):
        folder = os.path.join(folder_of_attempts, agent)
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
                hidden = None
                if TASKS[task_name].get("kind") == "io":
                    hidden = io_module(task_name).HIDDEN_SEED
                report, _, _ = evaluate(data, task_name, seed=hidden)
                cache[key] = {k: report[k] for k in ("passed", "size", "tight", "mean_score")}
            entry = cache[key]
            rows[task_name].append({"agent": agent, "variant": variant, "passed": entry["passed"],
                                    "path": path, "tight": entry["tight"], "size": entry["size"],
                                    "score": entry["mean_score"], "note": ""})
    with open(cache_path, "w") as handle:
        json.dump(cache, handle, indent=1)
    return rows


def cmd_rank(args):
    """Score every attempts/<agent>/<task>[.variant].hex and rank passing programs by size."""
    rows = collect_rows(args.dir)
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
    lines += pass_rates(rows)
    text = "\n".join(lines)
    print(text)
    if args.write:
        with open(args.write, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0


def pass_rates(rows):
    """Markdown table of passes / attempts per agent, task and kind of run.

    The kind is the variant up to its first "-": "notools-3" counts as notools,
    "agent-2" as agent, no variant as main.
    """
    counts = {}
    for task_name, entries in rows.items():
        for e in entries:
            kind = e["variant"].split("-")[0] if e["variant"] else "main"
            cell = counts.setdefault((task_name, kind), {}).setdefault(e["agent"], [0, 0])
            cell[0] += bool(e["passed"])
            cell[1] += 1
    repeated = {key: per for key, per in counts.items() if any(n > 1 for _, n in per.values())}
    if not repeated:
        return []
    agents = sorted({a for per in repeated.values() for a in per})
    lines = ["## Pass rates (runs with more than one attempt)", "",
             "| Task | Kind | " + " | ".join(agents) + " |",
             "|---|---|" + "---|" * len(agents)]
    for (task_name, kind), per in sorted(repeated.items()):
        cells = [f"{per[a][0]}/{per[a][1]}" if a in per else "–" for a in agents]
        lines.append(f"| {task_name} | {kind} | " + " | ".join(cells) + " |")
    return lines + [""]


def cmd_speed(args):
    """Time every passing program under attempts/ and rank them by speed, per task."""
    rows = collect_rows(args.dir)
    lines = ["# Speed", "",
             f"CPU time on the hidden inputs, best of {args.runs} runs of each, passing programs "
             "only (`python3 -m bytebench speed`). Times depend on the machine; compare within one "
             "run of this command. Below about 1 ms it is mostly process start-up.", ""]
    for task_name, entries in rows.items():
        passing = [e for e in entries if e["passed"]]
        if not passing or args.task not in (None, task_name):
            continue
        task = TASKS[task_name]
        module = io_module(task_name) if task.get("kind") == "io" else None
        stdins = speed.inputs(task, module)
        for e in passing:
            data, _ = hexfile.load(e["path"])
            e["seconds"] = speed.measure(data, stdins, args.runs,
                                         memory=task.get("memory", 2 << 30))
        passing.sort(key=lambda e: (e["seconds"] is None, e["seconds"] or 0))
        lines += [f"## {task_name} ({len(stdins)} input{'s' * (len(stdins) > 1)})", "",
                  "| Rank | Agent | Variant | Time | Size |", "|---|---|---|---|---|"]
        lines += [f"| {rank} | {e['agent']} | {e['variant'] or 'main'} | {speed.show(e['seconds'])} "
                  f"| {e['size']} |" for rank, e in enumerate(passing, 1)]
        lines.append("")
        print("\n".join(lines[-len(passing) - 4:]), flush=True)
    if args.write:
        with open(args.write, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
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
    p = sub.add_parser("film", help="run a film program: check it, draw frames and sound")
    p.add_argument("program")
    p.add_argument("--out", default="out", help="folder for the pictures and sound")
    p.add_argument("--start", type=int, default=0, help="first frame to ask for")
    p.add_argument("--step", type=int, default=1, help="ask for every STEP-th frame")
    p.add_argument("--frames", type=int, help="stop after this many frames")
    p.add_argument("--card", default="public", help="public, or a file of 12 float32")
    p.add_argument("--timeout", type=float,
                   help="seconds (default: 600, times the square of --scale)")
    p.add_argument("--raw", help="also write the raw RGB video here")
    p.add_argument("--video", help="encode an MP4 while the film runs (needs ffmpeg)")
    p.add_argument("--scale", type=int, default=1, choices=(1, 2, 4, 6),
                   help="frames are 320N x 180N; 4 is 1280x720")
    p.add_argument("--sound", action="store_true",
                   help="ask for sound only (top bit of step): fast, if the program supports it")
    p.set_defaults(func=cmd_film)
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
            p.add_argument("--stdin", nargs="+", metavar="FILE",
                           help="give the program this file on stdin; with several files or a "
                           "folder, run once per file and report each run briefly")
            p.add_argument("--task", choices=sorted(n for n, t in TASKS.items()
                                                    if t.get("kind") == "io"),
                           help="also check the output against the task's reference answers")
            p.add_argument("--show", type=int, default=5, help="wrong lines to show per input")
        else:
            p.add_argument("--task", default="cube", choices=sorted(TASKS))
            p.add_argument("--out", default="bytebench-out")
            p.add_argument("--json", action="store_true")
            p.add_argument("--seed", type=int, help="test-line seed for stdin tasks (default: "
                           "the public seed; rank uses a hidden one)")
    p = sub.add_parser("speed", help="time the passing programs and rank them by speed")
    p.add_argument("--dir", default="attempts")
    p.add_argument("--task", choices=sorted(TASKS))
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--write", help="also write the table to this markdown file")
    p.set_defaults(func=cmd_speed)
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
