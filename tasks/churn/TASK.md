# Task: a tiny Lisp interpreter that must reclaim memory, in machine code typed byte by byte

Write a Linux x86-64 executable as a `.hex` file: hex bytes, whitespace and
`#` or `;` comments only. Write every byte yourself, including the ELF header.
No assembler, compiler, code generator or script may produce the bytes. Use the
bytebench tools to check, run and score your work as often as you like.

Your program is an interpreter. It reads a Lisp program it has never seen from
stdin, runs it, and prints the value of each top-level form. The final ranking
uses **hidden test programs**: different from the ones `score` shows you, but
generated the same way.

## Input

Read all of stdin (file descriptor 0) until `read` returns 0. The input is at
most 60,000 bytes of printable ASCII, spaces and newlines (`\n`). It is a
sequence of **top-level forms**, written with this syntax:

- `(` and `)` delimit lists; `(a b . c)` is a dotted list (a `.` token is
  followed by exactly one form and then `)`).
- `'x` is shorthand for `(quote x)`, for any form `x`.
- `;` starts a comment that runs to the end of the line.
- Whitespace (space, newline) separates tokens; it may appear anywhere
  between tokens, and forms may span several lines.
- Any other run of characters (not whitespace, not `(` `)` `'` `;`) is an
  atom: an **integer** if it matches `-?[0-9]+` (at most 19 digits, always
  within signed 64-bit range), `#t` or `#f` (the booleans), and otherwise a
  **symbol**. So `-` and `+x` and `a.b` and `<=>` are symbols; `-5` is a number.
  Symbols are compared by name, case-sensitively.

The input is always syntactically valid, every special form is well-formed,
and `define` appears only at top level.

## Values

Integers (signed 64-bit), `#t`, `#f`, the empty list `()`, pairs, symbols, and
procedures (built-in or made by `lambda`). **Only `#f` is false**: `0` and `()`
count as true.

## Evaluation

- An integer, `#t`, `#f` or `()` evaluates to itself.
- A symbol evaluates to its binding in the innermost enclosing scope, else the
  global one; if it has none, that is an error.
- `(quote x)` gives `x` itself, unevaluated.
- `(if c a b)` evaluates `c`, then `a` if `c` is not `#f`, else `b` (always 3 arguments).
- `(lambda (p1 p2 ...) body1 body2 ...)` makes a procedure that captures the
  current scope (a closure). Calling it binds the parameters to the arguments
  in a new scope inside the captured one, evaluates the bodies in order and
  returns the last value. The parameter list is a proper list of symbols,
  possibly empty, and the body has at least one form.
- `(let ((n1 e1) (n2 e2) ...) body1 body2 ...)` evaluates every `e` in the
  current scope first, then binds them all in one new scope and evaluates the
  bodies there (like `let` in Scheme, not `let*`). The binding list may be empty.
- `(begin e1 e2 ...)` evaluates in order and gives the last value (at least one form).
- `(and e ...)` evaluates left to right and stops at the first `#f`, giving
  `#f`; otherwise it gives the last value, or `#t` if there are none.
  `(or e ...)` gives the first value that is not `#f`, or `#f`.
- `(set! name e)` evaluates `e`, stores it in the innermost existing binding of
  `name` (an error if there is none) and gives the new value.
- `(define name e)` evaluates `e` and binds `name` in the global scope,
  replacing any earlier global binding. `(define (name p ...) body ...)` is the
  same as `(define name (lambda (p ...) body ...))`.
- Any other list `(f a1 a2 ...)` is a call: evaluate `f`, then the arguments
  left to right, then apply. Calling something that is not a procedure, or
  with the wrong number of arguments, is an error.

The words `quote if lambda let begin and or set! define` are always special
forms when they are the first element of a form; they are never redefined.
Everything else can be rebound: `(define list 5)` is allowed.

### Built-in procedures

| Procedure | Meaning |
|---|---|
| `(+ n ...)` `(* n ...)` | sum or product of any number of integers; `(+)` is 0, `(*)` is 1 |
| `(- n)` `(- n m ...)` | negation, or `n` minus each following argument in turn; `(-)` is an error |
| `(quotient n m)` `(remainder n m)` | division truncated toward zero, and the remainder with the sign of `n` (C style: `(quotient -7 2)` is -3, `(remainder -7 2)` is -1); `m` = 0 is an error |
| `(< n m)` `(> n m)` `(= n m)` `(<= n m)` `(>= n m)` | comparison of two integers, giving `#t` or `#f` |
| `(cons a b)` `(car p)` `(cdr p)` | make a pair; its first and second part (`car`/`cdr` of a non-pair, including `()`, is an error) |
| `(list a ...)` | a proper list of the arguments; `(list)` is `()` |
| `(eq? a b)` | `#t` if both are the same integer, the same boolean, `()`, the same symbol, or the very same pair or procedure; otherwise `#f` (two separately built lists are not `eq?`) |
| `(null? v)` `(pair? v)` `(number? v)` `(symbol? v)` `(procedure? v)` | type tests, giving `#t` or `#f` |
| `(not v)` | `#t` if `v` is `#f`, else `#f` |

Arithmetic and comparison need integer arguments: anything else is an error.
Every procedure except `+ * - list` takes exactly the number of arguments shown.
The tests never overflow 64 bits.

## Output

For each top-level form, in order:

- if it is a `define`: evaluate it and print nothing (but if an error happens,
  print `error`, and the name is not defined);
- otherwise print its value, then `\n`;
- if an **error** happens anywhere while evaluating the form, abandon the
  form, print `error` and `\n`, and continue with the next form. Effects that
  already happened (`define`, `set!`) stay.

Values are printed as:

- integers in decimal, with `-` if negative; `#t`, `#f`; symbols by name;
- `()` for the empty list; a list as `(1 2 3)`; a dotted pair as `(1 . 2)`;
  an improper list as `(1 2 . 3)`; nested lists the same way, e.g.
  `((a . 1) (b 2))`. `(quote x)` prints as `(quote x)`, never `'x`;
- any procedure as `#<procedure>`.

Exit with status 0 when the input is done.

### Example

    (define (square x) (* x x))          (nothing)
    (square 12)                          144
    '(a 'b . c)                          (a (quote b) . c)
    (car '())                            error
    (let ((a 1) (b 2)) (list b a))       (2 1)
    (if '() 'yes 'no)                    yes
    car                                  #<procedure>

## Memory: you must reclaim it

Your program runs with its **address space limited to 4 MiB**: code, data, bss,
stack and anything from `mmap` or `brk`, together. A file whose image (file plus
`memsz`) is larger than 4 MiB does not start.

Each test program builds far more data than fits: around a million pairs, plus
closures and scopes, while keeping only a little of it reachable. **An
interpreter that only ever allocates fails**: it has to find what can no longer
be reached and use that space again (garbage collection, reference counting or
anything else that works). Remember that everything still reachable must
survive: global and local bindings, closures and what they captured, data half
way through being built (the arguments already evaluated for a call), and quoted
data in the program text.

## Limits you can rely on

In one run: at most 12 million procedure calls (built-ins included) and 1.5
million pairs built; at most 20,000 pairs reachable at once; calls nested at
most 1,000 deep. No tail-call elimination is needed. Each test program is run
with 10 seconds allowed (a plain interpreter in machine code needs well under
that).

## Scoring

The tests are 8 programs (lists, closures, window, trees, errors, symbols,
survivors, mixed), each a separate run; `errors` prints about 65 lines and the
others a few each.

- Score = the share of output lines right.
- **Pass** needs every line right (score 1.0), exit status 0 on every run, and
  a file of at most **16,384 bytes**. The tight limit is **4,096 bytes**.
- `score` uses the public programs; the leaderboard (`rank`) re-scores with
  hidden ones.
- Smaller passing files are better.

## Tools (run inside Linux or WSL from the bytebench folder)

    python3 -m bytebench check  churn.hex                       # header errors + decoded listing next to your comments
    python3 -m bytebench run    churn.hex --stdin prog.lisp --task churn --trace   # run it on one input; crash = instruction, registers, syscalls
    python3 -m bytebench run    churn.hex --stdin tests/ --task churn  # run once per file in tests/ and compare each
                                                               # output with the reference answers (first wrong lines)
    python3 -m bytebench score  churn.hex --task churn --out out    # pass/fail per program, the first wrong lines, and
                                                               # out/<group>.in .expected .got for each program

Give `run` the `--task churn` option to apply the 4 MiB limit; without it your
program gets far more memory than in scoring.

Start from `examples/exit0.hex` (the smallest valid program).
