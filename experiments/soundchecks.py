"""Three checks on a synth recipe, each with cases it must pass and must fail.

    python experiments/soundchecks.py          # print the calibration table

`grit`      harsh distortion and aliasing: energy of a played chord that is not
            on any harmonic of its notes.
`ringing`   metallic reverb: how far single resonances stick out of the tail.
`density`   grainy, fluttering reverb: whether the echoes are dense like a room.

Clicks and clipping are in `bytebench/sound.py`, which also reads a program's
own output.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import synth
from instrument import RATE, hz

# Where each check draws its line; see `calibration` for what lies on each side.
GRIT_LIMIT = -50.0        # dB
RINGING_LIMIT = 14.0      # dB
DENSITY_LIMIT = 0.85      # of a Gaussian's


def grit(x: np.ndarray, frequencies: list[float], width: float = 0.012) -> float:
    """Energy away from every harmonic of `frequencies`, in dB of the whole.

    "Away" is more than `width` of the harmonic's frequency or 8 Hz, which
    leaves room for detuning and drift.
    """
    x = np.atleast_2d(x)
    x = x[:, int(0.05 * RATE):int(0.9 * RATE)]
    power = (np.abs(np.fft.rfft(x * np.hanning(x.shape[1]), 1 << 18)) ** 2).sum(0)
    f = np.fft.rfftfreq(1 << 18, 1 / RATE)
    near = f < 20
    for base in frequencies:
        for n in range(1, int(RATE / 2 / base) + 1):
            near |= np.abs(f - n * base) <= max(8.0, width * min(n, 8) * base / 4)
    return float(10 * np.log10(power[~near].sum() / power.sum() + 1e-20))


def tail(response: np.ndarray, start: float = 0.3, seconds: float = 1.0) -> np.ndarray:
    """A stretch of an impulse response with its decay taken out."""
    x = np.atleast_2d(response)[0][int(start * RATE):int((start + seconds) * RATE)].copy()
    blocks = x[: len(x) // 480 * 480].reshape(-1, 480)
    level = np.log(np.sqrt((blocks ** 2).mean(1)) + 1e-12)
    slope = np.polyfit(np.arange(len(level)) * 480, level, 1)[0]
    return x * np.exp(-min(slope, 0) * np.arange(len(x)))


def ringing(response: np.ndarray) -> float:
    """99.5th percentile over median of the tail's spectrum, 200 Hz to 3 kHz, in dB.

    Noise gives about 9. A few resonances that ring on give far more.
    """
    x = tail(response)
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    band = power[(f >= 200) & (f < 3000)]
    return float(10 * np.log10(np.percentile(band, 99.5) / (np.median(band) + 1e-30)))


def density(response: np.ndarray) -> float:
    """Share of samples beyond one standard deviation in 20 ms windows, over a Gaussian's."""
    x = tail(response, 0.1, 0.6)
    window = int(0.02 * RATE)
    blocks = x[: len(x) // window * window].reshape(-1, window)
    spread = blocks.std(1, keepdims=True) + 1e-20
    return float((np.abs(blocks) > spread).mean() / 0.3173)


def impulse(seconds: float = 2.0) -> np.ndarray:
    x = np.zeros((2, int(seconds * RATE)))
    x[:, 0] = 1.0
    return x


# --- what each check is calibrated on ----------------------------------------
def noise_room(seconds: float = 2.6) -> np.ndarray:
    t = np.arange(2 * RATE) / RATE
    return np.random.default_rng(3).standard_normal(len(t)) * 10 ** (-3 * t / seconds)


def combs(delays: tuple[int, ...], seconds: float = 2.6) -> np.ndarray:
    """Parallel feedback delays, the textbook cheap reverb."""
    out = np.zeros(2 * RATE)
    for d in delays:
        g = 10 ** (-3 * d / (seconds * RATE))
        for k, n in enumerate(range(0, len(out), d)):
            out[n] += g ** k
    return out


def chord(kind: str) -> tuple[np.ndarray, list[float]]:
    """A fifth played by the recipe, or by three ways of getting it wrong."""
    notes = (69, 76)
    frequencies = [hz(m) * 2 ** (c / 1200) for m in notes for c in synth.DETUNE]
    good = sum(synth.pad(i, hz(m), 0.7, RATE) for i, m in enumerate(notes))
    if kind == "recipe":
        return good, frequencies
    if kind == "overdriven":
        return np.tanh(2.5 * good), frequencies
    if kind == "8-bit":
        peak = np.abs(good).max()
        return np.round(good / peak * 127) / 127, frequencies
    t = np.arange(int(1.45 * RATE)) / RATE                  # textbook sawtooth: it aliases
    naive = sum(2 * ((hz(m * 1) * t) % 1) - 1 for m in notes)
    return np.stack([naive, naive]), [hz(m) for m in notes]


def calibration() -> dict:
    return {
        "grit": {kind: grit(*chord(kind)) for kind in ("recipe", "naive saw", "overdriven", "8-bit")},
        "rooms": {
            name: (ringing(r), density(r))
            for name, r in (
                ("noise tail (the accepted clip)", noise_room()),
                ("recipe", synth.room(impulse())),
                ("four combs", combs((1557, 1617, 1491, 1422))),
                ("one comb", combs((2205,))),
                ("eight short lines", combs((421, 463, 523, 587, 641, 701, 769, 839))),
            )
        },
    }


def main() -> int:
    result = calibration()
    print(f"grit of a chord, dB (limit {GRIT_LIMIT})")
    for name, value in result["grit"].items():
        print(f"  {name:32s} {value:7.1f}")
    print(f"rooms: ringing dB (limit {RINGING_LIMIT}), density (limit {DENSITY_LIMIT})")
    for name, (ring, dense) in result["rooms"].items():
        print(f"  {name:32s} {ring:7.1f} {dense:6.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
