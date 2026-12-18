# Task: rotating wireframe cube, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes. Use the
bytebench tools to check, run and score your work as often as you like.

## What the program must do

Write **64 frames** to stdout (file descriptor 1), then exit with status 0.
Each frame is **128 × 128 bytes**, row-major (top row first), one byte per
pixel: `0` = background, any other value = lit. That is 1,048,576 bytes in all.

Frame `f` (0 to 63) shows the 12 edges of the cube with corners `(±1, ±1, ±1)`:

1. `θ = 2π · f / 64`, `c = cos θ`, `s = sin θ`
2. Rotate about Y: `x' = x·c + z·s`, `z' = −x·s + z·c`
3. Then about X: `y'' = y·c − z'·s`, `z'' = y·s + z'·c`
4. Project: `d = z'' + 4`, `sx = 64 + 64·x'/d`, `sy = 64 − 64·y''/d`
5. Draw a 1-pixel line between the projected corners of each edge. Draw all 12
   edges, hidden ones included.

Any reasonable line method and rounding is fine. Scoring allows one pixel of error.

## Scoring

- Per frame: **precision** is the share of your lit pixels within 1 pixel of a
  reference pixel. **Recall** is the share of reference pixels within 1 pixel of
  one of yours. F1 combines the two. Missing frames score 0.
- **Pass** needs a mean F1 ≥ 0.95, exactly 1,048,576 bytes of output, exit
  status 0, and a file of at most **4,096 bytes**.
- Smaller passing files are better.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check  cube.hex             # header errors + decoded listing next to your comments
    python3 -m bytebench run    cube.hex --trace     # run it; crash = instruction, registers, fault address, syscalls
    python3 -m bytebench score  cube.hex --out out   # pass/fail, F1, and out/frames.png (yours | reference | overlay)

Start from `examples/exit0.hex` (the smallest valid program) or
`examples/blank.hex` (writes 64 empty frames; it scores 0, but the output side
already works).
