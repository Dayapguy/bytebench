"""The "intro" task: a particle renderer plus a stereo synthesizer, like a 4K intro.

Stream format: for each of 64 frames, 128*128 video bytes, then 500 stereo
samples (left, right, signed 16-bit little-endian, interleaved) = 2000 bytes.
Video runs at 16 frames/s and audio at 8000 samples/s, so together they last 4 seconds.
"""

import math
import os
import struct

from . import score as metrics

W = H = 128
FRAMES = 64
PARTICLES = 4096
RATE = 8000
SAMPLES_PER_FRAME = 500
VIDEO_BYTES = W * H
AUDIO_BYTES = SAMPLES_PER_FRAME * 4
CHUNK = VIDEO_BYTES + AUDIO_BYTES
STEP_SAMPLES = 4000                       # one note = 0.5 s = 8 frames
SEMITONES = [0, 3, 7, 12, 7, 3, -2, 2]
AMPLITUDE = 8000


# ---------------------------------------------------------------- video
def particle_angles(count=PARTICLES):
    """(a, b) torus angles for every particle, from the specified LCG."""
    state = 1
    out = []
    for _ in range(count):
        state = (1103515245 * state + 12345) % (1 << 31)
        u = state / (1 << 31)
        state = (1103515245 * state + 12345) % (1 << 31)
        v = state / (1 << 31)
        out.append((2 * math.pi * u, 2 * math.pi * v))
    return out


def particle_frame(f, angles, rounding=lambda x: math.floor(x + 0.5), weight=40):
    theta = 2 * math.pi * f / FRAMES
    c, s = math.cos(theta), math.sin(theta)
    r = 0.4 + 0.2 * math.sin(2 * math.pi * f / 32)
    counts = [0] * (W * H)
    for a, b in angles:
        ring = 1 + r * math.cos(b)
        x, y, z = ring * math.cos(a), r * math.sin(b), ring * math.sin(a)
        x, z = x * c + z * s, -x * s + z * c
        y, z = y * c - z * s, y * s + z * c
        d = z + 4
        px, py = rounding(64 + 64 * x / d), rounding(64 - 64 * y / d)
        if 0 <= px < W and 0 <= py < H:
            counts[py * W + px] += 1
    return bytes(min(255, weight * n) for n in counts)


# ---------------------------------------------------------------- audio
def note_frequency(step):
    return 220 * 2 ** (SEMITONES[step] / 12)


def audio_reference():
    left, right = [], []
    for n in range(FRAMES * SAMPLES_PER_FRAME):
        step = n // STEP_SAMPLES
        f = note_frequency(step)
        env = 1 - 2 * (n % STEP_SAMPLES) / RATE
        t = n / RATE
        square = 1 if (f * t) % 1 < 0.5 else -1
        left.append(round(AMPLITUDE * env * square))
        right.append(round(AMPLITUDE * env * math.sin(2 * math.pi * (f / 2) * t)))
    return left, right


def reference():
    angles = particle_angles()
    left, right = audio_reference()
    return {"video": [particle_frame(f, angles) for f in range(FRAMES)],
            "left": left, "right": right}


# ---------------------------------------------------------------- scoring
BLUR = 1   # box blur radius: 1 = 3x3, tolerates a particle landing one pixel off


def _blur(frame, radius=None):
    """Sum over the (2r+1)^2 neighbourhood of each pixel (box blur, not normalised)."""
    k = BLUR if radius is None else radius
    rows = []
    for y in range(H):
        row = frame[y * W:(y + 1) * W]
        rows.append([sum(row[max(0, x - k):x + k + 1]) for x in range(W)])
    out = [0] * (W * H)
    for y in range(H):
        span = range(max(0, y - k), min(H, y + k + 1))
        for x in range(W):
            out[y * W + x] = sum(rows[yy][x] for yy in span)
    return out


def compare_video(frame, ref):
    """1 - (L1 distance of 5x5-blurred images) / (blurred reference mass)."""
    a, r = _blur(frame), _blur(ref)
    diff = sum(abs(p - q) for p, q in zip(a, r))
    mass = sum(r) or 1
    bad = {}
    for i, (p, q) in enumerate(zip(a, r)):
        if abs(p - q) > 0.5 * max(q, (2 * BLUR + 1) ** 2 * 40):    # well off, relative to a lit pixel's weight
            if frame[i] or ref[i]:
                bad[i] = "missing" if p < q else "extra"
    return {"score": max(0.0, 1 - diff / mass), "lit": sum(1 for v in frame if v), "bad": bad}


def compare_channel(got, want):
    """1 - relative RMS error, where each sample may match a neighbour (1-sample jitter)."""
    if not want:
        return 0.0
    n = len(want)
    got = list(got) + [0] * (n - len(got))
    err = 0
    for i in range(n):
        err += min((got[i] - want[j]) ** 2 for j in (i - 1, i, i + 1) if 0 <= j < n)
    power = sum(v * v for v in want) or 1
    return max(0.0, 1 - math.sqrt(err / power))


def split(stream):
    frames, left, right = [], [], []
    for k in range(min(len(stream) // CHUNK + 1, FRAMES)):
        chunk = stream[k * CHUNK:(k + 1) * CHUNK]
        if len(chunk) >= VIDEO_BYTES:
            frames.append(chunk[:VIDEO_BYTES])
        audio = chunk[VIDEO_BYTES:]
        audio = audio[:len(audio) // 4 * 4]
        for l, r in struct.iter_unpack("<hh", audio):
            left.append(l)
            right.append(r)
    return frames, left, right


def frequency_estimate(samples):
    """Frequency from upward zero crossings (interpolated), in Hz."""
    times = [i + (-p) / (q - p) for i, (p, q) in enumerate(zip(samples, samples[1:]))
             if p < 0 <= q]
    if len(times) < 2:
        return 0.0
    return (len(times) - 1) * RATE / (times[-1] - times[0])


def audio_notes(left, right, ref):
    """Plain-words check of each note: pitch and loudness per channel."""
    lines = []
    for step in range(len(SEMITONES)):
        lo, hi = step * STEP_SAMPLES, step * STEP_SAMPLES + 2000   # loud first half
        parts = []
        for name, got, want, expect in (("L", left, ref["left"], note_frequency(step)),
                                        ("R", right, ref["right"], note_frequency(step) / 2)):
            g = got[lo:hi]
            if len(g) < hi - lo:
                parts.append(f"{name}: missing")
                continue
            rms = math.sqrt(sum(v * v for v in g) / len(g))
            want_rms = math.sqrt(sum(v * v for v in want[lo:hi]) / (hi - lo))
            parts.append(f"{name}: {frequency_estimate(g):6.1f} Hz (want {expect:6.1f}), "
                         f"rms {rms:5.0f} (want {want_rms:5.0f})")
        lines.append(f"  note {step}: " + "; ".join(parts))
    return lines


def score(stream, task, outdir=None):
    ref = reference()
    frames, left, right = split(stream)
    per_frame = [compare_video(f, r) for f, r in zip(frames, ref["video"])]
    video = sum(p["score"] for p in per_frame) / FRAMES
    audio_l = compare_channel(left, ref["left"])
    audio_r = compare_channel(right, ref["right"])
    audio = (audio_l + audio_r) / 2
    worst = sorted(range(len(per_frame)), key=lambda i: per_frame[i]["score"])[:5]
    marks = {
        "frames_received": len(frames), "frames_expected": FRAMES,
        "bytes_received": len(stream), "bytes_expected": FRAMES * CHUNK,
        "mean_score": round(min(video, audio), 4), "metric": task["metric"],
        "video_score": round(video, 4), "audio_score": round(audio, 4),
        "audio_left": round(audio_l, 4), "audio_right": round(audio_r, 4),
        "worst_frames": [{"frame": i, "score": round(per_frame[i]["score"], 3),
                          "lit": per_frame[i]["lit"]} for i in worst],
        "per_frame_score": [round(p["score"], 3) for p in per_frame],
        "reference": ref["video"], "frames": frames, "bad": [p["bad"] for p in per_frame],
        "notes": [f"video {video:.4f}  audio {audio:.4f} (left {audio_l:.4f}, right {audio_r:.4f})",
                  "audio by note (first half of each note):"] + audio_notes(left, right, ref),
        "files": {},
    }
    if outdir:
        wav = os.path.join(outdir, "audio.wav")
        write_wav(wav, left, right)
        wave = os.path.join(outdir, "waveform.png")
        waveform_png(wave, left, right, ref)
        marks["files"] = {"audio (listen)": os.path.abspath(wav),
                          "waveform: grey = reference, yellow = yours; rows = notes, "
                          "left then right": os.path.abspath(wave)}
    return marks


# ---------------------------------------------------------------- outputs
def write_wav(path, left, right):
    n = min(len(left), len(right))
    data = b"".join(struct.pack("<hh", left[i], right[i]) for i in range(n))
    with open(path, "wb") as handle:
        handle.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
                     + struct.pack("<IHHIIHH", 16, 1, 2, RATE, RATE * 4, 4, 16)
                     + b"data" + struct.pack("<I", len(data)) + data)


def waveform_png(path, left, right, ref, shown=160, height=48, scale=2):
    """One row per note: the first `shown` samples of left and right channels."""
    width = 2 * shown + 8
    rows = []
    for step in range(len(SEMITONES)):
        start = step * STEP_SAMPLES + 400
        canvas = [[(0, 0, 0)] * width for _ in range(height)]
        for panel, (got, want) in enumerate(((left, ref["left"]), (right, ref["right"]))):
            x0 = panel * (shown + 8)
            for k in range(shown):
                canvas[height // 2][x0 + k] = (40, 40, 40)
                for series, colour in ((want, (150, 150, 150)), (got, (250, 210, 40))):
                    if start + k < len(series):
                        y = height // 2 - int(series[start + k] * (height // 2 - 2) / 9000)
                        if 0 <= y < height:
                            canvas[y][x0 + k] = colour
        for line in canvas:
            flat = bytearray()
            for px in line:
                flat += bytes(px) * scale
            rows += [flat] * scale
        rows += [bytes((60, 60, 60)) * (width * scale)] * (2 * scale)
    metrics.png(path, width * scale, len(rows), rows)
