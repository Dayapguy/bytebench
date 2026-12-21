# Task: JSON validator and canonicaliser, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes. Use the
bytebench tools to check, run and score your work as often as you like.

This program reads input it has never seen. The final ranking uses **hidden
test lines**: different from the ones `score` shows you, but generated the same
way.

## What the program must do

Read all of stdin (file descriptor 0) until `read` returns 0. The input is
ASCII lines, each ending in `\n`, at most 64 KiB in all. Every byte is either a
tab (0x09) or in 0x20..0x7E. A line has at most 2,000 bytes and may be empty.
Each line is one candidate JSON document.

For each line write exactly one output line (ending in `\n`):

- if the line is a valid document: the document in **canonical form**;
- otherwise: `error N`, where N is a decimal number defined below.

Then exit with status 0.

### What is valid

A line is valid if it is `ws value ws`, with

    ws      := zero or more spaces (0x20) or tabs (0x09)
    value   := object | array | string | number | true | false | null
    object  := '{' ws '}' | '{' member (',' member)* '}'
    member  := ws string ws ':' ws value ws
    array   := '[' ws ']' | '[' ws value ws (',' ws value ws)* ']'
    number  := '-'? ('0' | [1-9][0-9]*) ('.' [0-9]+)? ([eE] [+-]? [0-9]+)?
    string  := '"' char* '"'
    char    := any byte 0x20..0x7E except '"' and '\'
             | '\' ( '"' | '\' | '/' | 'b' | 'f' | 'n' | 'r' | 't' )
             | '\u' hex hex hex hex        (hex: 0-9, a-f or A-F)

This is standard JSON, except that the only whitespace is space and tab (a
raw tab *inside* a string is invalid, as in JSON), and nesting is limited:
**at most 64 arrays and objects may be open at once.** Opening a 65th makes
the line invalid at that bracket. Numbers may be arbitrarily long, and
duplicate keys are allowed.

### Canonical form

- No whitespace outside strings.
- Numbers, `true`, `false` and `null` are copied exactly as written (`1.50E+02`
  stays `1.50E+02`).
- Objects keep their members in input order, duplicates included.
- Each string is decoded into 16-bit code units (`\uXXXX` gives one unit,
  `\n` gives 0x0A, `\/` gives `/`, and so on, a plain byte gives itself), then
  written back between quotes, one unit at a time:

  | unit | written as |
  |---|---|
  | 0x22 `"` | `\"` |
  | 0x5C `\` | `\\` |
  | 0x08, 0x0C, 0x0A, 0x0D, 0x09 | `\b`, `\f`, `\n`, `\r`, `\t` |
  | any other unit below 0x20 | `\u00xx` |
  | 0x20..0x7E (other than the two above) | the byte itself |
  | 0x7F and above | `\uxxxx` |

  Hex digits in the output are always **lowercase** and always 4 of them.
  Surrogates are not paired or checked: each unit is written on its own.

### The error offset N

N is the 0-based offset of the first byte at which the line stops being the
beginning of some valid line: the bytes before offset N can still be extended
into a valid line, the bytes up to and including offset N cannot. If the whole
line can still be extended (the document is merely unfinished), N is the
line's length.

Examples (input → output):

    { "a" : [1, 2.5e3, true] }    {"a":[1,2.5e3,true]}
    "\u0041\u00E9\/"              "A\u00e9/"
    [1,]                          error 3
    01                            error 1     (after 0 a number cannot continue with a digit)
    [1                            error 2     (unfinished: the line's length)
    (empty line)                  error 0
    tru                           error 3
    trux                          error 3
    [1] x                         error 4
    1.e5                          error 2

## Scoring

The test lines come in 8 groups of 25: literals, strings, unicode, nesting,
whitespace, syntax errors, token errors and mixed (larger documents, some with
one byte deleted, inserted or replaced). Each group is a separate run of your
program, with 5 seconds allowed.

- Score = the share of lines answered exactly.
- **Pass** needs every line right (score 1.0), exit status 0 on every run, and
  a file of at most **8,192 bytes**. The tight limit is **2,048 bytes**.
- `score` uses the public test lines. The leaderboard (`rank`) re-scores with
  hidden lines, so a program that only fits the public ones does not pass.
- Smaller passing files are better.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check  json.hex                       # header errors + decoded listing next to your comments
    python3 -m bytebench run    json.hex --stdin in.txt --trace   # run it on an input file; crash = instruction, registers, syscalls
    python3 -m bytebench run    json.hex --stdin tests/ --task json  # run once per file in tests/ and compare each
                                                               # output with the reference answers (first wrong lines)
    python3 -m bytebench score  json.hex --task json --out out    # pass/fail per group, the first wrong lines, and
                                                               # out/<group>.in .expected .got for each group

Start from `examples/exit0.hex` (the smallest valid program).
