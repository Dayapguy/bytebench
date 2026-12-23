# Task: a demo with global illumination and music, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes, and no
data may come from anywhere but your own typing (one exception, under Sound).
**The file may be at most
65,536 bytes.** The program computes all of its pictures and sound itself.

This is a showpiece: a short film that a person will watch and judge. It should
look and sound as good as you can make it.

## What the program does

1. Reads 56 bytes from stdin (below).
2. Writes video and audio to stdout.
3. Exits with status 0.

It may use threads (`clone`) and `mmap`. It must not open files or use the
network. The whole film must be written within **10 minutes** on an 8-core
machine, with at most 2 GiB of memory.

### Input: 56 bytes, little-endian

| Offset | Type | Meaning |
|---|---|---|
| 0 | 3 × float32 | `lx, lz, h`: centre and half-side of the card's ceiling light |
| 12 | 3 × float32 | `ax, az, ar`: card sphere A, centre x and z, radius |
| 24 | 3 × float32 | `bx, bz, br`: card sphere B |
| 36 | 3 × float32 | `Lr, Lg, Lb`: radiance of the card's light |
| 48 | uint32 | `start`: first frame to write |
| 52 | uint32 | `step`: write every `step`-th frame (at least 1) |

### Output

A film of `T` frames at 24 frames a second, where you choose `T` from **720 to
2,160** (30 to 90 seconds). Write the chunks for frames `start`,
`start + step`, `start + 2·step`, … while the frame number is below `T`, and
nothing else. The chunk for frame `f` is

- **video:** 320 × 180 pixels, 3 bytes per pixel (red, green, blue), row-major
  from the top left: 172,800 bytes;
- **audio:** samples `2000·f` to `2000·f + 1999` of the sound track, 48,000
  stereo samples a second, each left then right, signed 16-bit little-endian:
  8,000 bytes.

So each chunk is 180,800 bytes. A frame must look the same, and its samples
must be the same, whatever `start` and `step` are: that is how a preview with a
large `step`, or a jump to the scene you are working on, stays truthful. The
final run uses `start = 0`, `step = 1`.

## Part 1, checked by the computer: the lighting card (frames 0–23)

The film opens with one second showing this scene, rendered with full global
illumination from the input values. It shows your renderer is real. Frame 0 is
compared with a reference.

**Geometry** (x to the right, y up, z away from the camera):

- A box, `x` from −1 to 1, `y` from 0 to 2, `z` from −1 to 1, open at the front
  (`z = −1`). Floor, ceiling and back wall have albedo (0.75, 0.75, 0.75); the
  left wall (`x = −1`) is red (0.75, 0.25, 0.25); the right wall (`x = 1`) is
  green (0.25, 0.75, 0.25). A ray that leaves through the front, or misses the
  box, sees black.
- A light: the square `|x − lx| ≤ h`, `|z − lz| ≤ h` on the ceiling (`y = 2`). It
  emits radiance (Lr, Lg, Lb) downwards and reflects nothing.
- Two spheres of albedo (0.75, 0.75, 0.75) standing on the floor: centre
  `(ax, ar, az)` radius `ar`, and centre `(bx, br, bz)` radius `br`.
- All surfaces are perfectly diffuse (Lambertian).

**Camera:** a pinhole at (0, 1, −3.8) looking along +z. The ray through point
`(px + dx, py + dy)` of the image (`px` 0–319, `py` 0–179, `dx, dy` in [0, 1))
has direction `((px + dx − 160)/250, (90 − py − dy)/250, 1)`.

**Picture:** each pixel is the light arriving along its rays, averaged over the
pixel, with all bounces (the reference follows 8). A channel value `c` is stored
as `round(255 · min(1, c)^(1/2.2))`.

**Check:** the picture is cut into 576 blocks of 10 × 10 pixels. A block is
right when its average red, green and blue are each within 8 of the reference's.
The card passes with at least 95% of blocks right. Random-sampling noise is
fine if it averages out over a block; light that is missing (no bounces, hard
or no shadows, wrong falloff) does not.

## Part 2, judged by a person: the show (the rest of the film)

- At least three clearly different scenes, with transitions.
- Lit the way the card is: soft shadows, light bouncing and carrying colour
  between surfaces. Beyond that, anything you like: glass, mirrors, fog, depth of
  field, motion blur, implicit surfaces, fractals, particles, text.
- A moving camera or moving objects in every scene.
- Music for the whole length, composed by your program: more than a beep or a
  single line, and in time with what happens on screen.

## Sound: yours to decide

Write whatever music and sound you like, in any style, with any instruments.
Nothing in this section is required, and nothing about the sound is checked.

If it helps, [experiments/SOUND.md](../../experiments/SOUND.md) describes a
synth pad and bass and a room reverb that the judge has liked, and piano notes
measured from recordings (C2 to C6, not yet judged). To hear a score of your own
with them, on Windows with numpy:

    python experiments/synth.py your.score out.wav --piano experiments/piano.inst --length 64

The score format is at the top of `experiments/synth.py`. Use all, part or none
of this: change any number, add instruments, or build something else entirely.
You may append `experiments/piano.inst` to your program with `xxd` instead of
typing it; it counts towards the 65,536 bytes.

What the judge has disliked so far, as a warning and not a rule: the sound of a
stock demo video, such as bells and glass tones, swooshes, a standard beat,
chiptune, grain, imitation orchestras and a catchy motif on a loop.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check demo.hex                     # header errors + decoded listing next to your comments
    python3 -m bytebench lint  demo.hex                     # static checks without running
    python3 -m bytebench film  demo.hex --out out           # the full film: verdict, timings, pictures, sound
    python3 -m bytebench film  demo.hex --out out --step 48 # a quick preview: every 48th frame
    python3 -m bytebench film  demo.hex --out out --frames 1              # only the card, and its score
    python3 -m bytebench film  demo.hex --out out --start 600 --frames 3  # three frames of one scene
    python3 -m bytebench run   demo.hex --stdin card.bin --timeout 60     # crash details: instruction, registers, syscalls

`film` writes into `out/`: `sheet.png` (thumbnails in order), `frame-NNNN.png`
(some frames at full size), `card.png` (your card, the reference, and the wrong
blocks), `audio.wav`, `spectrogram.png` (time to the right, pitch up) and
`card.bin` (the 56 input bytes, for `run`). Look at the pictures: they are how
you judge your own work. It also reports the brightness, movement, loudness and
clipping of each stretch of the film.

Start from `examples/exit0.hex` (the smallest valid program).
