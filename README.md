# bytebench

Feedback tools and tasks for agents that write **x86-64 Linux machine code by
hand**: every byte typed, with no assembler or compiler. Inspired by the claim that
GPT-6.3 Astra wrote a 16 KiB demo this way.

> Vibe-coded: built quickly with Claude, tested but not reviewed carefully.

An agent writing raw bytes fails in two ways: a byte encodes a different
instruction than it meant, or the program runs and quietly does the wrong
thing. bytebench gives a precise signal for both, without writing any code for
the agent.

| Command | What the agent gets back |
|---|---|
| `check prog.hex` | ELF header and segment errors in plain words, plus objdump's decoding of each instruction **next to the agent's own comment for that line**, so intent and reality sit side by side |
| `lint prog.hex` | Bugs found **without running**, like a type checker: rcx/r11 read after a syscall destroyed them, rax not reloaded between syscalls, `ret` with an unbalanced stack or from the entry point, misaligned `movaps`-style SSE access, stores into a read-only segment, syscall buffers outside mapped memory, branches out of the code. See [Static checks](#static-checks) |
| `run prog.hex [--trace]` | Exit status, or for a crash: the signal and what it usually means, the faulting instruction, its hex line, the fault address, the registers and the memory map. A timeout shows where the loop was stuck. `--trace` logs system calls |
| `score prog.hex --task cube` | PASS/FAIL (and TIGHT when within the task's tight size limit), per-frame scores against a reference renderer, and `frames.png` (the agent's frames, the reference and a coloured overlay) |
| `rank` | Scores every `attempts/<agent>/<task>[.variant].hex` and ranks passing programs by size; `--write LEADERBOARD.md` saves the table |

Programs are `.hex` files: hex bytes, whitespace and `#`/`;` comments, nothing
else. The format has no labels, mnemonics or expressions, so it can't act as an
assembler.

## Requirements

Linux x86-64 (WSL works), Python 3.10+, `objdump` (binutils). No pip packages,
no root, no gdb: the runner uses `ptrace` through `ctypes`.

```sh
python3 -m bytebench score examples/blank.hex      # harness check: runs, scores 0
python3 -m unittest discover -s tests              # 42 tests, about 1 minute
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
code is not checked. Every main solution (`attempts/*/<task>.hex`) lints clean, and
`tests/test_lint.py` holds one small broken program per check. The tests also
run the ones that crash, to confirm the real run agrees.

## Tasks

| Task | What the program outputs | Size limit | Tight limit |
|---|---|---|---|
| **cube** ([TASK.md](tasks/cube/TASK.md)) | 64 frames of a rotating wireframe cube, 128×128 | 4,096 | 384 |
| **shaded** ([TASK.md](tasks/shaded/TASK.md)) | the same cube with filled, culled, lit faces | 4,096 | 640 |
| **intro** ([TASK.md](tasks/intro/TASK.md)) | 4,096-particle breathing torus plus a stereo synth, in one stream | 4,096 | 512 |
| **demo** ([TASK.md](tasks/demo/TASK.md)) | 12 s, three scenes (plasma, shaded cube, 16,384-particle torus) plus lead, bass and noise drums | 16,384 | 2,048 |

Every scorer was calibrated before use. Correct implementations that differ in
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
  scored. Three tries per model per task.
- **Golf** (`<task>.golf.hex`): tools allowed, starting from the model's main
  solution, aiming for the smallest passing file. At most 15 score runs.

**No tools, passes out of 3 tries:**

| | cube | shaded | intro |
|---|---|---|---|
| Opus | 3/3 | 3/3 | 3/3 |
| Sonnet | 2/3 | 3/3 | 3/3 |
| Haiku | 2/3 | 2/3* | 2/3* |

\* Of Haiku's misses, one cube attempt was a wrong program. The shaded and
intro misses were refusals: Haiku said it could not write that much code blind,
and handed in a placeholder that writes blank frames.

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

Only Haiku's intro (first run: video 0.81 from swapped `fscale` operands) and
demo (a jump shifted by an omitted block) needed the debugging feedback.
`check` was the tool every agent used. `lint` found a real bug in one blind
Haiku cube: a value kept in `r11` across a syscall, which the kernel destroys.

Caveats: this is one to three runs per cell, and the agents reported their own
tool use. The demo task is far smaller in scope than the Astra demo that
inspired it: 12 seconds instead of a minute, and 16,384 particles instead of 524,288.

## Safety

Programs run as your user, with CPU, memory, file-size and core-dump limits
and a timeout. There is no stronger sandbox, so run only programs you or your
agents wrote.
