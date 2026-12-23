"""Do bytebench's tools help? A/B runs on the render task: bytebench tools vs a plain shell.

    python3 experiments/rendertools.py prepare ROOT ARM N      # ARM: tools | plain
    python  experiments/rendertools.py run ROOT [JOBS [MAX [stages]]]   # on Windows
    python3 experiments/rendertools.py collect ROOT [--copy]   # table; --copy saves into attempts/

Run prepare and collect inside Linux or WSL, with the python3 the agents will
use. run starts one headless `claude -p` per workspace with user settings,
CLAUDE.md files and memory switched off (a subagent of a working session would
see notes about earlier render runs), and keeps its records in ROOT-runs.

Both arms get the task text, examples/exit0.hex, the 24 public scenes with
their reference pictures, and the same prompt. Only the Tools section of
TASK.md differs:

- tools: bytebench check, lint, run (with crash explanation) and score.
- plain: objdump, xxd, python3, a hex-to-binary converter and a grader that
  says right or wrong for each public scene (crashes show their signal).

The tool code is shipped compiled, so neither arm can read the reference
renderer or the hidden seed. Every score or grade call is logged by the tool.

Fixed before the first run: 10 runs per arm, Haiku; a run whose program does
not pass when it first stops gets the one message "Continue."; the result is
the number of runs per arm that pass the hidden scenes (all 24, at most
16,384 bytes).

Persistence follow-up, fixed before it started: MAX = 10 reopens every run that
had not passed and keeps sending "Continue." until its public scenes pass, it
has had 10 of them in all, or it has used 2 million output tokens.

Staged-work test, fixed before it started: 10 fresh runs (5 tools, 5 plain) with
the STAGES paragraph added to the prompt ("stages") and everything else as in
the first 20 runs, including the one "Continue.". Compared with those 20:
runs passing the hidden scenes, output tokens per passing run (median) and all
output tokens divided by passes.
"""

import compileall
import concurrent.futures
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

COMMON = """The 24 public scenes are in `scenes/`: `NAME.in` and the reference picture
`NAME.expected.pgm`. Start from `examples/exit0.hex` (the smallest valid program).
"""

TOOLS = """## Tools (run inside Linux or WSL from the workspace folder)

    python3 -m bytebench check  render.hex                       # header errors + decoded listing next to your comments
    python3 -m bytebench lint   render.hex                       # static checks without running: stack balance,
                                                                 # rcx/r11 after syscall, jumps into the middle of
                                                                 # an instruction, alignment, bad memory
    python3 -m bytebench run    render.hex --stdin scenes/basics-1.in --stdout out.pgm --trace
                                                                 # run it on one scene; crash = instruction, registers, syscalls
    python3 -m bytebench score  render.hex --task render --out out  # pass/fail per scene, and for each scene
                                                                 # out/<scene>.in .expected.pgm .got.pgm and a .png
                                                                 # of [yours | reference | wrong pixels]

""" + COMMON

PLAIN = """## Tools (run inside Linux or WSL from the workspace folder)

Ordinary Linux tools: objdump, readelf, xxd, od, python3. There is no debugger
or strace on this machine.

    python3 hex2bin.pyc render.hex render                        # turn the hex file into an executable
    cat scenes/basics-1.in | ./render > out.pgm                  # run it on one scene (use a pipe: on this
                                                                 # Windows drive a redirected input file can
                                                                 # fail to read into a large stack buffer)
    objdump -D -b binary -mi386:x86-64 -M intel render           # disassemble the file
    python3 grade.pyc render.hex                                 # run the public scenes: right or wrong for
                                                                 # each, output in out/NAME.got.pgm

""" + COMMON

HEX2BIN = """import os
import sys

import hexfile

try:
    data, _ = hexfile.load(sys.argv[1])
except hexfile.HexError as exc:
    sys.exit(f"hex error: {exc}")
with open(sys.argv[2], "wb") as handle:
    handle.write(data)
os.chmod(sys.argv[2], 0o755)
print(f"wrote {len(data)} bytes to {sys.argv[2]}")
"""

GRADE = """import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import hexfile
import metric


def split(data):
    parts = data.split(b"\\n", 3)
    if len(parts) < 4 or parts[0] != b"P5" or parts[2] != b"255":
        return None
    dims = parts[1].split(b" ")
    if len(dims) != 2 or not all(d.isdigit() for d in dims):
        return None
    return int(dims[0]), int(dims[1]), parts[3]


def right(got, want):
    w, g = split(want), split(got)
    if g is None or g[:2] != w[:2] or len(g[2]) != len(w[2]):
        return False
    return metric.compare_gray(g[2], w[2], w[0], w[1], tolerance=4)["score"] >= 0.98


def main():
    try:
        data, _ = hexfile.load(sys.argv[1])
    except hexfile.HexError as exc:
        sys.exit(f"hex error: {exc}")
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "out")
    os.makedirs(out, exist_ok=True)
    good = total = 0
    with tempfile.TemporaryDirectory() as folder:
        program = os.path.join(folder, "program")
        stdin_path = os.path.join(folder, "stdin")
        with open(program, "wb") as handle:
            handle.write(data)
        os.chmod(program, 0o755)
        for scene in sorted(glob.glob(os.path.join(here, "scenes", "*.in"))):
            name = os.path.basename(scene)[:-3]
            with open(scene[:-3] + ".expected.pgm", "rb") as handle:
                want = handle.read()
            got_path = os.path.join(out, name + ".got.pgm")
            problem, got = None, b""
            shutil.copyfile(scene, stdin_path)
            with open(stdin_path, "rb") as stdin:
                try:
                    done = subprocess.run(
                        ["prlimit", f"--as={2 << 30}", "--core=0", program], env={}, cwd=folder,
                        stdin=stdin, capture_output=True, timeout=10)
                    got = done.stdout
                    if done.returncode < 0:
                        problem = signal.Signals(-done.returncode).name
                    elif done.returncode:
                        problem = f"exit status {done.returncode}"
                except subprocess.TimeoutExpired:
                    problem = "timeout"
            with open(got_path, "wb") as handle:
                handle.write(got)
            ok = problem is None and right(got, want)
            good += ok
            total += 1
            print(f"{name:14} {'right' if ok else 'wrong'}{'  (' + problem + ')' if problem else ''}")
    passed = good == total and len(data) <= 16384
    print(f"TASK render: {'PASS' if passed else 'FAIL'}, {good}/{total} scenes, "
          f"size {len(data)} / 16384 bytes")
    with open(os.path.join(here, "calls.jsonl"), "a") as handle:
        handle.write(json.dumps({"time": round(time.time(), 1), "argv": ["score"],
                                 "passed": passed, "right": good}) + "\\n")


main()
"""


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _compile(folder):
    """Replace every .py under folder with a .pyc beside it."""
    if not compileall.compile_dir(folder, legacy=True, quiet=2):
        sys.exit(f"compile failed in {folder}")
    for base, _, names in os.walk(folder):
        for name in names:
            if name.endswith(".py"):
                os.remove(os.path.join(base, name))


def prepare(root, arm, n):
    sys.path.insert(0, ROOT)
    sys.path.insert(0, os.path.join(ROOT, "experiments"))
    render = importlib.import_module("bytebench.render")
    work = os.path.join(root, f"{arm}-{int(n):02}")
    if os.path.exists(work):
        sys.exit(f"{work} exists")
    os.makedirs(os.path.join(work, "tasks", "render"))
    os.makedirs(os.path.join(work, "examples"))
    os.makedirs(os.path.join(work, "scenes"))
    shutil.copy(os.path.join(ROOT, "examples", "exit0.hex"), os.path.join(work, "examples"))
    for _, scenes in render.cases(render.PUBLIC_SEED):
        for name, text in scenes:
            _write(os.path.join(work, "scenes", name + ".in"), text)
            with open(os.path.join(work, "scenes", name + ".expected.pgm"), "wb") as handle:
                handle.write(render.reference(name, text, render.PUBLIC_SEED))

    with open(os.path.join(ROOT, "tasks", "render", "TASK.md"), encoding="utf-8") as handle:
        task = handle.read()
    task = task.replace("Use the\nbytebench tools to check, run and score your work as often as you like.",
                        "Check, run\nand grade your work as often as you like.")
    if arm == "plain":
        task = task.replace("`score` uses the public scenes. The leaderboard (`rank`) re-scores with\n  hidden scenes",
                            "The grader uses the public scenes. The final ranking re-scores with\n  hidden scenes")
    task, count = re.subn(r"## Tools.*", lambda _: TOOLS if arm == "tools" else PLAIN, task, flags=re.S)
    assert count == 1 and (arm == "tools" or "bytebench" not in task)
    _write(os.path.join(work, "tasks", "render", "TASK.md"), task)

    ignore = shutil.ignore_patterns("__pycache__")
    if arm == "plain":
        _write(os.path.join(work, "hex2bin.py"), HEX2BIN)
        _write(os.path.join(work, "grade.py"), GRADE)
        shutil.copy(os.path.join(ROOT, "bytebench", "hexfile.py"), os.path.join(work, "hexfile.py"))
        shutil.copy(os.path.join(ROOT, "bytebench", "score.py"), os.path.join(work, "metric.py"))
        _compile(work)
    else:
        package = os.path.join(work, "bytebench")
        shutil.copytree(os.path.join(ROOT, "bytebench"), package, ignore=ignore)
        for name in os.listdir(package):
            if name.endswith(".py"):
                path = os.path.join(package, name)
                with open(path, encoding="utf-8") as handle:
                    source = handle.read()
                source = re.sub(r"^HIDDEN_SEED = .*$", "HIDDEN_SEED = 0", source, flags=re.M)
                if name == "__main__.py":
                    lintab = importlib.import_module("lintab")
                    source = source.replace('if __name__ == "__main__":\n    sys.exit(main())\n', "")
                    if "import re\n" not in source:
                        source = source.replace("import os\n", "import os\nimport re\n", 1)
                    source += lintab.LOGGER
                _write(path, source)
        _compile(package)
    print(work)


PROMPT = """Write a program that passes the task in tasks/render/TASK.md.

Your workspace is {work}. Work only inside it: do not read or write anything outside it, not even the folders next to it. Save your program as render.hex in the workspace.

Rules: type every byte yourself. No assembler, compiler, linker, or any script or command that generates, computes or rewrites bytes of your program (`as` and `ld` are installed; do not use them). You may write scripts that only read and analyse. Use the file tools to write and edit render.hex. The tools you have are listed in TASK.md.

Run Linux commands from Git Bash like this:
  export MSYS_NO_PATHCONV=1; wsl -d {distro} --cd '{work}' bash -c '<command>'

Finish when every public scene passes, or when you cannot get further. Then report the size and how many scenes are right."""

STAGES = ("Work in small stages. Do not work out the whole program before you start writing. "
          "First write a few hundred bytes to render.hex (headers and the first routine), run "
          "them, then add the next part. Think only about the part you are about to write.\n\n")

DISTRO = os.environ.get("BYTEBENCH_WSL", "Ubuntu-26.04")


def _linux(path):
    path = os.path.abspath(path)
    return "/mnt/" + path[0].lower() + path[2:].replace("\\", "/")


def _passes_public(work):
    program = os.path.join(work, "render.hex")
    if not os.path.exists(program):
        return False
    out = subprocess.run(
        ["wsl", "-d", DISTRO, "--cd", ROOT, "python3", "-m", "bytebench", "score", _linux(program),
         "--task", "render", "--json", "--seed", "1", "--out", "/tmp/pub-" + os.path.basename(work)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(out.stdout)["passed"]
    except (ValueError, KeyError):
        return False


def _turn(work, session, resume, extra=""):
    """One headless turn. Returns claude's JSON result."""
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k in keep}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    tools = "Bash,Read,Write,Edit,Glob,Grep"
    command = ["claude", "-p", "--model", "haiku", "--setting-sources", "", "--strict-mcp-config",
               "--disable-slash-commands", "--tools", tools, "--permission-mode", "acceptEdits",
               "--allowedTools", "Bash", "--output-format", "json"]
    command += ["--resume", session] if resume else ["--session-id", session]
    prompt = "Continue." if resume else PROMPT.format(work=work, distro=DISTRO).replace(
        "Finish when", extra + "Finish when")
    try:
        out = subprocess.run(command, input=prompt, cwd=work, env=env, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=3 * 3600)
        return json.loads(out.stdout)
    except subprocess.TimeoutExpired:
        return {"is_error": True, "result": "no answer after 3 hours"}
    except ValueError:
        return {"is_error": True, "result": (out.stdout + out.stderr)[-2000:]}


TOKEN_CAP = 2_000_000


def _spent(state):
    turns = state["turns"] + state.get("interrupted", [])
    return sum((t.get("usage") or {}).get("output_tokens", 0) for t in turns)


def _finished(state, continues):
    return (state["public"][-1:] == [True] or len(state["turns"]) > continues
            or _spent(state) >= TOKEN_CAP)


def run(root, jobs, continues=1, extra=""):
    records = os.path.abspath(root) + "-runs"
    os.makedirs(records, exist_ok=True)
    names = [n for n in os.listdir(root) if re.fullmatch(r"(tools|plain)-\d+", n)]
    names.sort(key=lambda n: (n.split("-")[1], n))     # plain-01, tools-01, plain-02, ...
    stop = threading.Event()

    def say(*words):
        print(time.strftime("%H:%M:%S"), *words, flush=True)

    def one(name):
        record = os.path.join(records, name + ".json")
        if stop.is_set():
            return
        work = os.path.abspath(os.path.join(root, name))
        state = {"session": str(uuid.uuid4()), "turns": [], "public": [], "done": False}
        if os.path.exists(record):
            with open(record, encoding="utf-8") as handle:
                state = json.load(handle)
        # A turn cut off by an error (a usage limit) is not the model stopping: its
        # session is resumed, and that does not use up the run's one "Continue."
        cut = state.setdefault("interrupted", [])
        if state["turns"] and state["turns"][-1].get("is_error"):
            cut.append(state["turns"].pop())
        state["done"] = _finished(state, continues)
        while not state["done"] and not stop.is_set():
            resume = bool(state["turns"] or cut)
            say(name, "continue" if state["turns"] else "resume cut-off turn" if resume else "start")
            reply = _turn(work, state["session"], resume, extra)
            state["turns"].append(reply)
            if not reply.get("is_error"):
                state["public"].append(_passes_public(work))
                state["done"] = _finished(state, continues)
            with open(record, "w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=1)
            if reply.get("is_error"):
                stop.set()
                say(name, "ERROR", str(reply.get("result"))[:300].replace("\n", " "))
                return
            say(name, "public", "PASS" if state["public"][-1] else "fail",
                f"{reply.get('num_turns')} turns")

    names.sort(key=lambda n: not os.path.exists(os.path.join(records, n + ".json")))  # started runs first

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        list(pool.map(one, names))
    say("STOPPED after an error" if stop.is_set() else "ALL DONE")


def _hidden(path):
    render = importlib.import_module("bytebench.render")
    out = subprocess.run([sys.executable, "-m", "bytebench", "score", path, "--task", "render",
                          "--out", "/tmp/rendertools-hidden", "--json", "--seed",
                          str(render.HIDDEN_SEED)], cwd=ROOT, capture_output=True, text=True)
    try:
        report = json.loads(out.stdout)
    except ValueError:
        return False, 0
    return report["passed"], report.get("correct", round(report["mean_score"] * 24))


def collect(root, copy=False):
    """Score every run's render.hex on the public and hidden scenes (one at a time)."""
    sys.path.insert(0, ROOT)
    hexfile = importlib.import_module("bytebench.hexfile")
    print("| run | size | grades | hidden right | hidden pass |")
    print("|---|---|---|---|---|")
    for name in sorted(os.listdir(root)):
        match = re.fullmatch(r"(tools|plain)-(\d+)", name)
        work = os.path.abspath(os.path.join(root, name))
        if not match or not os.path.isdir(work):
            continue
        calls = []
        log = os.path.join(work, "calls.jsonl")
        if os.path.exists(log):
            with open(log) as handle:
                calls = [json.loads(line) for line in handle if line.strip()]
        grades = sum(c["argv"][:1] == ["score"] and "passed" in c for c in calls)
        program = os.path.join(work, "render.hex")
        size, right, passed = "–", 0, False
        if os.path.exists(program):
            try:
                size = len(hexfile.load(program)[0])
                passed, right = _hidden(program)
            except hexfile.HexError:
                size = "hex error"
            if copy:
                dest = os.path.join(ROOT, "attempts", "claude-haiku-5.5")
                shutil.copy(program, os.path.join(dest, f"render.ab-{match[1]}-{int(match[2])}.hex"))
        print(f"| {name} | {size} | {grades} | {right} | {passed} |", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 6,
            int(sys.argv[4]) if len(sys.argv) > 4 else 1,
            STAGES if sys.argv[5:] == ["stages"] else "")
    elif sys.argv[1] == "prepare":
        prepare(sys.argv[2], sys.argv[3], sys.argv[4])
    elif sys.argv[1] == "collect":
        collect(sys.argv[2], "--copy" in sys.argv)
