"""The sound recipe, and a player for scores that uses it.

    python experiments/synth.py SCORE OUT.wav [--piano TABLES.bin]

Every number here is meant to be copied into hand-typed machine code: nothing
needs an FFT, a random reverb tail or a library. See SOUND.md.

A score is text. `tempo BEAT BPM` changes the speed from that beat on; every
other line is `BEAT INSTRUMENT LOUDNESS BEATS NOTE...` with the instruments
`piano` (from the measured tables), `pad` (the synth) and `bass` (a sine).
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instrument
from instrument import RATE, hz, midi_of

ROLL = 0.018                                      # seconds between the notes of a piano chord

# --- the pad -----------------------------------------------------------------
DETUNE = (-5.0, 5.5)                              # cents, one sawtooth a side
CEILING = 9000.0                                  # no harmonic above this: nothing can alias
PAD_TAIL, BASS_TAIL = 21_600, 14_400              # samples after the held part
DRIFT = 0.0012                                    # how far the pitch wanders


GOLDEN = 0.6180339887                             # frac(n * GOLDEN) stands in for random


def pad(number: int, f0: float, loud: float, held: int) -> np.ndarray:
    """Two detuned sawtooths built from sines, through a filter that closes.

    `number` is the note's place in the list, and `held` is in samples.
    """
    t = np.arange(held + PAD_TAIL) / RATE
    cutoff = 650 + 1700 * loud * np.exp(-t / 0.45)
    envelope = (np.clip(t / 0.012, 0, 1) * (0.55 + 0.45 * np.exp(-t / 0.9))
                * np.clip(1 - (t - held / RATE) / 0.4, 0, 1) ** 2)
    start = 2 * np.pi * (number * GOLDEN % 1)
    drift = DRIFT * np.sin(2 * np.pi * 0.7 * t + start) / (2 * np.pi * 0.7)
    out = np.zeros((2, len(t)))
    for side, cents in enumerate(DETUNE):
        phase = 2 * np.pi * f0 * 2 ** (cents / 1200) * (t + drift)
        for n in range(1, int(CEILING / f0) + 1):
            gain = 1 / n / (1 + (n * f0 / cutoff) ** 4)
            out[side] += gain * np.sin(n * phase + n * 0.3 * (n * GOLDEN % 1))
    return out * envelope * loud


def bass(f0: float, loud: float, held: int) -> np.ndarray:
    t = np.arange(held + BASS_TAIL) / RATE
    envelope = np.clip(t / 0.04, 0, 1) * np.clip(1 - (t - held / RATE) / 0.3, 0, 1) ** 2
    low = np.sin(2 * np.pi * f0 * t) * envelope * loud
    return np.stack([low, low])


# --- the room ----------------------------------------------------------------
PREDELAY = 864                                    # 18 ms
ALLPASS = ((142, 379, 107, 277), (151, 353, 113, 263))
ALLPASS_GAIN = 0.6
LINES = (3089, 3547, 4001, 4523, 4999, 5501, 6007, 6521)      # short lines ring like a pipe
LEFT = np.array([1, -1, 1, -1, 1, -1, 1, -1])
RIGHT = np.array([1, 1, -1, -1, 1, 1, -1, -1])
DAMP = 0.35                                       # share of the previous sample in the loop


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    """One pole: y += a * (x - y)."""
    a = 1 - np.exp(-2 * np.pi * cutoff / RATE)
    out, y = np.empty_like(x), 0.0
    for i, v in enumerate(x.tolist()):
        y += a * (v - y)
        out[i] = y
    return out


def allpass(x: np.ndarray, delay: int, gain: float) -> np.ndarray:
    """y[n] = -g x[n] + x[n-D] + g y[n-D]."""
    out = -gain * x
    for start in range(delay, len(x), delay):
        end = min(start + delay, len(x))
        out[start:end] += x[start - delay:end - delay] + gain * out[start - delay:end - delay]
    return out


def room(x: np.ndarray, seconds: float = 2.6, cutoff: float = 4200.0) -> np.ndarray:
    """The wet signal only: two diffusers into eight delay lines that share their output.

    `seconds` is the time to fall 60 dB. Feedback is the Householder matrix
    (each line gets itself minus a quarter of the sum of all eight).
    """
    length = x.shape[1]
    feed = []
    for side in (0, 1):
        y = lowpass(np.concatenate([np.zeros(PREDELAY), x[side]])[:length], cutoff)
        for delay in ALLPASS[side]:
            y = allpass(y, delay, ALLPASS_GAIN)
        feed.append(y)
    gains = np.array([10 ** (-3 * d / (seconds * RATE)) for d in LINES])
    store = [np.zeros(length + d) for d in LINES]          # store[i][n + d] is line i's input at n
    last = np.zeros(8)
    out = np.zeros((2, length))
    block = min(LINES)
    for start in range(0, length, block):
        end = min(start + block, length)
        read = np.stack([store[i][start:end] for i in range(8)])
        previous = np.concatenate([last[:, None], read[:, :-1]], axis=1)
        last = read[:, -1].copy()
        damped = ((1 - DAMP) * read + DAMP * previous) * gains[:, None]
        mixed = damped - damped.sum(0) / 4
        for i, d in enumerate(LINES):
            store[i][start + d:end + d] = mixed[i] + feed[i % 2][start:end]
        out[0, start:end] = LEFT @ read
        out[1, start:end] = RIGHT @ read
    return out / np.sqrt(8)


# --- the score and the mix ---------------------------------------------------
GAIN = {"piano": 1.0, "pad": 0.055, "bass": 0.05}
SEND = {"piano": 0.22, "pad": 0.2, "bass": 0.04}
ECHO_BEATS, ECHO_GAIN = 1.5, 0.25                  # the pad only, crossing sides


def read_score(text: str) -> tuple[list[tuple[float, float]], list[tuple]]:
    """(tempo changes, [(beat, instrument, loudness, beats, [midi])])."""
    tempos, events = [], []
    for number, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split()
        if not words:
            continue
        try:
            if words[0] == "tempo":
                tempos.append((float(words[1]), float(words[2])))
            else:
                if words[1] not in GAIN or len(words) < 5:
                    raise ValueError
                events.append((float(words[0]), words[1], float(words[2]), float(words[3]),
                               [midi_of(w) for w in words[4:]]))
        except (ValueError, KeyError, IndexError):
            raise ValueError(f"score line {number}: {line.strip()!r}") from None
    if not tempos or tempos[0][0] != 0:
        raise ValueError("the score must start with `tempo 0 BPM`")
    return sorted(tempos), sorted(events)


def seconds_at(tempos: list[tuple[float, float]], beat: float) -> float:
    total = 0.0
    for i, (start, bpm) in enumerate(tempos):
        stop = tempos[i + 1][0] if i + 1 < len(tempos) else beat
        total += max(0.0, min(beat, stop) - start) * 60 / bpm
    return total


def piano_note(tables: dict, at: np.ndarray, edges: np.ndarray, midi: int, loud: float,
               held: float, rng: np.random.Generator, cache: dict) -> np.ndarray:
    """The nearest measured note of the right touch, moved to pitch and damped."""
    touch = "pp" if loud < 0.5 else "mf"
    near = min((m for m, t in tables if t == touch), key=lambda m: abs(m - midi))
    if abs(near - midi) > 2:
        raise ValueError(f"no {touch} table within two semitones of note {midi}")
    length = int((held + 0.5) * RATE)
    if (midi, touch) not in cache or cache[midi, touch].shape[1] < length:
        cache[midi, touch] = instrument.render_note(tables[near, touch], at, edges, midi, length, rng)
    t = np.arange(length) / RATE
    damper = np.clip(1 - (t - held) / 0.45, 0, 1) ** 2
    # within a touch, a softer note is the same note turned down
    scale = loud / (0.35 if touch == "pp" else 0.6)
    return cache[midi, touch][:, :length] * damper * scale


KINDS = ("pad", "bass")


def note_list(score: str) -> tuple[int, list[tuple]]:
    """The synth part of a score as plain numbers, which a program can be given:
    (echo delay in samples, [(start, held, frequency, loudness, kind)])."""
    tempos, events = read_score(score)
    notes = []
    for beat, name, loud, beats, chord in events:
        if name == "piano":
            continue
        start = seconds_at(tempos, beat)
        held = seconds_at(tempos, beat + beats) - start
        for midi in chord:
            notes.append((int(start * RATE), round(held * RATE), float(np.float32(hz(midi))),
                          float(np.float32(loud)), KINDS.index(name)))
    return int(ECHO_BEATS * 60 / tempos[0][1] * RATE), notes


def add(bus: np.ndarray, first: int, sound: np.ndarray) -> None:
    count = min(bus.shape[1] - first, sound.shape[1])
    if count > 0:
        bus[:, first:first + count] += sound[:, :count]


def synth_buses(echo_delay: int, notes: list[tuple], total: int) -> dict:
    """The pad (with its echo) and the bass, each (2, total)."""
    buses = {name: np.zeros((2, total)) for name in KINDS}
    for number, (start, held, f0, loud, kind) in enumerate(notes):
        sound = pad(number, f0, loud, held) if kind == 0 else bass(f0, loud, held)
        add(buses[KINDS[kind]], start, sound)
    if 0 < echo_delay < total:
        echo = np.zeros((2, total))
        echo[0, echo_delay:] = buses["pad"][1, :-echo_delay]
        echo[1, echo_delay:] = buses["pad"][0, :-echo_delay]
        buses["pad"] += ECHO_GAIN * echo
    return buses


def mix(buses: dict, wet: bool = True) -> np.ndarray:
    dry = sum(GAIN[n] * buses[n] for n in buses)
    if not wet:
        return dry
    return dry + room(sum(GAIN[n] * SEND[n] * buses[n] for n in buses))


def render(score: str, tables_data: bytes | None = None, length: float = 64.0,
           wet: bool = True) -> np.ndarray:
    tempos, events = read_score(score)
    total = int(length * RATE)
    echo_delay, notes = note_list(score)
    buses = synth_buses(echo_delay, notes, total)
    if any(event[1] == "piano" for event in events):
        if not tables_data:
            raise ValueError("this score has a piano part: give the tables")
        tables, at, edges = instrument.unpack(tables_data)
        rng = np.random.default_rng(1)
        cache: dict = {}
        buses["piano"] = np.zeros((2, total))
        for beat, name, loud, beats, chord in events:
            if name != "piano":
                continue
            start = seconds_at(tempos, beat)
            held = seconds_at(tempos, beat + beats) - start
            for i, midi in enumerate(chord):
                sound = piano_note(tables, at, edges, midi, loud, held, rng, cache)
                add(buses["piano"], int((start + i * ROLL) * RATE), sound)
    return mix(buses, wet)


def finish(x: np.ndarray, gain: float) -> np.ndarray:
    """Level, a short fade at each end, and a soft ceiling that only touches peaks."""
    t = np.arange(x.shape[1]) / RATE
    end = x.shape[1] / RATE
    x = x * gain * np.clip(t / 0.02, 0, 1) * np.clip((end - t) / 2.0, 0, 1)
    over = np.abs(x) > 0.6
    x[over] = np.sign(x[over]) * (0.6 + 0.35 * np.tanh((np.abs(x[over]) - 0.6) / 0.35))
    return x


def save(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((np.clip(x, -1, 1).T * 32767).astype("<i2").tobytes())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("score", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--piano", type=Path, help="tables written by instrument.py")
    parser.add_argument("--length", type=float, default=64.0)
    parser.add_argument("--loudness", type=float, default=0.085, help="RMS before the ceiling")
    args = parser.parse_args(argv)
    mix = render(args.score.read_text(encoding="utf-8"),
                 args.piano.read_bytes() if args.piano else None, args.length)
    gain = args.loudness / np.sqrt((mix ** 2).mean())
    out = finish(mix, gain)
    save(args.out, out)
    print(f"{args.out.name}: gain {gain:.3f}, peak {np.abs(out).max():.2f}, "
          f"{(np.abs(mix * gain) > 0.6).mean() * 100:.3f}% of samples touch the ceiling")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
