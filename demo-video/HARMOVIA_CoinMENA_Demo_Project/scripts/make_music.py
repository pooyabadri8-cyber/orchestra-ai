"""Original score and sound effects, synthesised from scratch with numpy (no samples, no licensed music).

Writes ../assets/audio/music.flac (75 s bed that builds to its peak in the publication scene, 45-62 s) and
../assets/audio/sfx/*.wav. Section times follow src/config.ts.
"""
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000
DUR = 75.0
OUT = Path(__file__).resolve().parents[2] / "assets/audio"
rng = np.random.default_rng(7)


def t_axis(sec):
    return np.arange(int(sec * SR)) / SR


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def fft_lowpass(x, cutoff, slope=2):
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    h = 1 / (1 + (f / cutoff) ** (2 * slope)) ** 0.5
    return np.fft.irfft(np.fft.rfft(x) * h, n)


def fft_highpass(x, cutoff):
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    h = 1 - 1 / (1 + (f / cutoff) ** 4) ** 0.5
    return np.fft.irfft(np.fft.rfft(x) * h, n)


def adsr(n, a, d, s, r):
    a, d, r = int(a * SR), int(d * SR), int(r * SR)
    env = np.full(n, s, dtype=float)
    env[:a] = np.linspace(0, 1, a) if a else 1
    if d:
        env[a:a + d] = np.linspace(1, s, min(d, max(n - a, 0)))[: len(env[a:a + d])]
    if r:
        env[-r:] *= np.linspace(1, 0, r)
    return env


def saw_add(freq, t, harmonics=14, detune_cents=(-7, 0, 7)):
    out = np.zeros_like(t)
    for dc in detune_cents:
        f = freq * 2 ** (dc / 1200)
        ph = rng.uniform(0, 2 * np.pi)
        for k in range(1, harmonics + 1):
            if f * k > 9000:
                break
            out += np.sin(2 * np.pi * f * k * t + ph * k) / k
    return out / len(detune_cents)


def reverb(x, seconds=2.8, mix=0.3):
    n = int(seconds * SR)
    ir = rng.standard_normal(n) * np.exp(-np.linspace(0, 7, n))
    ir = fft_lowpass(ir, 5000)
    ir /= np.abs(ir).sum() ** 0.5 * 6
    L = len(x) + n
    wet = np.fft.irfft(np.fft.rfft(x, L) * np.fft.rfft(ir, L), L)[: len(x)]
    return (1 - mix) * x + mix * wet


def place(buf, sig, start):
    i = int(start * SR)
    j = min(i + len(sig), len(buf))
    if i < len(buf):
        buf[i:j] += sig[: j - i]


def seg_env(times, values, n):
    return np.interp(np.arange(n) / SR, times, values)


N = int(DUR * SR)
music = np.zeros(N)

# ---------------------------------------------------------------- harmony: D minor, Dm9 - Bbmaj7 - Fadd9 - C(sus)
BAR = 60 / 92 * 4  # 92 BPM
CHORDS = [[50, 57, 60, 64, 69], [46, 53, 57, 62, 69], [41, 53, 57, 60, 67], [48, 55, 60, 62, 67]]
# pad: whole film, chord every bar from 7.2 s, a long D drone before that
pad = np.zeros(N)
t = t_axis(7.6)
for m in (38, 45, 50, 57, 64):
    pad[: len(t)] += saw_add(hz(m), t, 8) * adsr(len(t), 3.0, 0, 1, 1.2) * 0.22
start = 7.2
i = 0
while start < 72.5:
    ch = CHORDS[i % 4]
    length = BAR + 0.6
    t = t_axis(length)
    sig = sum(saw_add(hz(m), t, 10) for m in ch) / len(ch)
    place(pad, sig * adsr(len(t), 0.5, 0, 1, 0.7), start)
    start += BAR
    i += 1
# final chord under the logo: D major add9 lift (resolution)
t = t_axis(6.0)
place(pad, sum(saw_add(hz(m), t, 10) for m in (38, 50, 57, 62, 66, 69, 76)) / 7 * adsr(len(t), 0.05, 0, 1, 3.5) * 1.1, 69.2)
cut = seg_env([0, 7, 17, 30, 45, 52, 62, 69, 75], [500, 900, 1300, 1800, 2600, 3400, 1500, 2400, 1200], N)
pad = fft_lowpass(pad, 2200) * 0.6 + fft_lowpass(pad, 700) * 0.4
pad *= seg_env([0, 3, 7, 30, 45, 52, 62, 66, 69, 71, 75], [0, .55, .6, .62, .75, .85, .55, .5, .8, .7, 0], N) * (cut / 3400) ** 0.3
music += pad * 0.55

# ---------------------------------------------------------------- arpeggio (from scene 2): soft plucks, 16ths
arp = np.zeros(N)
step = BAR / 16
pos = 7.2
k = 0
while pos < 62.2:
    bar_i = int((pos - 7.2) // BAR)
    ch = CHORDS[bar_i % 4]
    notes = [ch[1] + 12, ch[2] + 12, ch[3] + 12, ch[4] + 12, ch[3] + 12, ch[2] + 12, ch[4], ch[3] + 12]
    m = notes[k % len(notes)]
    t = t_axis(0.35)
    s = (np.sin(2 * np.pi * hz(m) * t) + 0.35 * np.sin(4 * np.pi * hz(m) * t) + 0.12 * np.sin(6 * np.pi * hz(m) * t))
    s *= np.exp(-t * 14)
    acc = 1.0 if k % 4 == 0 else 0.62
    place(arp, s * acc, pos)
    pos += step
    k += 1
arp = reverb(arp, 1.6, 0.35)
arp *= seg_env([0, 7.2, 9, 17, 30, 45, 58, 62.2, 63], [0, 0, .35, .45, .55, .8, .85, .5, 0], N)
music += arp * 0.16

# ---------------------------------------------------------------- bass (from scene 3)
bass = np.zeros(N)
start = 7.2 + BAR * 6
i = 6
while start < 62.3:
    root = CHORDS[i % 4][0] - 12
    for half in range(2):
        t = t_axis(BAR / 2)
        s = np.sin(2 * np.pi * hz(root) * t) + 0.25 * np.sin(4 * np.pi * hz(root) * t)
        place(bass, s * adsr(len(t), 0.01, 0.3, 0.7, 0.08), start + half * BAR / 2)
    start += BAR
    i += 1
bass *= seg_env([0, 17, 20, 30, 45, 62, 62.3], [0, 0, .5, .6, .9, .9, 0], N)
music += bass * 0.2

# ---------------------------------------------------------------- drums (scene 4 soft, scene 5 full)
drums = np.zeros(N)
beat = BAR / 4


def kick():
    t = t_axis(0.45)
    f = 48 + 90 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)


def hat():
    t = t_axis(0.06)
    return fft_highpass(rng.standard_normal(len(t)), 7000) * np.exp(-t * 70)


def clap():
    t = t_axis(0.25)
    n = fft_lowpass(fft_highpass(rng.standard_normal(len(t)), 900), 4000)
    env = np.exp(-t * 18) + 0.6 * np.exp(-((t - 0.012) % 0.011) * 300) * (t < 0.035)
    return n * env


K, H, C = kick(), hat(), clap()
pos = 30.6
b = 0
while pos < 62.2:
    full = pos >= 45.2
    place(drums, K * (0.9 if full else 0.55), pos)
    place(drums, H * (0.22 if full else 0.12), pos + beat / 2)
    if full:
        place(drums, H * 0.12, pos + beat / 4)
        place(drums, H * 0.12, pos + 3 * beat / 4)
        if b % 2 == 1:
            place(drums, C * 0.35, pos)
    pos += beat
    b += 1
music += reverb(drums, 0.8, 0.12) * 0.5

# ---------------------------------------------------------------- risers into scene changes
def riser(sec, f0=300, f1=5000):
    t = t_axis(sec)
    n = rng.standard_normal(len(t))
    out = np.zeros_like(n)
    chunks = 40
    for c in range(chunks):
        a, b2 = c * len(t) // chunks, (c + 1) * len(t) // chunks
        fc = f0 * (f1 / f0) ** (c / chunks)
        seg = n[a:b2]
        out[a:b2] = fft_lowpass(seg, fc) if len(seg) > 64 else seg
    return out * np.linspace(0, 1, len(t)) ** 2


place(music, riser(2.2) * 0.05, 5.0)
place(music, riser(3.2, 200, 7000) * 0.07, 42.0)

music = reverb(music, 2.4, 0.18)
music = np.tanh(music * 1.4) / 1.4
music /= np.abs(music).max()
music *= 0.8
fade = int(2.5 * SR)
music[-fade:] *= np.linspace(1, 0, fade)
stereo = np.stack([music, np.roll(music, int(0.011 * SR))], axis=1)
OUT.mkdir(parents=True, exist_ok=True)
sf.write(OUT / "music.flac", stereo, SR, subtype="PCM_16")

# ---------------------------------------------------------------- sound effects
SFX = OUT / "sfx"
SFX.mkdir(exist_ok=True)


def save(name, sig, gain=0.8):
    sig = sig / max(np.abs(sig).max(), 1e-9) * gain
    f = int(0.004 * SR)
    sig[-f:] *= np.linspace(1, 0, f)
    sf.write(SFX / f"{name}.wav", sig, SR, subtype="PCM_16")


# whoosh: band-passed noise sweeping up then down
t = t_axis(1.1)
n = rng.standard_normal(len(t))
w = np.zeros_like(n)
for c in range(30):
    a, b2 = c * len(t) // 30, (c + 1) * len(t) // 30
    fc = 400 + 3800 * np.sin(np.pi * c / 30)
    w[a:b2] = fft_lowpass(fft_highpass(n[a:b2], fc * 0.4), fc)
save("whoosh", reverb(w * np.sin(np.pi * t / 1.1) ** 2, 1.0, 0.3), 0.55)
# data tick: tiny high blip
t = t_axis(0.05)
save("tick", np.sin(2 * np.pi * 2400 * t) * np.exp(-t * 120), 0.35)
# ui click
t = t_axis(0.07)
save("click", (np.sin(2 * np.pi * 1500 * t) * 0.6 + fft_highpass(rng.standard_normal(len(t)), 3000) * 0.4) * np.exp(-t * 90), 0.5)
# check: soft two-note confirmation (A5 then E6)
t = t_axis(0.6)
tone = lambda f: (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 8)
conf = np.zeros(int(0.8 * SR)); place_ = lambda s, at: conf.__setitem__(slice(int(at * SR), int(at * SR) + len(s)), conf[int(at * SR):int(at * SR) + len(s)] + s)
place_(tone(hz(81)), 0.0); place_(tone(hz(88)), 0.11)
save("confirm", reverb(conf, 1.2, 0.3), 0.5)
# soft agent-node pop
t = t_axis(0.18)
save("pop", np.sin(2 * np.pi * (600 + 500 * np.exp(-t * 40)) * t) * np.exp(-t * 28), 0.4)
# logo impact: low boom + shimmer
t = t_axis(3.5)
boom = np.sin(2 * np.pi * np.cumsum(40 + 50 * np.exp(-t * 6)) / SR) * np.exp(-t * 2.2)
shim = sum(np.sin(2 * np.pi * hz(m) * t) for m in (74, 81, 86, 90)) * np.exp(-t * 1.4) * 0.12
save("impact", reverb(boom + shim, 2.5, 0.35), 0.7)
print("music and sfx written to", OUT)
