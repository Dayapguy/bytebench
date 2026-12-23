"""Turn recorded notes into small tables a hand-typed program can carry.

    python experiments/instrument.py NOTES_DIR OUT.bin [--times 20] [--bands 9]

NOTES_DIR holds WAV files named `touch.Note.wav` (`pp.D4.wav`, `mf.Bb2.wav`),
48 kHz. The piano tables in this repo come from the University of Iowa Musical
Instrument Samples (theremin.music.uiowa.edu), which are free to use.

A note is stored as its partials (a sine each: frequency, side balance, loudness
over time) plus the loudness over time of the noise in a few frequency bands,
which is the hammer and the soundboard. `distance` says how far a rebuilt note
is from the recording; `experiments/synth.py` plays music from the tables.

Table file, little-endian:

    b"INST", u8 notes, u8 T (time points), u8 B (noise bands), u8 0
    T u16: the time points, milliseconds
    B+1 u16: the band edges, Hz
    per note: u8 midi, u8 touch (0 pp, 1 mf), u8 partials P, u8 0
      P times: u16 frequency in fifths of a hertz, u8 balance (0 left, 255 right),
               T u8 loudness in half decibels below full scale
      B times: T u8 noise loudness, same unit (255 is silence)
"""

from __future__ import annotations

import argparse
import struct
import sys
import wave
from pathlib import Path

import numpy as np

RATE = 48_000
TOUCHES = ("pp", "mf")
STEPS = {"C": 0, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "Gb": 6, "G": 7,
         "Ab": 8, "A": 9, "Bb": 10, "B": 11}
FRAME, HOP = 2048, 512


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def midi_of(name: str) -> int:
    """'Bb2' -> 46."""
    return STEPS[name[:-1]] + 12 * (int(name[-1]) + 1)


def time_points(count: int, last: float = 8.0) -> np.ndarray:
    """Dense at the strike, sparse in the tail."""
    head = [0.0, 0.008, 0.02, 0.04]
    return np.concatenate([head, np.geomspace(0.07, last, count - len(head))])


def band_edges(count: int) -> np.ndarray:
    return np.concatenate([[0], np.round(np.geomspace(100, 12_000, count - 1)), [24_000]])


def onset_of(x: np.ndarray) -> int:
    """The sample where the note starts. A soft take has several percent of its peak in
    noise before the key is struck, so look for the first clearly loud 2 ms and walk back
    to the last quiet ones before it."""
    step = RATE // 500
    loud = np.abs(x).max(0)
    env = loud[: len(loud) // step * step].reshape(-1, step).max(1)
    hit = int(np.argmax(env > 0.3 * env.max()))
    quiet = np.flatnonzero(env[:hit] < 0.1 * env.max())
    start = int(quiet[-1]) + 1 if len(quiet) else 0
    return max(0, start * step - int(0.004 * RATE))


def load(path: Path, seconds: float = 8.5) -> tuple[np.ndarray, np.ndarray]:
    """(the note from its first sound as (2, samples), the hiss level before it)."""
    with wave.open(str(path)) as handle:
        if handle.getframerate() != RATE or handle.getsampwidth() != 2:
            raise ValueError(f"{path.name}: want 16-bit {RATE} Hz")
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
        x = data.reshape(-1, handle.getnchannels()).T / 32768.0
    if len(x) == 1:
        x = np.concatenate([x, x])
    onset = onset_of(x)
    # hiss: the quietest tenth-second anywhere in the file
    step = RATE // 10
    blocks = x[:, : x.shape[1] // step * step].reshape(2, -1, step)
    power = (blocks ** 2).mean((0, 2))
    live = power[power > 0]
    quiet = blocks[:, int(np.flatnonzero(power == live.min())[0])] if len(live) else blocks[:, 0]
    x = x[:, onset:onset + int(seconds * RATE)].copy()
    x[:, :48] *= np.linspace(0, 1, 48)
    return x, quiet


def partial_frequencies(x: np.ndarray, midi: int, floor: float = 1e-3) -> list[float]:
    """The peaks near each multiple of the note, following the string's stretch."""
    f0 = hz(midi)
    size = 1 << 19
    head = x.mean(0)[: int(1.2 * RATE)]
    spectrum = np.abs(np.fft.rfft(head * np.hanning(len(head)), size))
    bin_hz = RATE / size
    found, stretch = [], 1.0
    for n in range(1, 60):
        expected = n * f0 * stretch
        if expected > 11_000:
            break
        reach = min(0.35 * f0, 0.012 * expected + 2)
        low, high = int((expected - reach) / bin_hz), int((expected + reach) / bin_hz) + 1
        k = low + int(np.argmax(spectrum[low:high]))
        if spectrum[k] > spectrum.max() * floor:
            stretch = k * bin_hz / (n * f0)
            found.append(k * bin_hz)
    return found


def envelopes(x: np.ndarray, frequencies: list[float], midi: int, at: np.ndarray) -> np.ndarray:
    """Loudness of each partial on each side at the times `at`: (P, 2, T)."""
    f0 = hz(midi)
    length = x.shape[1]
    window = np.hanning(int(max(0.025, 4 / f0) * RATE) | 1)
    window /= window.sum()
    size = 1 << int(np.ceil(np.log2(length + len(window))))
    reply = np.fft.fft(window, size)
    t = np.arange(length) / RATE
    index = np.minimum((at * RATE).astype(int), length - 1)
    out = np.zeros((len(frequencies), 2, len(at)))
    for p, f in enumerate(frequencies):
        turn = np.exp(-2j * np.pi * f * t)
        for side in (0, 1):
            smooth = np.fft.ifft(np.fft.fft(x[side] * turn, size) * reply)
            out[p, side] = 2 * np.abs(smooth[len(window) // 2 + index])
    return out


def stft(v: np.ndarray) -> np.ndarray:
    padded = np.concatenate([np.zeros(FRAME // 2), v, np.zeros(FRAME)])
    frames = np.lib.stride_tricks.sliding_window_view(padded, FRAME)[::HOP]
    return np.fft.rfft(frames * np.hanning(FRAME), axis=1)


def band_power(v: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Median power per band and frame (the median ignores the peaks): (frames, B)."""
    power = np.abs(stft(v)) ** 2
    freqs = np.fft.rfftfreq(FRAME, 1 / RATE)
    return np.stack([np.median(power[:, (freqs >= lo) & (freqs < hi)], axis=1)
                     for lo, hi in zip(edges[:-1], edges[1:])], axis=1)


def noise_reference(edges: np.ndarray) -> np.ndarray:
    """Band power of the unit white noise that `noise` shapes."""
    white = np.random.default_rng(0).standard_normal(RATE)
    return band_power(white, edges)[4:-8].mean(0)


def noise(rng: np.random.Generator, gains: np.ndarray, at: np.ndarray,
          edges: np.ndarray, length: int) -> np.ndarray:
    """White noise whose level in each band follows `gains` (B, T)."""
    white = stft(rng.standard_normal(length))
    frame_times = np.arange(len(white)) * HOP / RATE
    freqs = np.fft.rfftfreq(FRAME, 1 / RATE)
    shape = np.zeros((len(white), len(freqs)))
    for b, (lo, hi) in enumerate(zip(edges[:-1], edges[1:])):
        shape[:, (freqs >= lo) & (freqs < hi)] = np.interp(frame_times, at, gains[b])[:, None]
    frames = np.fft.irfft(white * shape, FRAME, axis=1) * np.hanning(FRAME)
    out = np.zeros(len(frames) * HOP + FRAME)
    for i, frame in enumerate(frames):
        out[i * HOP:i * HOP + FRAME] += frame
    return out[FRAME // 2:FRAME // 2 + length] / 1.5


def to_bytes(levels: np.ndarray) -> np.ndarray:
    return np.clip(np.round(-40 * np.log10(levels + 1e-12)), 0, 255).astype(np.uint8)


def from_bytes(packed: np.ndarray) -> np.ndarray:
    return np.where(packed == 255, 0.0, 10 ** (-packed.astype(float) / 40))


def sines(table: dict, at: np.ndarray, length: int, rng: np.random.Generator,
          ratio: float = 1.0) -> np.ndarray:
    """The partials of a table, (2, length), frequencies scaled by `ratio`."""
    t = np.arange(length) / RATE
    out = np.zeros((2, length))
    for f, balance, packed in zip(table["frequency"], table["balance"], table["levels"]):
        if f * ratio > RATE * 0.45:
            continue
        levels = from_bytes(packed)
        log = np.log(levels + 1e-9)
        envelope = np.interp(t, at, log)
        # past the last point the note keeps fading at its last rate, never rising
        slope = min(0.0, (log[-1] - log[-3]) / (at[-1] - at[-3]))
        envelope = np.exp(envelope + slope * np.maximum(t - at[-1], 0))
        angle = 2 * np.pi * f * ratio * t + rng.uniform(0, 2 * np.pi)
        wave_ = envelope * np.sin(angle)
        right = balance / 255
        out[0] += wave_ * np.sqrt(2) * np.cos(right * np.pi / 2)
        out[1] += wave_ * np.sqrt(2) * np.sin(right * np.pi / 2)
    return out * np.clip(t / 0.003, 0, 1)


def render_note(table: dict, at: np.ndarray, edges: np.ndarray, midi: float,
                length: int, rng: np.random.Generator) -> np.ndarray:
    """A note from a table, moved to the pitch `midi`."""
    out = sines(table, at, length, rng, hz(midi) / hz(table["midi"]))
    gains = from_bytes(table["noise"])
    ramp = np.clip(np.arange(length) / (0.003 * RATE), 0, 1)        # or the noise clicks
    for side in (0, 1):
        out[side] += noise(rng, gains, at, edges, length) * ramp
    return out


def measure(x: np.ndarray, hiss: np.ndarray, midi: int, at: np.ndarray,
            edges: np.ndarray, floor: float = 1e-3) -> dict:
    frequencies = partial_frequencies(x, midi, floor)
    levels = envelopes(x, frequencies, midi, at)                    # (P, 2, T)
    mono = np.sqrt((levels ** 2).mean(1))
    energy = (levels ** 2).sum(2)
    right = np.arctan2(np.sqrt(energy[:, 1]), np.sqrt(energy[:, 0])) / (np.pi / 2)
    table = {"midi": midi,
             "frequency": [round(f * 5) / 5 for f in frequencies],
             "balance": np.clip(np.round(right * 255), 0, 255).astype(np.uint8),
             "levels": to_bytes(mono)}
    # what the sines miss, less the hiss of the recording
    rebuilt = sines(table, at, x.shape[1], np.random.default_rng(midi))
    lack = sum(np.maximum(band_power(x[s], edges) - band_power(rebuilt[s], edges)
                          - 2 * band_power(hiss[s], edges).mean(0), 0) for s in (0, 1)) / 2
    gains = np.sqrt(lack / noise_reference(edges))                  # (frames, B)
    frame_times = np.arange(len(gains)) * HOP / RATE
    knots = np.array([np.interp(at, frame_times, gains[:, b]) for b in range(len(edges) - 1)])
    knots[0, at > 0.15] = 0          # below 100 Hz only the hammer's thump; later it is room rumble
    table["noise"] = to_bytes(knots)
    table["noise"][knots < 1e-6] = 255
    return table


def pack(tables: list[dict], touches: list[int], at: np.ndarray, edges: np.ndarray) -> bytes:
    out = bytearray(b"INST")
    out += struct.pack("<4B", len(tables), len(at), len(edges) - 1, 0)
    out += np.round(at * 1000).astype("<u2").tobytes()
    out += edges.astype("<u2").tobytes()
    for table, touch in zip(tables, touches):
        out += struct.pack("<4B", table["midi"], touch, len(table["frequency"]), 0)
        for f, balance, levels in zip(table["frequency"], table["balance"], table["levels"]):
            out += struct.pack("<HB", round(f * 5), int(balance)) + levels.tobytes()
        out += table["noise"].tobytes()
    return bytes(out)


def unpack(data: bytes) -> tuple[dict, np.ndarray, np.ndarray]:
    """({(midi, touch): table}, time points, band edges)."""
    if data[:4] != b"INST":
        raise ValueError("not an instrument table")
    notes, count, bands, _ = data[4:8]
    at = np.frombuffer(data, "<u2", count, 8) / 1000
    edges = np.frombuffer(data, "<u2", bands + 1, 8 + 2 * count).astype(float)
    where = 8 + 2 * count + 2 * (bands + 1)
    tables = {}
    for _ in range(notes):
        midi, touch, partials, _ = data[where:where + 4]
        where += 4
        rows = np.frombuffer(data, np.uint8, partials * (3 + count), where).reshape(partials, -1)
        where += rows.size
        tables[midi, TOUCHES[touch]] = {
            "midi": midi,
            "frequency": (rows[:, 0] + 256.0 * rows[:, 1]) / 5,
            "balance": rows[:, 2],
            "levels": rows[:, 3:],
            "noise": np.frombuffer(data, np.uint8, bands * count, where).reshape(bands, count),
        }
        where += bands * count
    return tables, at, edges


def distance(a: np.ndarray, b: np.ndarray, seconds: float = 2.0) -> float:
    """Mean difference in decibels between two sounds' spectrograms, at three scales.

    Only bins that one of the two makes audible (within 60 dB of `a`'s peak)
    count, and `b` is first scaled to `a`'s loudness.
    """
    a, b = np.atleast_2d(a).mean(0), np.atleast_2d(b).mean(0)
    length = min(len(a), len(b), int(seconds * RATE))
    a, b = a[:length], b[:length]
    b = b * np.sqrt((a ** 2).mean() / ((b ** 2).mean() + 1e-20))
    total = []
    for size in (512, 2048, 8192):
        frames = [np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(v, size)[::size // 4]
                                     * np.hanning(size), axis=1)) for v in (a, b)]
        floor = frames[0].max() * 1e-3
        heard = np.maximum(frames[0], frames[1]) > floor      # silence in both proves nothing
        total.append(np.abs(20 * np.log10((frames[0] + floor) / (frames[1] + floor)))[heard].mean())
    return float(np.mean(total))


def recordings(folder: Path) -> list[tuple[int, str, Path]]:
    out = []
    for path in sorted(folder.glob("*.wav")):
        parts = path.stem.split(".")
        if len(parts) == 2 and parts[0] in TOUCHES:
            out.append((midi_of(parts[1]), parts[0], path))
    return sorted(out, key=lambda r: (TOUCHES.index(r[1]), r[0]))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("notes", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--times", type=int, default=20)
    parser.add_argument("--bands", type=int, default=9)
    parser.add_argument("--floor", type=float, default=1e-3, help="quietest partial kept")
    parser.add_argument("--only", help="comma-separated names, e.g. pp.D2,mf.D4")
    args = parser.parse_args(argv)
    at, edges = time_points(args.times), band_edges(args.bands)
    wanted = recordings(args.notes)
    if args.only:
        wanted = [r for r in wanted if r[2].stem in args.only.split(",")]
    tables, touches, scores = [], [], []
    for midi, touch, path in wanted:
        x, hiss = load(path)
        table = measure(x, hiss, midi, at, edges, args.floor)
        stored = unpack(pack([table], [TOUCHES.index(touch)], at, edges))[0][midi, touch]
        rebuilt = render_note(stored, at, edges, midi, x.shape[1], np.random.default_rng(1))
        scores.append(distance(x, rebuilt))
        print(f"{path.stem:8} {len(table['frequency']):2} partials  distance {scores[-1]:.1f} dB")
        tables.append(table)
        touches.append(TOUCHES.index(touch))
    data = pack(tables, touches, at, edges)
    args.out.write_bytes(data)
    print(f"{len(tables)} notes, {len(data)} bytes, mean distance {np.mean(scores):.2f} dB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
