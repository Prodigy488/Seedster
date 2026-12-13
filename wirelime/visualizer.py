"""A small spectrum visualizer for the play bar, fed by the audio that is actually playing."""
from __future__ import annotations

import math
from array import array
from collections import deque

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

WINDOW = 384            # samples analysed per frame


class Spectrum:
    """Log-spaced band levels (0..1) from a rolling window of mono samples, using Goertzel filters."""

    def __init__(self, bands: int = 32, lo: float = 45.0, hi: float = 14000.0):
        self.bands = bands
        self.lo, self.hi = lo, hi
        self.buf: deque[float] = deque(maxlen=WINDOW)
        self.rate = 44100
        self.levels = [0.0] * bands
        self.peaks = [0.0] * bands
        self._coef: list[float] = []
        self._coef_rate = 0

    def feed(self, raw, fmt: str, channels: int, rate: int) -> None:
        """raw: bytes-like PCM. fmt: 'h' (int16), 'i' (int32), 'f' (float32) or 'B' (uint8)."""
        if rate != self.rate:
            self.rate, self.buf = rate, deque(maxlen=WINDOW)
        a = array(fmt)
        a.frombytes(bytes(raw)[: len(raw) - len(raw) % a.itemsize])
        scale = {"h": 32768.0, "i": 2147483648.0, "f": 1.0, "B": 128.0}[fmt]
        off = 128.0 if fmt == "B" else 0.0
        ch = max(1, channels)
        tail = a[-WINDOW * ch:]
        for i in range(0, len(tail) - ch + 1, ch):
            s = 0.0
            for c in range(ch):
                s += tail[i + c]
            self.buf.append((s / ch - off) / scale)

    def _coefs(self) -> list[float]:
        if self._coef_rate != self.rate:
            ratio = self.hi / self.lo
            top = min(self.hi, self.rate / 2.2)
            self._coef = [2 * math.cos(2 * math.pi * min(top, self.lo * ratio ** (i / (self.bands - 1))) / self.rate)
                          for i in range(self.bands)]
            self._coef_rate = self.rate
        return self._coef

    def step(self, active: bool) -> list[float]:
        """Advance one frame: measure the newest samples (when playing) and ease the bars up and down."""
        n = len(self.buf)
        raw = [0.0] * self.bands
        if active and n >= 128:
            xs = list(self.buf)
            win = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]
            xs = [x * w for x, w in zip(xs, win)]
            for b, k in enumerate(self._coefs()):
                s1 = s2 = 0.0
                for x in xs:
                    s0 = x + k * s1 - s2
                    s2, s1 = s1, s0
                power = s1 * s1 + s2 * s2 - k * s1 * s2
                mag = math.sqrt(max(power, 0.0)) * 2.0 / n
                db = 20 * math.log10(mag + 1e-9)
                tilt = 3.0 * b / self.bands               # highs carry less energy; lift them a little
                raw[b] = min(1.0, max(0.0, (db + 62 + tilt * 2) / 56))
        for b in range(self.bands):
            r, cur = raw[b], self.levels[b]
            self.levels[b] = cur + (r - cur) * (0.55 if r > cur else 0.14)
            self.peaks[b] = max(self.levels[b], self.peaks[b] - 0.012)
        return self.levels


class Visualizer(QWidget):
    """Draws the bars. Runs its timer only while it is visible and music is playing."""

    def __init__(self, ctl, bands: int = 32):
        super().__init__()
        self.setObjectName("visualizer")
        self.ctl = ctl
        self.enabled = bool(ctl.win.cfg.get("visualizer", True))
        self.spec = Spectrum(bands)
        self.setFixedSize(bands * 12 + 4, 38)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._frame)
        self.accent = QColor("#7ad32e")
        self.alt = QColor("#2ea8d3")
        ctl.audio_chunk.connect(self._chunk)

    def set_colors(self, accent: str, alt: str) -> None:
        self.accent, self.alt = QColor(accent), QColor(alt)
        self.update()

    def _chunk(self, raw, fmt: str, channels: int, rate: int) -> None:
        if self.isVisible():
            self.spec.feed(raw, fmt, channels, rate)

    def _playing(self) -> bool:
        from PySide6.QtMultimedia import QMediaPlayer
        return self.ctl.player.playbackState() == QMediaPlayer.PlayingState

    def _frame(self) -> None:
        playing = self._playing()
        self.spec.step(playing)
        if not playing and max(self.spec.levels) < 0.01 and max(self.spec.peaks) < 0.01:
            self.timer.stop()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def wake(self) -> None:
        if self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = self.spec.bands
        w, h = self.width(), self.height()
        gap, bw = 4.0, 8.0
        g = QLinearGradient(0, h, 0, 0)
        g.setColorAt(0.0, self.alt)
        g.setColorAt(1.0, self.accent)
        p.setPen(Qt.NoPen)
        x0 = (w - (n * bw + (n - 1) * gap)) / 2
        for i in range(n):
            x = x0 + i * (bw + gap)
            lv = self.spec.levels[i]
            bh = max(3.0, lv * (h - 2))
            p.setBrush(QBrush(g))
            p.drawRoundedRect(QRectF(x, h - bh, bw, bh), 2.5, 2.5)
            pk = self.spec.peaks[i]
            if pk > 0.03:
                c = QColor(self.accent)
                c.setAlpha(170)
                p.setBrush(c)
                p.drawRoundedRect(QRectF(x, h - pk * (h - 2) - 3, bw, 2), 1, 1)
