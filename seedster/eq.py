"""A ten-band graphic equalizer in plain Python (no extra libraries).

Each band is a standard "peaking" filter (the first and last are shelves) and the bands are chained. Only the bands that
are actually turned up or down are run, and the loop is generated once per setting, so a typical setting costs a few
percent of one CPU core."""
from __future__ import annotations

import math
from array import array

BANDS = (32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
LABELS = ("32", "64", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
RANGE_DB = 12
PRESETS = {
    "Flat":         [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Bass boost":   [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Treble boost": [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    "Vocal":        [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    "Rock":         [5, 4, 2, -1, -2, -1, 2, 4, 5, 5],
    "Pop":          [-1, 2, 4, 5, 3, 0, -1, -1, 1, 2],
    "Electronic":   [5, 4, 1, 0, -2, 2, 1, 2, 4, 5],
    "Classical":    [0, 0, 0, 0, 0, 0, -2, -3, -3, -4],
    "Loudness":     [6, 4, 0, 0, -1, 0, -1, 0, 3, 5],
}
_FMTS = {"h": (32767.0, True), "i": (2147483647.0, True), "f": (1.0, False)}
_kernels: dict[int, object] = {}


def biquad(kind: str, f0: float, gain_db: float, fs: float, q: float = 1.1) -> tuple[float, float, float, float, float]:
    """Normalised coefficients (b0, b1, b2, a1, a2) for a peaking / low-shelf / high-shelf filter."""
    A = 10 ** (gain_db / 40)
    w = 2 * math.pi * f0 / fs
    cw, sw = math.cos(w), math.sin(w)
    al = sw / (2 * q)
    if kind == "peak":
        b0, b1, b2 = 1 + al * A, -2 * cw, 1 - al * A
        a0, a1, a2 = 1 + al / A, -2 * cw, 1 - al / A
    else:
        s = 2 * math.sqrt(A) * al
        if kind == "low":
            b0 = A * ((A + 1) - (A - 1) * cw + s)
            b1 = 2 * A * ((A - 1) - (A + 1) * cw)
            b2 = A * ((A + 1) - (A - 1) * cw - s)
            a0 = (A + 1) + (A - 1) * cw + s
            a1 = -2 * ((A - 1) + (A + 1) * cw)
            a2 = (A + 1) + (A - 1) * cw - s
        else:
            b0 = A * ((A + 1) + (A - 1) * cw + s)
            b1 = -2 * A * ((A - 1) + (A + 1) * cw)
            b2 = A * ((A + 1) + (A - 1) * cw - s)
            a0 = (A + 1) - (A - 1) * cw + s
            a1 = 2 * ((A - 1) - (A + 1) * cw)
            a2 = (A + 1) - (A - 1) * cw - s
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def _kernel(n: int):
    """A function that runs n chained filters over a list of samples, written out flat for speed."""
    if n in _kernels:
        return _kernels[n]
    lines = ["def k(xs, C, S, th, rg, as_int):"]
    for i in range(n):
        lines.append(f"    b0_{i}, b1_{i}, b2_{i}, a1_{i}, a2_{i} = C[{i}]")
        lines.append(f"    x1_{i}, x2_{i}, y1_{i}, y2_{i} = S[{i}]")
    lines += ["    out = []", "    ap = out.append", "    for x in xs:"]
    prev = "x"
    for i in range(n):
        lines.append(f"        y{i} = b0_{i}*{prev} + b1_{i}*x1_{i} + b2_{i}*x2_{i} - a1_{i}*y1_{i} - a2_{i}*y2_{i}")
        lines.append(f"        x2_{i} = x1_{i}; x1_{i} = {prev}; y2_{i} = y1_{i}; y1_{i} = y{i}")
        prev = f"y{i}"
    lines += [f"        v = {prev}",
              "        if v > th: v = th + rg * tanh((v - th) / rg)",          # a gentle ceiling instead of harsh clipping
              "        elif v < -th: v = -th - rg * tanh((-th - v) / rg)",
              "        ap(int(v) if as_int else v)"]
    for i in range(n):
        lines.append(f"    S[{i}] = [x1_{i}, x2_{i}, y1_{i}, y2_{i}]")
    lines.append("    return out")
    ns: dict = {"tanh": math.tanh}
    exec("\n".join(lines), ns)       # noqa: S102  (our own generated text, nothing from outside)
    _kernels[n] = ns["k"]
    return ns["k"]


class Equalizer:
    def __init__(self):
        self.gains = [0.0] * len(BANDS)
        self._rate = 0
        self._chans = 0
        self._coefs: list[tuple] = []
        self._state: list[list[list[float]]] = []
        self._dirty = True

    def set_gains(self, gains) -> None:
        g = [max(-RANGE_DB, min(RANGE_DB, float(x))) for x in list(gains)[:len(BANDS)]]
        self.gains = g + [0.0] * (len(BANDS) - len(g))
        self._dirty = True

    def active(self) -> bool:
        return any(abs(g) >= 0.05 for g in self.gains)

    def _prepare(self, rate: int, chans: int) -> None:
        if not self._dirty and rate == self._rate and chans == self._chans:
            return
        keep_state = rate == self._rate and chans == self._chans and len(self._coefs) == self._count()
        self._rate, self._chans, self._dirty = rate, chans, False
        idx = [i for i, g in enumerate(self.gains) if abs(g) >= 0.05 and BANDS[i] < rate * 0.45]
        # turning a band up adds loudness; take most of the biggest boost off first so loud music rarely hits the ceiling
        pre = 10 ** (-0.6 * max([0.0] + [self.gains[i] for i in idx]) / 20)
        coefs = []
        for n, i in enumerate(idx):
            kind = "low" if i == 0 else ("high" if i == len(BANDS) - 1 else "peak")
            corner = {0: 100, len(BANDS) - 1: 10000}.get(i, BANDS[i])      # the two end bands are shelves
            c = biquad(kind, corner, self.gains[i], rate)
            if n == 0:
                c = (c[0] * pre, c[1] * pre, c[2] * pre, c[3], c[4])
            coefs.append(c)
        if not (keep_state and len(coefs) == len(self._coefs)):
            self._state = [[[0.0] * 4 for _ in coefs] for _ in range(chans)]
        self._coefs = coefs

    def _count(self) -> int:
        return sum(1 for i, g in enumerate(self.gains) if abs(g) >= 0.05 and BANDS[i] < (self._rate or 44100) * 0.45)

    def reset(self) -> None:
        self._state = [[[0.0] * 4 for _ in self._coefs] for _ in range(self._chans)]

    def process(self, raw, fmt: str, channels: int, rate: int) -> bytes | None:
        """Equalised copy of interleaved PCM, or None when nothing needs doing (flat) or the format is not handled."""
        if fmt not in _FMTS or channels < 1 or not self.active():
            return None
        self._prepare(rate, channels)
        if not self._coefs:
            return None
        top, as_int = _FMTS[fmt]
        th = top * 0.92
        rg = top - th
        a = array(fmt)
        data = bytes(raw)
        a.frombytes(data[: len(data) - len(data) % (a.itemsize * channels)])
        out = array(fmt, bytes(len(a) * a.itemsize))
        k = _kernel(len(self._coefs))
        for c in range(channels):
            out[c::channels] = array(fmt, k(a[c::channels].tolist(), self._coefs, self._state[c], th, rg, as_int))
        return out.tobytes()
