"""An original electro track for the trailer, synthesised from scratch (no samples, nothing borrowed).

120 BPM, A minor, 35 bars: a slow-building intro, drop, breakdown, a bigger second drop, outro. The same retro electro
core as before, now with a cinematic layer: pulsing sub bass, a bowed-string ostinato in a 3-3-2 rhythm, taiko-style
hits, a long-note heroic lead and an echo on the lead and arp. Pure Python, a few minutes to render.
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
BARS = 35
TAIL = 2.0
N = int((BARS * BAR + TAIL) * SR)

CHORDS = [(45, 52, 60), (50, 57, 62), (53, 57, 60), (52, 56, 59)]      # Am Dm F E: low, dark, with the E major tension
ROOTS = [33, 26, 29, 28]
LEAD = [[64, 0, 60, 64, 0, 67, 64, 60], [65, 0, 62, 65, 0, 69, 65, 62],
        [65, 0, 60, 65, 0, 69, 65, 60], [64, 0, 59, 64, 0, 68, 64, 59]]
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
        f = 38 + 95 * math.exp(-t * 26)                 # deeper, with a longer low thud
        ph += 2 * math.pi * f / SR
        out.append(math.sin(ph) * math.exp(-t * 5.6) * (1.0 if i > 40 else i / 40) * 1.15)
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
        out.append((x - prev * 0.9) * math.exp(-i / SR * dec) * 0.17)      # crude high-pass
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


def strings(freq: float, secs: float, gain: float, attack: float = 0.5, cutoff: float = 2400) -> list[float]:
    """A bowed-string pad: three detuned saws, slow swell and a little vibrato."""
    n = int(secs * SR)
    out, lp = [], 0.0
    a = 1 - math.exp(-2 * math.pi * cutoff / SR)
    ph = [0.0, 0.0, 0.0]
    det = (1.0, 1.0045, 0.9957)
    att = max(1, int(attack * SR))
    for i in range(n):
        t = i / SR
        vib = 1 + 0.0035 * math.sin(2 * math.pi * 5.2 * t) * min(1.0, t / 0.6)
        x = 0.0
        for k in range(3):
            ph[k] += freq * det[k] * vib / SR
            if ph[k] >= 1: ph[k] -= 1
            x += ph[k] - 0.5
        lp += a * (x - lp)
        env = min(1.0, i / att) * (1.0 if i < n - 2000 else (n - i) / 2000)
        out.append(lp * env * gain)
    return out


def stab(freq: float, gain: float) -> list[float]:
    """A short, tight bowed note for the ostinato."""
    n = int(0.15 * SR)
    out, lp, p1, p2 = [], 0.0, 0.0, 0.0
    a = 1 - math.exp(-2 * math.pi * 3000 / SR)
    for i in range(n):
        p1 += freq / SR; p2 += freq * 1.006 / SR
        if p1 >= 1: p1 -= 1
        if p2 >= 1: p2 -= 1
        lp += a * ((p1 + p2) - 1.0 - lp)
        out.append(lp * math.exp(-i / SR * 22) * min(1.0, i / 60) * gain)
    return out


def taiko() -> list[float]:
    out, ph = [], 0.0
    for i in range(int(1.1 * SR)):
        t = i / SR
        f = 46 + 70 * math.exp(-t * 14)
        ph += 2 * math.pi * f / SR
        body = math.sin(ph) * math.exp(-t * 3.2)
        skin = (random.random() * 2 - 1) * math.exp(-t * 30) * 0.5
        out.append((body + skin) * (1.0 if i > 30 else i / 30))
    return out


def echo(bus: array, delay_s: float, fb: float, taps: int = 3) -> None:
    """Dotted-eighth echo, added back into the same bus."""
    d = int(delay_s * SR)
    src = array("f", bus)
    for k in range(1, taps + 1):
        g = fb ** k
        off = d * k
        for i in range(off, len(bus)):
            bus[i] += src[i - off] * g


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
    lead = array("f", bytes(4 * N))           # long-note melody, echoed, ducked only a little
    arpbus = array("f", bytes(4 * N))
    fx = array("f", bytes(4 * N))
    TK = taiko()
    K, C, H, HO = kick(), clap(), hat(), hat(True)

    def at_beat(b: float) -> int:
        return int(b * BEAT * SR)

    drop1, brk, drop2, outro = range(4, 14), range(14, 18), range(18, 32), range(32, 35)
    kick_bars = set(drop1) | set(drop2) | {3} | set(outro)
    for bar in range(BARS):
        b0 = bar * 4
        if bar in kick_bars:
            for k in (0, 2):                                    # half-time: the kick on one and three, slow and heavy
                if bar == 3 and k < 2:
                    continue
                mix_into(drums, K, at_beat(b0 + k), 1.0 if bar not in outro else 0.85)
            if bar % 2 == 1 and bar not in outro:
                mix_into(drums, K, at_beat(b0 + 3.5), 0.6)       # a late ghost kick every other bar
        if bar in drop1 or bar in drop2:
            for k in (1, 3):
                mix_into(drums, HO, at_beat(b0 + k + 0.5), 0.35)
            for k in (0, 2):
                mix_into(drums, H, at_beat(b0 + k + 0.5), 0.3)
            mix_into(drums, C, at_beat(b0 + 2), 0.95)         # the snare lands on three only
        if bar == 17:                                           # snare-ish roll into the second drop
            for s in range(16):
                mix_into(drums, C, at_beat(b0 + s * 0.25), 0.12 + 0.05 * s)
        if bar in drop1 or bar in drop2:                        # taiko on the one, and a fill at the end of each phrase
            mix_into(drums, TK, at_beat(b0), 0.55 if bar in drop2 else 0.4)
            if bar % 4 == 3:
                for k, off in enumerate((2.0, 2.5, 3.0, 3.25, 3.5, 3.75)):
                    mix_into(drums, TK, at_beat(b0 + off), 0.25 + 0.05 * k)

    for bar in range(BARS):
        b0 = bar * 4
        chord, root = CHORDS[bar % 4], ROOTS[bar % 4]
        energy = 0.6 if bar < 4 else 1.0
        # pad: two detuned saws per note, filter opens through the intro
        cut = 300 + 90 * min(bar, 4) ** 2 if bar < 4 else 900
        for m in chord:
            mix_into(music, tone(hz(m), BAR * 1.02, "saw", 0.085 * energy, cut, 0.15, 0.007, 0.06), at_beat(b0))
        # arp: 16ths from bar 1 on
        if bar >= 1 and bar not in outro:
            for s in range(0, 16, 2):
                m = chord[[0, 1, 2, 1][s % 4]] + 12 + (12 if s % 8 >= 4 and bar in drop2 else 0)
                g = 0.11 if bar in drop1 or bar in drop2 else 0.08
                mix_into(arpbus, tone(hz(m), 0.2, "saw", g * 1.1, 1000 + 1100 * (0.5 + 0.5 * math.sin(s / 16 * 3.1 + bar * 0.4)), 13, 0.004), at_beat(b0 + s / 4))
        # bass: rolling 16ths with an octave pop, the driving feel of retro electro
        if bar in drop1 or bar in drop2 or bar in outro:
            for s16 in (3, 6, 10, 14):                          # a slow, heavy pulse around the half-time kicks
                up = 12 if s16 == 14 else 0
                mix_into(music, tone(hz(root + up), 0.3, "saw", 0.4, 330, 6, 0.005), at_beat(b0 + s16 / 4))
            mix_into(music, tone(hz(root), BAR, "sine", 0.34, 200, 0.12), at_beat(b0))
            mix_into(music, tone(hz(root + 12), BAR, "sine", 0.08, 260, 0.2), at_beat(b0))
        # the old plucked lead: soft in the breakdown, full in the second drop
        if bar in brk or bar in drop2:
            g = 0.05 if bar in brk else 0.1
            for e, m in enumerate(LEAD[bar % 4]):
                if m:
                    mix_into(arpbus, tone(hz(m), 0.3, "saw", g, 3200, 7, 0.004), at_beat(b0 + e / 2))
        # ---- cinematic layer
        if bar < 4:                                             # intro: a low pulse that slowly wakes up, strings swelling in
            for e in range(8):
                mix_into(music, tone(hz(root + 12), 0.24, "saw", 0.09 + 0.05 * bar, 220 + 80 * bar, 10), at_beat(b0 + e / 2))
            for m in chord:
                mix_into(music, strings(hz(m), BAR * 1.05, 0.055 + 0.02 * bar, 1.6, 900), at_beat(b0))
        if bar in brk:                                          # breakdown: bare strings and the pulse
            for m in chord:
                mix_into(music, strings(hz(m), BAR * 1.05, 0.08, 1.0, 1100), at_beat(b0))
            for e in range(8):
                mix_into(music, tone(hz(root), 0.25, "sine", 0.22, 400, 9), at_beat(b0 + e / 2))
        if bar in drop1 or bar in drop2:                        # the 3-3-2 bowed ostinato, doubled in the second drop
            stabs = stab(hz(chord[0] + 12), 1.0), stab(hz(chord[1] + 12), 1.0), stab(hz(chord[2]), 1.0)
            for step in (0, 3, 6, 8, 11, 14):
                for j, st in enumerate(stabs):
                    mix_into(music, st, at_beat(b0 + step / 4), (0.1 if bar in drop1 else 0.14) * (0.8 if j == 2 else 1.0))
            if bar in drop2:
                mix_into(music, strings(hz(chord[0] + 12), BAR * 1.02, 0.05, 0.4, 1300), at_beat(b0))
        # heroic lead in the second drop: long notes, a minor-key tune over the chords
        if bar in drop2 and bar >= 20:
            tune = [[(0, 69, 2), (2, 67, 1), (3, 64, 1)], [(0, 65, 2), (2, 69, 1), (3, 72, 1)],
                    [(0, 69, 2), (2, 72, 1), (3, 69, 1)], [(0, 68, 2), (2, 71, 1), (3, 64, 1)]][bar % 4]
            for beat_off, m, dur in tune:
                mix_into(lead, tone(hz(m), dur * BEAT * 1.05, "saw", 0.13, 1700, 1.0, 0.006, 0.03), at_beat(b0 + beat_off))

    mix_into(fx, noise_riser(2 * BAR, 0.5), at_beat(0 + 2 * 4), 1.0)
    mix_into(fx, noise_riser(2 * BAR, 0.8), at_beat(16 * 4), 1.0)
    mix_into(fx, noise_riser(BAR, 0.5), at_beat(13 * 4), 0.7)
    crash = [(random.random() * 2 - 1) * math.exp(-i / SR * 2.2) * 0.35 for i in range(int(2.4 * SR))]
    for bar in (4, 18, 32):
        mix_into(fx, crash, at_beat(bar * 4), 1.0)
        mix_into(fx, TK, at_beat(bar * 4), 0.8)
    echo(lead, BEAT * 0.75, 0.5, 4)
    echo(arpbus, BEAT * 0.75, 0.38, 2)

    # sidechain: the pads, arp and bass duck on every kick
    beat_n = BEAT * SR
    for i in range(N):
        ph = (i % (2 * beat_n)) / SR                           # one pump every two beats
        duck = 1 - 0.9 * math.exp(-ph / 0.2)
        music[i] = (music[i] + arpbus[i]) * duck + lead[i] * (1 - 0.3 * math.exp(-ph / 0.11))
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
    lp = 0.0
    k = 1 - math.exp(-2 * math.pi * 5200 / SR)          # roll off the top end: darker overall
    for i, x in enumerate(mono):
        lp += k * (x - lp)
        x = math.tanh((lp * 0.85 + x * 0.15) * g * 1.3)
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
