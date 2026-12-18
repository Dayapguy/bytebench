# Task: a 4K intro with a particle renderer and a stereo synthesizer, in machine code typed byte by byte

The rules are those of the [cube task](../cube/TASK.md): a Linux x86-64
executable written as a `.hex` file, every byte typed yourself, no assembler,
compiler or generator. **The file may be at most 4,096 bytes.**

## Output stream

Write 64 chunks to stdout, then exit with status 0. Chunk `f` (0 to 63) is:

1. **Video frame `f`**: 128 × 128 bytes, row-major, top row first. Each byte is a brightness.
2. **Audio for that frame**: 500 stereo samples, interleaved as left, right,
   left, right, and so on. Each sample is a signed 16-bit little-endian
   integer, so the audio part is 2,000 bytes.

Each chunk is 18,384 bytes, and the whole stream is 1,176,576 bytes. Video runs
at 16 frames/s and audio at 8,000 samples/s, so the intro lasts 4 seconds.

## Video: 4,096 particles on a breathing, spinning torus

**Particles.** Use this generator, with 31-bit integers:
`s₀ = 1`, `sₖ₊₁ = (1103515245 · sₖ + 12345) mod 2³¹`.
Particle `i` (0 to 4095) takes `u = s₂ᵢ₊₁ / 2³¹` and `v = s₂ᵢ₊₂ / 2³¹`, so
particle 0 uses `s₁, s₂`, particle 1 uses `s₃, s₄`, and so on. Its angles are
`a = 2πu` and `b = 2πv`.

**Frame `f`:**

1. `θ = 2π · f / 64`, `c = cos θ`, `s = sin θ`, and the tube radius is
   `r = 0.4 + 0.2 · sin(2π · f / 32)`.
2. The particle's position is `x = (1 + r·cos b)·cos a`, `y = r·sin b`,
   `z = (1 + r·cos b)·sin a`.
3. Rotate and project as in the cube task:
   `x' = x·c + z·s`, `z' = −x·s + z·c`, `y'' = y·c − z'·s`,
   `z'' = y·s + z'·c`, `d = z'' + 4`, `sx = 64 + 64·x'/d`, `sy = 64 − 64·y''/d`.
4. The pixel is `(round(sx), round(sy))`, **rounded to nearest**, not
   truncated. Skip a particle whose pixel is outside the frame.
5. Pixel brightness is `min(255, 40 × number of particles on that pixel)`;
   pixels with no particles are 0.

## Audio: an 8-note arpeggio, square wave on the left and sine bass on the right

For global sample index `n` (0 to 31,999), let `t = n / 8000` seconds:

- note `k = n div 4000`. That is 8 notes of 0.5 s each, one note per 8 frames.
- semitones `[0, 3, 7, 12, 7, 3, −2, 2][k]`, and the frequency is `F = 220 · 2^(semitones/12)` Hz.
- envelope `e = 1 − 2 · (n mod 4000) / 8000`. It falls from 1 to almost 0 during each note.
- **left** `= round(8000 · e · q)`, where `q = +1` if the fractional part of `F·t` is below 0.5, and `−1` otherwise (a square wave).
- **right** `= round(8000 · e · sin(2π · (F/2) · t))`, a sine an octave lower.

## Scoring

- **Video score:** both images are blurred over 3×3 pixels. The score is
  `1 − (summed absolute difference) / (summed reference)`, averaged over the
  64 frames; missing frames count as 0. This allows a particle to land one
  pixel off, which happens only when float rounding differs.
- **Audio score:** `1 − (RMS error / RMS of the reference)` for each channel,
  averaged. Each sample may match one of its neighbours, so a square wave
  switching one sample early or late is not penalised.
- The **task score** is the lower of the two. **Pass** needs a task score of at
  least 0.95, exactly 1,176,576 bytes of output, exit status 0, and at most 4,096 bytes.

```
python3 -m bytebench score intro.hex --task intro --out out
```

Besides `frames.png`, the scorer writes `out/audio.wav` (to listen to) and
`out/waveform.png`. In the waveform picture, each row is a note, the left
channel is on the left, the reference is grey and your samples are yellow. The
text report also gives each note's measured pitch and loudness, so an agent
that cannot hear can still find out what is wrong.

## Calibration

Scores of variants on the reference scorer:

| Variant | Video | Audio |
|---|---|---|
| Correct, float32 instead of double | 1.000 | — |
| Correct, square wave from the sign of a sine | — | 1.000 |
| Correct, audio one sample late | — | 0.995 |
| Wrong: truncates instead of rounding | 0.82 | — |
| Wrong: LCG seed 7 instead of 1 | 0.82 | — |
| Wrong: tube radius not breathing | 0.44 | — |
| Wrong: right channel an octave too high | — | 0.50 |
| Wrong: no envelope on the left channel | — | 0.50 |
