# Task: a synthesizer, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes, and no
data may come from anywhere but your own typing. **The file may be at most
65,536 bytes.**

The program reads a list of notes from stdin, synthesises **64 seconds of
music** exactly as described here, writes it to stdout and exits with status 0.
It may use threads (`clone`) and `mmap`. It must not open files or use the
network. Limit: 180 seconds on an 8-core machine. This player will later share a
film's 10 minutes with its pictures, so faster is better.

## Input, little-endian

A 12-byte header, then one 20-byte record per note:

| field | type | meaning |
|---|---|---|
| `E` | uint32 | echo delay, samples |
| `G` | float32 | output gain |
| `N` | uint32 | number of notes (at most 512) |
| per note: `start` | uint32 | first sample of the note |
| `held` | uint32 | samples until it is released |
| `f0` | float32 | frequency, Hz |
| `loud` | float32 | loudness, 0 to 1 |
| `kind` | uint32 | 0 pad, 1 bass |

Notes are numbered `k` = 0, 1, 2, ... in the order given. Notes may run past the
end of the music; drop what falls outside.

## Output

Exactly 3,072,000 stereo samples (64 s at 48,000 Hz), each left then right,
signed 16-bit little-endian: 12,288,000 bytes. A value `v` is stored as
`trunc(32767 * clamp(v, -1, 1))`. Rounding to nearest is fine too.

## The sound

`R = 48000`. `frac(x)` is the part after the point. `g = 0.6180339887`.
`clamp(x) = min(1, max(0, x))`.

### A pad note

Lasts `held + 21600` samples from `start`. For sample `i` of the note,
`t = i / R`, `T = held / R`:

    cutoff = 650 + 1700 * loud * exp(-t / 0.45)
    env    = clamp(t / 0.012) * (0.55 + 0.45 * exp(-t / 0.9))
             * clamp(1 - (t - T) / 0.4)^2
    drift  = 0.0012 * sin(2π * 0.7 * t + 2π * frac(k * g)) / (2π * 0.7)

Two sawtooths, one per side, **built from sines**: left is detuned `c = -5`
cents, right `c = +5.5` cents. With `p = 2π * f0 * 2^(c/1200) * (t + drift)`:

    side = Σ for n = 1 .. floor(9000 / f0):
               sin(n * p + n * 0.3 * frac(n * g)) / (n * (1 + (n*f0/cutoff)^4))
    out  = side * env * loud

`n * p` grows to millions of radians: keep the phase in double precision, or
reduce it, before it loses accuracy.

### A bass note

Lasts `held + 14400` samples. The same on both sides:

    out = sin(2π * f0 * t) * clamp(t / 0.04) * clamp(1 - (t - T) / 0.3)^2 * loud

### Mixing

Add all pad notes into one stereo buffer `P` and all bass notes into another,
`B`, both 3,072,000 samples and starting at silence.

1. **Echo** (pad only, once, crossing sides), reading `P` as it was before this
   step: `P_left[n] += 0.25 * P_right[n - E]`, and `P_right[n] += 0.25 *
   P_left[n - E]`, for `n >= E`.
2. `dry  = 0.055 * P + 0.05 * B`
3. `send = 0.055 * 0.2 * P + 0.05 * 0.04 * B`
4. `out = dry + room(send)`, then
   `out[n] *= G * clamp(n / 960) * clamp((3072000 - n) / 96000)`.

Every sample stays within ±0.6 with these inputs.

### The room (all buffers start as zeros)

Per side, `side` = 0 left, 1 right:

1. **Delay** by 864 samples: `x[n] = send[side][n - 864]`.
2. **Low-pass**, one pole: `y += a * (x[n] - y)`, `a = 1 - exp(-2π * 4200 / R)`.
3. **Four all-passes in series**, `g_a = 0.6`, delays (142, 379, 107, 277) on
   the left and (151, 353, 113, 263) on the right:
   `v[n] = -g_a * u[n] + u[n - D] + g_a * v[n - D]`
   (`u` in, `v` out). The last one's output is `feed[side][n]`.

Then **eight delay lines** of lengths
`D_i` = 3089, 3547, 4001, 4523, 4999, 5501, 6007, 6521, with
`gain_i = 10^(-3 * D_i / (2.6 * R))`. For each sample `n`:

    r_i = what line i wrote D_i samples ago          (its output)
    d_i = gain_i * (0.65 * r_i + 0.35 * r_i_previous)
    m_i = d_i - (d_0 + ... + d_7) / 4
    line i writes m_i + feed[i mod 2][n]

    room_left[n]  = (r0 - r1 + r2 - r3 + r4 - r5 + r6 - r7) / sqrt(8)
    room_right[n] = (r0 + r1 - r2 - r3 + r4 + r5 - r6 - r7) / sqrt(8)

`r_i_previous` is `r_i` at sample `n - 1`.

## The check

Each second of each side is compared with a reference in two ways. Their
spectrograms may differ by **1.0 dB** on average and **2.5 dB** in any one
second, with loudness within **1 dB**. And in every second louder than -45 dBFS
the difference, sample by sample, must be at least **40 dB** below the sound.
A correct program in single precision, with phases in double, scores about 70 dB.

`experiments/synth.py` is the reference implementation, if anything here is
unclear.

## Tools (run from the folder that holds this file, on Windows)

    python experiments/drift_check.py synth.hex                  # run it on the note list and compare
    python experiments/drift_check.py synth.hex --wav out.wav    # also keep its sound
    python experiments/drift_check.py synth.hex --input notes.bin    # also write the input file

The program runs inside WSL (Linux), where the other tools run too:

    wsl -- python3 -m bytebench check synth.hex     # header errors + decoded listing next to your comments
    wsl -- python3 -m bytebench lint  synth.hex     # static checks without running
    wsl -- python3 -m bytebench run   synth.hex --stdin notes.bin --timeout 60   # crash details

Start from `examples/exit0.hex` (the smallest valid program).
