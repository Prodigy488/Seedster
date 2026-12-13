"""An original electro track for the trailer, synthesised from scratch (no samples, nothing borrowed).

120 BPM, A minor, 25 bars: intro, drop, breakdown, second drop, outro. Pure Python, about a minute to render.
"""
from __future__ import annotations

import math
import random
import struct
import sys
import wave
from array import array

SR = 44100
BPM = 120
BEAT = 60.0 / BPM
BAR = BEAT * 4
BARS = 25
TAIL = 2.0
N = int((BARS * BAR + TAIL) * SR)

CHORDS = [(57, 60, 64), (53, 57, 60), (55, 60, 64), (55, 59, 62)]      # Am F C G, one per bar
ROOTS = [33, 29, 36, 31]
LEAD = [[76, 0, 72, 76, 0, 79, 76, 72], [77, 0, 72, 77, 0, 81, 77, 72],
        [76, 0, 72, 76, 0, 79, 84, 79], [74, 0, 71, 74, 0, 79, 74, 71]]
random.seed(7)


def hz(m: int) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def mix_into(dst: array, src: list[float] | array, at: int, gain: float = 1.0) -> None:
    end = min(len(dst), at + len(src))
    for i in range(at, end):
        dst[i] += src[i - at] * gain


def kick() -> list[float]:
    out, ph = [], 0.0
    for i in range(int(0.42 * SR)):
        t = i / SR
        f = 48 + 110 * math.exp(-t * 28)
        ph += 2 * math.pi * f / SR
        out.append(math.sin(ph) * math.exp(-t * 7.5) * (1.0 if i > 40 else i / 40))
    return out


def clap() -> list[float]:
    out = []
    for i in range(int(0.26 * SR)):
        t = i / SR
        env = (math.exp(-t * 38) + 0.7 * math.exp(-((t - 0.012) % 0.03) * 40) * (t < 0.04)) if t < 0.04 else math.exp(-t * 22)
        out.append((random.random() * 2 - 1) * env * 0.55)
    return out


def hat(open_: bool = False) -> list[float]:
    n, dec = (int(0.22 * SR), 14) if open_ else (int(0.06 * SR), 70)
    out, prev = [], 0.0
    for i in range(n):
        x = random.random() * 2 - 1
        out.append((x - prev * 0.9) * math.exp(-i / SR * dec) * 0.3)      # crude high-pass
        prev = x
    return out


def tone(freq: float, secs: float, kind: str, gain: float, cutoff: float, decay: float, detune: float = 0.0,
         attack: float = 0.004) -> list[float]:
    n = int(secs * SR)
    out = []
    p1 = p2 = 0.0
    lp = 0.0
    a = 1 - math.exp(-2 * math.pi * cutoff / SR)
    d1, d2 = freq / SR, freq * (1 + detune) / SR
    att = max(1, int(attack * SR))
    for i in range(n):
        p1 += d1
        p2 += d2
        if p1 >= 1: p1 -= 1
        if p2 >= 1: p2 -= 1
        if kind == "saw":
            x = (p1 + p2) - 1.0
        elif kind == "square":
            x = (0.5 if p1 < 0.5 else -0.5) + (0.5 if p2 < 0.5 else -0.5)
        else:
            x = math.sin(6.2831853 * p1)
        lp += a * (x - lp)
        env = math.exp(-i / SR * decay) * (i / att if i < att else 1.0)
        if i > n - 400:
            env *= (n - i) / 400
        out.append(lp * env * gain)
    return out


def noise_riser(secs: float, gain: float) -> list[float]:
    n = int(secs * SR)
    out, lp = [], 0.0
    for i in range(n):
        k = i / n
        a = 0.02 + 0.55 * k * k
        lp += a * ((random.random() * 2 - 1) - lp)
        out.append(lp * k * k * gain)
    return out


def build() -> tuple[array, array]:
    drums = array("f", bytes(4 * N))
    music = array("f", bytes(4 * N))          # sidechained bus
    fx = array("f", bytes(4 * N))
    K, C, H, HO = kick(), clap(), hat(), hat(True)

    def at_beat(b: float) -> int:
        return int(b * BEAT * SR)

    drop1, brk, drop2, outro = range(4, 12), range(12, 16), range(16, 23), range(23, 25)
    kick_bars = set(drop1) | set(drop2) | {3} | set(outro)
    for bar in range(BARS):
        b0 = bar * 4
        if bar in kick_bars:
            for k in range(4):
                if bar == 3 and k < 2:
                    continue
                mix_into(drums, K, at_beat(b0 + k), 0.95 if bar not in outro else 0.8)
        if bar in drop1 or bar in drop2:
            for k in range(4):
                mix_into(drums, HO if k % 2 else H, at_beat(b0 + k + 0.5), 0.5)
                mix_into(drums, H, at_beat(b0 + k + 0.75), 0.25)
            for k in (1, 3):
                mix_into(drums, C, at_beat(b0 + k), 0.7)
        if bar == 15:                                           # snare-ish roll into the second drop
            for s in range(16):
                mix_into(drums, C, at_beat(b0 + s * 0.25), 0.12 + 0.05 * s)

    for bar in range(BARS):
        b0 = bar * 4
        chord, root = CHORDS[bar % 4], ROOTS[bar % 4]
        energy = 0.6 if bar < 4 else 1.0
        # pad: two detuned saws per note, filter opens through the intro
        cut = 500 + 140 * min(bar, 4) ** 2 if bar < 4 else 1700
        for m in chord:
            mix_into(music, tone(hz(m), BAR * 1.02, "saw", 0.075 * energy, cut, 0.15, 0.007, 0.06), at_beat(b0))
        # arp: 16ths from bar 1 on
        if bar >= 1 and bar not in outro:
            for s in range(16):
                m = chord[[0, 1, 2, 1][s % 4]] + 12 + (12 if s % 8 >= 4 and bar in drop2 else 0)
                g = 0.11 if bar in drop1 or bar in drop2 else 0.08
                mix_into(music, tone(hz(m), 0.2, "square", g, 2400 + 2200 * math.sin(s / 16 * 3.1), 14), at_beat(b0 + s / 4))
        # bass: rolling 16ths with an octave pop, the driving feel of retro electro
        if bar in drop1 or bar in drop2 or bar in outro:
            for s16 in range(16):
                if s16 % 4 == 0:
                    continue                                    # leave the kick's beat clear
                up = 12 if s16 % 8 == 7 else 0
                mix_into(music, tone(hz(root + up), 0.13, "saw", 0.3, 520, 14), at_beat(b0 + s16 / 4))
            mix_into(music, tone(hz(root), BAR, "sine", 0.2, 300, 0.2), at_beat(b0))
        # lead melody: soft in the breakdown, full in the second drop
        if bar in brk or bar in drop2:
            g = 0.05 if bar in brk else 0.13
            for e, m in enumerate(LEAD[bar % 4]):
                if m:
                    mix_into(music, tone(hz(m), 0.3, "saw", g, 3200, 7, 0.004), at_beat(b0 + e / 2))

    mix_into(fx, noise_riser(2 * BAR, 0.5), at_beat(0 + 2 * 4), 1.0)
    mix_into(fx, noise_riser(BAR, 0.7), at_beat(14 * 4), 1.0)
    mix_into(fx, noise_riser(BAR, 0.5), at_beat(11 * 4), 0.7)
    crash = [(random.random() * 2 - 1) * math.exp(-i / SR * 2.2) * 0.35 for i in range(int(2.4 * SR))]
    for bar in (4, 16, 23):
        mix_into(fx, crash, at_beat(bar * 4), 1.0)

    # sidechain: the pads, arp and bass duck on every kick
    beat_n = BEAT * SR
    for i in range(N):
        ph = (i % beat_n) / SR
        duck = 1 - 0.82 * math.exp(-ph / 0.11)
        music[i] *= duck
    out = array("f", bytes(4 * N))
    for i in range(N):
        out[i] = drums[i] + music[i] + fx[i]
    peak = max(max(out), -min(out)) or 1.0
    return out, array("f", [0.0])


def write_wav(path: str) -> None:
    mono, _ = build()
    peak = max(max(mono), -min(mono))
    g = 0.92 / peak
    fade = int(1.8 * SR)
    frames = bytearray()
    for i, x in enumerate(mono):
        x = math.tanh(x * g * 1.25)
        if i > N - fade:
            x *= (N - i) / fade
        # a little stereo movement so it feels wide
        l = x * (1 - 0.06 * math.sin(i / SR * 0.7))
        r = x * (1 + 0.06 * math.sin(i / SR * 0.7))
        frames += struct.pack("<hh", int(l * 32000), int(r * 32000))
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))


if __name__ == "__main__":
    write_wav(sys.argv[1])
    print("wrote", sys.argv[1], round(N / SR, 1), "s")
