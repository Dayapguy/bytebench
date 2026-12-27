"""Compare a program's frames with the reference and draw pictures of the result.

Each compare function returns {"score": 0..1, ..., "bad": {pixel index: kind}}
where kind is "missing" (reference has it, program not / too dark) or "extra".
"""

import re
import struct
import zlib


def _neighbours(i, width, height):
    y, x = divmod(i, width)
    for yy in (y - 1, y, y + 1):
        if 0 <= yy < height:
            for xx in (x - 1, x, x + 1):
                if 0 <= xx < width:
                    yield yy * width + xx


def _dilate(frame, width, height):
    """Pixels within Chebyshev distance 1 of a lit pixel."""
    lit = bytearray(width * height)
    for i, value in enumerate(frame):
        if value:
            for j in _neighbours(i, width, height):
                lit[j] = 1
    return lit


_LIT = b"\0" + b"\1" * 255


def _pixel_indices(mask, size):
    if mask:
        for match in re.finditer(b"\1", mask.to_bytes(size, "little")):
            yield match.start()


def compare_lines(frame, reference, width, height):
    """Precision, recall and F1 of lit pixels with a one-pixel tolerance."""
    size = width * height
    if (type(frame) not in (bytes, bytearray) or type(reference) not in (bytes, bytearray)
            or len(frame) != size or len(reference) != size or width <= 0):
        return _compare_lines_scalar(frame, reference, width, height)

    # One low bit per byte keeps pixel indices equal to byte offsets.
    got = int.from_bytes(frame.translate(_LIT), "little")
    want = int.from_bytes(reference.translate(_LIT), "little")
    lit = got.bit_count()
    if not got or not want:
        return {"score": 0.0, "precision": 0.0, "recall": 0.0, "lit": lit,
                "bad": {i: "missing" for i in _pixel_indices(want, size)}}

    stride = 8 * width
    first = int.from_bytes((b"\1" + bytes(width - 1)) * height, "little")
    last = first << (stride - 8)

    def dilate(mask):
        # Stop horizontal shifts at row edges. The intersection below
        # discards any bits shifted past the bottom of the frame.
        row = mask | ((mask & ~last) << 8) | ((mask & ~first) >> 8)
        return row | (row << stride) | (row >> stride)

    extra = got & ~dilate(want)
    missing = want & ~dilate(got)
    bad = {i: "extra" for i in _pixel_indices(extra, size)}
    for i in _pixel_indices(missing, size):
        bad[i] = "missing"
    precision = (lit - extra.bit_count()) / lit
    total = want.bit_count()
    recall = (total - missing.bit_count()) / total
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"score": f1, "precision": precision, "recall": recall, "lit": lit, "bad": bad}


def _compare_lines_scalar(frame, reference, width, height):
    got = [i for i, v in enumerate(frame) if v]
    want = [i for i, v in enumerate(reference) if v]
    if not got or not want:
        return {"score": 0.0, "precision": 0.0, "recall": 0.0, "lit": len(got),
                "bad": {i: "missing" for i in want}}
    near_want = _dilate(reference, width, height)
    near_got = _dilate(frame, width, height)
    bad = {i: "extra" for i in got if not near_want[i]}
    bad.update({i: "missing" for i in want if not near_got[i]})
    precision = sum(near_want[i] for i in got) / len(got)
    recall = sum(near_got[i] for i in want) / len(want)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"score": f1, "precision": precision, "recall": recall, "lit": len(got), "bad": bad}


def compare_gray(frame, reference, width, height, tolerance=12):
    """Share of pixels lit in either image whose brightness is right.

    A pixel counts as right when it matches the reference within `tolerance`,
    or when, at an edge, both images agree with some neighbour of each other.
    """
    if isinstance(frame, (bytes, bytearray)) and tolerance >= 0 and frame == reference:
        lit = len(frame) - frame.count(0)
        return {"score": 1.0 if lit else 0.0, "wrong_pixels": 0, "lit": lit, "bad": {}}
    total, right, bad = 0, 0, {}
    for i, (g, r) in enumerate(zip(frame, reference)):
        if not g and not r:
            continue
        total += 1
        if abs(g - r) <= tolerance:
            right += 1
            continue
        near = list(_neighbours(i, width, height))
        if any(abs(g - reference[j]) <= tolerance for j in near) and \
                any(abs(r - frame[j]) <= tolerance for j in near):
            right += 1
        else:
            bad[i] = "missing" if g < r else "extra"
    score = right / total if total else 0.0
    return {"score": score, "wrong_pixels": len(bad), "lit": sum(1 for v in frame if v),
            "bad": bad}


def split_frames(stream, task):
    size = task["width"] * task["height"]
    count = min(len(stream) // size, task["frames"])
    return [stream[i * size:(i + 1) * size] for i in range(count)]


def score(stream, task, outdir=None):
    if "scorer" in task:
        return task["scorer"](stream, task, outdir)
    reference = task["reference"]()
    frames = split_frames(stream, task)
    per_frame = [task["compare"](f, r, task["width"], task["height"])
                 for f, r in zip(frames, reference)]
    expected = task["width"] * task["height"] * task["frames"]
    mean = sum(p["score"] for p in per_frame) / task["frames"]  # missing frames count as 0
    worst = sorted(range(len(per_frame)), key=lambda i: per_frame[i]["score"])[:5]
    return {
        "frames_received": len(frames), "frames_expected": task["frames"],
        "bytes_received": len(stream), "bytes_expected": expected,
        "mean_score": round(mean, 4), "metric": task["metric"],
        "worst_frames": [{"frame": i, **{k: round(v, 3) for k, v in per_frame[i].items()
                                         if k != "bad"}} for i in worst],
        "per_frame_score": [round(p["score"], 3) for p in per_frame],
        "reference": reference, "frames": frames, "bad": [p["bad"] for p in per_frame],
    }


def png(path, width, height, rows_rgb):
    """Write an RGB PNG from a list of bytes rows (3 bytes per pixel)."""
    raw = b"".join(b"\x00" + bytes(row) for row in rows_rgb)

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        handle.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        handle.write(chunk(b"IEND", b""))


PICKS = (0, 3, 6, 11, 21, 29, 38, 53)


def contact_sheet(path, frames, reference, bad, task, picks=PICKS, scale=2):
    """Rows of [program output | reference | overlay] for the frames in picks."""
    w, h = task["width"], task["height"]
    gap = 4
    sheet_w = (3 * w + 2 * gap) * scale
    rows = []
    blank = bytes(w * h)
    for pick in picks:
        got = frames[pick] if pick < len(frames) else blank
        want = reference[pick]
        wrong = bad[pick] if pick < len(bad) else {i: "missing" for i, v in enumerate(want) if v}
        for y in range(h):
            line = bytearray()
            for panel in range(3):
                for x in range(w):
                    i = y * w + x
                    g, r = got[i], want[i]
                    if panel == 0:
                        px = (g, g, g)
                    elif panel == 1:
                        px = (r, r, r)
                    elif i in wrong:
                        px = (230, 40, 40) if wrong[i] == "missing" else (40, 220, 230)
                    else:
                        v = max(g, r)
                        px = (v, v, v) if v == 255 or not v else (v // 2 + 40,) * 3
                    line += bytes(px) * scale
                if panel < 2:
                    line += bytes((60, 60, 60)) * (gap * scale)
            rows += [line] * scale
        rows += [bytes((60, 60, 60)) * sheet_w] * (gap * scale)
    png(path, sheet_w, len(rows), rows)
