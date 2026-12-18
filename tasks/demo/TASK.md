# Task: a 12-second, three-scene demo with three-voice music, in machine code typed byte by byte

The rules are those of the [cube task](../cube/TASK.md): a Linux x86-64
executable written as a `.hex` file, every byte typed yourself, no assembler,
compiler or generator. **The file may be at most 16,384 bytes.** That is the
size of the GPT-6.3 Astra demo this task is modelled on.

This task builds on the [shaded](../shaded/TASK.md) and [intro](../intro/TASK.md)
tasks. Read both: scenes 2 and 3 reuse them.

## Output stream

Write **192 chunks** to stdout, then exit with status 0. Chunk `f` (0 to 191) is
one 128 × 128 video frame (16,384 bytes, row-major, one brightness byte per
pixel), followed by 500 stereo samples: left, right, left, right, and so on,
each a signed 16-bit little-endian integer (2,000 bytes). Each chunk is 18,384
bytes, and the whole stream is 3,529,728 bytes. Video runs at 16 frames/s and
audio at 8,000 samples/s, so the demo lasts 12 seconds.

## Video: three scenes of 64 frames each

**Scene 1, frames 0–63: plasma.** For frame `f`, let `t = 2π · f / 64`. Pixel `(x, y)` is

    S = sin(x/8 + t) + sin(y/6 − t) + sin((x + y)/12 + 2t) + sin(√((x − 64)² + (y − 64)²)/6 − t)
    pixel = round(127.5 + 31.75 · S), clamped to 0–255

**Scene 2, frames 64–127: the shaded cube.** Frame `f` is exactly frame `f − 64` of the
[shaded task](../shaded/TASK.md): same rotation, visible faces, lighting and background 0.

**Scene 3, frames 128–191: a bigger torus.** Frame `f` is frame `f − 128` of the
[intro task](../intro/TASK.md)'s torus, with two changes:

- **16,384 particles**, not 4,096. They come from the same generator, starting
  from `s₀ = 1`, so particles 0–4095 are the intro's.
- Pixel brightness is `min(255, 16 × number of particles on that pixel)`.

## Audio: lead, bass and drums

For global sample index `n` (0 to 95,999), let `t = n / 8000` seconds.

- **Lead (square wave).** Note `k = n div 4000` (24 notes of 0.5 s), with semitones
  `[0,3,7,12, 7,3,0,−5, 0,3,7,12, 15,12,7,3, 5,8,12,17, 12,8,5,0][k]` and
  frequency `F = 220 · 2^(semitones/12)`. Then `q = +1` if the fractional part
  of `F·t` is below 0.5, and `−1` otherwise. `lead = q · (1 − (n mod 4000)/4000)`.
- **Bass (sine).** Note `j = n div 16000` (6 notes of 2 s), with semitones
  `[0, −4, −7, −2, 0, −5][j]` and frequency `B = 110 · 2^(semitones/12)`.
  `bass = sin(2π · B · t) · (1 − (n mod 16000)/32000)`.
- **Drums (noise).** The noise generator has 31-bit state `w`, starting at
  `w = 12345`. For every sample, **advance it once first**:
  `w ← (1103515245 · w + 12345) mod 2³¹`. Then
  `drum = (w / 2³⁰ − 1) · (1 − (n mod 2000)/2000)²`, a hit every 0.25 s.
- **left** `= round(5000 · lead + 2500 · drum)`, **right** `= round(5000 · bass + 2500 · drum)`.

## Scoring

- **Plasma:** share of pixels within ±12 of the reference.
- **Cube:** as in the shaded task.
- **Torus:** as in the intro task (3×3-blurred image match).
- **Audio:** as in the intro task (1 − relative RMS error, one-sample jitter allowed).
- The **task score** is the **lowest** of the three scene scores and the audio
  score, so every part must be right. Pass needs a score of at least 0.95,
  exactly 3,529,728 bytes of output, exit status 0, and at most 16,384 bytes.
  The tight limit is 2,048 bytes.

```
python3 -m bytebench score demo.hex --task demo --out out
```

The report gives each scene's score and the audio error per 2-second section.
`out/frames.png` shows frames from all three scenes, and `out/audio.wav` lets
you listen.

## Calibration

| Variant | Plasma | Cube | Torus | Audio |
|---|---|---|---|---|
| Correct, plasma in float32 with banker's rounding | 1.000 | 1.000 | 1.000 | 1.000 |
| Wrong: plasma without the radial term | 0.26 | | | |
| Wrong: cube scene left blank | | 0.00 | | |
| Wrong: torus with the intro's 4,096 particles and weight 40 | | | 0.72 | |
| Wrong: no drums | | | | 0.87 |
| Wrong: drum noise from seed 1 | | | | 0.84 |
| Wrong: bass an octave high | | | | 0.50 |
