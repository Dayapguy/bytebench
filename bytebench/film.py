"""The `film` task: run a program that writes a film, check it, and draw what it made.

Format and rules: tasks/film/TASK.md. The program reads 56 bytes (the lighting
card's parameters, a start frame and a step) and writes 320x180 RGB frames, each
followed by its 2,000 stereo samples. Only the card (frame 0) is checked against
a reference; the rest is for a person to judge, so `film` reports what it can
measure and draws pictures and a spectrogram to look at.
"""

import array
import cmath
import json
import math
import os
import resource
import signal
import struct
import subprocess
import tempfile
import threading
import time
import wave

from .score import png

WIDTH, HEIGHT, FPS, RATE = 320, 180, 24, 48_000
VIDEO = WIDTH * HEIGHT * 3
SAMPLES = RATE // FPS                   # stereo samples per frame
AUDIO = SAMPLES * 4
CHUNK = VIDEO + AUDIO
MIN_FRAMES, MAX_FRAMES = 720, 2160
SIZE_LIMIT = 65_536
TIME_LIMIT = 600.0                      # seconds of wall time for the whole film
MEMORY = 2 << 30
CARD_BLOCK, CARD_TOLERANCE, CARD_PASS = 10, 8, 0.95

# lx lz h, sphere a (x z r), sphere b (x z r), light radiance (r g b)
CARDS = {
    "public": (0.0, 0.0, 0.60, -0.45, 0.30, 0.35, 0.45, -0.25, 0.30, 4.5, 4.5, 4.5),
    "hidden": (0.25, 0.15, 0.55, 0.40, 0.35, 0.40, -0.50, -0.30, 0.25, 5.5, 4.4, 3.0),
}
TASKS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "tasks", "film")


def stdin_bytes(card, start=0, step=1):
    return struct.pack("<12f2I", *card, start, step)


def block_means(frame):
    """Average red, green and blue of each 10x10 block, row by row."""
    out = []
    size = CARD_BLOCK
    for by in range(HEIGHT // size):
        for bx in range(WIDTH // size):
            total = [0, 0, 0]
            for y in range(by * size, (by + 1) * size):
                at = (y * WIDTH + bx * size) * 3
                row = frame[at:at + size * 3]
                for channel in range(3):
                    total[channel] += sum(row[channel::3])
            out.append([t / (size * size) for t in total])
    return out


def card_reference(name):
    """Block means of the reference card, or None if it is not in this folder."""
    try:
        with open(os.path.join(TASKS_DIR, f"card-{name}.json")) as handle:
            return json.load(handle)["blocks"]
    except OSError:
        return None


def score_card(frame, reference):
    """(share of blocks right, indices of the wrong ones, worst difference)."""
    wrong, worst = [], 0.0
    for index, (got, want) in enumerate(zip(block_means(frame), reference)):
        difference = max(abs(g - w) for g, w in zip(got, want))
        worst = max(worst, difference)
        if difference > CARD_TOLERANCE:
            wrong.append(index)
    return 1 - len(wrong) / len(reference), wrong, worst


def _rows(frame, width=WIDTH):
    return [frame[at:at + width * 3] for at in range(0, len(frame), width * 3)]


def _shrink(frame, factor=2):
    """Every factor-th pixel of every factor-th row."""
    out = []
    for y in range(0, HEIGHT, factor):
        row = frame[y * WIDTH * 3:(y + 1) * WIDTH * 3]
        line = bytearray(WIDTH // factor * 3)
        for channel in range(3):
            line[channel::3] = row[channel::3 * factor]
        out.append(bytes(line))
    return out


def card_picture(path, frame, reference, wrong):
    """The program's card, the reference's blocks, and the program's card with wrong
    blocks outlined in magenta."""
    size = CARD_BLOCK
    across = WIDTH // size
    marked = bytearray(frame)
    for index in wrong:
        by, bx = divmod(index, across)
        for i in range(size):
            for x, y in ((bx * size + i, by * size), (bx * size + i, by * size + size - 1),
                         (bx * size, by * size + i), (bx * size + size - 1, by * size + i)):
                marked[(y * WIDTH + x) * 3:(y * WIDTH + x) * 3 + 3] = b"\xff\x00\xff"
    rows = []
    for y in range(HEIGHT):
        middle = b"".join(bytes(int(round(v)) for v in reference[(y // size) * across + x // size])
                          for x in range(WIDTH))
        gap = bytes((60, 60, 60)) * 4
        rows.append(bytes(frame[y * WIDTH * 3:(y + 1) * WIDTH * 3]) + gap + middle + gap
                    + bytes(marked[y * WIDTH * 3:(y + 1) * WIDTH * 3]))
    png(path, WIDTH * 3 + 8, HEIGHT, rows)


def sheet(path, thumbs, columns=6):
    """Thumbnails (lists of rows, 160x90) in reading order."""
    w, h, gap = WIDTH // 2, HEIGHT // 2, 3
    grey = bytes((60, 60, 60))
    width = columns * w + (columns - 1) * gap
    rows = []
    for first in range(0, len(thumbs), columns):
        line = thumbs[first:first + columns]
        for y in range(h):
            row = (grey * gap).join(thumb[y] for thumb in line)
            rows.append(row + grey * (width - len(row) // 3))
        rows += [grey * width] * gap
    png(path, width, len(rows), rows)


def _fft(values):
    n = len(values)
    if n == 1:
        return values
    even, odd = _fft(values[0::2]), _fft(values[1::2])
    turned = [cmath.exp(-2j * math.pi * k / n) * odd[k] for k in range(n // 2)]
    return ([e + t for e, t in zip(even, turned)]
            + [e - t for e, t in zip(even, turned)])


def spectrogram(path, mono, columns=600, size=1024, height=256):
    """Time to the right, frequency up (0 to 12 kHz, the low end stretched)."""
    if len(mono) < size:
        return False
    columns = min(columns, max(1, len(mono) // (size // 2)))
    window = [0.5 - 0.5 * math.cos(2 * math.pi * i / size) for i in range(size)]
    top = size // 4                     # 12 kHz at 48 kHz
    bins = [min(top - 1, int(top * (((height - 1 - y) / (height - 1)) ** 2))) for y in range(height)]
    picture = [bytearray(columns * 3) for _ in range(height)]
    for column in range(columns):
        at = int(column * (len(mono) - size) / max(1, columns - 1))
        spectrum = _fft([complex(mono[at + i] * window[i]) for i in range(size)])
        for y, bin_index in enumerate(bins):
            level = abs(spectrum[bin_index]) / (size / 4)      # 1.0 = a full-scale sine
            shade = max(0.0, min(1.0, 1 + math.log10(level / 32768 + 1e-9) / 4))
            picture[y][column * 3:column * 3 + 3] = bytes(
                (int(255 * min(1, shade * 1.6)), int(255 * shade * shade),
                 int(255 * max(0, shade - 0.5) * 2)))
    png(path, columns, height, picture)
    return True


class _Stream:
    """Cuts the program's output into chunks and keeps what the report needs."""

    def __init__(self, start, step, raw):
        self.start, self.step, self.raw = start, step, raw
        self.keep_every = 1             # doubles whenever more than 36 frames are held
        self.pending = bytearray()
        self.chunks = self.bytes = 0
        self.first_frame = None
        self.stats = []                 # (brightness, movement, rms, peak, clipped samples)
        self.audio = array.array("h")
        self.kept = []                  # (chunk index, frame number, pixels)
        self.previous = None
        self.done_at = None

    def feed(self, block):
        self.bytes += len(block)
        self.pending += block
        while len(self.pending) >= CHUNK:
            chunk = bytes(self.pending[:CHUNK])
            del self.pending[:CHUNK]
            self._chunk(chunk)

    def _chunk(self, chunk):
        index = self.chunks
        frame_number = self.start + index * self.step
        self.chunks += 1
        if self.chunks > MAX_FRAMES:
            return
        video = chunk[:VIDEO]
        if index == 0:
            self.first_frame = video
        sample = video[::97]
        brightness = sum(sample) / len(sample)
        movement = (sum(map(abs, map(int.__sub__, sample, self.previous))) / len(sample)
                    if self.previous else 0.0)
        self.previous = sample
        sound = array.array("h")
        sound.frombytes(chunk[VIDEO:])
        self.audio.extend(sound)
        rms = math.sqrt(sum(v * v for v in sound) / len(sound))
        peak = max(max(sound), -min(sound))
        clipped = sum(1 for v in sound if v >= 32767 or v <= -32768)
        self.stats.append((brightness, movement, rms, peak, clipped))
        if self.raw:
            self.raw.write(video)
        if index % self.keep_every == 0:
            self.kept.append((index, frame_number, video))
            if len(self.kept) > 36:
                self.keep_every *= 2
                self.kept = [k for k in self.kept if k[0] % self.keep_every == 0]


def execute(data, stdin, timeout, stream, max_chunks=None):
    """Run the program, feeding its output to `stream`. Returns (exit status text,
    ok, wall seconds, stderr)."""
    workdir = tempfile.mkdtemp(prefix="bytebench-film-")
    path = os.path.join(workdir, "prog")
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o700)

    def limits():
        cpu = int(timeout * (os.cpu_count() or 1)) + 5
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    started = time.monotonic()
    try:
        with open(os.path.join(workdir, "stderr"), "w+b") as errors:
            try:
                process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, preexec_fn=limits,
                                           cwd=workdir, env={}, start_new_session=True)
            except OSError as exc:
                return f"the kernel refused to execute the file: {exc.strerror}", False, 0.0, ""
            state = {"timed_out": False}

            def stop():
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            def expire():
                state["timed_out"] = True
                stop()

            tail = []
            reader = threading.Thread(target=lambda: tail.append(process.stderr.read(4096)),
                                      daemon=True)
            reader.start()
            timer = threading.Timer(timeout, expire)
            timer.start()
            enough = False
            try:
                try:
                    process.stdin.write(stdin)
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                while True:
                    block = process.stdout.read1(1 << 20)
                    if not block:
                        break
                    stream.feed(block)
                    if max_chunks and stream.chunks >= max_chunks:
                        enough = True
                        break
                    if stream.chunks > MAX_FRAMES:
                        break
                if enough or stream.chunks > MAX_FRAMES:
                    stop()
                process.wait()
            finally:
                timer.cancel()
                stop()
                process.wait()
            reader.join(timeout=2)
            process.stdout.close()
            process.stderr.close()
    finally:
        wall = time.monotonic() - started
        for name in os.listdir(workdir):
            os.unlink(os.path.join(workdir, name))
        os.rmdir(workdir)
    errors_text = tail[0].decode("utf-8", "replace") if tail else ""
    code = process.returncode
    if state["timed_out"]:
        return f"stopped: still running after {timeout:g} s", False, wall, errors_text
    if enough:
        return f"stopped after {max_chunks} frames, as asked", True, wall, errors_text
    if code < 0:
        return f"crashed: {signal.Signals(-code).name}", False, wall, errors_text
    return f"exited with status {code}", code == 0, wall, errors_text


def film(data, outdir, card="public", start=0, step=1, frames=None, timeout=TIME_LIMIT,
         raw_path=None):
    """Run the film and write pictures and sound into outdir. Returns the report."""
    os.makedirs(outdir, exist_ok=True)
    for name in os.listdir(outdir):
        if name.startswith("frame-") and name.endswith(".png"):
            os.unlink(os.path.join(outdir, name))
    values = CARDS[card] if isinstance(card, str) else card
    stdin = stdin_bytes(values, start, step)
    with open(os.path.join(outdir, "card.bin"), "wb") as handle:
        handle.write(stdin)
    raw = open(raw_path, "wb") if raw_path else None
    stream = _Stream(start, step, raw)
    try:
        status, ok, wall, errors = execute(data, stdin, timeout, stream, max_chunks=frames)
    finally:
        if raw:
            raw.close()

    report = {"status": status, "ok": ok, "wall": wall, "bytes": stream.bytes,
              "chunks": stream.chunks, "leftover": len(stream.pending), "size": len(data),
              "stderr": errors, "start": start, "step": step, "stats": stream.stats,
              "card": None, "passed": False}
    reference = card_reference(card) if isinstance(card, str) else None
    if start == 0 and stream.first_frame and reference:
        share, wrong, worst = score_card(stream.first_frame, reference)
        report["card"] = {"share": share, "wrong": len(wrong), "worst": worst,
                          "passed": share >= CARD_PASS}
        card_picture(os.path.join(outdir, "card.png"), stream.first_frame, reference, wrong)
    if stream.kept:
        for _, number, video in stream.kept:
            png(os.path.join(outdir, f"frame-{number:04d}.png"), WIDTH, HEIGHT, _rows(video))
        sheet(os.path.join(outdir, "sheet.png"), [_shrink(video) for _, _, video in stream.kept])
        report["thumbs"] = [number for _, number, _ in stream.kept]
    if stream.audio:
        with wave.open(os.path.join(outdir, "audio.wav"), "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(RATE)
            handle.writeframes(stream.audio.tobytes())
        mono = [(a + b) / 2 for a, b in zip(stream.audio[0::2], stream.audio[1::2])]
        spectrogram(os.path.join(outdir, "spectrogram.png"), mono)

    full = start == 0 and step == 1 and frames is None
    problems = []
    if not ok:
        problems.append(status)
    if len(data) > SIZE_LIMIT:
        problems.append(f"the file is {len(data)} bytes, over {SIZE_LIMIT}")
    if stream.pending:
        problems.append(f"{len(stream.pending)} bytes left over after the last whole chunk "
                        f"({CHUNK} bytes each)")
    if full:
        if not MIN_FRAMES <= stream.chunks <= MAX_FRAMES:
            problems.append(f"{stream.chunks} frames; a film is {MIN_FRAMES} to {MAX_FRAMES}")
        if not report["card"] or not report["card"]["passed"]:
            problems.append("the lighting card does not pass")
    else:
        problems.append("a preview, not the full film")
    report["problems"] = problems
    report["passed"] = not problems
    return report


def describe(report):
    lines = [f"{report['status']}   wall time {report['wall']:.1f} s   "
             f"file {report['size']} bytes",
             f"{report['chunks']} chunks, {report['bytes']} bytes out"
             + (f", {report['leftover']} left over" if report["leftover"] else "")]
    if report["stderr"]:
        lines.append("stderr: " + report["stderr"][:500])
    if report["chunks"]:
        per = report["wall"] / report["chunks"]
        lines.append(f"about {per * 1000:.0f} ms a frame: a 60 s film (1440 frames) would take "
                     f"{per * 1440:.0f} s of the {TIME_LIMIT:.0f} s allowed (start-up included)")
    card = report["card"]
    if card:
        lines.append(f"card: {card['share']:.1%} of blocks right ({card['wrong']} wrong, worst "
                     f"difference {card['worst']:.0f}): {'PASS' if card['passed'] else 'FAIL'}"
                     f"  (card.png: yours | reference | wrong blocks outlined)")
    stats = report["stats"]
    if stats:
        count = len(stats)
        part = max(1, -(-count // 12))
        lines.append("frames        brightness  movement  loudness(rms)  peak  clipped")
        for first in range(0, count, part):
            piece = stats[first:first + part]
            low = report["start"] + first * report["step"]
            high = report["start"] + (first + len(piece) - 1) * report["step"]
            lines.append(f"{low:5}-{high:<5}   {sum(s[0] for s in piece) / len(piece):7.0f}   "
                         f"{sum(s[1] for s in piece) / len(piece):7.1f}   "
                         f"{sum(s[2] for s in piece) / len(piece):10.0f}   "
                         f"{max(s[3] for s in piece):6}  {sum(s[4] for s in piece):6}")
    if report.get("thumbs"):
        shown = report["thumbs"]
        lines.append(f"sheet.png shows frames {', '.join(map(str, shown[:8]))}"
                     f"{', ...' if len(shown) > 8 else ''}")
    lines.append("FILM: PASS (the computer's part; the rest is judged by eye)" if report["passed"]
                 else "FILM: not passing: " + "; ".join(report["problems"]))
    return "\n".join(lines)
