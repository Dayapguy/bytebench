// A correct solution of the churn task, to calibrate it: a lisp interpreter with
// a mark-and-sweep collector. Built with `--cfg nogc` it only ever allocates,
// which must fail under the memory limit and pass without it.
//
//   rustc --edition 2021 --target x86_64-unknown-linux-musl -C linker=rust-lld \
//         -C opt-level=3 -C panic=abort tests/churn_standin.rs -o churn_standin
#![allow(unexpected_cfgs)]

use std::io::{Read, Write};

#[derive(Clone, Copy, PartialEq)]
enum V {
    Int(i64),
    Bool(bool),
    Nil,
    Sym(u32),
    Pair(u32),
    Proc(u32),
    Built(u8),
}

#[derive(Clone, Copy)]
enum Obj {
    Free(u32),
    Pair(V, V),
    Proc(V, V, u32),     // parameter list, body, environment
    Bind(u32, V, u32),   // name, value, next binding
}

const END: u32 = u32::MAX;
const HEAP: usize = 40_000;
const SPECIAL: [&str; 9] = ["quote", "if", "define", "lambda", "let", "begin", "and", "or", "set!"];
const BUILTINS: [&str; 19] = ["+", "*", "-", "quotient", "remainder", "<", ">", "=", "<=", ">=",
    "cons", "car", "cdr", "list", "eq?", "null?", "pair?", "number?", "symbol?"];
const EXTRA: [&str; 2] = ["procedure?", "not"];

type R = Result<V, ()>;

struct M {
    heap: Vec<Obj>,
    mark: Vec<bool>,
    free: u32,
    roots: Vec<V>,
    envs: Vec<u32>,
    names: Vec<String>,
    globals: Vec<Option<V>>,
}

impl M {
    fn sym(&mut self, name: &str) -> u32 {
        if let Some(i) = self.names.iter().position(|n| n == name) {
            return i as u32;
        }
        self.names.push(name.to_string());
        self.globals.push(None);
        self.names.len() as u32 - 1
    }

    fn collect(&mut self) {
        self.mark.clear();
        self.mark.resize(self.heap.len(), false);
        let mut todo: Vec<u32> = Vec::new();
        let push = |todo: &mut Vec<u32>, v: V| {
            if let V::Pair(i) | V::Proc(i) = v {
                todo.push(i);
            }
        };
        for v in self.roots.iter().chain(self.globals.iter().flatten()) {
            push(&mut todo, *v);
        }
        todo.extend(self.envs.iter().filter(|&&e| e != END));
        while let Some(i) = todo.pop() {
            if self.mark[i as usize] {
                continue;
            }
            self.mark[i as usize] = true;
            match self.heap[i as usize] {
                Obj::Pair(a, b) => {
                    push(&mut todo, a);
                    push(&mut todo, b);
                }
                Obj::Proc(p, b, env) => {
                    push(&mut todo, p);
                    push(&mut todo, b);
                    if env != END {
                        todo.push(env);
                    }
                }
                Obj::Bind(_, v, next) => {
                    push(&mut todo, v);
                    if next != END {
                        todo.push(next);
                    }
                }
                Obj::Free(_) => {}
            }
        }
        self.free = END;
        for i in (0..self.heap.len()).rev() {
            if !self.mark[i] {
                self.heap[i] = Obj::Free(self.free);
                self.free = i as u32;
            }
        }
    }

    // Everything reachable from the new object must already be rooted by the caller.
    fn alloc(&mut self, obj: Obj) -> u32 {
        if !cfg!(nogc) && self.free == END && self.heap.len() >= HEAP {
            let keep = self.roots.len();
            let envs = self.envs.len();
            match obj {
                Obj::Pair(a, b) => self.roots.extend([a, b]),
                Obj::Proc(p, b, env) => {
                    self.roots.extend([p, b]);
                    self.envs.push(env);
                }
                Obj::Bind(_, v, next) => {
                    self.roots.push(v);
                    self.envs.push(next);
                }
                Obj::Free(_) => {}
            }
            self.collect();
            self.roots.truncate(keep);
            self.envs.truncate(envs);
        }
        if !cfg!(nogc) && self.free != END {
            let i = self.free;
            if let Obj::Free(next) = self.heap[i as usize] {
                self.free = next;
            }
            self.heap[i as usize] = obj;
            return i;
        }
        self.heap.push(obj);
        self.heap.len() as u32 - 1
    }

    fn cons(&mut self, a: V, b: V) -> V {
        V::Pair(self.alloc(Obj::Pair(a, b)))
    }

    fn car(&self, v: V) -> R {
        match v {
            V::Pair(i) => match self.heap[i as usize] {
                Obj::Pair(a, _) => Ok(a),
                _ => Err(()),
            },
            _ => Err(()),
        }
    }

    fn cdr(&self, v: V) -> R {
        match v {
            V::Pair(i) => match self.heap[i as usize] {
                Obj::Pair(_, b) => Ok(b),
                _ => Err(()),
            },
            _ => Err(()),
        }
    }

    fn lookup(&self, name: u32, mut env: u32) -> Option<u32> {
        while env != END {
            if let Obj::Bind(n, _, next) = self.heap[env as usize] {
                if n == name {
                    return Some(env);
                }
                env = next;
            }
        }
        None
    }

    fn eval(&mut self, x: V, env: u32) -> R {
        match x {
            V::Sym(s) => {
                if let Some(b) = self.lookup(s, env) {
                    if let Obj::Bind(_, v, _) = self.heap[b as usize] {
                        return Ok(v);
                    }
                }
                self.globals[s as usize].ok_or(())
            }
            V::Pair(_) => {
                let (roots, envs) = (self.roots.len(), self.envs.len());
                self.envs.push(env);
                let result = self.form(x, env);
                self.roots.truncate(roots);
                self.envs.truncate(envs);
                result
            }
            other => Ok(other),
        }
    }

    fn body(&mut self, mut list: V, env: u32) -> R {
        let mut value = V::Nil;
        while let V::Pair(_) = list {
            value = self.eval(self.car(list)?, env)?;
            list = self.cdr(list)?;
        }
        Ok(value)
    }

    fn closure(&mut self, params: V, body: V, env: u32) -> V {
        V::Proc(self.alloc(Obj::Proc(params, body, env)))
    }

    fn form(&mut self, x: V, env: u32) -> R {
        let head = self.car(x)?;
        let rest = self.cdr(x)?;
        if let V::Sym(s) = head {
            if (s as usize) < SPECIAL.len() {
                return self.special(s, rest, env);
            }
        }
        let f = self.eval(head, env)?;
        self.roots.push(f);
        let base = self.roots.len();
        let mut list = rest;
        while let V::Pair(_) = list {
            let v = self.eval(self.car(list)?, env)?;
            self.roots.push(v);
            list = self.cdr(list)?;
        }
        self.apply(f, base)
    }

    fn apply(&mut self, f: V, base: usize) -> R {
        let count = self.roots.len() - base;
        match f {
            V::Proc(i) => {
                let Obj::Proc(mut params, body, mut env) = self.heap[i as usize] else {
                    return Err(());
                };
                self.envs.push(env);
                let mut n = 0;
                while let V::Pair(_) = params {
                    if n == count {
                        return Err(());
                    }
                    let V::Sym(name) = self.car(params)? else { return Err(()) };
                    let value = self.roots[base + n];
                    env = self.alloc(Obj::Bind(name, value, env));
                    *self.envs.last_mut().unwrap() = env;
                    params = self.cdr(params)?;
                    n += 1;
                }
                if n != count {
                    return Err(());
                }
                self.body(body, env)
            }
            V::Built(b) => self.builtin(b, base),
            _ => Err(()),
        }
    }

    fn builtin(&mut self, b: u8, base: usize) -> R {
        let args: Vec<V> = self.roots[base..].to_vec();
        let name = if (b as usize) < BUILTINS.len() {
            BUILTINS[b as usize]
        } else {
            EXTRA[b as usize - BUILTINS.len()]
        };
        let int = |v: V| if let V::Int(n) = v { Ok(n) } else { Err(()) };
        let arity = match name {
            "+" | "*" | "-" | "list" => None,
            "car" | "cdr" | "null?" | "pair?" | "number?" | "symbol?" | "procedure?" | "not" => Some(1),
            _ => Some(2),
        };
        if arity.is_some_and(|n| n != args.len()) {
            return Err(());
        }
        Ok(match name {
            "+" => V::Int(args.iter().try_fold(0i64, |a, &v| int(v).map(|n| a.wrapping_add(n)))?),
            "*" => V::Int(args.iter().try_fold(1i64, |a, &v| int(v).map(|n| a.wrapping_mul(n)))?),
            "-" => {
                let first = int(*args.first().ok_or(())?)?;
                if args.len() == 1 {
                    V::Int(first.wrapping_neg())
                } else {
                    V::Int(args[1..].iter().try_fold(first, |a, &v| int(v).map(|n| a.wrapping_sub(n)))?)
                }
            }
            "quotient" => V::Int(int(args[0])?.checked_div(int(args[1])?).ok_or(())?),
            "remainder" => V::Int(int(args[0])?.checked_rem(int(args[1])?).ok_or(())?),
            "<" => V::Bool(int(args[0])? < int(args[1])?),
            ">" => V::Bool(int(args[0])? > int(args[1])?),
            "=" => V::Bool(int(args[0])? == int(args[1])?),
            "<=" => V::Bool(int(args[0])? <= int(args[1])?),
            ">=" => V::Bool(int(args[0])? >= int(args[1])?),
            "cons" => self.cons(args[0], args[1]),
            "car" => self.car(args[0])?,
            "cdr" => self.cdr(args[0])?,
            "list" => {
                let mut list = V::Nil;
                for &v in args.iter().rev() {
                    self.roots.push(list);
                    list = self.cons(v, list);
                }
                list
            }
            "eq?" => V::Bool(args[0] == args[1]),
            "null?" => V::Bool(args[0] == V::Nil),
            "pair?" => V::Bool(matches!(args[0], V::Pair(_))),
            "number?" => V::Bool(matches!(args[0], V::Int(_))),
            "symbol?" => V::Bool(matches!(args[0], V::Sym(_))),
            "procedure?" => V::Bool(matches!(args[0], V::Proc(_) | V::Built(_))),
            _ => V::Bool(args[0] == V::Bool(false)),
        })
    }

    fn special(&mut self, s: u32, rest: V, env: u32) -> R {
        let first = if rest == V::Nil { V::Nil } else { self.car(rest)? };
        match SPECIAL[s as usize] {
            "quote" => Ok(first),
            "if" => {
                let then = self.cdr(rest)?;
                let test = self.eval(first, env)?;
                let next = if test != V::Bool(false) { self.car(then)? } else { self.car(self.cdr(then)?)? };
                self.eval(next, env)
            }
            "define" => {
                let after = self.cdr(rest)?;
                if let V::Pair(_) = first {
                    let V::Sym(name) = self.car(first)? else { return Err(()) };
                    let f = self.closure(self.cdr(first)?, after, env);
                    self.globals[name as usize] = Some(f);
                } else {
                    let V::Sym(name) = first else { return Err(()) };
                    let v = self.eval(self.car(after)?, env)?;
                    self.globals[name as usize] = Some(v);
                }
                Ok(V::Nil)
            }
            "lambda" => Ok(self.closure(first, self.cdr(rest)?, env)),
            "let" => {
                let base = self.roots.len();
                let mut list = first;
                while let V::Pair(_) = list {
                    let value = self.car(self.cdr(self.car(list)?)?)?;
                    let v = self.eval(value, env)?;
                    self.roots.push(v);
                    list = self.cdr(list)?;
                }
                let mut scope = env;
                self.envs.push(scope);
                let mut list = first;
                let mut n = 0;
                while let V::Pair(_) = list {
                    let V::Sym(name) = self.car(self.car(list)?)? else { return Err(()) };
                    let value = self.roots[base + n];
                    scope = self.alloc(Obj::Bind(name, value, scope));
                    *self.envs.last_mut().unwrap() = scope;
                    list = self.cdr(list)?;
                    n += 1;
                }
                self.body(self.cdr(rest)?, scope)
            }
            "begin" => self.body(rest, env),
            "and" | "or" => {
                let and = SPECIAL[s as usize] == "and";
                let mut value = V::Bool(and);
                let mut list = rest;
                while let V::Pair(_) = list {
                    value = self.eval(self.car(list)?, env)?;
                    if (value == V::Bool(false)) == and {
                        break;
                    }
                    list = self.cdr(list)?;
                }
                Ok(value)
            }
            _ => {
                let V::Sym(name) = first else { return Err(()) };
                let v = self.eval(self.car(self.cdr(rest)?)?, env)?;
                if let Some(b) = self.lookup(name, env) {
                    if let Obj::Bind(n, _, next) = self.heap[b as usize] {
                        self.heap[b as usize] = Obj::Bind(n, v, next);
                    }
                } else if self.globals[name as usize].is_some() {
                    self.globals[name as usize] = Some(v);
                } else {
                    return Err(());
                }
                Ok(v)
            }
        }
    }

    fn read(&mut self, tokens: &[String], at: &mut usize) -> V {
        let token = tokens[*at].clone();
        *at += 1;
        match token.as_str() {
            "(" => self.read_list(tokens, at),
            "'" => {
                let quoted = self.read(tokens, at);
                self.roots.push(quoted);
                let inner = self.cons(quoted, V::Nil);
                self.roots.push(inner);
                let q = V::Sym(self.sym("quote"));
                self.cons(q, inner)
            }
            "#t" => V::Bool(true),
            "#f" => V::Bool(false),
            _ => match token.parse::<i64>() {
                Ok(n) if token.bytes().last().is_some_and(|c| c.is_ascii_digit()) && !token.starts_with('+') => V::Int(n),
                _ => V::Sym(self.sym(&token)),
            },
        }
    }

    fn read_list(&mut self, tokens: &[String], at: &mut usize) -> V {
        if tokens[*at] == ")" {
            *at += 1;
            return V::Nil;
        }
        if tokens[*at] == "." {
            *at += 1;
            let tail = self.read(tokens, at);
            *at += 1;
            return tail;
        }
        let head = self.read(tokens, at);
        self.roots.push(head);
        let tail = self.read_list(tokens, at);
        self.roots.push(tail);
        self.cons(head, tail)
    }

    fn show(&self, v: V, out: &mut String) {
        match v {
            V::Int(n) => out.push_str(&n.to_string()),
            V::Bool(b) => out.push_str(if b { "#t" } else { "#f" }),
            V::Nil => out.push_str("()"),
            V::Sym(s) => out.push_str(&self.names[s as usize]),
            V::Proc(_) | V::Built(_) => out.push_str("#<procedure>"),
            V::Pair(_) => {
                out.push('(');
                let mut v = v;
                loop {
                    self.show(self.car(v).unwrap(), out);
                    v = self.cdr(v).unwrap();
                    match v {
                        V::Pair(_) => out.push(' '),
                        V::Nil => break,
                        other => {
                            out.push_str(" . ");
                            self.show(other, out);
                            break;
                        }
                    }
                }
                out.push(')');
            }
        }
    }
}

fn tokens(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    for line in text.lines() {
        let line = line.split(';').next().unwrap_or("");
        let spaced = line.replace('(', " ( ").replace(')', " ) ").replace('\'', " ' ");
        out.extend(spaced.split_whitespace().map(str::to_string));
    }
    out
}

fn main() {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text).unwrap();
    let mut m = M {
        heap: Vec::with_capacity(if cfg!(nogc) { 0 } else { HEAP }),
        mark: Vec::new(),
        free: END,
        roots: Vec::new(),
        envs: Vec::new(),
        names: Vec::new(),
        globals: Vec::new(),
    };
    for name in SPECIAL {
        m.sym(name);
    }
    for (i, name) in BUILTINS.iter().chain(EXTRA.iter()).enumerate() {
        let s = m.sym(name);
        m.globals[s as usize] = Some(V::Built(i as u8));
    }
    let tokens = tokens(&text);
    let mut at = 0;
    let define = m.sym("define");
    let stdout = std::io::stdout();
    while at < tokens.len() {
        let form = m.read(&tokens, &mut at);
        m.roots.clear();
        m.roots.push(form);
        let is_define = m.car(form) == Ok(V::Sym(define));
        let result = m.eval(form, END);
        let mut line = String::new();
        match result {
            Ok(v) if !is_define => m.show(v, &mut line),
            Ok(_) => continue,
            Err(()) => line.push_str("error"),
        }
        line.push('\n');
        stdout.lock().write_all(line.as_bytes()).unwrap();
    }
}
