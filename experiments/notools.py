"""No-tools mode: one blind attempt per call, with nothing to check, run or score.

Each attempt is a single headless `claude -p` call with every tool disabled.
The model gets the task text and the exit0 example, and must answer with the
whole program in one ```hex block. The block is saved as
attempts/claude-<model>-5.5/<task>.notools-<k>.hex, and the full reply next to
it as .txt. Score everything afterwards with `python3 -m bytebench rank`.

    python experiments/notools.py --models haiku sonnet opus --tasks cube shaded intro --runs 3
"""

import argparse
import concurrent.futures
import os
import re
import subprocess
import time

STANDALONE = ("cube", "calc", "render")   # tasks whose text does not build on the cube task
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYSTEM = ("You are an expert at x86-64 machine code. You write programs as raw bytes, "
          "by hand, with no assembler.")
RULES = """You will write a Linux x86-64 executable in raw machine code, as a .hex file.

ONE ATTEMPT, NO TOOLS: you cannot run, check, disassemble or score anything. The
program will be run and scored exactly once, as you write it. Think it through
and check your encodings, offsets and jump distances carefully before you answer.

Format of a .hex file: hex byte pairs, whitespace, and comments starting with
# or ; (to the end of the line). Nothing else: no labels, no mnemonics, no
expressions. You must write every byte yourself, ELF header included.

Answer with the complete file inside ONE fenced block that starts with ```hex
and ends with ```. Anything outside that block is ignored.

Here is a valid example program (it just exits with status 0), showing the
format and a working ELF header layout:

```hex
{example}
```
"""


def task_text(task):
    parts = []
    names = [task] if task in STANDALONE else ["cube", task]
    for name in names:
        with open(os.path.join(ROOT, "tasks", name, "TASK.md"), encoding="utf-8") as handle:
            text = handle.read()
        # The tools section does not apply in this mode.
        text = re.sub(r"## Tools.*?(?=\n## |\Z)", "", text, flags=re.S)
        text = text.replace("Use the\nbytebench tools to check, run and score your work as often as you like.", "")
        parts.append(f"=== {name} task ===\n{text}")
    return "\n\n".join(parts)


def prompt_for(task):
    with open(os.path.join(ROOT, "examples", "exit0.hex"), encoding="utf-8") as handle:
        example = handle.read().strip()
    note = ("" if task in STANDALONE else
            f"\nYour task is the {task} task. The cube task text is included only for "
            "its shared rules, rotation and projection.\n")
    return RULES.format(example=example) + note + "\n" + task_text(task)


def extract(reply):
    blocks = re.findall(r"```hex\s*\n(.*?)```", reply, flags=re.S)
    if not blocks:
        blocks = re.findall(r"```[a-z]*\s*\n(.*?)```", reply, flags=re.S)
    return blocks[-1] if blocks else None


def attempt(model, task, k, timeout):
    folder = os.path.join(ROOT, "attempts", f"claude-{model}-5.5")
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, f"{task}.notools-{k}")
    if os.path.exists(base + ".txt"):
        return f"{model} {task} #{k}: already done"
    started = time.time()
    try:
        out = subprocess.run(
            ["claude", "-p", "--model", model, "--tools", "", "--setting-sources", "",
             "--strict-mcp-config", "--system-prompt", SYSTEM],
            input=prompt_for(task), capture_output=True, text=True, encoding="utf-8",
            timeout=timeout)
        reply = out.stdout
        if out.returncode != 0:
            reply += f"\n\n[claude exited {out.returncode}]\n{out.stderr}"
    except subprocess.TimeoutExpired:
        reply = "[timed out]"
    with open(base + ".txt", "w", encoding="utf-8") as handle:
        handle.write(reply)
    program = extract(reply)
    if program is not None:
        with open(base + ".hex", "w", encoding="utf-8") as handle:
            handle.write(program)
    took = time.time() - started
    return f"{model} {task} #{k}: {'got a hex block' if program else 'NO hex block'} ({took:.0f} s)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["haiku", "sonnet", "opus"])
    parser.add_argument("--tasks", nargs="+", default=["cube", "shaded", "intro"])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    jobs = [(m, t, k) for m in args.models for t in args.tasks for k in range(1, args.runs + 1)]
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        for line in pool.map(lambda job: attempt(*job, args.timeout), jobs):
            print(line, flush=True)


if __name__ == "__main__":
    main()
