# Task: a 3D scene renderer, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes. Use the
bytebench tools to check, run and score your work as often as you like.

This is the large task. The program reads a 3D scene it has never seen and
renders it: number parsing, a look-at camera, perspective, clipping at the
near plane, a depth buffer, smooth normals, diffuse and specular light,
two-sided faces and fog. The final ranking uses **hidden scenes**: different
from the ones `score` shows you, but generated the same way.

## Input

Read all of stdin (file descriptor 0) until `read` returns 0. The input is
ASCII text, at most 512 KiB. Each line holds one record: a keyword and its
numbers, separated by one or more spaces or tabs. Lines may start or end with
spaces or tabs. `#` starts a comment that runs to the end of the line. Blank
lines and comment-only lines may appear anywhere. Lines end in `\n`.

| Record | Meaning |
|---|---|
| `size W H` | picture width and height in pixels, integers, 16 to 256 |
| `camera ex ey ez tx ty tz fov` | eye position, the point it looks at, vertical field of view in degrees |
| `ambient a` | ambient light, 0 to 1 |
| `light dx dy dz i` | a directional light: direction **towards** the light (not unit length), intensity |
| `fog near far` | optional: linear fog by view depth (see below) |
| `shine k p` | optional: specular strength k, integer exponent p (1 to 64) |
| `v x y z` | a vertex; vertices are numbered 1, 2, 3, ... in the order of their `v` lines |
| `f a b c` | a flat triangle on vertices a, b, c (integers) |
| `s a b c` | a smooth triangle on vertices a, b, c (integers) |

There is exactly one `size`, `camera` and `ambient` line, one to four `light`
lines, at most one `fog` and one `shine` line, at most 8,192 vertices and at
most 8,192 triangles. Records may come in any order: a triangle may name a
vertex whose `v` line comes later.

Numbers are decimal: an optional `-`, one or more digits, and optionally a `.`
followed by one or more digits (`3`, `-0.25`, `12.500`, `007.5`). No `+`, no
exponents. Every value has magnitude below 1,000.

## The picture

**Camera.** `forward = normalize(target - eye)`,
`right = normalize(cross(forward, (0, 1, 0)))`, `up = cross(right, forward)`.
A point p has view coordinates `x = dot(p - eye, right)`,
`y = dot(p - eye, up)`, `z = dot(p - eye, forward)` (z is the view depth).
The camera never looks straight up or down.

**Pixels.** With `f = (H / 2) / tan(fov / 2)`, pixel (px, py) (px from 0 at
the left, py from 0 at the top) looks along the ray through the view-space
point `((px + 0.5 - W/2) / f, -(py + 0.5 - H/2) / f, 1)`. The pixel shows the
triangle that this ray meets first, counting only hits at view depth
`z >= 0.1` (the near plane). Triangles may cross the near plane and may reach
behind the camera: only their part at `z >= 0.1` is drawn. A pixel whose ray
hits nothing is background: value 0.

**Normals.** For triangle (a, b, c), the face normal is
`n = normalize(cross(b - a, c - a))`. A flat triangle uses n everywhere. A
smooth triangle uses, at the hit point, the normalized blend of its three
**vertex normals** with the hit point's barycentric weights. The vertex
normal of vertex v is `normalize(sum of cross(b - a, c - a))` over every
smooth triangle that uses v (the cross products are not normalized first, so
bigger triangles count more). Flat triangles do not count towards vertex
normals.

**Two-sided.** Triangles have no front or back: if the camera sees the side
that n points away from (if `dot(n, a - eye) > 0`), the normal used for light
(the face normal or the blended one) is negated.

**Light.** At the hit point P with normal N (unit length), V the unit vector
from P to the eye, and for each light L the unit direction towards it, with
intensity i:

    b = ambient
    for each light:  if dot(N, L) > 0:
                         b += i * dot(N, L)
                         if shine k p is given:  H = normalize(L + V)
                                                 if dot(N, H) > 0:  b += i * k * dot(N, H)^p
    value = 255 * min(1, b)
    with fog near far:   value *= clamp((far - z) / (far - near), 0, 1)      (z = view depth of P)
    pixel = max(1, round(value))

So every pixel that shows a triangle is at least 1, and background is 0.

## Output

Write a binary PGM picture to stdout: the ASCII header `P5\nW H\n255\n`
(W and H in decimal), then W*H bytes, one per pixel, row by row from the top
left. Then exit with status 0.

## Scoring

There are 24 scenes in 8 groups of 3: basics, depth, smooth, lights, near
plane, fog, big meshes and format (comments, tabs, odd numbers, odd sizes,
records in any order). Each scene is a separate run of your program, with 10
seconds allowed.

- A scene is right when the header is exact and at least **98%** of the
  pixels that are non-zero in either picture match the reference within
  **±4**. At edges, a pixel also counts as right when it matches a neighbour
  (so the exact rule for pixels on triangle edges does not matter).
  Calibration: a correct renderer in 32-bit floats, written in a different way
  from the reference, scores 100% on every scene. Gouraud shading, ignoring
  the near plane, one-sided faces or plain averaging of vertex normals each
  fail several scenes.
- Score = the share of scenes right. **Pass** needs all 24, exit status 0 on
  every run, and a file of at most **16,384 bytes**. The tight limit is
  **4,096 bytes**.
- `score` uses the public scenes. The leaderboard (`rank`) re-scores with
  hidden scenes, so a program that only fits the public ones does not pass.
- Smaller passing files are better.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check  render.hex                       # header errors + decoded listing next to your comments
    python3 -m bytebench run    render.hex --stdin scene.txt --stdout out.pgm --trace
                                                                 # run it on one scene; crash = instruction, registers, syscalls
    python3 -m bytebench score  render.hex --task render --out out  # pass/fail per scene, and for each scene
                                                                 # out/<scene>.in .expected.pgm .got.pgm and a .png
                                                                 # of [yours | reference | wrong pixels]

Start from `examples/exit0.hex` (the smallest valid program).
