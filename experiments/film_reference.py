"""Render the reference lighting cards of the film task.

    python3 experiments/film_reference.py [SAMPLES] [public hidden]

A plain path tracer written from tasks/film/TASK.md: Lambertian surfaces, the
light sampled directly at every hit, 8 bounces, cosine-weighted directions. It
stores only what the scorer compares (the average colour of each 10x10 block) in
tasks/film/card-<name>.json. Not copied into agents' workspaces.
"""

import json
import math
import multiprocessing
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bytebench import film  # noqa: E402

WHITE, RED, GREEN = (0.75, 0.75, 0.75), (0.75, 0.25, 0.25), (0.25, 0.75, 0.25)
BOUNCES = 8


def hit_sphere(ox, oy, oz, dx, dy, dz, sphere):
    cx, cy, cz, r = sphere
    px, py, pz = ox - cx, oy - cy, oz - cz
    a = dx * dx + dy * dy + dz * dz
    b = px * dx + py * dy + pz * dz
    disc = b * b - a * (px * px + py * py + pz * pz - r * r)
    if disc <= 0:
        return None
    root = math.sqrt(disc)
    t = (-b - root) / a
    if t > 1e-6:
        return t
    t = (-b + root) / a
    return t if t > 1e-6 else None


def nearest(ox, oy, oz, dx, dy, dz, spheres):
    """(distance, normal, albedo, is the light) of the first surface, or None."""
    best, found = 1e30, None
    for axis, value, normal, albedo in (
            (0, -1.0, (1.0, 0.0, 0.0), RED), (0, 1.0, (-1.0, 0.0, 0.0), GREEN),
            (1, 0.0, (0.0, 1.0, 0.0), WHITE), (1, 2.0, (0.0, -1.0, 0.0), WHITE),
            (2, 1.0, (0.0, 0.0, -1.0), WHITE)):
        d = (dx, dy, dz)[axis]
        if d == 0:
            continue
        t = (value - (ox, oy, oz)[axis]) / d
        if not 1e-6 < t < best:
            continue
        x, y, z = ox + dx * t, oy + dy * t, oz + dz * t
        if (axis != 0 and not -1 <= x <= 1) or (axis != 1 and not 0 <= y <= 2) \
                or (axis != 2 and not -1 <= z <= 1):
            continue
        best, found = t, (normal, albedo, value == 2.0 and axis == 1)
    for sphere in spheres:
        t = hit_sphere(ox, oy, oz, dx, dy, dz, sphere)
        if t is not None and t < best:
            r = sphere[3]
            normal = ((ox + dx * t - sphere[0]) / r, (oy + dy * t - sphere[1]) / r,
                      (oz + dz * t - sphere[2]) / r)
            best, found = t, (normal, WHITE, False)
    return (best,) + found if found else None


def radiance(ox, oy, oz, dx, dy, dz, scene, rand):
    spheres, lx, lz, h, light = scene
    total = [0.0, 0.0, 0.0]
    weight = [1.0, 1.0, 1.0]
    for bounce in range(BOUNCES + 1):
        hit = nearest(ox, oy, oz, dx, dy, dz, spheres)
        if hit is None:
            break
        t, normal, albedo, ceiling = hit
        x, y, z = ox + dx * t, oy + dy * t, oz + dz * t
        if ceiling and abs(x - lx) <= h and abs(z - lz) <= h:
            if bounce == 0:                 # later hits are counted by the direct sample
                total = [total[i] + weight[i] * light[i] for i in range(3)]
            break
        if bounce == BOUNCES:
            break
        nx, ny, nz = normal
        x, y, z = x + nx * 1e-5, y + ny * 1e-5, z + nz * 1e-5
        weight = [weight[i] * albedo[i] for i in range(3)]
        # the light, sampled directly
        sx, sz = lx + (2 * rand() - 1) * h, lz + (2 * rand() - 1) * h
        wx, wy, wz = sx - x, 2.0 - y, sz - z
        d2 = wx * wx + wy * wy + wz * wz
        d = math.sqrt(d2)
        cos_here = (nx * wx + ny * wy + nz * wz) / d
        cos_light = wy / d
        if cos_here > 0 and cos_light > 0:
            blocked = False
            for sphere in spheres:
                s = hit_sphere(x, y, z, wx, wy, wz, sphere)
                if s is not None and s < 1:
                    blocked = True
                    break
            if not blocked:
                g = cos_here * cos_light * 4 * h * h / (d2 * math.pi)
                total = [total[i] + weight[i] * light[i] * g for i in range(3)]
        # the next direction, cosine-weighted about the normal
        u, v = rand(), rand()
        radius, angle = math.sqrt(u), 2 * math.pi * v
        a, b, c = radius * math.cos(angle), radius * math.sin(angle), math.sqrt(1 - u)
        if abs(nx) < 0.9:
            tx, ty, tz = 0.0, nz, -ny
        else:
            tx, ty, tz = -nz, 0.0, nx
        length = math.sqrt(tx * tx + ty * ty + tz * tz)
        tx, ty, tz = tx / length, ty / length, tz / length
        bx, by, bz = ny * tz - nz * ty, nz * tx - nx * tz, nx * ty - ny * tx
        ox, oy, oz = x, y, z
        dx, dy, dz = (tx * a + bx * b + nx * c, ty * a + by * b + ny * c,
                      tz * a + bz * b + nz * c)
    return total


def block(job):
    index, samples, card = job
    lx, lz, h, ax, az, ar, bx, bz, br = card[:9]
    scene = (((ax, ar, az, ar), (bx, br, bz, br)), lx, lz, h, card[9:])
    rand = random.Random(1000 + index).random
    size = film.CARD_BLOCK
    by, bx_ = divmod(index, film.WIDTH // size)
    side = int(math.sqrt(samples))
    total = [0.0, 0.0, 0.0]
    for py in range(by * size, (by + 1) * size):
        for px in range(bx_ * size, (bx_ + 1) * size):
            pixel = [0.0, 0.0, 0.0]
            for i in range(side * side):
                jx = (i % side + rand()) / side
                jy = (i // side + rand()) / side
                value = radiance(0.0, 1.0, -3.8, (px + jx - 160) / 250, (90 - py - jy) / 250, 1.0,
                                 scene, rand)
                pixel = [pixel[c] + value[c] for c in range(3)]
            for c in range(3):
                total[c] += round(255 * min(1.0, pixel[c] / (side * side)) ** (1 / 2.2))
    return [round(t / (size * size), 2) for t in total]


def main(argv):
    samples = int(argv[0]) if argv else 144
    names = argv[1:] or ["public", "hidden"]
    count = (film.WIDTH // film.CARD_BLOCK) * (film.HEIGHT // film.CARD_BLOCK)
    with multiprocessing.Pool() as pool:
        for name in names:
            jobs = [(i, samples, film.CARDS[name]) for i in range(count)]
            blocks = pool.map(block, jobs, chunksize=1)
            path = os.path.join(film.TASKS_DIR, f"card-{name}.json")
            with open(path, "w", newline="\n") as handle:
                json.dump({"samples": samples, "card": film.CARDS[name], "blocks": blocks}, handle,
                          separators=(",", ":"))
            print(path, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
