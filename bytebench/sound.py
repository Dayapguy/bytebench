"""Measure a soundtrack, for agents that cannot hear it.

    python3 -m bytebench.sound track.wav [spectrogram.png]

It finds technical faults (clicks, a lopsided balance, a narrow stereo image).
It says nothing about whether the music is any good.
"""

import array
import cmath
import math
import sys
import wave

from .score import png

RATE = 48_000
SIZE = 2048
BANDS = (("sub <60", 0, 60), ("bass 60-250", 60, 250), ("mid 250-2k", 250, 2000),
         ("presence 2-6k", 2000, 6000), ("air >6k", 6000, 24_001))


def _fft(values):
    n = len(values)
    if n == 4:                          # the last two levels, written out
        a, b, c, d = values
        e, f, g, h = a + c, a - c, b + d, (b - d) * -1j
        return [e + g, f + h, e - g, f - h]
    even, odd = _fft(values[0::2]), _fft(values[1::2])
    turned = [w * o for w, o in zip(_twiddles(n), odd)]
    return [e + t for e, t in zip(even, turned)] + [e - t for e, t in zip(even, turned)]


_CACHE = {}


def _magnitudes(first, second):
    """Magnitudes of the spectra of two real windows, with one complex transform."""
    spectrum = _fft([complex(a, b) for a, b in zip(first, second)])
    n = len(spectrum)
    pairs = [(spectrum[k], spectrum[-k % n].conjugate()) for k in range(n // 2 + 1)]
    return [abs(p + q) / 2 for p, q in pairs], [abs(p - q) / 2 for p, q in pairs]


def _twiddles(n):
    if n not in _CACHE:
        _CACHE[n] = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
    return _CACHE[n]


def clicks(mono):
    """Times (s) of lone single-sample steps: a jump far larger than the change
    on either side of it, as when a note is cut off or restarted without a fade.
    A drum hit or noise changes fast on both sides, so it is not counted, and
    steps less than 50 ms apart are taken for a square or saw wave, not clicks."""
    step = [abs(b - a) for a, b in zip(mono, mono[1:])]
    sharp = []
    for i, height in enumerate(step):
        if height > 0.03 * 32768:
            near = max(step[max(0, i - 24):max(0, i - 1)], default=0), max(step[i + 2:i + 25], default=0)
            if height > 4 * max(near):
                sharp.append(i)
    apart = RATE // 20
    edges = [-apart * 2] + sharp + [len(step) + apart * 2]
    return [(i + 1) / RATE for before, i, after in zip(edges, edges[1:], edges[2:])
            if i - before > apart and after - i > apart]


def analyse(samples, columns=800, rows=360):
    """samples: interleaved 16-bit stereo. Returns (measurements, spectrogram rows)."""
    left, right = samples[0::2], samples[1::2]
    mono = [(a + b) / 2 for a, b in zip(left, right)]
    count = len(mono)
    mid = sum(v * v for v in mono)
    side = sum(((a - b) / 2) ** 2 for a, b in zip(left, right))
    peak = max(max(samples), -min(samples))
    rms = math.sqrt(sum(v * v for v in samples) / len(samples))
    result = {"seconds": count / RATE, "peak": peak / 32768, "rms": rms / 32768,
              "width": side / mid if mid else 0.0, "clicks": clicks(mono),
              "clipped": sum(1 for v in samples if v >= 32767 or v <= -32768), "bands": None}
    if count < SIZE:
        return result, None

    columns = min(columns, max(1, count // (SIZE // 2)))
    window = [0.5 - 0.5 * math.cos(2 * math.pi * i / SIZE) for i in range(SIZE)]
    hz = RATE / SIZE
    # 30 Hz at the bottom to 20 kHz at the top, equal space for each octave
    places = [30 * (20_000 / 30) ** ((rows - 1 - y) / (rows - 1)) / hz for y in range(rows)]
    total = [0.0] * len(BANDS)
    picture = [bytearray(columns * 3) for _ in range(rows)]
    def windowed(column):
        at = int(column * (count - SIZE) / max(1, columns - 1))
        return [v * w for v, w in zip(mono[at:at + SIZE], window)]

    ready = {}
    for column in range(columns):
        if column % 2 == 0:
            ready = dict(zip((column, column + 1),
                             _magnitudes(windowed(column), windowed(min(column + 1, columns - 1)))))
        level = ready[column]
        for band, (_, low, high) in enumerate(BANDS):
            total[band] += sum(v * v for v in level[max(1, math.ceil(low / hz)):math.ceil(high / hz)])
        for y, place in enumerate(places):
            k = int(place)
            value = level[k] + (level[k + 1] - level[k]) * (place - k)
            shade = 20 * math.log10(value / (SIZE / 4) / 32768 + 1e-7)
            shade = max(0.0, min(1.0, (shade + 90) / 80))
            picture[y][column * 3:column * 3 + 3] = bytes(
                (int(255 * min(1, shade * 1.6)), int(255 * shade * shade),
                 int(255 * max(0, shade - 0.5) * 2)))
    whole = sum(total) or 1.0
    result["bands"] = [t / whole for t in total]
    return result, picture


def describe(result):
    if not result["bands"]:
        return "sound: too short to measure"
    lines = [f"sound: {result['seconds']:.1f} s, peak {result['peak']:.2f}, rms {result['rms']:.3f}, "
             f"{result['clipped']} clipped samples",
             "  energy by band: " + ", ".join(f"{name} Hz {share:.1%}"
                                             for (name, _, _), share in zip(BANDS, result["bands"])),
             "    (11 electronic tracks by Kevin MacLeod, median and range: sub 11% 1-56, "
             "bass 49% 30-70, mid 26% 5-54, presence 3% 0-13, air 2% 0-11)",
             f"  stereo width (side/mid energy): {result['width']:.3f}  "
             "(those tracks: median 0.15, 0.00-0.74)",
             f"  lone one-sample steps: {len(result['clicks'])} (a click if a note starts or "
             "ends there; harmless in a deliberately hard-edged sound)"
             + (" at " + ", ".join(f"{t:.3f}s" for t in result["clicks"][:10])
                if result["clicks"] else "")]
    return "\n".join(lines)


def load(path):
    with wave.open(path) as handle:
        samples = array.array("h")
        samples.frombytes(handle.readframes(handle.getnframes()))
    return samples


def draw(path, picture):
    png(path, len(picture[0]) // 3, len(picture), picture)


def main(argv):
    result, picture = analyse(load(argv[0]))
    print(describe(result))
    if picture and len(argv) > 1:
        draw(argv[1], picture)


if __name__ == "__main__":
    main(sys.argv[1:])
