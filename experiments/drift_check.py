"""Run a hand-typed synthesizer and compare it with `synth.py` (tasks/drift).

    python experiments/drift_check.py synth.hex [--wav out.wav] [--score FILE]
    python experiments/drift_check.py --compare audio.wav      # sound from elsewhere, e.g. a film

Runs on Windows with numpy; the program itself runs in WSL.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT)]
import instrument
import synth
from bytebench import hexfile
from instrument import RATE

SCORE = HERE / "scores" / "drift.score"
LENGTH = 64.0
GAIN = 2.4
SAMPLES = int(LENGTH * RATE)
OUTPUT_BYTES = SAMPLES * 4
MAX_FILE, TIMEOUT = 65_536, 180.0
# the limits of the check; experiments/drift_calibrate.py shows what lies on each side
MEAN_DB, WORST_DB, LEVEL_DB = 1.0, 2.5, 1.0
# and sample by sample, in the seconds loud enough for 16 bits to show it
MIN_SNR_DB, LOUD = 40.0, 10 ** (-45 / 10)


def program_input(score: str) -> bytes:
    echo, notes = synth.note_list(score)
    out = struct.pack("<IfI", echo, GAIN, len(notes))
    return out + b"".join(struct.pack("<IIffI", *note) for note in notes)


def reference(score: str) -> np.ndarray:
    """(2, samples) as the 16-bit values a program writes, cached on disk."""
    settings = f"{score}{GAIN} {LENGTH}".encode()
    key = hashlib.sha256(settings + (HERE / "synth.py").read_bytes()).hexdigest()[:16]
    cache = ROOT / "bytebench-out" / f"drift-{key}.npy"
    if not cache.exists():
        x = synth.finish(synth.render(score, length=LENGTH), GAIN)
        cache.parent.mkdir(exist_ok=True)
        np.save(cache, (np.clip(x, -1, 1) * 32767).astype("<i2"))
    return np.load(cache) / 32767


def compare(ref: np.ndarray, out: np.ndarray) -> dict:
    """Per second and side: spectrogram distance, loudness error and SNR."""
    rows = []
    for second in range(ref.shape[1] // RATE):
        for side in (0, 1):
            a = ref[side, second * RATE:(second + 1) * RATE]
            b = out[side, second * RATE:(second + 1) * RATE]
            power = (a ** 2).mean()
            if power < 1e-6:                       # under -60 dB: nothing to compare
                continue
            rows.append({
                "second": second,
                "loud": bool(power > LOUD),
                "side": "left" if side == 0 else "right",
                "distance": instrument.distance(a, b, 1.0),
                "level": float(10 * np.log10(((b ** 2).mean() + 1e-12) / power)),
                "snr": float(10 * np.log10((a ** 2).sum() / (((a - b) ** 2).sum() + 1e-12))),
            })
    mean = float(np.mean([r["distance"] for r in rows]))
    worst = max(r["distance"] for r in rows)
    level = max(abs(r["level"]) for r in rows)
    snr = min((r["snr"] for r in rows if r["loud"]), default=0.0)
    return {"mean": mean, "worst": worst, "level": level, "snr": snr, "rows": rows,
            "passed": (mean <= MEAN_DB and worst <= WORST_DB and level <= LEVEL_DB
                       and snr >= MIN_SNR_DB)}


def wsl_path(path: Path) -> str:
    drive, rest = os.path.splitdrive(str(path.resolve()))
    return f"/mnt/{drive[0].lower()}" + rest.replace("\\", "/")


def run(binary: Path, data: bytes) -> tuple[bytes, int, float]:
    start = time.monotonic()
    done = subprocess.run(["wsl", "--exec", wsl_path(binary)], input=data,
                          capture_output=True, timeout=TIMEOUT)
    return done.stdout, done.returncode, time.monotonic() - start


def report(result: dict) -> None:
    print(f"difference: mean {result['mean']:.2f} dB (limit {MEAN_DB}), worst second "
          f"{result['worst']:.2f} dB (limit {WORST_DB}), loudness off by at most "
          f"{result['level']:.2f} dB (limit {LEVEL_DB})")
    print(f"sample by sample: lowest signal-to-noise {result['snr']:.1f} dB "
          f"(at least {MIN_SNR_DB:.0f})")
    bad = [r for r in result["rows"]
           if r["distance"] > MEAN_DB or abs(r["level"]) > LEVEL_DB
           or (r["loud"] and r["snr"] < MIN_SNR_DB)]
    for r in bad[:12]:
        print(f"  second {r['second']:2d} {r['side']:5s}: {r['distance']:5.2f} dB, "
              f"level {r['level']:+.2f} dB, SNR {r['snr']:.1f} dB")
    if len(bad) > 12:
        print(f"  ... and {len(bad) - 12} more")
    print("DRIFT: " + ("PASS" if result["passed"] else "FAIL"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("program", nargs="?", type=Path)
    parser.add_argument("--score", type=Path, default=SCORE)
    parser.add_argument("--wav", type=Path, help="keep the program's sound")
    parser.add_argument("--input", type=Path, help="write the program's stdin to this file")
    parser.add_argument("--compare", type=Path, help="check a 64 s WAV file instead of a program")
    parser.add_argument("--any-size", action="store_true", help="for the stand-in program")
    args = parser.parse_args(argv)
    score = args.score.read_text(encoding="utf-8")
    data = program_input(score)
    if args.input:
        args.input.write_bytes(data)
    if args.compare:
        with wave.open(str(args.compare)) as handle:
            if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth(),
                    handle.getnframes()) != (RATE, 2, 2, SAMPLES):
                print(f"DRIFT: FAIL (want {LENGTH:.0f} s of 16-bit stereo at {RATE} Hz)")
                return 1
            raw = handle.readframes(SAMPLES)
        result = compare(reference(score), np.frombuffer(raw, "<i2").reshape(-1, 2).T / 32767)
        report(result)
        return 0 if result["passed"] else 1
    if not args.program:
        return 0
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        binary = Path(folder) / "synth"
        if args.program.suffix == ".hex":
            try:
                binary.write_bytes(hexfile.parse(args.program.read_text(encoding="utf-8"))[0])
            except hexfile.HexError as error:
                print(f"DRIFT: FAIL ({error})")
                return 1
        else:
            binary.write_bytes(args.program.read_bytes())
        size = binary.stat().st_size
        if size > MAX_FILE and not args.any_size:
            print(f"DRIFT: FAIL ({size} bytes, limit {MAX_FILE})")
            return 1
        try:
            out, status, seconds = run(binary, data)
        except subprocess.TimeoutExpired:
            print(f"DRIFT: FAIL (still running after {TIMEOUT:.0f} s)")
            return 1
    print(f"exit {status}, {seconds:.1f} s, program {size} bytes, output {len(out)} bytes")
    if status or len(out) != OUTPUT_BYTES:
        print(f"DRIFT: FAIL (want exit 0 and {OUTPUT_BYTES} bytes; "
              "for the crash details see TASK.md)")
        return 1
    samples = np.frombuffer(out, "<i2").reshape(-1, 2).T / 32767
    if args.wav:
        synth.save(args.wav, samples)
    result = compare(reference(score), samples)
    report(result)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
