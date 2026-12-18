"""The "render" task: a 3D scene renderer that reads its scene from stdin.

The program reads a text scene (camera, lights, fog, vertices and flat or
smooth triangles) and writes one greyscale PGM picture. Every hidden scene is
new, so it has to be a general renderer: number parsing, a look-at camera,
perspective, near-plane clipping, a depth buffer, smooth vertex normals,
per-pixel diffuse and specular light, two-sided faces and fog.

The reference below defines every pixel by the ray through its centre, so
any correct method (clipping + rasterising, or ray casting) gives the same
picture up to rounding. Scoring is per scene: the share of non-background
pixels whose brightness is within TOLERANCE, with a one-pixel allowance at
edges (score.compare_gray). A scene passes at PASS_PIXELS or more.
"""

import math
import os
import random

PUBLIC_SEED = 1
HIDDEN_SEED = 2026_12_18
SCENES_PER_GROUP = 3
TOLERANCE = 4
PASS_PIXELS = 0.98
NEAR = 0.1
MAX_SIZE = 256
MAX_VERTICES = 8192
MAX_FACES = 8192

GROUPS = ["basics", "depth", "smooth", "lights", "near plane", "fog", "big meshes", "format"]


class SceneError(ValueError):
    pass


# ---------------------------------------------------------------- reading

def _number(token):
    body = token[1:] if token.startswith("-") else token
    whole, dot, frac = body.partition(".")
    if not whole.isdigit() or (dot and not frac.isdigit()) or not whole.isascii():
        raise SceneError(f"bad number {token!r}")
    return float(token)


def parse(text):
    """Scene dict from the text format in tasks/render/TASK.md."""
    scene = {"lights": [], "fog": None, "shine": None, "vertices": [], "faces": []}
    for raw in text.split("\n"):
        line = raw.split("#", 1)[0].split()
        if not line:
            continue
        key, args = line[0], line[1:]
        want = {"size": 2, "camera": 7, "ambient": 1, "light": 4, "fog": 2, "shine": 2,
                "v": 3, "f": 3, "s": 3}.get(key)
        if want is None or len(args) != want:
            raise SceneError(f"bad line {raw!r}")
        if key in ("size", "f", "s"):
            if not all(a.isdigit() for a in args):
                raise SceneError(f"bad integers in {raw!r}")
            nums = [int(a) for a in args]
        else:
            nums = [_number(a) for a in args]
        if key == "size":
            scene["size"] = tuple(nums)
        elif key == "camera":
            scene["camera"] = (tuple(nums[:3]), tuple(nums[3:6]), nums[6])
        elif key == "ambient":
            scene["ambient"] = nums[0]
        elif key == "light":
            scene["lights"].append((tuple(nums[:3]), nums[3]))
        elif key == "fog":
            scene["fog"] = tuple(nums)
        elif key == "shine":
            scene["shine"] = (nums[0], int(nums[1]))
        elif key == "v":
            scene["vertices"].append(tuple(nums))
        else:
            scene["faces"].append((key == "s", tuple(n - 1 for n in nums)))
    for key in ("size", "camera", "ambient"):
        if key not in scene:
            raise SceneError(f"no {key} line")
    nv = len(scene["vertices"])
    if any(not 0 <= i < nv for _, idx in scene["faces"] for i in idx):
        raise SceneError("face uses a vertex that does not exist")
    return scene


# ---------------------------------------------------------------- vectors

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n else (0.0, 0.0, 0.0)


def camera_basis(eye, target):
    forward = _unit(_sub(target, eye))
    right = _unit(_cross(forward, (0.0, 1.0, 0.0)))
    up = _cross(right, forward)
    return right, up, forward


# ---------------------------------------------------------------- rendering

def render(scene):
    """The picture as bytes (width*height, row-major), 0 = background."""
    width, height = scene["size"]
    eye, target, fov = scene["camera"]
    right, up, forward = camera_basis(eye, target)
    focal = (height / 2) / math.tan(math.radians(fov) / 2)

    def view(p):
        d = _sub(p, eye)
        return (_dot(d, right), _dot(d, up), _dot(d, forward))

    def rotate(v):
        return (_dot(v, right), _dot(v, up), _dot(v, forward))

    verts = [view(p) for p in scene["vertices"]]
    faces = scene["faces"]

    # smooth vertex normals: sum of the (area-weighted) normals of smooth faces
    vnorm = [[0.0, 0.0, 0.0] for _ in verts]
    for smooth, (a, b, c) in faces:
        if smooth:
            n = _cross(_sub(verts[b], verts[a]), _sub(verts[c], verts[a]))
            for i in (a, b, c):
                acc = vnorm[i]
                acc[0] += n[0]
                acc[1] += n[1]
                acc[2] += n[2]
    vnorm = [_unit(n) for n in vnorm]

    npix = width * height
    depth = [math.inf] * npix
    owner = [-1] * npix
    bary = [None] * npix
    half_w, half_h = width / 2, height / 2

    for index, (smooth, (ia, ib, ic)) in enumerate(faces):
        a, b, c = verts[ia], verts[ib], verts[ic]
        normal = _cross(_sub(b, a), _sub(c, a))
        plane = _dot(normal, a)
        if plane == 0:
            continue                       # edge-on: the plane goes through the eye
        poly = _clip_near([a, b, c])
        if not poly:
            continue
        xs = [half_w + focal * p[0] / p[2] for p in poly]
        ys = [half_h - focal * p[1] / p[2] for p in poly]
        x0 = max(0, math.floor(min(xs) - 1))
        x1 = min(width - 1, math.ceil(max(xs) + 1))
        y0 = max(0, math.floor(min(ys) - 1))
        y1 = min(height - 1, math.ceil(max(ys) + 1))
        if x0 > x1 or y0 > y1:
            continue
        # edge functions: dot(d, cross(b, c)) etc. for d = (X, Y, 1)
        ea, eb, ec = _cross(b, c), _cross(c, a), _cross(a, b)
        step_a, step_b, step_c = ea[0] / focal, eb[0] / focal, ec[0] / focal
        step_n = normal[0] / focal
        X0 = (x0 + 0.5 - half_w) / focal
        for py in range(y0, y1 + 1):
            Y = -(py + 0.5 - half_h) / focal
            fa = ea[0] * X0 + ea[1] * Y + ea[2]
            fb = eb[0] * X0 + eb[1] * Y + eb[2]
            fc = ec[0] * X0 + ec[1] * Y + ec[2]
            den = normal[0] * X0 + normal[1] * Y + normal[2]
            row = py * width
            for px in range(x0, x1 + 1):
                if ((fa >= 0 and fb >= 0 and fc >= 0) or (fa <= 0 and fb <= 0 and fc <= 0)) \
                        and den != 0:
                    t = plane / den
                    i = row + px
                    if NEAR <= t < depth[i]:
                        depth[i] = t
                        owner[i] = index
                        bary[i] = (fa / den, fb / den, fc / den)
                fa += step_a
                fb += step_b
                fc += step_c
                den += step_n

    lights = [(_unit(rotate(d)), k) for d, k in scene["lights"]]
    ambient = scene["ambient"]
    shine = scene["shine"]
    fog = scene["fog"]
    face_normal = []
    for smooth, (ia, ib, ic) in faces:
        a, b, c = verts[ia], verts[ib], verts[ic]
        n = _cross(_sub(b, a), _sub(c, a))
        face_normal.append((_unit(n), _dot(n, a) > 0))   # (unit normal, seen from behind)

    out = bytearray(npix)
    for i in range(npix):
        index = owner[i]
        if index < 0:
            continue
        smooth, (ia, ib, ic) = faces[index]
        n, behind = face_normal[index]
        if smooth:
            wa, wb, wc = bary[i]
            na, nb, nc = vnorm[ia], vnorm[ib], vnorm[ic]
            n = _unit((wa * na[0] + wb * nb[0] + wc * nc[0],
                       wa * na[1] + wb * nb[1] + wc * nc[1],
                       wa * na[2] + wb * nb[2] + wc * nc[2]))
        if behind:
            n = (-n[0], -n[1], -n[2])
        t = depth[i]
        py, px = divmod(i, width)
        point = ((px + 0.5 - half_w) / focal * t, -(py + 0.5 - half_h) / focal * t, t)
        light = ambient
        to_eye = _unit((-point[0], -point[1], -point[2])) if shine else None
        for direction, strength in lights:
            lambert = _dot(n, direction)
            if lambert > 0:
                light += strength * lambert
                if shine:
                    h = _unit((direction[0] + to_eye[0], direction[1] + to_eye[1],
                               direction[2] + to_eye[2]))
                    s = _dot(n, h)
                    if s > 0:
                        light += strength * shine[0] * s ** shine[1]
        value = 255 * min(1.0, light)
        if fog:
            value *= min(1.0, max(0.0, (fog[1] - t) / (fog[1] - fog[0])))
        out[i] = max(1, int(value + 0.5))
    return bytes(out)


def _clip_near(poly):
    """The part of a polygon (view space) with z >= NEAR."""
    out = []
    for k, p in enumerate(poly):
        q = poly[(k + 1) % len(poly)]
        if p[2] >= NEAR:
            out.append(p)
        if (p[2] >= NEAR) != (q[2] >= NEAR):
            s = (NEAR - p[2]) / (q[2] - p[2])
            out.append((p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1]), NEAR))
    return out


def pgm(scene, pixels):
    width, height = scene["size"]
    return f"P5\n{width} {height}\n255\n".encode() + pixels


# ---------------------------------------------------------------- meshes

class Mesh:
    def __init__(self):
        self.vertices, self.faces = [], []

    def add(self, other, transform, flip=False):
        """Append another mesh; flip=True reverses its winding (it changes nothing drawn)."""
        base = len(self.vertices)
        self.vertices += [transform(p) for p in other.vertices]
        self.faces += [(s, tuple(i + base for i in (f[::-1] if flip else f)))
                       for s, f in other.faces]


def box(sx, sy, sz):
    m = Mesh()
    m.vertices = [(x * sx, y * sy, z * sz) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    for a, b, c, d in quads:
        m.faces += [(False, (a, b, c)), (False, (a, c, d))]
    return m


def pyramid(r, h):
    m = Mesh()
    m.vertices = [(-r, 0, -r), (r, 0, -r), (r, 0, r), (-r, 0, r), (0, h, 0)]
    m.faces = [(False, (0, 1, 2)), (False, (0, 2, 3))]
    m.faces += [(False, (b, a, 4)) for a, b in ((0, 1), (1, 2), (2, 3), (3, 0))]
    return m


def grid_surface(nu, nv, point, smooth, wrap_u=False, wrap_v=False):
    """Quads over a (u, v) grid; point(i, j) gives vertex (i, j)."""
    m = Mesh()
    cols = nu if wrap_u else nu + 1
    rows = nv if wrap_v else nv + 1
    m.vertices = [point(i, j) for j in range(rows) for i in range(cols)]
    for j in range(nv):
        for i in range(nu):
            a = j * cols + i
            b = j * cols + (i + 1) % cols
            c = ((j + 1) % rows) * cols + (i + 1) % cols
            d = ((j + 1) % rows) * cols + i
            m.faces += [(smooth, (a, b, c)), (smooth, (a, c, d))]
    return m


def sphere(r, nu, nv):
    m = Mesh()
    m.vertices = [(0, r, 0)]
    for j in range(1, nv):
        th = math.pi * j / nv
        for i in range(nu):
            ph = 2 * math.pi * i / nu
            m.vertices.append((r * math.sin(th) * math.cos(ph), r * math.cos(th),
                               -r * math.sin(th) * math.sin(ph)))
    m.vertices.append((0, -r, 0))
    bottom = len(m.vertices) - 1
    ring = lambda j, i: 1 + (j - 1) * nu + i % nu
    for i in range(nu):
        m.faces.append((True, (0, ring(1, i), ring(1, i + 1))))
        m.faces.append((True, (bottom, ring(nv - 1, i + 1), ring(nv - 1, i))))
    for j in range(1, nv - 1):
        for i in range(nu):
            a, b = ring(j, i), ring(j, i + 1)
            c, d = ring(j + 1, i + 1), ring(j + 1, i)
            m.faces += [(True, (a, d, c)), (True, (a, c, b))]
    return m


def torus(big, small, nu, nv):
    def point(i, j):
        u, v = 2 * math.pi * i / nu, 2 * math.pi * j / nv
        rr = big + small * math.cos(v)
        return (rr * math.cos(u), small * math.sin(v), -rr * math.sin(u))
    return grid_surface(nu, nv, point, True, True, True)


def cylinder(r, h, n):
    side = grid_surface(n, 1, lambda i, j: (r * math.cos(2 * math.pi * i / n), h * j,
                                            -r * math.sin(2 * math.pi * i / n)),
                        True, wrap_u=True)
    side.faces = [(s, (a, c, b)) for s, (a, b, c) in side.faces]
    for y, flip in ((0, True), (h, False)):
        cap = Mesh()
        cap.vertices = [(0, y, 0)] + [(r * math.cos(2 * math.pi * i / n), y,
                                       -r * math.sin(2 * math.pi * i / n)) for i in range(n)]
        for i in range(n):
            f = (0, 1 + i, 1 + (i + 1) % n)
            cap.faces.append((False, (f[0], f[2], f[1]) if flip else f))
        side.add(cap, lambda p: p)
    return side


def ground(half, cells, y=0.0):
    step = 2 * half / cells
    return grid_surface(cells, cells, lambda i, j: (-half + i * step, y, half - j * step), False)


def rock(rng, r, nu, nv):
    m = sphere(r, nu, nv)
    m.vertices = [tuple(c * rng.uniform(0.85, 1.15) for c in p) for p in m.vertices]
    return m


def place(rng, scale, at, spin=True):
    yaw = rng.uniform(0, 2 * math.pi)
    tilt = rng.uniform(-0.6, 0.6) if spin else 0.0
    cy, sy, ct, st = math.cos(yaw), math.sin(yaw), math.cos(tilt), math.sin(tilt)

    def transform(p):
        x, y, z = (c * scale for c in p)
        y, z = y * ct - z * st, y * st + z * ct
        x, z = x * cy + z * sy, -x * sy + z * cy
        return (x + at[0], y + at[1], z + at[2])
    return transform


# ---------------------------------------------------------------- scenes

def _fmt(value, rng=None, style="plain"):
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    if style == "odd" and rng:
        roll = rng.random()
        if roll < 0.25 and "." not in text:
            text += "." + "0" * rng.randint(1, 3)
        elif roll < 0.5 and "." in text:
            text += "0" * rng.randint(1, 2)
        elif roll < 0.6:
            sign = "-" if text.startswith("-") else ""
            text = sign + "0" * rng.randint(1, 2) + text.lstrip("-")
    return text


def _object(rng, kind, detail=1.0):
    if kind == "box":
        return box(rng.uniform(0.4, 1.2), rng.uniform(0.4, 1.2), rng.uniform(0.4, 1.2))
    if kind == "pyramid":
        return pyramid(rng.uniform(0.6, 1.2), rng.uniform(0.8, 2.0))
    n = lambda lo, hi: max(4, int(rng.randint(lo, hi) * detail))
    if kind == "sphere":
        return sphere(rng.uniform(0.7, 1.3), n(12, 24), n(8, 14))
    if kind == "torus":
        return torus(rng.uniform(0.9, 1.3), rng.uniform(0.25, 0.5), n(16, 32), n(8, 16))
    if kind == "cylinder":
        return cylinder(rng.uniform(0.4, 0.9), rng.uniform(1.0, 2.2), n(10, 24))
    return rock(rng, rng.uniform(0.7, 1.2), n(10, 18), n(7, 12))


def _scene(rng, group):
    """One random scene for a group; retried until it fits the limits."""
    while True:
        scene = _try_scene(rng, group)
        if len(scene["vertices"]) <= MAX_VERTICES and len(scene["faces"]) <= MAX_FACES:
            return scene


def _try_scene(rng, group):
    flat_kinds, round_kinds = ["box", "pyramid"], ["sphere", "torus", "cylinder", "rock"]
    width = rng.choice([96, 128, 160])
    height = rng.choice([72, 96, 120])
    objects = Mesh()
    count = rng.randint(1, 3)
    kinds = flat_kinds + round_kinds
    detail = 1.0
    fov = rng.uniform(35, 65)
    with_ground = rng.random() < 0.4
    lights = [(_light_dir(rng), rng.uniform(0.5, 0.9))]
    ambient = rng.uniform(0.05, 0.25)
    shine = fog = None
    if group == "basics":
        kinds, count, with_ground = flat_kinds, 1, False
    elif group == "depth":
        kinds, count, with_ground = flat_kinds + ["cylinder"], rng.randint(4, 7), True
    elif group == "smooth":
        kinds = round_kinds
    elif group == "lights":
        count = rng.randint(2, 4)
        lights = [(_light_dir(rng), rng.uniform(0.3, 0.8)) for _ in range(rng.randint(2, 4))]
        shine = (rng.uniform(0.3, 0.8), rng.choice([4, 8, 16, 24, 32]))
        ambient = rng.uniform(0.0, 0.3)
    elif group == "near plane":
        count, with_ground, fov = rng.randint(3, 6), True, rng.uniform(60, 85)
    elif group == "fog":
        count, with_ground = rng.randint(4, 8), True
    elif group == "big meshes":
        kinds, count, detail = round_kinds, rng.randint(1, 3), 2.4
        width, height = rng.choice([(256, 192), (240, 160), (192, 192)])
    elif group == "format":
        width, height = rng.choice([(33, 47), (101, 61), (150, 41), (47, 130), (64, 64)])
    if rng.random() < 0.3 and group not in ("lights", "basics"):
        shine = (rng.uniform(0.2, 0.6), rng.choice([8, 16, 32]))
    spread = 0.9 * (count - 1)
    for _ in range(count):
        at = (rng.uniform(-spread, spread), rng.uniform(0.6, 1.4), rng.uniform(-spread, spread))
        objects.add(_object(rng, rng.choice(kinds), detail),
                    place(rng, rng.uniform(0.7, 1.2), at), flip=rng.random() < 0.5)

    # aim the camera at the objects' bounding sphere
    lo = [min(p[k] for p in objects.vertices) for k in range(3)]
    hi = [max(p[k] for p in objects.vertices) for k in range(3)]
    centre = tuple((a + b) / 2 for a, b in zip(lo, hi))
    radius = max(math.dist(centre, p) for p in objects.vertices)
    aspect_fov = min(fov, 2 * math.degrees(math.atan(math.tan(math.radians(fov) / 2)
                                                     * width / height)))
    dist = radius / math.sin(math.radians(aspect_fov) / 2) * rng.uniform(0.8, 1.15)
    yaw = rng.uniform(0, 2 * math.pi)
    lift = rng.uniform(0.15, 0.75)
    if group == "near plane":
        dist *= rng.uniform(0.35, 0.55)
        lift = rng.uniform(0.0, 0.25)
    direction = (math.cos(yaw) * math.cos(lift), math.sin(lift), math.sin(yaw) * math.cos(lift))
    eye = tuple(c + dist * d for c, d in zip(centre, direction))
    if with_ground:
        eye = (eye[0], max(eye[1], 0.3), eye[2])
    target = tuple(c + rng.uniform(-0.15, 0.15) * radius for c in centre)
    scene = Mesh()
    scene.add(objects, lambda p: p)
    if group == "near plane":
        # something large right at the camera, cut open by the near plane
        ahead = _unit(_sub(target, eye))
        at = tuple(e + a * rng.uniform(0.2, 0.6) for e, a in zip(eye, ahead))
        scene.add(_object(rng, rng.choice(kinds)), place(rng, rng.uniform(0.8, 1.3), at),
                  flip=rng.random() < 0.5)
    if with_ground:
        scene.add(ground(dist + radius + 4, rng.choice([1, 2, 4, 8])), lambda p: p)
    if group == "fog":
        fog = (dist * rng.uniform(0.5, 0.8), dist * rng.uniform(1.4, 2.0))
    return {
        "size": (width, height), "camera": (eye, target, fov), "ambient": ambient,
        "lights": lights, "fog": fog, "shine": shine,
        "vertices": scene.vertices, "faces": scene.faces,
    }


def _light_dir(rng):
    th = rng.uniform(0, 2 * math.pi)
    el = rng.uniform(0.2, 1.3)
    return (math.cos(th) * math.cos(el), math.sin(el), math.sin(th) * math.cos(el))


def write(scene, rng, odd=False):
    """The scene as text; odd=True uses the unusual-but-valid spellings."""
    style = "odd" if odd else "plain"
    f = lambda v: _fmt(v, rng, style)
    sep = (lambda: rng.choice([" ", "  ", "\t", " \t "])) if odd else (lambda: " ")
    lines = []

    def emit(*parts):
        line = parts[0]
        for p in parts[1:]:
            line += sep() + p
        if odd and rng.random() < 0.08:
            line = sep() + line
        if odd and rng.random() < 0.08:
            line += sep() + "# " + rng.choice(["note", "v 1 2 3", "f 1 2 3", "x#y"])
        lines.append(line)

    header = []
    width, height = scene["size"]
    header.append(("size", str(width), str(height)))
    eye, target, fov = scene["camera"]
    header.append(("camera", *map(f, eye), *map(f, target), f(fov)))
    header.append(("ambient", f(scene["ambient"])))
    for d, k in scene["lights"]:
        header.append(("light", *map(f, d), f(k)))
    if scene["fog"]:
        header.append(("fog", *map(f, scene["fog"])))
    if scene["shine"]:
        header.append(("shine", f(scene["shine"][0]), str(scene["shine"][1])))
    body = [("v", *map(f, p)) for p in scene["vertices"]]
    faces = [("s" if s else "f", *(str(i + 1) for i in idx)) for s, idx in scene["faces"]]
    if odd:
        lines.append("# a scene for bytebench render")
        rng.shuffle(header)
        mixed = body + faces
        # keep vertex order but interleave faces anywhere
        order = sorted(range(len(mixed)), key=lambda k: (k if k < len(body)
                                                         else rng.uniform(0, len(body))))
        records = header[:2] + [mixed[k] for k in order] + header[2:]
        for rec in records:
            if rng.random() < 0.05:
                lines.append(rng.choice(["", "   ", "\t", "# comment line"]))
            emit(*rec)
    else:
        for rec in header + body + faces:
            emit(*rec)
    return "\n".join(lines) + "\n"


MAX_INPUT = 512 * 1024


def _check(text):
    """Raise if a generated scene breaks a promise of the task text."""
    scene = parse(text)
    width, height = scene["size"]
    eye, target, fov = scene["camera"]
    numbers = [x for p in scene["vertices"] for x in p] + list(eye) + list(target)
    problems = [
        len(text) > MAX_INPUT, not (16 <= width <= MAX_SIZE and 16 <= height <= MAX_SIZE),
        len(scene["vertices"]) > MAX_VERTICES, len(scene["faces"]) > MAX_FACES,
        not 1 <= len(scene["lights"]) <= 4, any(abs(x) >= 1000 for x in numbers),
        abs(camera_basis(eye, target)[2][1]) > 0.95,
        scene["fog"] is not None and not scene["fog"][0] < scene["fog"][1],
    ]
    if any(problems):
        raise SceneError(f"generated scene breaks the task limits: {problems}")


def cases(seed):
    """[(group, [(scene name, scene text)])], the same for the same seed."""
    rng = random.Random(seed)
    out = []
    for group in GROUPS:
        scenes = []
        for k in range(SCENES_PER_GROUP):
            scene = _scene(rng, group)
            text = write(scene, rng, odd=(group == "format"))
            _check(text)
            name = f"{group.replace(' ', '-')}-{k + 1}"
            scenes.append((name, text))
        out.append((group, scenes))
    return out


# ---------------------------------------------------------------- reference cache

def _cache_dir():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "bytebench-out", "render-cache")


def reference(name, text, seed):
    """Reference picture bytes (with the PGM header), cached on disk by content."""
    import hashlib
    key = hashlib.sha256(f"{VERSION}\n{text}".encode()).hexdigest()[:24]
    path = os.path.join(_cache_dir(), f"{key}.pgm")
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        pass
    scene = parse(text)
    data = pgm(scene, render(scene))
    os.makedirs(_cache_dir(), exist_ok=True)
    tmp = path + f".{os.getpid()}"
    with open(tmp, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)
    return data


VERSION = 1  # bump when render() changes, to drop cached pictures


# ---------------------------------------------------------------- scoring

def split_pgm(data):
    """(width, height, pixels) of a binary PGM with the exact header this task asks for."""
    parts = data.split(b"\n", 3)
    if len(parts) < 4 or parts[0] != b"P5" or parts[2] != b"255":
        return None
    dims = parts[1].split(b" ")
    if len(dims) != 2 or not all(d.isdigit() for d in dims):
        return None
    return int(dims[0]), int(dims[1]), parts[3]


def compare(got, want):
    """Pixel score of one scene: (score 0..1, note, bad pixels or None)."""
    from . import score as metrics
    w = split_pgm(want)
    g = split_pgm(got)
    if g is None:
        return 0.0, "no valid PGM header (want b'P5\\n%d %d\\n255\\n')" % w[:2], None
    if g[:2] != w[:2]:
        return 0.0, f"size {g[0]}x{g[1]}, want {w[0]}x{w[1]}", None
    width, height, want_px = w
    if len(g[2]) != len(want_px):
        return 0.0, f"{len(g[2])} pixel bytes, want {len(want_px)}", None
    result = metrics.compare_gray(g[2], want_px, width, height, tolerance=TOLERANCE)
    return result["score"], f"{result['wrong_pixels']} wrong pixels", result["bad"]


def picture(path, got, want, bad, scale=2):
    """PNG of [your output | reference | wrong pixels: red = too dark/missing, cyan = extra]."""
    from . import score as metrics
    w = split_pgm(want)
    width, height, want_px = w
    g = split_pgm(got)
    got_px = g[2] if g and g[:2] == w[:2] and len(g[2]) == len(want_px) else bytes(len(want_px))
    bad = bad or {}
    gap = 4
    rows = []
    for y in range(height):
        line = bytearray()
        for panel in range(3):
            for x in range(width):
                i = y * width + x
                if panel == 0:
                    px = (got_px[i],) * 3
                elif panel == 1:
                    px = (want_px[i],) * 3
                else:
                    kind = bad.get(i)
                    v = want_px[i] // 3
                    px = (255, 60, 60) if kind == "missing" else (60, 255, 255) if kind else (v, v, v)
                line += bytes(px) * scale
            if panel < 2:
                line += bytes((40, 40, 40)) * gap * scale
        for _ in range(scale):
            rows.append(bytes(line))
    metrics.png(path, (3 * width + 2 * gap) * scale, height * scale, rows)


def run_cases(data, seed=PUBLIC_SEED, timeout=10.0, show=6, outdir=None):
    """Run the program once per scene. Returns (report dict, first bad run or None).

    With outdir, writes <scene>.in, .expected.pgm, .got.pgm and .png there.
    """
    from . import runner
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    groups, failures, bad_run, all_clean = [], [], None, True
    passed = total = 0
    pixel_scores = []
    for group, scenes in cases(seed):
        good, statuses = 0, []
        for name, text in scenes:
            want = reference(name, text, seed)
            result = runner.run(data, timeout=timeout, stdin=text.encode(),
                                stdout_cap=2 * len(want) + 4096)
            clean = result["exit_code"] == 0 and not result["signal"] and not result["timed_out"]
            if not clean:
                all_clean = False
                bad_run = bad_run or (name, result)
                statuses.append("TIMEOUT" if result["timed_out"] else
                                result["signal"] or f"exit {result['exit_code']}")
            got = result["stdout"]
            score, note, bad = compare(got, want)
            pixel_scores.append(score)
            ok = clean and score >= PASS_PIXELS
            good += ok
            if not ok and len(failures) < show:
                failures.append((group, name, f">= {PASS_PIXELS:.0%} of pixels right",
                                 f"{score:.2%} ({note})"))
            if outdir:
                base = os.path.join(outdir, name)
                for suffix, content in ((".in", text.encode()), (".expected.pgm", want),
                                        (".got.pgm", got)):
                    with open(base + suffix, "wb") as handle:
                        handle.write(content)
                picture(base + ".png", got, want, bad)
        status = statuses[0] if statuses else "ok"
        groups.append({"group": group, "correct": good, "lines": len(scenes), "status": status})
        passed += good
        total += len(scenes)
    return {"mean_score": round(passed / total, 4), "correct": passed, "lines": total,
            "clean_exit": all_clean, "groups": groups, "failures": failures,
            "pixel_score": round(sum(pixel_scores) / len(pixel_scores), 4)}, bad_run
