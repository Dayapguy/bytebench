"""Can the 128k reply limit be avoided? Haiku on render, bytebench tools arm.

Fixed before the first run: 5 runs with a "work in small stages" paragraph added to
the prompt, 5 with --effort low. A run stops at the first of: a reply of 127,000+
output tokens (capped), render.hex reaching 1,024 bytes (reached), 200,000 output
tokens (tokens), or the model ending its turn (ended). Success is "reached".
Baseline from the 20 earlier runs: 0 reached 1 KB before a capped reply.

    python3 experiments/rendertools.py prepare ROOT/stages tools N    # in WSL, N = 1..5
    python3 experiments/rendertools.py prepare ROOT/low tools N       # in WSL, N = 1..5
    python  experiments/captest.py ROOT                               # on Windows
"""
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rendertools as r  # noqa: E402

STAGES = ("Work in small stages. Do not work out the whole program before you start writing. "
          "First write a few hundred bytes to render.hex (headers and the first routine), run "
          "them, then add the next part. Think only about the part you are about to write.\n\n")


def size(path):
    if not os.path.exists(path):
        return 0
    total = 0
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split("#", 1)[0].split()
            if parts and all(re.fullmatch("[0-9a-fA-F]{2}", p) for p in parts):
                total += len(parts)
    return total


def replies(session):
    """message id -> (output tokens, thinking tokens) from the session transcript."""
    found = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    seen = {}
    if found:
        with open(found[0], encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("type") == "assistant":
                    message = entry["message"]
                    usage = message.get("usage") or {}
                    details = usage.get("output_tokens_details") or {}
                    seen[message.get("id")] = (usage.get("output_tokens", 0),
                                               details.get("thinking_tokens", 0),
                                               message.get("model"))
    return seen


def one(root, name):
    record = os.path.join(root, name.replace("/", "-") + ".json")
    if os.path.exists(record):
        return
    work = os.path.abspath(os.path.join(root, name))
    session = str(uuid.uuid4())
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k in keep}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    tools = "Bash,Read,Write,Edit,Glob,Grep"
    command = ["claude", "-p", "--model", "haiku", "--setting-sources", "", "--strict-mcp-config",
               "--disable-slash-commands", "--tools", tools, "--permission-mode", "acceptEdits",
               "--allowedTools", "Bash", "--output-format", "json", "--session-id", session]
    prompt = r.PROMPT.format(work=work, distro=r.DISTRO)
    if name.startswith("low/"):
        command += ["--effort", "low"]
    else:
        assert "Finish when" in prompt
        prompt = prompt.replace("Finish when", STAGES + "Finish when")
    start = time.time()
    with open(record + ".out", "w", encoding="utf-8") as out:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out,
                                   stderr=subprocess.STDOUT, cwd=work, env=env)
        process.stdin.write(prompt.encode("utf-8"))
        process.stdin.close()
        outcome = None
        while outcome is None:
            time.sleep(10)
            seen = replies(session)
            spent = sum(v[0] for v in seen.values())
            largest = max((v[0] for v in seen.values()), default=0)
            program = size(os.path.join(work, "render.hex"))
            if largest >= 127000:
                outcome = "capped"
            elif program >= 1024:
                outcome = "reached"
            elif spent >= 200000:
                outcome = "tokens"
            elif process.poll() is not None:
                outcome = "ended"
            elif time.time() - start > 3600:
                outcome = "timeout"
        if process.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            process.wait()
    seen = replies(session)
    result = {"run": name, "outcome": outcome, "session": session, "bytes": size(os.path.join(work, "render.hex")),
              "tokens": sum(v[0] for v in seen.values()), "thinking": sum(v[1] or 0 for v in seen.values()),
              "largest_reply": max((v[0] for v in seen.values()), default=0), "replies": len(seen),
              "models": sorted({v[2] for v in seen.values() if v[2]}),
              "minutes": round((time.time() - start) / 60, 1)}
    with open(record, "w", encoding="utf-8") as handle:
        json.dump(result, handle)
    print(time.strftime("%H:%M:%S"), json.dumps(result), flush=True)


def main(root):
    root = os.path.abspath(root)
    names = [f"{v}/tools-{n:02}" for n in range(1, 6) for v in ("stages", "low")]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda name: one(root, name), names))
    print(time.strftime("%H:%M:%S"), "ALL DONE", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
