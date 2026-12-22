//! A stand-in for the film task, to check the scorer and the pipeline.
//!
//!     rustc --edition 2021 --target x86_64-unknown-linux-musl -C linker=rust-lld \
//!         -C opt-level=3 -C panic=abort -C strip=symbols tests/film_standin.rs
//!
//! It renders the card from tasks/film/TASK.md (path tracing, 8 bounces) on all
//! cores, then a moving light over two spheres, with a plain two-note tune.
//! Wrong variants, for calibration, by environment-free compile flags:
//! `--cfg direct` (no bounces), `--cfg point` (point light, hard shadows),
//! `--cfg linear` (no gamma), `--cfg plain` (white side walls).

use std::io::{Read, Write};

const W: usize = 320;
const H: usize = 180;
const FRAMES: usize = 720;
const SAMPLES: usize = 2000;

#[derive(Clone, Copy)]
struct V(f32, f32, f32);
impl std::ops::Add for V {
    type Output = V;
    fn add(self, o: V) -> V { V(self.0 + o.0, self.1 + o.1, self.2 + o.2) }
}
impl std::ops::Sub for V {
    type Output = V;
    fn sub(self, o: V) -> V { V(self.0 - o.0, self.1 - o.1, self.2 - o.2) }
}
impl std::ops::Mul<f32> for V {
    type Output = V;
    fn mul(self, s: f32) -> V { V(self.0 * s, self.1 * s, self.2 * s) }
}
impl std::ops::Mul<V> for V {
    type Output = V;
    fn mul(self, o: V) -> V { V(self.0 * o.0, self.1 * o.1, self.2 * o.2) }
}
fn dot(a: V, b: V) -> f32 { a.0 * b.0 + a.1 * b.1 + a.2 * b.2 }

struct Scene {
    spheres: [(V, f32); 2],
    lx: f32,
    lz: f32,
    h: f32,
    light: V,
}

struct Rand(u32);
impl Rand {
    fn next(&mut self) -> f32 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 17;
        self.0 ^= self.0 << 5;
        (self.0 >> 8) as f32 / 16_777_216.0
    }
}

fn sphere(o: V, d: V, c: V, r: f32) -> Option<f32> {
    let p = o - c;
    let a = dot(d, d);
    let b = dot(p, d);
    let disc = b * b - a * (dot(p, p) - r * r);
    if disc <= 0.0 {
        return None;
    }
    let root = disc.sqrt();
    let t = (-b - root) / a;
    if t > 1e-4 {
        return Some(t);
    }
    let t = (-b + root) / a;
    if t > 1e-4 { Some(t) } else { None }
}

fn nearest(s: &Scene, o: V, d: V) -> Option<(f32, V, V, bool)> {
    const WHITE: V = V(0.75, 0.75, 0.75);
    let red = if cfg!(plain) { WHITE } else { V(0.75, 0.25, 0.25) };
    let green = if cfg!(plain) { WHITE } else { V(0.25, 0.75, 0.25) };
    let walls = [
        (0, -1.0, V(1.0, 0.0, 0.0), red),
        (0, 1.0, V(-1.0, 0.0, 0.0), green),
        (1, 0.0, V(0.0, 1.0, 0.0), WHITE),
        (1, 2.0, V(0.0, -1.0, 0.0), WHITE),
        (2, 1.0, V(0.0, 0.0, -1.0), WHITE),
    ];
    let mut best = 1e30;
    let mut found = None;
    for (axis, value, normal, albedo) in walls {
        let (od, dd) = match axis {
            0 => (o.0, d.0),
            1 => (o.1, d.1),
            _ => (o.2, d.2),
        };
        if dd == 0.0 {
            continue;
        }
        let t = (value - od) / dd;
        if !(t > 1e-4 && t < best) {
            continue;
        }
        let p = o + d * t;
        if (axis != 0 && p.0.abs() > 1.0001)
            || (axis != 1 && !(-0.0001..=2.0001).contains(&p.1))
            || (axis != 2 && p.2.abs() > 1.0001)
        {
            continue;
        }
        best = t;
        found = Some((t, normal, albedo, axis == 1 && value == 2.0));
    }
    for (c, r) in s.spheres {
        if let Some(t) = sphere(o, d, c, r) {
            if t < best {
                best = t;
                found = Some((t, (o + d * t - c) * (1.0 / r), WHITE, false));
            }
        }
    }
    found
}

fn radiance(s: &Scene, mut o: V, mut d: V, rand: &mut Rand) -> V {
    let bounces = if cfg!(direct) { 1 } else { 8 };
    let mut total = V(0.0, 0.0, 0.0);
    let mut weight = V(1.0, 1.0, 1.0);
    for bounce in 0..=bounces {
        let Some((t, n, albedo, ceiling)) = nearest(s, o, d) else { break };
        let p = o + d * t;
        if ceiling && (p.0 - s.lx).abs() <= s.h && (p.2 - s.lz).abs() <= s.h {
            if bounce == 0 {
                total = total + weight * s.light;
            }
            break;
        }
        if bounce == bounces {
            break;
        }
        let p = p + n * 1e-3;
        weight = weight * albedo;
        let spread = if cfg!(point) { 0.0 } else { s.h };
        let q = V(s.lx + (2.0 * rand.next() - 1.0) * spread, 2.0,
                  s.lz + (2.0 * rand.next() - 1.0) * spread);
        let w = q - p;
        let d2 = dot(w, w);
        let cos_here = dot(n, w) / d2.sqrt();
        let cos_light = w.1 / d2.sqrt();
        if cos_here > 0.0 && cos_light > 0.0
            && !s.spheres.iter().any(|&(c, r)| sphere(p, w, c, r).is_some_and(|t| t < 1.0))
        {
            let g = cos_here * cos_light * 4.0 * s.h * s.h / (d2 * std::f32::consts::PI);
            total = total + weight * s.light * g;
        }
        let (u, v) = (rand.next(), rand.next());
        let (radius, angle) = (u.sqrt(), 2.0 * std::f32::consts::PI * v);
        let (a, b, c) = (radius * angle.cos(), radius * angle.sin(), (1.0 - u).sqrt());
        let tangent = if n.0.abs() < 0.9 { V(0.0, n.2, -n.1) } else { V(-n.2, 0.0, n.0) };
        let tangent = tangent * (1.0 / dot(tangent, tangent).sqrt());
        let bi = V(n.1 * tangent.2 - n.2 * tangent.1, n.2 * tangent.0 - n.0 * tangent.2,
                   n.0 * tangent.1 - n.1 * tangent.0);
        o = p;
        d = tangent * a + bi * b + n * c;
    }
    total
}

fn render(scene: &Scene, side: usize) -> Vec<u8> {
    let mut frame = vec![0u8; W * H * 3];
    let cores = std::thread::available_parallelism().map_or(1, |n| n.get());
    let next = std::sync::atomic::AtomicUsize::new(0);
    let rows: Vec<std::sync::Mutex<&mut [u8]>> =
        frame.chunks_mut(W * 3).map(std::sync::Mutex::new).collect();
    std::thread::scope(|scope| {
        for _ in 0..cores {
            scope.spawn(|| loop {
                let py = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                if py >= H {
                    break;
                }
                let mut rand = Rand(0x9e37_79b9 ^ (py as u32 + 1).wrapping_mul(2_654_435_761));
                let mut row = rows[py].lock().unwrap();
                for px in 0..W {
                    let mut sum = V(0.0, 0.0, 0.0);
                    for i in 0..side * side {
                        let jx = ((i % side) as f32 + rand.next()) / side as f32;
                        let jy = ((i / side) as f32 + rand.next()) / side as f32;
                        let d = V((px as f32 + jx - 160.0) / 250.0,
                                  (90.0 - py as f32 - jy) / 250.0, 1.0);
                        sum = sum + radiance(scene, V(0.0, 1.0, -3.8), d, &mut rand);
                    }
                    let n = (side * side) as f32;
                    for (c, v) in [sum.0, sum.1, sum.2].into_iter().enumerate() {
                        let v = (v / n).min(1.0);
                        let v = if cfg!(linear) { v } else { v.powf(1.0 / 2.2) };
                        row[px * 3 + c] = (255.0 * v).round() as u8;
                    }
                }
            });
        }
    });
    frame
}

fn main() {
    let mut input = [0u8; 56];
    std::io::stdin().read_exact(&mut input).unwrap();
    let f = |i: usize| f32::from_le_bytes(input[i * 4..i * 4 + 4].try_into().unwrap());
    let start = u32::from_le_bytes(input[48..52].try_into().unwrap()) as usize;
    let step = u32::from_le_bytes(input[52..56].try_into().unwrap()).max(1) as usize;
    let card = Scene {
        spheres: [(V(f(3), f(5), f(4)), f(5)), (V(f(6), f(8), f(7)), f(8))],
        lx: f(0),
        lz: f(1),
        h: f(2),
        light: V(f(9), f(10), f(11)),
    };
    let out = std::io::stdout();
    let mut out = out.lock();
    let mut still: Option<Vec<u8>> = None;
    for frame in (start..FRAMES).step_by(step) {
        let video = if frame < 24 {
            still.get_or_insert_with(|| render(&card, 8)).clone()
        } else {
            let t = frame as f32 / 24.0;
            let show = Scene {
                spheres: [(V(-0.4, 0.4, 0.2), 0.4), (V(0.45, 0.3, -0.3), 0.3)],
                lx: 0.5 * t.sin(),
                lz: 0.5 * t.cos(),
                h: 0.2,
                light: V(14.0, 11.0, 9.0),
            };
            render(&show, 2)
        };
        out.write_all(&video).unwrap();
        let mut sound = Vec::with_capacity(SAMPLES * 4);
        for n in frame * SAMPLES..(frame + 1) * SAMPLES {
            let t = n as f32 / 48_000.0;
            let note = if (n / 24_000) % 2 == 0 { 220.0 } else { 330.0 };
            let v = ((2.0 * std::f32::consts::PI * note * t).sin() * 8000.0) as i16;
            sound.extend_from_slice(&v.to_le_bytes());
            sound.extend_from_slice(&v.to_le_bytes());
        }
        out.write_all(&sound).unwrap();
    }
}
