"""Task definitions: what the program must output and the reference it is scored against.

A task program writes `frames` raw frames of width*height bytes to stdout
(row-major, one byte per pixel, 0 = background) and exits with status 0.
"""

import math

from . import intro, score as metrics


def _line(frame, width, height, x0, y0, x1, y1):
    """Bresenham line, both endpoints included, clipped per pixel."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    error = dx + dy
    while True:
        if 0 <= x0 < width and 0 <= y0 < height:
            frame[y0 * width + x0] = 255
        if x0 == x1 and y0 == y1:
            return
        double = 2 * error
        if double >= dy:
            error += dy
            x0 += sx
        if double <= dx:
            error += dx
            y0 += sy


CUBE_VERTICES = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
CUBE_EDGES = [(a, b) for a in range(8) for b in range(a + 1, 8)
              if sum(p != q for p, q in zip(CUBE_VERTICES[a], CUBE_VERTICES[b])) == 1]


def _cube_faces():
    """(outward normal, four vertex indices in order around the face) for the 6 faces."""
    faces = []
    for axis in range(3):
        u, v = [a for a in range(3) if a != axis]
        for sign in (-1, 1):
            loop = []
            for pu, pv in ((-1, -1), (-1, 1), (1, 1), (1, -1)):
                point = [0, 0, 0]
                point[axis], point[u], point[v] = sign, pu, pv
                loop.append(CUBE_VERTICES.index(tuple(point)))
            normal = [0, 0, 0]
            normal[axis] = sign
            faces.append((tuple(normal), loop))
    return faces


CUBE_FACES = _cube_faces()
LIGHT = (-1 / math.sqrt(3), 1 / math.sqrt(3), -1 / math.sqrt(3))


def rotate(point, frame, frames=64):
    theta = 2 * math.pi * frame / frames
    c, s = math.cos(theta), math.sin(theta)
    x, y, z = point
    x, z = x * c + z * s, -x * s + z * c          # rotate about Y by theta
    y, z = y * c - z * s, y * s + z * c          # then about X by theta
    return x, y, z


def project(point, size=128, focal=64.0, distance=4.0):
    x, y, z = point
    depth = z + distance
    return size / 2 + focal * x / depth, size / 2 - focal * y / depth


def cube_points(frame, frames=64, size=128):
    """Projected (sx, sy) floats of the 8 cube vertices for one frame."""
    return [project(rotate(v, frame, frames), size) for v in CUBE_VERTICES]


def cube_reference(frames=64, size=128):
    out = []
    for f in range(frames):
        frame = bytearray(size * size)
        points = [(int(math.floor(x + 0.5)), int(math.floor(y + 0.5)))
                  for x, y in cube_points(f, frames, size)]
        for a, b in CUBE_EDGES:
            _line(frame, size, size, *points[a], *points[b])
        out.append(bytes(frame))
    return out


def shade(normal):
    """Brightness of a face whose rotated unit normal is `normal`."""
    light = sum(n * l for n, l in zip(normal, LIGHT))
    return int(math.floor(40 + 215 * max(0.0, light) + 0.5))


def visible_faces(f, frames=64, size=128):
    """[(brightness, [four projected points])] for the faces seen in frame f."""
    points = cube_points(f, frames, size)
    seen = []
    for normal, loop in CUBE_FACES:
        n = rotate(normal, f, frames)
        if n[2] < -0.25:   # the face points toward the camera at z = -4
            seen.append((shade(n), [points[i] for i in loop]))
    return seen


def _fill_face(frame, size, polygon, value):
    """Intersect the convex face's inclusive edge half-planes on each row."""
    xs, ys = zip(*polygon)
    left = max(0, math.floor(min(xs)))
    right = min(size - 1, math.ceil(max(xs)))
    edges = [(x, y, x1 - x, y1 - y)
             for (x, y), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1])]
    pixel = bytes([value])
    for py in range(max(0, math.floor(min(ys))), min(size, math.ceil(max(ys)) + 1)):
        for sign in (-1, 1):  # Accept either winding, including points on edges.
            lo, hi = left, right
            for x, y, dx, dy in edges:
                term = dx * (py - y)
                if dy == 0:
                    if sign * term < 0:
                        break
                    continue
                # Division can round across an integer. Test the nearest pixel
                # with the original cross product to decide which side owns it.
                px = round(x + term / dy)
                outside = sign * (term - dy * (px - x)) < 0
                if sign * dy > 0:
                    hi = min(hi, px - outside)
                else:
                    lo = max(lo, px + outside)
                if lo > hi:
                    break
            else:
                if lo <= hi:
                    frame[py * size + lo:py * size + hi + 1] = pixel * (hi - lo + 1)


def shaded_reference(frames=64, size=128):
    out = []
    for f in range(frames):
        frame = bytearray(size * size)
        for value, polygon in visible_faces(f, frames, size):
            _fill_face(frame, size, polygon, value)
        out.append(bytes(frame))
    return out


TASKS = {
    "cube": {
        "width": 128, "height": 128, "frames": 64, "size_limit": 4096, "tight_limit": 384,
        "pass_score": 0.95,
        "reference": cube_reference, "compare": metrics.compare_lines,
        "metric": "F1 of lit pixels, 1-pixel tolerance",
        "legend": "white = both, red = reference pixel missed, cyan = extra pixel",
    },
    "shaded": {
        "width": 128, "height": 128, "frames": 64, "size_limit": 4096, "tight_limit": 640,
        "pass_score": 0.95,
        "reference": shaded_reference, "compare": metrics.compare_gray,
        "metric": "share of non-background pixels with the right brightness (±12), "
                  "1-pixel tolerance at edges",
        "legend": "grey = right, red = missing or too dark, cyan = extra or too bright",
    },
    "intro": {
        "width": 128, "height": 128, "frames": 64, "size_limit": 4096, "tight_limit": 512,
        "pass_score": 0.95,
        "scorer": intro.score,
        "metric": "the lower of video (blurred-image match) and audio (1 - relative RMS error)",
        "legend": "grey = right, red = missing or too dim, cyan = extra or too bright",
    },
    "demo": {
        "width": 128, "height": 128, "frames": 192, "size_limit": 16384, "tight_limit": 2048,
        "pass_score": 0.95, "picks": (5, 40, 70, 90, 110, 140, 165, 185),
        "scorer": lambda stream, task, outdir=None: _demo().score(stream, task, outdir),
        "metric": "the lowest of the plasma, cube and torus scene scores and the audio score",
        "legend": "grey = right, red = missing or too dim, cyan = extra or too bright",
    },
    "calc": {
        "kind": "io", "size_limit": 4096, "tight_limit": 1024, "pass_score": 1.0,
        "metric": "share of test lines answered exactly (pass needs all of them)",
    },
    "lisp": {
        "kind": "io", "module": "lisptask", "size_limit": 16384, "tight_limit": 4096,
        "pass_score": 1.0,
        "metric": "share of output lines right (pass needs all of them)",
    },
    "churn": {
        "kind": "io", "module": "churntask", "size_limit": 16384, "tight_limit": 4096,
        "pass_score": 1.0, "timeout": 10.0, "memory": 4 << 20,
        "metric": "share of output lines right (pass needs all of them)",
    },
    "json": {
        "kind": "io", "module": "jsontask", "size_limit": 8192, "tight_limit": 2048,
        "pass_score": 1.0,
        "metric": "share of test lines answered exactly (pass needs all of them)",
    },
    "render": {
        "kind": "io", "size_limit": 16384, "tight_limit": 4096, "pass_score": 1.0,
        "timeout": 10.0, "unit": "scenes",
        "metric": "share of scenes rendered right (98% of pixels within ±4; pass needs all)",
    },
}


def _demo():
    from . import demo      # imported lazily: demo imports this module
    return demo
