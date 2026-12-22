"""Time programs: CPU time on the inputs the hidden scoring uses, best of several runs.

Only programs that already pass are worth timing, so a fast wrong program never
ranks. A time is the sum over the task's inputs (one empty input for a picture
task) of the fastest of `runs` runs, in user plus system CPU seconds. Output
goes to /dev/null, so a slow pipe does not count against the program.
"""

import os
import resource
import shutil
import tempfile


def inputs(task, module=None):
    """The stdin of every run that makes up one timing of a task."""
    if task.get("kind") != "io":
        return [b""]
    out = []
    for _, items in module.cases(module.HIDDEN_SEED):
        if items and isinstance(items[0], tuple):       # render: (scene name, scene text)
            out += [text.encode() for _, text in items]
        else:                                           # lines of one input
            out.append("".join(line + "\n" for line in items).encode())
    return out


def _once(path, stdin_path, cpu_limit, memory):
    """(CPU seconds, exited with status 0) for one run."""
    pid = os.fork()
    if pid == 0:  # child
        try:
            os.dup2(os.open(stdin_path, os.O_RDONLY), 0)
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, 1)
            os.dup2(null, 2)
            os.chdir(os.path.dirname(path))
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            os.execve(path, [path], {})
        finally:
            os._exit(127)
    _, status, usage = os.wait4(pid, 0)
    clean = os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
    return usage.ru_utime + usage.ru_stime, clean


def measure(data, stdins, runs=5, cpu_limit=20, memory=2 << 30):
    """CPU seconds to get through all the inputs, or None if a run does not exit 0."""
    workdir = tempfile.mkdtemp(prefix="bytebench-speed-")
    try:
        path = os.path.join(workdir, "prog")
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, 0o700)
        total = 0.0
        for number, stdin in enumerate(stdins):
            stdin_path = os.path.join(workdir, f"stdin{number}")
            with open(stdin_path, "wb") as handle:
                handle.write(stdin)
            times = []
            for _ in range(runs):
                seconds, clean = _once(path, stdin_path, cpu_limit, memory)
                if not clean:
                    return None
                times.append(seconds)
            total += min(times)
        return total
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def show(seconds):
    """A time for a table: milliseconds below a second."""
    if seconds is None:
        return "–"
    if seconds >= 1:
        return f"{seconds:.2f} s"
    return f"{seconds * 1000:.1f} ms"
