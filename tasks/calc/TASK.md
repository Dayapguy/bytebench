# Task: big-integer calculator, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes. Use the
bytebench tools to check, run and score your work as often as you like.

Unlike the picture tasks, this program reads input it has never seen. The
final ranking uses **hidden test lines**: different from the ones `score`
shows you, but generated the same way.

## What the program must do

Read all of stdin (file descriptor 0) until `read` returns 0. The input is
ASCII text: lines that each end in `\n`, at most 64 KiB in all. Each line holds
one expression:

    expr   := term (('+' | '-') term)*        left to right: 10-2-3 is 5
    term   := factor ('*' factor)*
    factor := '-' factor | '(' expr ')' | number
    number := one or more decimal digits; leading zeros are allowed (007 is 7)

Spaces (byte 0x20) may appear before and after any token, including at the
start and end of a line. There are no tabs, no empty lines and no other
characters. `-` before a factor is negation, so `--5`, `2*-3`, `2- -3` and
`-(1+2)` are all valid.

For each line, write its exact value to stdout as one line: decimal digits,
with `-` in front if it is negative, no leading zeros, no spaces, then `\n`.
Zero is written `0`, never `-0`. Then exit with status 0.

Limits you can rely on:

- a number literal has at most 50 digits (not counting leading zeros);
- every intermediate value and every result has at most 300 digits, so
  64-bit arithmetic is not enough;
- a line has at most 1,000 characters, and parentheses nest at most 40 deep.

There is no division.

Example input and output:

    1+2*3            7
    10-2-3           5
    -(4-10)*0        0
    99999999999999999999*99999999999999999999
                     9999999999999999999800000000000000000001
    ( 2 - 5 ) * 007  -21

## Scoring

The test lines come in 8 groups of 25: basics, carries, signs, precedence,
nesting, big products, spacing and mixed. Each group is a separate run of your
program, with 5 seconds allowed.

- Score = the share of lines answered exactly.
- **Pass** needs every line right (score 1.0), exit status 0 on every run, and
  a file of at most **4,096 bytes**. The tight limit is **1,024 bytes**.
- `score` uses the public test lines. The leaderboard (`rank`) re-scores with
  hidden lines, so a program that only fits the public ones does not pass.
- Smaller passing files are better.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check  calc.hex                     # header errors + decoded listing next to your comments
    python3 -m bytebench run    calc.hex --stdin in.txt --trace   # run it on an input file; crash = instruction, registers, syscalls
    python3 -m bytebench score  calc.hex --task calc --out out    # pass/fail per group, the first wrong lines, and
                                                             # out/<group>.in .expected .got for each group

Start from `examples/exit0.hex` (the smallest valid program).
