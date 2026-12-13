"""The Seedster logo: a glossy lime orb with a signal 'S' through it, plus the wordmark."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QApplication, QWidget

LIME_HI, LIME, LIME_LO = QColor("#e6ff7a"), QColor("#8fe300"), QColor("#2f8f00")


def draw_mark(p: QPainter, rect: QRectF) -> None:
    """The orb, drawn to fit ``rect`` (used for the window logo and the app icon)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    r = min(rect.width(), rect.height()) / 2
    c = rect.center()
    # soft glow
    glow = QRadialGradient(c, r * 1.25)
    glow.setColorAt(0.7, QColor(143, 227, 0, 70))
    glow.setColorAt(1.0, QColor(143, 227, 0, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(c, r * 1.25, r * 1.25)
    # body
    body = QRadialGradient(QPointF(c.x() - r * 0.25, c.y() - r * 0.35), r * 1.25)
    body.setColorAt(0.0, LIME_HI)
    body.setColorAt(0.45, LIME)
    body.setColorAt(1.0, LIME_LO)
    p.setBrush(body)
    p.drawEllipse(c, r * 0.9, r * 0.9)
    # glass rim
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 150), max(1.0, r * 0.05)))
    p.drawEllipse(c, r * 0.9, r * 0.9)
    # the mark: an S drawn as one flowing signal line
    w = QPainterPath()
    x0, x1, y0, y1 = c.x() - r * 0.36, c.x() + r * 0.36, c.y() - r * 0.50, c.y() + r * 0.50
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    w.moveTo(x1, y0 + (y1 - y0) * 0.12)
    w.cubicTo(x1, y0 - (y1 - y0) * 0.06, x0, y0 - (y1 - y0) * 0.06, x0, y0 + (y1 - y0) * 0.28)
    w.cubicTo(x0, my, x1, my, x1, y0 + (y1 - y0) * 0.72)
    w.cubicTo(x1, y1 + (y1 - y0) * 0.06, x0, y1 + (y1 - y0) * 0.06, x0, y0 + (y1 - y0) * 0.88)
    pen = QPen(QColor(8, 50, 0, 90), r * 0.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.translate(0, r * 0.04)
    p.drawPath(w)
    p.translate(0, -r * 0.04)
    p.setPen(QPen(QColor("#ffffff"), r * 0.16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(w)
    # gloss
    gloss = QPainterPath()
    gloss.addEllipse(QRectF(c.x() - r * 0.72, c.y() - r * 0.86, r * 1.44, r * 0.95))
    g = QLinearGradient(c.x(), c.y() - r * 0.86, c.x(), c.y() + r * 0.1)
    g.setColorAt(0.0, QColor(255, 255, 255, 170))
    g.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawPath(gloss)
    p.restore()


class LogoWidget(QWidget):
    """Orb + 'Seedster' wordmark + a small tagline."""

    def __init__(self, width: int = 268):
        super().__init__()
        self.setFixedSize(QSize(width, 74))
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.phase = 0.0
        self.level = 0.0      # 0 idle .. 1 flat out: the waves swell and speed up with transfer speed
        self.target = 0.0
        self.busy = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def set_level(self, level: float, busy: bool) -> None:
        self.target, self.busy = level, busy

    def showEvent(self, e):
        self.timer.start(40)
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def _tick(self):
        self.level += (self.target - self.level) * 0.08
        self.phase += 0.045 + 0.10 * self.level + (0.02 if self.busy else 0)
        self.update()

    def _waves(self, p: QPainter, x0: float, x1: float, base: float) -> None:
        """Soft ribbons of light flowing left to right under the name."""
        amp = 1.6 + 3.2 * self.level + (0.6 if self.busy else 0)   # stays inside its own band, clear of the text
        width = x1 - x0
        for k, (alpha, speed, freq, lw) in enumerate(((120, 1.0, 1.0, 1.6), (70, -0.7, 1.7, 1.3), (45, 1.4, 2.4, 1.0))):
            path = QPainterPath()
            steps = 56
            for i in range(steps + 1):
                t = i / steps
                env = math.sin(math.pi * t) ** 0.8          # fade the ends out
                y = base + env * amp * math.sin(t * math.tau * freq * 1.3 + self.phase * speed + k * 1.7)
                x = x0 + width * t
                path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
            g = QLinearGradient(x0, 0, x1, 0)
            g.setColorAt(0.0, QColor(143, 227, 0, 0))
            g.setColorAt(0.25, QColor(190, 255, 80, alpha))
            g.setColorAt(0.75, QColor(120, 220, 255, alpha))
            g.setColorAt(1.0, QColor(143, 227, 0, 0))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(143, 227, 0, 22), lw + 3))   # glow
            p.drawPath(path)
            p.setPen(QPen(g, lw))
            p.drawPath(path)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        app = QApplication.instance()
        text = QColor(app.property("wl_text") or "#ffffff")
        muted = QColor(text)
        muted.setAlpha(150)
        self._waves(p, 62, self.width() - 6, 46)
        draw_mark(p, QRectF(6, 13, 48, 48))
        x = 64
        f1 = QFont("Bahnschrift", 1)
        f1.setPixelSize(27)
        f1.setWeight(QFont.Normal)
        f2 = QFont(f1)
        f2.setWeight(QFont.Bold)
        wire = QPainterPath()
        wire.setFillRule(Qt.WindingFill)        # letters whose strokes overlap must not show holes
        wire.addText(x, 36, f1, "Seed")
        lime = QPainterPath()
        lime.setFillRule(Qt.WindingFill)
        lime.addText(x + QFontMetricsF(f1).horizontalAdvance("Seed"), 36, f2, "ster")
        p.setPen(Qt.NoPen)
        p.setBrush(text)
        p.drawPath(wire)
        grad = QLinearGradient(0, 14, 0, 40)
        grad.setColorAt(0, LIME_HI)
        grad.setColorAt(1, LIME)
        p.setPen(QPen(QColor(143, 227, 0, 60), 3))   # soft glow under the letters
        p.setBrush(Qt.NoBrush)
        p.drawPath(lime)
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(lime)
        tag = QFont("Bahnschrift", 1)
        narrow = self.width() < 250
        x = 60 if narrow else x
        tag.setPixelSize(8 if narrow else 9)
        tag.setLetterSpacing(QFont.AbsoluteSpacing, 1.1 if narrow else 2.4)
        p.setFont(tag)
        p.setPen(muted)
        p.drawText(QPointF(x + 2, 64), "SEARCH · STREAM · SHARE")
        p.end()


from PySide6.QtGui import QFontMetricsF  # noqa: E402  (kept at the bottom to keep the imports above short)
