//! A stand-in for the drift task, written from tasks/drift/TASK.md alone, to show
//! that the text is complete and that a correct program passes the check.
//!
//!     rustc --edition 2021 --target x86_64-unknown-linux-musl -C linker=rust-lld \
//!         -C opt-level=3 -C panic=abort -C strip=symbols tests/drift_standin.rs
//!     python experiments/drift_check.py drift_standin

use std::f64::consts::TAU;
use std::io::{Read, Write};

const R: f64 = 48_000.0;
const N: usize = 3_072_000;
const G: f64 = 0.618_033_988_7;
type Stereo = [Vec<f32>; 2];

fn clamp(x: f64) -> f64 {
    x.max(0.0).min(1.0)
}

fn stereo() -> Stereo {
    [vec![0.0; N], vec![0.0; N]]
}

fn pad(out: &mut Stereo, k: usize, start: usize, held: usize, f0: f64, loud: f64) {
    let harmonics = (9000.0 / f0).floor() as usize;
    for i in 0..held + 21_600 {
        if start + i >= N {
            break;
        }
        let t = i as f64 / R;
        let cutoff = 650.0 + 1700.0 * loud * (-t / 0.45).exp();
        let release = clamp(1.0 - (t - held as f64 / R) / 0.4);
        let env = clamp(t / 0.012) * (0.55 + 0.45 * (-t / 0.9).exp()) * release * release;
        let drift = 0.0012 * (TAU * 0.7 * t + TAU * (k as f64 * G).fract()).sin() / (TAU * 0.7);
        for (side, cents) in [-5.0f64, 5.5].iter().enumerate() {
            let p = TAU * f0 * (cents / 1200.0).exp2() * (t + drift);
            let mut sum = 0.0;
            for n in 1..=harmonics {
                let n = n as f64;
                let q = n * f0 / cutoff;
                sum += (n * p + n * 0.3 * (n * G).fract()).sin() / (n * (1.0 + q * q * q * q));
            }
            out[side][start + i] += (sum * env * loud) as f32;
        }
    }
}

fn bass(out: &mut Stereo, start: usize, held: usize, f0: f64, loud: f64) {
    for i in 0..held + 14_400 {
        if start + i >= N {
            break;
        }
        let t = i as f64 / R;
        let release = clamp(1.0 - (t - held as f64 / R) / 0.3);
        let v = ((TAU * f0 * t).sin() * clamp(t / 0.04) * release * release * loud) as f32;
        out[0][start + i] += v;
        out[1][start + i] += v;
    }
}

fn room(send: &Stereo) -> Stereo {
    let a = (1.0 - (-TAU * 4200.0 / R).exp()) as f32;
    let diffusers = [[142usize, 379, 107, 277], [151, 353, 113, 263]];
    let mut feed = stereo();
    for side in 0..2 {
        let mut y = 0.0f32;
        for n in 0..N {
            let x = if n >= 864 { send[side][n - 864] } else { 0.0 };
            y += a * (x - y);
            feed[side][n] = y;
        }
        for &d in &diffusers[side] {
            let u = feed[side].clone();
            for n in 0..N {
                let (old_u, old_v) = if n >= d { (u[n - d], feed[side][n - d]) } else { (0.0, 0.0) };
                feed[side][n] = -0.6 * u[n] + old_u + 0.6 * old_v;
            }
        }
    }
    let lengths = [3089usize, 3547, 4001, 4523, 4999, 5501, 6007, 6521];
    let gains: Vec<f32> = lengths.iter().map(|&d| 10f64.powf(-3.0 * d as f64 / (2.6 * R)) as f32).collect();
    let mut lines: Vec<Vec<f32>> = lengths.iter().map(|&d| vec![0.0; d]).collect();
    let mut previous = [0.0f32; 8];
    let mut out = stereo();
    let scale = 8f32.sqrt();
    for n in 0..N {
        let mut r = [0.0f32; 8];
        let mut d = [0.0f32; 8];
        for i in 0..8 {
            r[i] = lines[i][n % lengths[i]];
            d[i] = gains[i] * (0.65 * r[i] + 0.35 * previous[i]);
            previous[i] = r[i];
        }
        let share: f32 = d.iter().sum::<f32>() / 4.0;
        for i in 0..8 {
            lines[i][n % lengths[i]] = d[i] - share + feed[i % 2][n];
        }
        out[0][n] = (r[0] - r[1] + r[2] - r[3] + r[4] - r[5] + r[6] - r[7]) / scale;
        out[1][n] = (r[0] + r[1] - r[2] - r[3] + r[4] + r[5] - r[6] - r[7]) / scale;
    }
    out
}

fn main() {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input).unwrap();
    let word = |at: usize| u32::from_le_bytes(input[at..at + 4].try_into().unwrap());
    let float = |at: usize| f32::from_le_bytes(input[at..at + 4].try_into().unwrap());
    let (echo, gain, notes) = (word(0) as usize, float(4) as f64, word(8) as usize);
    let (mut p, mut b) = (stereo(), stereo());
    for k in 0..notes {
        let at = 12 + 20 * k;
        let (start, held) = (word(at) as usize, word(at + 4) as usize);
        let (f0, loud) = (float(at + 8) as f64, float(at + 12) as f64);
        if word(at + 16) == 0 {
            pad(&mut p, k, start, held, f0, loud);
        } else {
            bass(&mut b, start, held, f0, loud);
        }
    }
    let before = [p[0].clone(), p[1].clone()];
    for side in 0..2 {
        for n in echo..N {
            p[side][n] += 0.25 * before[1 - side][n - echo];
        }
    }
    let (mut dry, mut send) = (stereo(), stereo());
    for side in 0..2 {
        for n in 0..N {
            dry[side][n] = 0.055 * p[side][n] + 0.05 * b[side][n];
            send[side][n] = 0.055 * 0.2 * p[side][n] + 0.05 * 0.04 * b[side][n];
        }
    }
    let wet = room(&send);
    let mut pcm = Vec::with_capacity(N * 4);
    for n in 0..N {
        let fade = clamp(n as f64 / 960.0) * clamp((N - n) as f64 / 96_000.0);
        for side in 0..2 {
            let v = (dry[side][n] + wet[side][n]) as f64 * gain * fade;
            let sample = (v.max(-1.0).min(1.0) * 32767.0) as i16;
            pcm.extend_from_slice(&sample.to_le_bytes());
        }
    }
    std::io::stdout().write_all(&pcm).unwrap();
}
