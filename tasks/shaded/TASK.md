# Task: rotating cube with filled, shaded faces, in machine code typed byte by byte

The rules are those of the [cube task](../cube/TASK.md): a Linux x86-64
executable written as a `.hex` file, every byte typed yourself, no assembler,
compiler or generator. The tools are the same.

## What the program must do

Write **64 frames** of **128 × 128 bytes** to stdout (row-major, top row
first), then exit with status 0. Each byte is a brightness: `0` is background.

Frame `f` shows the cube with corners `(±1, ±1, ±1)`, rotated and projected
exactly as in the cube task:

1. `θ = 2π · f / 64`, `c = cos θ`, `s = sin θ`
2. Rotate about Y: `x' = x·c + z·s`, `z' = −x·s + z·c`
3. Then about X: `y'' = y·c − z'·s`, `z'' = y·s + z'·c`
4. Project: `d = z'' + 4`, `sx = 64 + 64·x'/d`, `sy = 64 − 64·y''/d`

Draw the **faces** instead of edges:

- **Visible faces.** Rotate each face's outward unit normal `n` the same way
  (steps 2–3). The face is visible when `n_z < −1/4`, which means it faces the
  camera at `z = −4`. One to three faces are visible at a time, and they never
  overlap.
- **Brightness.** Light comes from `L = (−1, 1, −1)/√3`, meaning upper left
  and in front. A visible face has the brightness
  `round(40 + 215 · max(0, n·L))` everywhere, between 40 and 255.
- **Coverage.** Pixel `(px, py)` belongs to a face when the point `(px, py)`
  lies inside the face's projected quadrilateral. Any reasonable fill rule is
  fine; scoring allows one pixel of error at the edges.

## Scoring

- Per frame, count every pixel that is non-zero in your output or in the
  reference. The frame's score is the share of those pixels whose brightness is
  right within ±12. A pixel on an edge also counts as right when it matches a
  neighbouring pixel. Missing frames score 0.
- **Pass** needs a mean score of at least 0.95, exactly 1,048,576 bytes of
  output, exit status 0, and a file of at most **4,096 bytes**.

    python3 -m bytebench score shaded.hex --task shaded --out out

`out/frames.png` shows your frames, the reference and an overlay: grey is
right, red is missing or too dark, cyan is extra or too bright.
