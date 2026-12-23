# What we found: can models hand-write x86-64 machine code?

Agents type a Linux program as hex bytes, with no assembler or compiler, and a
harness runs it and scores the output on inputs they have not seen. These
results are for Claude Opus, Sonnet and Haiku 5.5 (the last task, `churn`, for
Sonnet and Opus 5.6), December 2026. The details
are in [README.md](README.md) and the full table in [LEADERBOARD.md](LEADERBOARD.md).

![Smallest passing program per task and model](findings.svg)

| Task | Opus 5.5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| cube | 207 | 337 | 527 |
| shaded | 291 | 507 | 636 |
| intro | 312 | 399 | 506 |
| calc | 612 | 586 | 783 |
| json | – | 767 | 1,130 |
| demo | 1,941 | 1,570 | 3,195 |
| lisp | – | 2,222 | 3,973 |
| render | 2,507 | 3,358 | 3,719 |

"–" means no passing run: Opus was not run on json or lisp. These are the
smallest passing files from any way of running a task, and Opus and Sonnet had
extra size-golfing runs on the three small picture tasks, so compare models with
care.

## They can

- **Blind, one try** (no tools, nothing run or checked): Opus and Sonnet each
  passed 27 of 30 picture programs, Haiku 18 of 30.
- **With tools:** a big-integer calculator passed 15 of 15 times. A Lisp
  interpreter and a 3D renderer, a few kilobytes each, were passed by Sonnet on
  its first or second scoring run.

## What helped, and what did not

- **A static checker (`lint`) did not change pass rates.** On the one task where
  we compared with and without it (json), both sides passed everything. It does
  find real bugs: it flags a likely cause in 5 of the 6 crashes of the blind
  picture runs.
- **A jump-offset checker (`labels`, since removed) showed no clear benefit.** Haiku passed the
  Lisp task 2 times in 3 with it (plus two other changes) against 1 in 3
  without, and the renderer 1 time in 3 with it against 2 in 3 without. Three
  runs a side cannot tell these apart.
- **Telling a stopped agent to continue mattered more than either.** Haiku's
  first stops on the renderer were skeletons or first drafts; after one
  "continue" message, 3 of its 6 runs passed. A larger test is below ("Keep
  telling it to continue").
- **The tools as a whole did not beat a plain shell** (next section).
- **Asking Haiku to work in small stages cut its token use on the renderer by
  about a fifth** ("Staged work on the full renderer").

## Do the tools help? Haiku on the renderer, 20 runs

10 runs of Haiku 5.5 on `render` had bytebench's `check`, `lint`, `run` and
`score`. Another 10 had a plain shell: `objdump`, `xxd`, `python3`, a
hex-to-binary converter and a grader that only says right or wrong for each
scene. Each run was a fresh `claude -p` process with no memory notes or
settings, the same prompt, and one "Continue." if it stopped without passing
([experiments/rendertools.py](experiments/rendertools.py), 2026-12-22 and 23).

| | bytebench tools | Plain shell |
|---|---|---|
| Passed the hidden scenes | 6 of 10 | 8 of 10 |
| Passed before any "Continue." | 6 | 6 |
| Passing size | 4,126 to 5,401 bytes | 3,939 to 5,174 bytes |
| Median time, passing runs | 41 minutes | 38 minutes |
| Median output tokens, passing runs | 508,000 | 450,000 |

- **8 against 6 is well within chance** (Fisher's exact test, p = 0.63). This
  does not show the tools hurt; it gives no sign that they help.
- **Every failure was a run that stopped early.** All 6 failing programs were
  1.1 KB or less, still skeletons. All 14 runs that wrote the whole renderer
  passed, on every hidden scene.
- **Agents built their own offset tools.** Four tools runs, all of which
  passed, wrote scripts that printed jump offsets to type, although the prompt
  forbade scripts that compute bytes. One plain run computed its
  floating-point constants the same way. Counting only runs without such
  scripts leaves 2 of 10 with tools and 7 of 10 plain; that cut was made after
  seeing the results, and where to draw it is a judgement. Three more runs (one
  with tools, two plain) wrote scripts that only listed label addresses and did
  the subtraction themselves; leaving those out too gives 1 and 5.
- The plain side had no debugger or strace; this machine has neither.
- An earlier version gave 670,000 and 702,000 median tokens. That added up the
  CLI's session totals, which already include the turns before them.
- Usage limits cut off 10 runs partway. Their sessions were resumed with the
  same word, "Continue.", and that did not count as the one above. So 8 of the
  12 runs shown as passing before any "Continue." had been sent it once, in the
  middle of their work.

## Keep telling it to continue

The 6 failed runs above were then reopened and sent "Continue." until the public
scenes passed, up to 10 in all or 2 million output tokens (limits fixed before
it started, 2026-12-23). The 14 runs that had passed would not change under this
rule, so the figures cover all 20.

| "Continue." messages allowed | 0 | 1 | 2 | 3 | 4 | 10 |
|---|---|---|---|---|---|---|
| Runs passing the hidden scenes, of 20 | 12 | 14 | 16 | 16 | 17 | 17 |

- **Every gain came by the fourth message.** The two runs that used all 10 still
  failed: one stayed at a 369-byte skeleton, declining to go on, and one wrote a
  4,725-byte renderer whose shading stayed wrong.
- One run passed all 24 public scenes but only 21 hidden ones, so it counts as a
  failure.
- The extra work was about 2 million output tokens, roughly 650,000 for each
  run rescued, about 1.4 times the median passing run from the start (456,000).
- By side, the totals became 9 of 10 with tools and 8 of 10 plain.
- No script wrote any `render.hex`. One of the rescued tools runs broke the
  rule in a smaller way: it wrote a script listing label addresses, and used
  Python to get the bytes of pi, which are in its program.

The same rule on `intro`, asking for 512 bytes or less starting from Haiku's
790-byte program: a fresh process got to **506 bytes** at its first stop, with 3
score runs in 15 minutes. An earlier attempt as a subagent had stopped without
changing a byte, after one reply that ran into the 128,000-token output limit.

## Haiku runs out of reply before writing anything

All 20 renderer runs had a reply that reached the 128,000-token maximum before a
single byte of the program had been written. There were 21 such replies, 35% of
all output tokens, and after 17 of them nothing was kept: the context did not
grow.
It is mostly a Haiku problem: on jobs given to both models, 3 of 13 Haiku agent
runs hit the limit and 0 of 13 Sonnet runs.

Two changes were then tried, 5 fresh runs each with the bytebench tools. A run
was stopped at its first such reply, at 1 KB of program, or at 200,000 output
tokens (fixed before it started; [experiments/captest.py](experiments/captest.py),
2026-12-23).

| | Runs reaching 1 KB with no reply at the limit |
|---|---|
| The 20 earlier runs | 0 of 20 |
| Prompt says to work in small stages | **5 of 5** |
| `--effort low` | 2 of 5 |

- The added paragraph was: "Work in small stages. Do not work out the whole
  program before you start writing. First write a few hundred bytes to
  render.hex (headers and the first routine), run them, then add the next part.
  Think only about the part you are about to write."
- Staged runs took a median of 140,000 output tokens to reach 1 KB, against
  258,000 for the 16 earlier runs that got there.
- Low effort is not clearly different from the earlier runs (p = 0.10, against
  p < 0.001 for stages, both compared with the 10 earlier tools runs), and some
  of its replies still ran past 100,000 tokens.
- This only measures the first 1 KB. The next section runs whole programs.

## Staged work on the full renderer

10 more runs of Haiku on `render` (5 with the tools, 5 with a plain shell) had
the staged-work paragraph and were otherwise set up like the first 20, with the
same code and the same single "Continue."
([experiments/rendertools.py](experiments/rendertools.py), 2026-12-23).

| | First 20 runs | 10 staged runs |
|---|---|---|
| Passed the hidden scenes before any "Continue." | 12 of 20 | 9 of 10 |
| Passed after at most one | 14 of 20 | 9 of 10 |
| Output tokens per passing run, median | 456,000 | 367,000 |
| All output tokens divided by passes | 546,000 | 420,000 |
| Minutes per passing run, median | 38 | 35 |
| Replies at the 128,000-token limit | 21 in 20 runs | 2 in 10 runs |

- **The saving in tokens is unlikely to be chance:** passing runs averaged
  384,000 against 466,000 (permutation test, p = 0.02).
- **The higher pass rate may be chance** (Fisher's exact test, p = 0.37 after
  one "Continue.", 0.20 before any).
- The two batches ran one after the other rather than mixed together.
- One staged run still reached the reply limit before writing anything.
- Two runs with tools wrote scripts that printed jump offsets as bytes to type.
  Counting only runs without such scripts gives 7 of 10, against 9 of 20 before.
- The one failure passed all 24 public scenes and 23 hidden ones.
- A usage limit cut off 2 runs, which were resumed with "Continue." as before.
- The smallest, 3,719 bytes, is Haiku's smallest passing renderer so far.

## Speed

The fastest passing program of each model, CPU time over all hidden inputs, best
of 7 runs, with the models' programs timed in turns (2026-12-23).
[SPEED.md](SPEED.md) has a fuller list, but it was made before the runs of 22 and
23 December.

| Task | Opus 5.5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| cube | 2.0 ms | 1.7 ms | 1.6 ms |
| shaded | 18 ms | 7.9 ms | 41 ms |
| intro | 26 ms | 85 ms | 85 ms |
| calc | 15 ms | 13 ms | 15 ms |
| json | – | 16 ms | 14 ms |
| demo | 1.10 s | 0.96 s | 1.01 s |
| lisp | – | 23 ms | 25 ms |
| render | 175 ms | 137 ms | 301 ms |

- cube, calc, json and lisp finish so fast that much of the time is process
  start-up, and small gaps move from one timing run to the next.
- The widest gaps are on the shaded cube, where Haiku's fastest takes about 5
  times as long as Sonnet's, and the renderer, about twice. An earlier version
  said 8 times on the renderer; the newer Haiku renderers are much faster.
- Golfing costs speed. Opus's 207-byte cube takes 23 ms against 2.0 ms for its
  fastest, and its 291-byte shaded cube 119 ms against 18 ms.

## A harder task: reclaiming memory

`churn` is the Lisp interpreter again, with 4 MiB of address space in total and
test programs that build far more data than fits. An interpreter that never
frees anything fails all 8 programs. We expected this to separate Sonnet from
Opus. It did not: one run each at medium effort, and both passed on their first
scoring run, on the hidden programs and five other seeds.

| | Sonnet 5.6 | Opus 5.6 |
|---|---|---|
| Size | 2,479 bytes | 1,512 bytes |
| Time, 8 programs | 2.9 s | 4.4 s |
| Time the run took | about 7 minutes | about 16 minutes |

Both wrote a garbage collector that treats anything on the stack that looks like
a cell address as in use, and both wrote the whole interpreter before testing
any of it. Opus's program is smaller and Sonnet's is faster. With one run each,
neither gap says much about the models.

Haiku 5.5 passed it too, three runs in three, at 4,170 to 5,684 bytes (none
within the 4,096-byte tight limit). Each stopped early and was told to
continue, so `churn` does not separate Haiku from the others on passing.

Then three runs each with no tools at all: the agent reads the task, writes the
file and never runs it. Opus 5.6 passed all three (2,075 to 2,215 bytes). Sonnet
5.6 passed two (2,696 and 3,245 bytes); its third ran but got 86% of the hidden
output lines right.

## The showpiece: a film

`film` asks for a 30 to 90 second demo with global illumination and music, in at
most 65,536 bytes. One run each at high effort, with tools. Both made a 64-second
film that passes, and both files are under 16 KiB.

| | Opus 5.6 | Sonnet 5.6 |
|---|---|---|
| Size | 16,145 bytes | 14,673 bytes |
| Full render, 8 cores (limit 600 s) | 220 s | 374 s |
| Lighting card, public and hidden | 98.8% and 99.0% | 100% and 100% |

Opus typed a small translator by hand and wrote most of its renderer and music in
its own compact code, which the translator turns into x86 when the program
starts. Sonnet wrote AVX2 directly. How the films look and sound is for a person
to judge; neither agent could hear its own music.

## How far to trust this

- Most comparisons have 3 to 10 runs a side; `churn` with tools has one.
- Every size and pass above was re-scored by the harness. Which tools an agent
  used is partly its own report.
- Agents were told not to use scripts that produce or edit bytes. Some Sonnet
  runs edited their own typed bytes with find-and-replace commands; nothing
  computed bytes for them.
- `labels` did more of the work than "no tool computes bytes" suggests. When an
  agent types `00` as a jump offset, the number of bytes the checker said it
  missed by was the offset to type. The `churn` runs, and some Haiku runs, filled
  their offsets this way.
- The earlier agent runs were subagents of a working session, which can see
  that session's memory notes. One saw a note that Haiku gives up on `render`
  and gave up within 90 seconds; its run was thrown away. Earlier results where
  an agent gave up or stopped early may be affected by such notes or by the
  output limit (above), and mostly I cannot tell which. The 20-run comparison
  and what followed it used fresh processes.
- Programs run with time, memory and file limits, not in a real sandbox.
