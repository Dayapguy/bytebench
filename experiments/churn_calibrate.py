"""Calibrate the churn task with the stand-in (tests/churn_standin.rs).

    python3 experiments/churn_calibrate.py DIR   # in Linux; DIR holds standin-gc and standin-nogc

Expected: the collecting stand-in is right on every program under the memory
limit, within the time limit; the one that never frees is right with plenty of
memory (so the stand-in itself is correct) and fails every program under it.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bytebench import churntask, runner  # noqa: E402

PLENTY = 2 << 30
ARMS = (("collects, limited", "standin-gc", churntask.MEMORY),
        ("never frees, plenty", "standin-nogc", PLENTY),
        ("never frees, limited", "standin-nogc", churntask.MEMORY))


def main(folder):
    for label, name, memory in ARMS:
        with open(os.path.join(folder, name), "rb") as handle:
            data = handle.read()
        for seed in (churntask.PUBLIC_SEED, churntask.HIDDEN_SEED):
            print(f"== {label}, seed {seed}", flush=True)
            for group, program, lines in churntask.build(seed):
                start = time.time()
                result = runner.run(data, timeout=60, stdin=program.encode(), memory=memory)
                right = result["stdout"].decode("latin-1").split("\n")[:-1] == lines
                status = result["signal"] or f"exit {result['exit_code']}"
                print(f"  {group:10} {status:8} right={right}  {time.time() - start:.2f} s",
                      flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
