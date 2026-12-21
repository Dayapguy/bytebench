"""Does `lint` help? A/B runs of agents on one task, with and without the lint tool.

    python3 experiments/lintab.py prepare ROOT ARM MODEL N    # ARM: lint | nolint | blind | static | plus
    python3 experiments/lintab.py collect ROOT [--copy]       # table; --copy saves into attempts/

The task is json unless BYTEBENCH_TASK names another stdin task (e.g. lisp).

Each run gets its own workspace ROOT/<arm>-<model>-<n>/ with the tools, the task
text and examples/exit0.hex, and nothing else (no other solutions). In the
nolint arm the lint command is removed. The blind and static arms test
writing without running: blind has no tools at all, static has only `check`
and `lint`, which never run the program. Every tool call is appended to
calls.jsonl by the tool itself, so the numbers below come from the log, not
from what the agent reports. The plus arm is the lint arm with every later
tool (labels, batch run); its prompt adds planning advice.
"""

import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK = os.environ.get("BYTEBENCH_TASK", "json")   # e.g. BYTEBENCH_TASK=lisp


def _module():
    """The module that holds the task's reference and test generator."""
    import importlib
    sys.path.insert(0, ROOT)
    tasks = importlib.import_module("bytebench.tasks").TASKS
    return importlib.import_module("bytebench." + tasks[TASK].get("module", TASK))

LOGGER = '''

def _logged_main():
    import contextlib, io, json as _json, time
    buffer = io.StringIO()
    start = time.time()
    code = None
    try:
        with contextlib.redirect_stdout(buffer):
            code = main()
    finally:
        text = buffer.getvalue()
        sys.stdout.write(text)
        entry = {"time": round(start, 1), "argv": sys.argv[1:], "exit": code}
        found = re.search(r"TASK \\w+: (PASS|FAIL)", text)
        if found:
            entry["passed"] = found.group(1) == "PASS"
            right = re.search(r"lines right (\\d+)/(\\d+)", text)
            entry["right"] = int(right.group(1)) if right else None
        if sys.argv[1:2] == ["lint"]:
            tail = re.search(r"(\\d+) errors, (\\d+) warnings", text)
            entry["lint"] = [int(tail.group(1)), int(tail.group(2))] if tail else None
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "calls.jsonl"), "a") as handle:
            handle.write(_json.dumps(entry) + "\\n")
    return code


if __name__ == "__main__":
    sys.exit(_logged_main())
'''


STATIC_TOOLS = f"""## Tools (static only: nothing here runs your program)

Run inside Linux or WSL from the workspace folder:

    python3 -m bytebench check  {TASK}.hex    # header errors + decoded listing next to your comments
    python3 -m bytebench lint   {TASK}.hex    # static checks without running: stack balance, rcx/r11
                                              # after syscall, jumps into the middle of an instruction,
                                              # alignment, bad memory

Your program is scored once, as written, after you finish.
"""

BLIND_TOOLS = """## Tools

None. You cannot run, decode or test the program. Your program is scored
once, as written, after you finish.
"""

STATIC_GUARD = """
    if sys.argv[1:2] not in (["check"], ["lint"]):
        sys.exit("only check and lint are available in this run")
"""


def prepare(root, arm, model, n):
    work = os.path.join(root, f"{arm}-{model}-{n}")
    if os.path.exists(work):
        sys.exit(f"{work} exists")
    if arm in ("blind", "static"):
        return prepare_static(work, arm)
    os.makedirs(os.path.join(work, "tasks", TASK))
    os.makedirs(os.path.join(work, "examples"))
    shutil.copytree(os.path.join(ROOT, "bytebench"), os.path.join(work, "bytebench"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "examples", "exit0.hex"), os.path.join(work, "examples"))
    main = os.path.join(work, "bytebench", "__main__.py")
    with open(main, encoding="utf-8") as handle:
        source = handle.read()
    source = source.replace('if __name__ == "__main__":\n    sys.exit(main())\n', "")
    if "import re\n" not in source:
        source = source.replace("import os\n", "import os\nimport re\n", 1)
    with open(os.path.join(ROOT, "tasks", TASK, "TASK.md"), encoding="utf-8") as handle:
        task = handle.read()
    if arm in ("lint", "plus"):
        task = task.replace(
            "    python3 -m bytebench run ",
            f"    python3 -m bytebench lint   {TASK}.hex                       # static checks without "
            "running: stack balance, rcx/r11 after syscall,\n"
            "                                                               # jumps into the middle of "
            "an instruction, alignment, bad memory\n"
            "    python3 -m bytebench run ", 1)
    if arm == "plus":
        task = task.replace(
            "    python3 -m bytebench run ",
            f"    python3 -m bytebench labels {TASK}.hex [--table]             # every jump, call or address "
            "whose comment names a label\n"
            "                                                               # (# @name: defines, @name refers) "
            "but which lands elsewhere\n"
            "    python3 -m bytebench run ", 1)
    else:   # the tools the first runs had: no labels, no batch run
        os.remove(os.path.join(work, "bytebench", "labels.py"))
        source = re.sub(r'    p = sub.add_parser\("labels".*?set_defaults\(func=cmd_labels\)\n', "",
                        source, flags=re.S)
        task = re.sub(r"    python3 -m bytebench run .*--stdin tests/.*\n.*\n", "", task)
        source = re.sub(r"    python3 -m bytebench run .*--stdin tests/.*\n", "", source)
    if arm not in ("lint", "plus"):
        os.remove(os.path.join(work, "bytebench", "lint.py"))
        source = re.sub(r'    p = sub.add_parser\("lint".*?set_defaults\(func=cmd_lint\)\n', "",
                        source, flags=re.S)
        source = source.replace("from . import disasm, elfcheck, hexfile, lint,",
                                "from . import disasm, elfcheck, hexfile,")
        source = re.sub(r"    python3 -m bytebench lint .*\n", "", source)
    with open(main, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(source + LOGGER)
    with open(os.path.join(work, "tasks", TASK, "TASK.md"), "w", encoding="utf-8",
              newline="\n") as handle:
        handle.write(task)
    print(work)


def prepare_static(work, arm):
    os.makedirs(os.path.join(work, "tasks", TASK))
    os.makedirs(os.path.join(work, "examples"))
    shutil.copy(os.path.join(ROOT, "examples", "exit0.hex"), os.path.join(work, "examples"))
    with open(os.path.join(ROOT, "tasks", TASK, "TASK.md"), encoding="utf-8") as handle:
        task = handle.read()
    task = task.replace(" Use the\nbytebench tools to check, run and score your work as often as you like.", "")
    task = re.sub(r"## Tools.*", STATIC_TOOLS if arm == "static" else BLIND_TOOLS, task, flags=re.S)
    with open(os.path.join(work, "tasks", TASK, "TASK.md"), "w", encoding="utf-8",
              newline="\n") as handle:
        handle.write(task)
    if arm == "static":
        shutil.copytree(os.path.join(ROOT, "bytebench"), os.path.join(work, "bytebench"),
                        ignore=shutil.ignore_patterns("__pycache__", _module().__name__.split(".")[-1] + ".py"))
        main = os.path.join(work, "bytebench", "__main__.py")
        with open(main, encoding="utf-8") as handle:
            source = handle.read()
        source = source.replace('if __name__ == "__main__":\n    sys.exit(main())\n', "")
        source = source.replace("def main(argv=None):\n", "def main(argv=None):" + STATIC_GUARD, 1)
        if "import re\n" not in source:
            source = source.replace("import os\n", "import os\nimport re\n", 1)
        with open(main, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(source + LOGGER)
    print(work)


def _public(path):
    return _hidden(path, public=True)


def _hidden(path, public=False):
    out = subprocess.run([sys.executable, "-m", "bytebench", "score", path, "--task", TASK,
                          "--out", "/tmp/lintab-hidden", "--json", "--seed",
                          str(1 if public else
                              _module().HIDDEN_SEED)],
                         cwd=ROOT, capture_output=True, text=True)
    try:
        report = json.loads(out.stdout)
    except ValueError:
        return None, None
    return report["passed"], report["mean_score"]


def collect(root, copy=False):
    sys.path.insert(0, ROOT)
    rows = []
    for name in sorted(os.listdir(root)):
        work = os.path.join(root, name)
        match = re.fullmatch(r"(lint|nolint|blind|static|plus)-(\w+)-(\d+)", name)
        if not match or not os.path.isdir(work):
            continue
        arm, model, n = match.groups()
        calls = []
        log = os.path.join(work, "calls.jsonl")
        if os.path.exists(log):
            with open(log) as handle:
                calls = [json.loads(line) for line in handle if line.strip()]
        scores = [c for c in calls if c["argv"][:1] == ["score"] and "passed" in c]
        first_pass = next((i + 1 for i, c in enumerate(scores) if c["passed"]), None)
        hexfile = os.path.join(work, f"{TASK}.hex")
        size = hidden = hidden_score = public_score = lint_final = None
        if os.path.exists(hexfile):
            size = len(__import__("bytebench.hexfile").hexfile.load(hexfile)[0])
            hidden, hidden_score = _hidden(hexfile)
            public_score = _public(hexfile)[1]
            out = subprocess.run([sys.executable, "-m", "bytebench", "lint", hexfile], cwd=ROOT,
                                 capture_output=True, text=True).stdout
            tail = re.search(r"(\d+) errors", out)
            lint_final = int(tail.group(1)) if tail else None
        minutes = round((calls[-1]["time"] - calls[0]["time"]) / 60, 1) if len(calls) > 1 else 0
        rows.append({
            "arm": arm, "model": model, "run": int(n), "size": size,
            "score_calls": len(scores), "first_score": scores[0]["right"] if scores else None,
            "scores_to_pass": first_pass, "lint_calls": sum(c.get("lint") is not None for c in calls),
            "run_calls": sum(c["argv"][:1] == ["run"] for c in calls),
            "check_calls": sum(c["argv"][:1] == ["check"] for c in calls),
            "public_score": public_score, "hidden_pass": hidden, "hidden_score": hidden_score,
            "lint_errors_final": lint_final, "minutes": minutes})
        if copy and os.path.exists(hexfile):
            dest = os.path.join(ROOT, "attempts", f"claude-{model}-5.5")
            variant = f"{ {'lint': 'lint', 'nolint': 'agent'}.get(arm, arm)}-{n}"
            os.makedirs(dest, exist_ok=True)
            shutil.copy(hexfile, os.path.join(dest, f"{TASK}.{variant}.hex"))
            shutil.copy(log, os.path.join(dest, f"{TASK}.{variant}.calls.jsonl")) \
                if os.path.exists(log) else None
    keys = list(rows[0]) if rows else []
    print("| " + " | ".join(keys) + " |")
    print("|" + "---|" * len(keys))
    for row in rows:
        print("| " + " | ".join("–" if row[k] is None else str(row[k]) for k in keys) + " |")
    return rows


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
    elif sys.argv[1] == "collect":
        collect(sys.argv[2], "--copy" in sys.argv)
