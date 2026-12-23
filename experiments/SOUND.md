# Sound for a hand-typed program

The agents' soundtracks sounded cheap because of how they built their
instruments, so this gives them two ways of building good ones: piano notes
measured from recordings, and one synth recipe. `synth.py` is the reference for
both; `scores/` holds three original pieces written for them.

```
python experiments/synth.py experiments/scores/still.score still.wav --piano experiments/piano.inst
python experiments/soundchecks.py
python experiments/instrument.py NOTES_DIR experiments/piano.inst --times 12 --floor 7e-4 --only ...
```

`synth.py` and `instrument.py` need numpy. The last command also needs the
recordings, which are not in the repo.

## Piano: `piano.inst`

24 notes (D2 to Bb5 in major thirds, soft and medium) in about 8.5 KB, measured
from the University of Iowa Musical Instrument Samples
(theremin.music.uiowa.edu), which are free to use. The file layout is at the top
of `instrument.py`. To play a note:

1. Take the measured note of the right touch closest to it (never more than two
   semitones away) and multiply its frequencies by the pitch ratio.
2. For each partial, a sine at a random start phase. Its loudness runs through
   the 12 stored points (straight lines in decibels), then keeps fading at the
   rate of the last three. The balance byte sets left against right.
3. Add white noise shaped to the stored level of each of the 9 bands: this is
   the hammer and the soundboard.
4. Fade in over 3 ms. From the note's end, damp it: gain `(1 - t/0.45)^2`.

How far a rebuilt note is from its recording (`distance`, decibels, smaller is
closer; every row is the mean over the same 24 notes):

| | dB |
|---|---|
| the recording itself | 0.0 |
| the recording with hiss added at -50 dB | 2.0 |
| **rebuilt from the tables** | **5.8** |
| the same without the noise bands | 6.6 |
| the same piano key, other touch | 7.2 |
| my first hand-made piano synth | 10.0 |
| a plain sine | 15.8 |

Measuring the partials from recordings did most of the work (10.0 to 6.6 dB);
keeping the noise added 0.8. Modelling the two or three strings behind each
partial did not help on the notes it was tried on.

## Synth: pad, bass and room

All numbers are in `synth.py`. The pad is two sawtooths, 10.5 cents apart, one
a side, **built from sines and stopped at 9 kHz**, so nothing can alias; each
harmonic is scaled by `1 / (1 + (f/cutoff)^4)` and the cutoff falls after the
attack. The room is two 18 ms-delayed, four-allpass diffusers into eight delay
lines of 64 to 136 ms that share their output. It needs no FFT and no random
tail.

## Checks

| check | catches | passes | fails |
|---|---|---|---|
| grit (limit -50 dB) | distortion, aliasing, bit crushing | recipe -62 | 8-bit -45, textbook sawtooth -19, overdrive -14 |
| ringing (limit 14 dB) | metallic reverb | recipe 12, noise tail 8 | four combs 39, one comb 50 |
| density (limit 0.85) | fluttering, grainy reverb | recipe 0.96, noise tail 1.00 | every comb below 0.05 |
| `bytebench/sound.py` | clicks, clipping, band balance, width | | |

The ringing check changed the recipe: the first delay lengths (40 to 90 ms)
scored 16.5 dB, and the longer ones above 12.4.

## The synth typed by hand: tasks/drift

An agent writes the pad, bass, echo and room in machine code from
`tasks/drift/TASK.md`; `drift_check.py` compares its output with `synth.py`
second by second (`drift_calibrate.py` shows what the check rejects, and
`tests/drift_standin.rs` is a correct program). Opus 5.6 (high effort) did it in
2,945 bytes (`attempts/claude-opus-5.6/drift.hex`), about 78 dB from the
reference, also on `tasks/drift/hidden.score`, which it had not seen.

Its first version had a real phase error and still passed the spectrogram
limits (0.4 dB mean, 20 to 28 dB sample by sample), so the check now also wants
40 dB sample by sample.

## What the checks cannot do

They say nothing about whether the music is any good; that is judged by ear.
And they test the recipe, not an agent's program: for that, compare the
program's sound with `synth.py`'s render of the same score.
