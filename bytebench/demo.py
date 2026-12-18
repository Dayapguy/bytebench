"""The "demo" task: a 12-second, three-scene demo with three-voice music, in at most 16 KiB.

Stream: 192 chunks. Each chunk is one 128x128 video frame (16384 bytes) followed by
500 stereo int16 samples (2000 bytes). That gives 16 frames/s and 8000 samples/s.

Scenes:  frames   0-63   plasma
         frames  64-127  the shaded cube (same as the shaded task, frame f-64)
         frames 128-191  16384-particle breathing torus (as the intro task, frame f-128)
Music:   lead square wave (left), bass sine (right), noise drums (both channels).
"""

import math
import os
import pickle
import struct
import tempfile

from . import intro, score as metrics, tasks as cube_tasks

W = H = 128
SCENE = 64
FRAMES = 3 * SCENE
RATE = 8000
SAMPLES_PER_FRAME = 500
VIDEO_BYTES = W * H
CHUNK = VIDEO_BYTES + SAMPLES_PER_FRAME * 4
TORUS_PARTICLES = 16384
TORUS_WEIGHT = 16
LEAD = [0, 3, 7, 12, 7, 3, 0, -5, 0, 3, 7, 12, 15, 12, 7, 3, 5, 8, 12, 17, 12, 8, 5, 0]
BASS = [0, -4, -7, -2, 0, -5]
VERSION = 1


# ---------------------------------------------------------------- video
def plasma_frame(f):
    t = 2 * math.pi * f / SCENE
    out = bytearray(W * H)
    for y in range(H):
        for x in range(W):
            s = (math.sin(x / 8 + t) + math.sin(y / 6 - t) + math.sin((x + y) / 12 + 2 * t)
                 + math.sin(math.sqrt((x - 64) ** 2 + (y - 64) ** 2) / 6 - t))
            out[y * W + x] = min(255, max(0, math.floor(127.5 + 31.75 * s + 0.5)))
    return bytes(out)


def video_reference():
    plasma = [plasma_frame(f) for f in range(SCENE)]
    cube = cube_tasks.shaded_reference(SCENE)
    angles = intro.particle_angles(TORUS_PARTICLES)
    torus = [intro.particle_frame(f, angles, weight=TORUS_WEIGHT) for f in range(SCENE)]
    return plasma + cube + torus


# ---------------------------------------------------------------- audio
def audio_reference():
    left, right = [], []
    noise = 12345
    for n in range(FRAMES * SAMPLES_PER_FRAME):
        t = n / RATE
        f_lead = 220 * 2 ** (LEAD[n // 4000] / 12)
        lead = (1 if (f_lead * t) % 1 < 0.5 else -1) * (1 - (n % 4000) / 4000)
        f_bass = 110 * 2 ** (BASS[n // 16000] / 12)
        bass = math.sin(2 * math.pi * f_bass * t) * (1 - (n % 16000) / 32000)
        noise = (1103515245 * noise + 12345) % (1 << 31)
        drum = (noise / (1 << 30) - 1) * (1 - (n % 2000) / 2000) ** 2
        left.append(math.floor(5000 * lead + 2500 * drum + 0.5))
        right.append(math.floor(5000 * bass + 2500 * drum + 0.5))
    return left, right


def reference():
    """Computed once, then cached on disk (it takes a while in Python)."""
    path = os.path.join(tempfile.gettempdir(), f"bytebench-demo-ref-v{VERSION}.pickle")
    try:
        with open(path, "rb") as handle:
            return pickle.load(handle)
    except (OSError, EOFError, pickle.UnpicklingError):
        pass
    left, right = audio_reference()
    ref = {"video": video_reference(), "left": left, "right": right}
    with open(path, "wb") as handle:
        pickle.dump(ref, handle)
    return ref


# ---------------------------------------------------------------- scoring
def compare_plasma(frame, ref):
    bad = {i: ("missing" if g < r else "extra") for i, (g, r) in enumerate(zip(frame, ref))
           if abs(g - r) > 12}
    return {"score": 1 - len(bad) / len(ref), "bad": bad}


def split(stream):
    frames, left, right = [], [], []
    for k in range(FRAMES):
        chunk = stream[k * CHUNK:(k + 1) * CHUNK]
        if len(chunk) >= VIDEO_BYTES:
            frames.append(chunk[:VIDEO_BYTES])
        audio = chunk[VIDEO_BYTES:]
        audio = audio[:len(audio) // 4 * 4]
        for l, r in struct.iter_unpack("<hh", audio):
            left.append(l)
            right.append(r)
    return frames, left, right


SCENE_NAMES = ["plasma", "cube", "torus"]


def score(stream, task, outdir=None):
    ref = reference()
    frames, left, right = split(stream)
    per_frame = []
    for f, (got, want) in enumerate(zip(frames, ref["video"])):
        scene = f // SCENE
        if scene == 0:
            per_frame.append(compare_plasma(got, want))
        elif scene == 1:
            per_frame.append(metrics.compare_gray(got, want, W, H))
        else:
            per_frame.append(intro.compare_video(got, want))
    scenes = []
    for s in range(3):
        part = per_frame[s * SCENE:(s + 1) * SCENE]
        scenes.append(sum(p["score"] for p in part) / SCENE)
    video = min(scenes)          # every scene must be right
    audio_l = intro.compare_channel(left, ref["left"])
    audio_r = intro.compare_channel(right, ref["right"])
    audio = (audio_l + audio_r) / 2
    worst = sorted(range(len(per_frame)), key=lambda i: per_frame[i]["score"])[:5]
    marks = {
        "frames_received": len(frames), "frames_expected": FRAMES,
        "bytes_received": len(stream), "bytes_expected": FRAMES * CHUNK,
        "mean_score": round(min(video, audio), 4), "metric": task["metric"],
        "video_score": round(video, 4), "audio_score": round(audio, 4),
        "scene_scores": {n: round(v, 4) for n, v in zip(SCENE_NAMES, scenes)},
        "audio_left": round(audio_l, 4), "audio_right": round(audio_r, 4),
        "worst_frames": [{"frame": i, "scene": SCENE_NAMES[i // SCENE],
                          "score": round(per_frame[i]["score"], 3)} for i in worst],
        "per_frame_score": [round(p["score"], 3) for p in per_frame],
        "reference": ref["video"], "frames": frames, "bad": [p["bad"] for p in per_frame],
        "notes": ["scenes: " + ", ".join(f"{n} {v:.4f}" for n, v in zip(SCENE_NAMES, scenes)),
                  f"video {video:.4f}  audio {audio:.4f} (left {audio_l:.4f}, right {audio_r:.4f})"]
                 + _audio_parts(left, right, ref),
        "files": {},
    }
    if outdir:
        wav = os.path.join(outdir, "audio.wav")
        intro.write_wav(wav, left, right)
        marks["files"] = {"audio (listen)": os.path.abspath(wav)}
    return marks


def _audio_parts(left, right, ref):
    """Per 2-second section: RMS error of each channel, to locate audio mistakes."""
    lines = ["audio error by 2-second section (RMS error / RMS of reference, 0 is perfect):"]
    for sec in range(6):
        lo, hi = sec * 16000, (sec + 1) * 16000
        parts = []
        for name, got, want in (("L", left, ref["left"]), ("R", right, ref["right"])):
            g = got[lo:hi]
            if len(g) < hi - lo:
                parts.append(f"{name} missing")
                continue
            w = want[lo:hi]
            err = math.sqrt(sum((a - b) ** 2 for a, b in zip(g, w)) / len(w))
            rms = math.sqrt(sum(b * b for b in w) / len(w)) or 1
            parts.append(f"{name} {err / rms:.3f}")
        lines.append(f"  {2 * sec:2d}-{2 * sec + 2:2d} s: " + ", ".join(parts))
    return lines
