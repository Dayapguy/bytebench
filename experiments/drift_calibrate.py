"""What the drift check lets through, and what it does not.

    python experiments/drift_calibrate.py

Renders the reference with one thing changed at a time (a few minutes each, run
side by side) and compares each with the unchanged one. The stand-in program,
tests/drift_standin.rs, is the other half: a correct program must pass.
"""

from __future__ import annotations

import inspect
import multiprocessing
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import drift_check as check
import synth

SHORT_LINES = (1933, 2309, 2677, 3001, 3329, 3671, 4001, 4409)
VARIANTS = {
    "other random phases": {"GOLDEN": 0.4142135624},
    "no harmonic ceiling": {"CEILING": 20_000.0},
    "no pitch wander": {"DRIFT": 0.0},
    "detune 4 cents, not 5 to 5.5": {"DETUNE": (-4.0, 4.0)},
    "no echo": {"ECHO_GAIN": 0.0},
    "no damping in the room": {"DAMP": 0.0},
    "shorter delay lines": {"LINES": SHORT_LINES},
    "no room": {"room": lambda x: np.zeros_like(x)},
    "one note a semitone high": {"note": 40},
    "harmonic phase without its n": {"rewrite": ("n * 0.3 * (n * GOLDEN % 1)",
                                                 "0.3 * (n * GOLDEN % 1)")},
}


def one(name: str) -> tuple[str, dict]:
    score = check.SCORE.read_text(encoding="utf-8")
    changes = dict(VARIANTS[name])
    wrong = changes.pop("note", None)
    rewrite = changes.pop("rewrite", None)
    if rewrite:
        source = inspect.getsource(synth.pad)
        assert rewrite[0] in source
        exec(source.replace(*rewrite), vars(synth))
    for key, value in changes.items():
        setattr(synth, key, value)
    if wrong is not None:
        notes_of = synth.note_list

        def one_wrong(text):
            echo, notes = notes_of(text)
            start, held, f0, loud, kind = notes[wrong]
            notes[wrong] = (start, held, f0 * 2 ** (1 / 12), loud, kind)
            return echo, notes

        synth.note_list = one_wrong
    x = synth.finish(synth.render(score, length=check.LENGTH), check.GAIN)
    out = (np.clip(x, -1, 1) * 32767).astype("<i2") / 32767
    return name, check.compare(check.reference(score), out)


def main() -> int:
    check.reference(check.SCORE.read_text(encoding="utf-8"))        # render it once, first
    print(f"limits: mean {check.MEAN_DB} dB, worst second {check.WORST_DB} dB, "
          f"loudness {check.LEVEL_DB} dB, signal-to-noise {check.MIN_SNR_DB} dB")
    with multiprocessing.Pool(4, maxtasksperchild=1) as pool:
        for name, r in pool.imap(one, VARIANTS):
            print(f"{name:30s} mean {r['mean']:5.2f}  worst {r['worst']:5.2f}  "
                  f"loudness {r['level']:5.2f}  snr {r['snr']:5.1f}  "
                  f"{'pass' if r['passed'] else 'FAIL'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
