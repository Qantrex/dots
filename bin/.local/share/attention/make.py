"""The attention sounds: python3 make.py <dir> writes <name>.wav and <name>.oga there, each as loud as its peak
allows up to the same short-term loudness."""
import subprocess
import sys
import wave

import numpy as np

SR = 48000
OUT = sys.argv[1]


def t(dur):
    return np.arange(int(SR * dur)) / SR


def bell(f, dur, decay, partials=((1, 1.0), (2.0, 0.45), (3.0, 0.25), (4.2, 0.12))):
    x = t(dur)
    s = sum(a * np.sin(2 * np.pi * f * m * x) * np.exp(-x * decay * m ** 0.5) for m, a in partials)
    attack = np.minimum(1, x / 0.003)                       # 3 ms: a clean, fast start
    return s * attack


def place(parts, total):
    out = np.zeros(int(SR * total))
    for start, sig in parts:
        i = int(SR * start)
        out[i:i + len(sig)] += sig[:len(out) - i]
    return out


def pluck(f, dur, bright=0.998):
    n = int(SR / f)
    buf = np.random.default_rng(7).uniform(-1, 1, n)
    buf = np.convolve(np.concatenate([buf, buf[:4]]), np.ones(5) / 5, "valid")[:n]   # a softer, rounder attack
    out = np.zeros(int(SR * dur))
    for i in range(len(out)):
        out[i] = buf[i % n]
        buf[i % n] = bright * 0.5 * (buf[i % n] + buf[(i + 1) % n])
    x = t(dur)
    return out * np.minimum(1, x / 0.004) + 0.5 * np.sin(2 * np.pi * f * x) * np.exp(-x * 7)   # plus a sung tone


def woodblock(f, dur):
    x = t(dur)
    body = (np.sin(2 * np.pi * f * x) * np.exp(-x * 22) + 0.5 * np.sin(2 * np.pi * f * 2.76 * x) * np.exp(-x * 40)
            + 0.25 * np.sin(2 * np.pi * f * 5.4 * x) * np.exp(-x * 70))
    return body * np.minimum(1, x / 0.0015)


sounds = {
    # Two rising bell notes, a fifth apart: the classic "ding-dong" flipped upwards.
    "two-tone": place([(0, bell(1319, 0.5, 9)), (0.14, bell(1976, 0.55, 8))], 0.7),
    # A bright plucked string an octave up, doubled: short and very present.
    "pluck": place([(0, pluck(1047, 0.45) + 0.6 * pluck(2093, 0.45))], 0.5),
    # Three quick rising pings: an alert that no music or voice sounds like.
    "triple-ping": place([(0, bell(1760, 0.18, 22)), (0.075, bell(2217, 0.18, 22)),
                          (0.15, bell(2637, 0.3, 14))], 0.45),
    # Knock-knock on a wood block: dry and percussive, cuts through music.
    "knock": place([(0, woodblock(1050, 0.16)), (0.15, woodblock(1050, 0.2))], 0.36),
}

TARGET = -13.0   # LUFS, loudest 400 ms: above YouTube's -14 LUFS programme level at the same system volume, peaks capped at -3 dBFS (headroom for the lossy encode)


def write(path, s):
    s = s / max(1e-9, np.abs(s).max()) * 0.94
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((s * 32767).astype("<i2").tobytes())
    return s


def write_raw(path, s):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((s * 32767).astype("<i2").tobytes())


def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "apad=pad_dur=0.5,ebur128=peak=true", "-f",
                        "null", "-"], capture_output=True, text=True)
    m = [float(l.split("M:")[1].split()[0]) for l in r.stderr.splitlines() if " M:" in l]
    return max(m) if m else None


DRIVE = {"pluck": 3.0, "knock": 3.5}    # gentle saturation: short, plucked sounds have little energy for their peak

for name, s in sounds.items():
    if name in DRIVE:
        s = np.tanh(DRIVE[name] * s / np.abs(s).max())
    p = f"{OUT}/{name}.wav"
    s = write(p, s)
    m = loudness(p)
    # Bring the loudest 400 ms to TARGET, as far as the peak allows.
    gain = 10 ** ((TARGET - m) / 20)
    peak = np.abs(s).max() * gain
    s = s * gain
    if peak > 0.708:          # -3 dBFS: a short sound this loud only needs its peak lowered, no limiter
        s = s / peak * 0.708
    write_raw(p, s)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", p, "-c:a", "libvorbis", "-q:a", "6",
                    p[:-4] + ".oga"], check=True)
    print(f"{name}: {len(s) / SR:.2f} s, momentary max {loudness(p[:-4] + '.oga'):.1f} LUFS")
