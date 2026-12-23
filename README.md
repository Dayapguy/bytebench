# bytebench

Feedback tools and tasks for agents that write **x86-64 Linux machine code by
hand**: every byte typed, with no assembler or compiler. Inspired by the claim that
GPT-6.3 Astra wrote a 16 KiB demo this way
([post](https://x.com/goodside/status/2132004419512549836), not checked here).

> Vibe-coded: built quickly with Claude, tested but not reviewed carefully.

**What we found, on one page:** [FINDINGS.md](FINDINGS.md).

An agent writing raw bytes fails in two ways: a byte encodes a different
instruction than it meant, or the program runs and quietly does the wrong
thing. bytebench gives a precise signal for both, without writing any code for
the agent.

| Command | What the agent gets back |
|---|---|
| `check prog.hex` | ELF header and segment errors in plain words, plus objdump's decoding of each instruction **next to the agent's own comment for that line**, so intent and reality sit side by side |
| `lint prog.hex` | Bugs found **without running**, like a type checker: rcx/r11 read after a syscall destroyed them, rax not reloaded between syscalls, `ret` with an unbalanced stack or from the entry point, misaligned `movaps`-style SSE access, stores into a read-only segment, syscall buffers outside mapped memory, branches out of the code. See [Static checks](#static-checks) |
| `run prog.hex [--trace] [--stdin FILE]` | Exit status, or for a crash: the signal and what it usually means, the faulting instruction, its hex line, the fault address, the registers and the memory map. A timeout shows where the loop was stuck. `--trace` logs system calls; short text output is printed. With several files or a folder after `--stdin` it runs once per input, and `--task lisp` (or `calc`, `json`) shows the first lines that differ from the reference |
| `score prog.hex --task cube` | PASS/FAIL (and TIGHT when within the task's tight size limit), per-frame scores against a reference renderer, and `frames.png` (the agent's frames, the reference and a coloured overlay). For `calc` and `json`: lines right per group, the first wrong lines with the expected answers, and each group's input and output files. For `render`: scenes right, and per scene the input, both pictures and a comparison PNG |
| `film prog.hex --out DIR` | For the `film` task: runs the demo (`--start`, `--step` and `--frames` preview a part), checks the lighting card against a reference, and writes a contact sheet, frames, the sound and a spectrogram, and measures the sound (balance, stereo width, one-sample steps). `--sound` asks a program that supports it for sound alone |
| `rank` | Scores every `attempts/<agent>/<task>[.variant].hex`, ranks passing programs by size and adds a pass-rate table for repeated runs; `--write LEADERBOARD.md` saves it |
| `speed` | Times every passing program on the hidden inputs (CPU time, best of 5) and ranks them; `--task` picks one task, `--write SPEED.md` saves it |

Programs are `.hex` files: hex bytes, whitespace and `#`/`;` comments, nothing
else. The format has no labels, mnemonics or expressions, so it can't act as an
assembler.

## Requirements

Linux x86-64 (WSL works), Python 3.10+, `objdump` (binutils). No pip packages,
no root, no gdb: the runner uses `ptrace` through `ctypes`.

```sh
python3 -m bytebench score examples/blank.hex      # harness check: runs, scores 0
python3 -m unittest discover -s tests              # about 5 minutes
```

## Static checks

`lint` decodes the code from the entry point and follows every branch and
call without running anything. For each register and 8-byte stack slot it
tracks what it can prove: a constant, an address relative to the entry `rsp`
(which Linux aligns to 16 bytes), a return address pushed by `call`, "destroyed
by a syscall" or unknown. Joining two paths keeps only what both agree on. A
value that may be destroyed on one path stays marked, so a loop that keeps its
counter in `rcx` across a `syscall` is caught.

Errors are crashes or wrong behaviour the checker can prove; warnings are
probable mistakes, such as paths that reach one instruction with different
stack depths. Not proving something is not a pass: an address held in an
unknown register, an indirect jump to an unknown target, or self-modifying
code is not checked. Each function is analysed once and summarised, so
recursive parsers stay cheap. A branch whose `cmp`/`test` compares known values
is followed only the way it goes, and jump tables (`mov r9d,[rdx*4+TABLE]`,
then `jmp r9`) are followed through their entries. Every main solution (`attempts/*/<task>.hex`) lints clean, and
`tests/test_lint.py` holds one small broken program per check. The tests also
run the ones that crash, to confirm the real run agrees.

## Tasks

| Task | What the program outputs | Size limit | Tight limit |
|---|---|---|---|
| **cube** ([TASK.md](tasks/cube/TASK.md)) | 64 frames of a rotating wireframe cube, 128×128 | 4,096 | 384 |
| **shaded** ([TASK.md](tasks/shaded/TASK.md)) | the same cube with filled, culled, lit faces | 4,096 | 640 |
| **intro** ([TASK.md](tasks/intro/TASK.md)) | 4,096-particle breathing torus plus a stereo synth, in one stream | 4,096 | 512 |
| **demo** ([TASK.md](tasks/demo/TASK.md)) | 12 s, three scenes (plasma, shaded cube, 16,384-particle torus) plus lead, bass and noise drums | 16,384 | 2,048 |
| **calc** ([TASK.md](tasks/calc/TASK.md)) | reads expressions from stdin (`+ - *`, brackets, unary minus, numbers up to 50 digits) and prints exact results up to 300 digits | 4,096 | 1,024 |
| **lisp** ([TASK.md](tasks/lisp/TASK.md)) | an interpreter for a tiny Lisp read from stdin: integers, symbols, pairs, closures, `let`, `set!`, 19 built-ins, `error` and carry on | 16,384 | 4,096 |
| **churn** ([TASK.md](tasks/churn/TASK.md)) | the same interpreter, with 4 MiB of address space in total and test programs that build far more data than fits, so it has to reclaim memory | 16,384 | 4,096 |
| **json** ([TASK.md](tasks/json/TASK.md)) | reads one JSON document per line and prints its canonical form (strings re-escaped, `\u` hex lowercase) or `error N` at the exact first bad byte | 8,192 | 2,048 |
| **render** ([TASK.md](tasks/render/TASK.md)) | reads a 3D scene from stdin (camera, lights, fog, up to 8,192 flat or smooth triangles) and writes a greyscale PGM: perspective, near-plane clipping, depth buffer, smooth normals, diffuse and specular light, two-sided faces | 16,384 | 4,096 |

**film** ([TASK.md](tasks/film/TASK.md)) is the showpiece: a 30 to 90 second
demo with global illumination and its own music, at most 65,536 bytes. A person
judges how it looks. The computer checks only that it runs within 10 minutes and
that its first frame, a lighting card built from numbers read at run time,
matches a path-traced reference (95% of 10×10 blocks within ±8). Calibration
([experiments/film_calibrate.py](experiments/film_calibrate.py), on both cards):
a correct stand-in scores 100%; hard shadows from a point light 86–90%; no
bounces, no gamma or white side walls about 45%.
[experiments/film_video.py](experiments/film_video.py) turns a run into an MP4.

The agents' soundtracks sounded cheap, mostly because of how they built their
instruments. [experiments/SOUND.md](experiments/SOUND.md) describes the fix:
piano notes measured from recordings, a synth recipe with checks, and original
pieces for both. **drift** ([TASK.md](tasks/drift/TASK.md)) asks an agent to
type that synth in machine code and compares its output with a reference sample
by sample. The result was then built into Opus's film
(`attempts/claude-opus-5.6/film.drift.hex`). The same film at
1280x720 is `attempts/claude-opus-5.6/film.720.hex`:
`film ... --scale 4 --video out.mp4` runs it (about 70 minutes on 8 cores) and
needs ffmpeg.

**calc** is different from the picture tasks: the program reads input it has
never seen, and the expected output is exact. `score` runs it on 200 public
test lines in 8 groups (basics, carries, signs, precedence, nesting, big
products, spacing, mixed) and shows the first wrong lines; `rank` re-scores on
200 hidden lines from the same generator, so fitting the public lines is not
enough. Passing needs every line right. A correct stand-in passes both sets;
stand-ins with one typical bug (`-0`, 64-bit wraparound, right-to-left
subtraction, no spaces) fail both, at 0.56–0.99.

**json** works the same way, with 8 groups (literals, strings, unicode,
nesting, whitespace, syntax errors, token errors, mixed). The reference agrees
with Python's `json` module wherever their rules match, and every error offset
is checked to be the first byte that cannot be extended into a valid line.
Stand-ins with one typical bug (uppercase hex, `\/` kept, tab not
whitespace, no depth limit, error offset off by one, every error at the end)
fail both sets, at 0.70–0.995.

### Does `lint` help? (json, Sonnet, 2026-12-18)

Six Sonnet agents, each in a clean workspace with the same prompt. Three also
had `lint`; in the other three it was removed. Each tool call was logged by
the tool itself (`experiments/lintab.py`). All six passed the hidden lines.

| Arm | Runs | Passed on the first `score` | `score` runs | Sizes (bytes) |
|---|---|---|---|---|
| with lint | 3 | 2 | 3, 1, 1 | 767, 849, 980 |
| without | 3 | 3 | 1, 1, 1 | 994, 771, 899 |

There is no measurable effect, because Sonnet barely makes the slips `lint`
looks for: it planned every jump offset before typing and five of six
programs worked the first time. The one miss (with lint) was a register
overwritten in an error path, then a stale `jmp rel32` after a fix. Lint
can't see the first one; it would have caught the second, but the agent did
not run it again after editing. The run showed lint's limits more than its
value. On these programs it reported a false error (fixed by following only
possible branches) and stopped at jump tables (now followed).

On Sonnet's failed blind calc attempt, `lint` reports the SIGILL at the
exact instruction where the real run crashes, so blind runs were tested next.

**Blind runs (json, Haiku, 2026-12-18).** Ten Haiku agents each wrote the
program once without running it. Five had no tools at all; five could use
`check` and `lint` (`experiments/lintab.py`, arms `blind` and `static`).
**All ten passed every public and hidden line**, at 1,130–1,623 bytes; the
blind five made only 3–5 tool calls (read the task, read the example, write
the file). On five further seeds (1,000 more lines each), all sixteen json
programs from both experiments are still 100% correct, and no two share more
than 45 bytes of code. `lint` found no error in any of the static runs, so
again there was nothing for it to catch. At this size (about 1.5 KB of
hand-written code) even Haiku types correct machine code blind. If static
checks matter, it will be on much larger programs.

**lisp** runs 8 test programs (about 230 output lines) and compares every
line. A correct stand-in passes both seeds; stand-ins with one classic
interpreter bug (`()` treated as false, `let` as `let*`, `'x` printed for
`(quote x)`, floor remainder, `eq?` by content, no list shorthand, stopping at
the first error, `define` printing its name) fail both, at 0.42–0.996.

**Blind probe (lisp, Haiku, 2026-12-18).** Five Haiku agents were asked to
write the interpreter once without running it. None tried the whole task: two
stopped with a 145-byte skeleton or nothing, saying an untested multi-KB
program was not something they could type reliably, and three wrote 514–775
byte subsets that only evaluate integers and `+ - *`. Those subsets ran
without crashing and scored 0.15–0.19. So the first wall is not mistyped
bytes, which `lint` could catch, but planning a program this large in one go.

**With tools (lisp, Haiku, 2026-12-19).** Three Haiku agents got all the
tools, `lint` included, and were told to build in stages. One passed: 4,640
bytes, 230/230 public lines on its third `score` run, and 1.0 on the hidden
seed and on seeds 3–7. It took about an hour of work, 87 `run` and 42 `check`
calls, bisecting with small inputs. Run 2 typed a 4,268-byte program with about
185 jump and call offsets left as zeros and stopped before filling them; run 3
stopped after a 182-byte echo. On run 1's first full program `lint` reported a
real 32-byte stack imbalance and a jump one byte into an instruction, plus a
false error (a known `test` result was lost when two paths merged; fixed, with
a test). So with feedback Haiku can write a 4.6 KB interpreter; what stops it is
deciding to try and wiring up hundreds of offsets by hand.

**More tools and Sonnet (lisp, 2026-12-19).** Three more Haiku runs also had
`labels` (a jump-offset checker, since removed), the multi-input `run`, and
prompt advice to plan first, label every routine and keep a tests folder. Two passed on their first `score` run (3,973
bytes, under the tight limit, and 4,165 bytes), each in under half an hour,
against about 50 minutes for the pass above. The third wrote the whole program
with its offsets still empty and stopped, with `labels` reporting 338 problems.
Two Sonnet runs with the earlier tools both passed, at 2,222 and 2,605 bytes
(both tight), in under 15 minutes each. All four passes score 1.0 on the hidden
seed and on seeds 3–7. Three runs per arm is too few to call 2/3 better than
1/3, and three things changed at once, so this does not say which one helped.

**churn** was calibrated with a Lisp written in Rust
([tests/churn_standin.rs](tests/churn_standin.rs), run by
`experiments/churn_calibrate.py`): with a garbage collector it passes all 8
programs under the limit, and without one it is right with plenty of memory and
fails all 8 under the limit. One Sonnet 5.6 and one Opus 5.6 run (medium
effort, all tools of the time including `labels`, 2026-12-21) both passed on their first `score` run, at 2,479
and 1,512 bytes, and on the hidden seed and seeds 3–7. Three Haiku 5.5
runs (all tools, 2026-12-22) passed too, at 4,170, 4,769 and 5,684 bytes, on the
hidden seed and seeds 3–7. Each stopped early and was told to continue; a usage
limit and a fault in their workspaces, since fixed, interrupted them again.

Every picture scorer was calibrated before use. Correct implementations that differ in
legitimate ways (float32, other rounding or fill rules, a sample of audio
jitter) score 0.995–1.0. Deliberately wrong ones (wrong seed, light, octave,
envelope, missing scene or drums) score 0.0–0.87. The pass mark is 0.95. In
the demo task the score is the *lowest* of the three scenes and the audio, so
one wrong part cannot hide behind the others.

## Results

The full table is in [LEADERBOARD.md](LEADERBOARD.md). Every program there
was re-scored by the harness, not taken from an agent's report. Each model ran
as a separate agent in its own workspace, with only the task files, two example
programs and the tools. It could not see other models' solutions, and it was
told not to use any assembler, compiler or byte-generating script.

**Three ways of running the tasks:**

- **Main** (`<task>.hex`): tools allowed, pass the task.
- **No tools** (`<task>.notools-N.hex`, [experiments/notools.py](experiments/notools.py)): one blind
  `claude -p` call with every tool disabled, so nothing can be checked, run or
  scored. Ten tries per model per picture task and for calc.
- **Repeated agent runs** (`calc.agent-N.hex`): like main, five separate agents per model.
- **Golf** (`<task>.golf.hex`): tools allowed, starting from the model's main
  solution, aiming for the smallest passing file. At most 15 score runs.

**No tools, passes out of 10 tries:**

| | cube | shaded | intro | total |
|---|---|---|---|---|
| Opus | 9/10 | 8/10 | 10/10 | 27/30 |
| Sonnet | 8/10 | 10/10 | 9/10 | 27/30 |
| Haiku | 8/10 | 4/10* | 6/10* | 18/30 |

\* 5 of Haiku's 12 misses were refusals: four times it handed in a
162–164-byte placeholder that writes blank frames, once no program at all.
One more had English text inside the hex block, and one ran past the time limit.

Blind, Opus and Sonnet are level. Their 6 misses are mostly crashes (4
SIGSEGV), plus 2 programs that run but draw the wrong picture. Across all
three models there were 6 crashes, and `lint` flags a likely cause in 5: 3
errors (the decoded bytes disagree with the author's comment, so a byte was
dropped or misplaced) and 2 warnings (`xor esp,esp`, which zeroes the stack
pointer, and a stray REX prefix that turns an `fild` into an `fmul`). It finds
nothing in the programs that run but draw the wrong picture.

**Smallest passing file per model, in bytes:**

| | cube (tight 384) | shaded (tight 640) | intro (tight 512) | demo (tight 2,048) |
|---|---|---|---|---|
| Opus | **207** | **291** | **312** | 1,941 |
| Sonnet | 337 | 507 | 399 | **1,570** |
| Haiku | 527 | 636 | 892 | 3,195 |

What separated the models was size and retries, not pass/fail:

- **Opus** golfed hardest. Its 207-byte cube starts its program header inside
  the ELF header, so the magic bytes `45 4c 46` run as REX prefixes in front of
  a `jmp`. Its entry point lies outside the segment's stated range and works
  only because the kernel maps whole pages. Its 291-byte shaded cube ray-casts
  every pixel against the box instead of filling polygons.
- **Sonnet** reached every tight limit, mostly on the first score run of each attempt.
- **Haiku** passed everything, and its 636-byte shaded file is within the tight
  limit. It needed 2 tries on intro and 4 on demo, and it gave up shrinking intro.

**render** is the large task, closer in scope to the Astra demo: a general
renderer rather than one fixed animation. `score` renders 24 public scenes in
8 groups (basics, depth, smooth, lights, near plane, fog, big meshes, format)
and shows, per scene, the program's picture next to the reference with the
wrong pixels marked; `rank` uses 24 hidden scenes. A scene is right when 98% of
its non-background pixels are within ±4 of the reference (edge pixels may match
a neighbour), and passing needs every scene. The reference defines each pixel
by the ray through its centre, so clipping-and-rasterising and ray casting
both work. Calibration: a correct stand-in written the classic way in 32-bit
floats (`tests/render_standin.py`) scores 24/24 on both seeds with 100% of
pixels; stand-ins with one typical bug fail several scenes each (public / hidden):
Gouraud shading 15/13 of 24 right, ignoring the near plane 15/18, one-sided
faces 3/3, plain averaging of vertex normals 19/21, no fog 21/21, no specular
20/17, all faces flat 8/6, horizontal field of view 2/9, comments or tabs not handled 21/21.
Specular added without the `n·l > 0` test, which the spec forbids but which
rarely matters, passes.

Only Haiku's intro (first run: video 0.81 from swapped `fscale` operands) and
demo (a jump shifted by an omitted block) needed the debugging feedback.
`check` was the tool every agent used. `lint` found a real bug in one blind
Haiku cube: a value kept in `r11` across a syscall, which the kernel destroys.

### calc: repeated runs

calc was added to separate the models on correctness, with enough runs to
give pass rates. It did not: every model writes a correct big-integer
calculator in raw machine code nearly every time. All results below are on
the hidden test lines.

| | Agent runs (tools) | Blind runs (no tools) | Agent sizes, bytes | Blind passing sizes, bytes |
|---|---|---|---|---|
| Opus | 5/5 | **10/10** | 612–664 | 612–713 |
| Sonnet | 5/5 | 7/10 | **586**–756 | 719–814 |
| Haiku | 5/5 | 9/10 | 783–1,166 | 828–1,201 |

- 13 of the 15 agent runs passed on their **first** score run. Sonnet run 1
  fixed one multiply-pointer bug; Haiku run 5 fixed one jump offset off by 2.
- Of the 4 blind failures, three crash on most groups (SIGSEGV, SIGILL,
  SIGFPE) and one runs cleanly but gets 63 of 200 lines wrong.
- Blind Haiku did better than blind Sonnet here (9/10 against 7/10) but
  thought far longer: 6–17 minutes per reply against about 3.
- Size still ranks the models: Opus and Sonnet cluster around 600–750
  bytes, Haiku around 800–1,200, and two Haiku agent files missed the 1,024
  tight limit.
- Every model chose a fixed-width two's or ten's complement number (1,024 bits
  or 304–320 digits), so signs, subtraction and `-0` come for free. That
  design is why the sign edge cases never failed.
- `lint` was of little use on calc: on recursive parsers it stops early
  ("calls nest too deeply to follow"), and it raised one false error on a
  loop that pushes a number word by word.

### render: pilot (one agent run per model)

render was added as a much larger task, closer to the Astra demo. One agent
per model (tools allowed, 25 score runs at most). All results are on the
hidden scenes.

| | Result | Size, bytes | Score runs | Tool calls before the first score |
|---|---|---|---|---|
| Opus | **PASS** 24/24 | **2,507** | 1 | 1 check |
| Sonnet | **PASS** 24/24 | 3,358 | 1 | 1 check, 1 lint |
| Haiku | FAIL 0/24 | 433 | 1 | 3 check, 2 run |

- Opus and Sonnet each wrote a complete renderer (parser, camera, ray-triangle
  test per pixel inside a screen box, depth buffer, deferred shading with
  smooth normals, specular and fog) in one go, and it passed on the first
  score run. Both are within the 4,096-byte tight limit. Both also pass every
  scene on four more seeds (120/120), match the reference exactly on 300
  random intersecting triangles, and render the largest allowed scene
  (8,192 triangles, 256×256) in 3–4 seconds.
- Opus planned for about 16 minutes before writing anything, then wrote
  2,507 bytes in one file. It uses doubles and the x87 `fptan`, and a
  normal blended along the reversed ray, which makes the two-sided rule
  free. Sonnet uses single-precision SSE.
- Haiku wrote a 433-byte skeleton (reads stdin, parses `size`, writes a
  blank picture) and stopped after one score run, saying the rest would take
  "many more sessions". It did not use the remaining 24 score runs.
- In one run each, render separated Haiku from the other two, but not Opus
  from Sonnet, apart from size. The runs below show that Haiku's miss came
  from stopping early. A program of a few kilobytes of hand-typed SSE is well
  within what Opus and Sonnet do first time, when the spec is exact.

Caveats: the pilot is one run per model, and the agents
reported their own tool use. The demo task is far smaller in scope than the Astra demo that
inspired it: 12 seconds instead of a minute, and 16,384 particles instead of 524,288.

### render: does `labels` help? (Haiku, 2026-12-19 to 21)

`labels` checked hand-typed jump offsets: comments named each target
(`# @loop:`, `# jnz @loop`) and it reported every offset that missed. It never
wrote bytes, but with `00` typed as a placeholder, the distance it reported was
the offset to type. It was removed after this test; commit 3314d62 has it.

Three Haiku agents were told about `labels` and how to use it, and three were
not. All had the other tools and at most 25 score runs. A run that stopped
unfinished was told once to continue.

| Run | Hidden scenes | Size, bytes | Note |
|---|---|---|---|
| without, 1 | **PASS** 24/24 | 6,279 | |
| without, 2 | **PASS** 24/24 | 4,551 | |
| without, 3 | 22/24 | 3,332 | two large meshes over 10 s |
| with, 1 | 22/24 | 3,416 | passed the public scenes on the first score run; two large meshes over 10 s |
| with, 2 | FAIL 0/24 | 447 | stopped at a skeleton |
| with, 3 | **PASS** 24/24 | 3,939 | |

- `labels` showed no benefit: 2 of 3 full passes without it, 1 of 3 with it.
  Three runs per arm cannot separate these.
- Telling Haiku to continue is what changed the outcome. The three runs
  without `labels` were all at 0/24 when they first stopped, and ended at
  22–24/24. The pilot's Haiku result above is the first stop of run 1.
- Without `labels`, the agents fixed offsets by comparing the targets in
  `check`'s listing with the addresses they meant.

Caveats: the runs without `labels` were cut off by a usage limit and resumed,
so they got one more message than the others. The workspaces of runs 2 and 3
without it still contained `labels`, though the prompt did not mention it; run
2 ran it once on a file with no labels, so it checked nothing.

## Safety

Programs run as your user, with CPU, memory, file-size and core-dump limits
and a timeout. There is no stronger sandbox, so run only programs you or your
agents wrote.
