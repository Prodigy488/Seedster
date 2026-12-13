"""Animated backgrounds for the holiday themes: snow, bokeh lights, bats, hearts, fireworks, clovers, leaves.

Everything is painted with QPainter behind the controls (the window's pages are see-through), at about 30 frames a
second, with a few dozen shapes at most, so it stays light.  ``Fx(kind)`` has ``resize``, ``step(dt)`` and ``paint``.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient

KINDS = ("snow", "christmas", "halloween", "hearts", "fireworks", "july", "clover", "leaves")

PALETTES = {
    "christmas": ["#ff4d4d", "#3ddc84", "#ffd166", "#6ec6ff", "#ffffff"],
    "hearts": ["#ff6ea8", "#ff3d7f", "#ff9ec4", "#e8195b", "#ffc2d9"],
    "fireworks": ["#ffd166", "#ffffff", "#ff8fab", "#7ae7ff", "#b6f23a"],
    "july": ["#ff4d4d", "#ffffff", "#4d8dff"],
    "leaves": ["#e8731a", "#c8321e", "#f2b134", "#8a4b1f", "#d9541e"],
    "clover": ["#2ecc71", "#27ae60", "#58d68d", "#1e9e57"],
}


def _c(hex_: str, alpha: float) -> QColor:
    c = QColor(hex_)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def heart_path(size: float) -> QPainterPath:
    s = size / 2
    p = QPainterPath()
    p.moveTo(0, s * 0.9)
    p.cubicTo(-s * 1.7, -s * 0.2, -s * 0.7, -s * 1.3, 0, -s * 0.45)
    p.cubicTo(s * 0.7, -s * 1.3, s * 1.7, -s * 0.2, 0, s * 0.9)
    return p


def leaf_path(size: float) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(0, -size)
    p.cubicTo(size * 0.9, -size * 0.5, size * 0.7, size * 0.6, 0, size)
    p.cubicTo(-size * 0.7, size * 0.6, -size * 0.9, -size * 0.5, 0, -size)
    return p


class Fx:
    def __init__(self, kind: str, seed: int | None = None):
        self.kind = kind if kind in KINDS else "snow"
        self.rng = random.Random(seed)
        self.w = self.h = 0
        self.t = 0.0
        self.items: list[dict] = []
        self.sparks: list[dict] = []
        self.next_burst = 0.4
        self._heart = {}
        self._made = 0
        self._leaf = {}

    # ---------------------------------------------------------------- setup
    def resize(self, w: int, h: int) -> None:
        if (w, h) == (self.w, self.h) or w < 50 or h < 50:
            return
        first = not self.items
        self.w, self.h = w, h
        if first:
            self.items = [self._new(init=True) for _ in range(self._count())]

    def _count(self) -> int:
        return {"snow": 85, "christmas": 60, "halloween": 26, "hearts": 26, "fireworks": 34, "july": 34,
                "clover": 24, "leaves": 30}[self.kind]

    def _new(self, init: bool = False) -> dict:
        r, w, h, k = self.rng, self.w, self.h, self.kind
        idx = self._made
        if init:
            self._made += 1
        x = r.uniform(0, w)
        y = r.uniform(-20, h) if init else r.uniform(-60, -10)
        if k in ("snow", "christmas"):
            if k == "christmas" and init and idx < 14:       # the first few are soft glowing lights
                return dict(type="bokeh", x=x, y=r.uniform(0, h), r=r.uniform(16, 46), ph=r.uniform(0, 6.3),
                            sp=r.uniform(0.4, 1.2), col=r.choice(PALETTES["christmas"][:4]), vx=r.uniform(-4, 4))
            size = r.uniform(1.3, 4.4)
            return dict(type="flake", x=x, y=y, r=size, vy=14 + size * 11, sw=r.uniform(5, 26), ph=r.uniform(0, 6.3),
                        fr=r.uniform(0.4, 1.3), a=r.uniform(0.45, 0.95), spin=r.uniform(-1, 1))
        if k == "halloween":
            if init and idx < 6:
                return dict(type="bat", x=r.uniform(0, w), y=r.uniform(40, h * 0.6), s=r.uniform(0.7, 1.5),
                            vx=r.choice((-1, 1)) * r.uniform(60, 150), ph=r.uniform(0, 6.3), by=r.uniform(14, 40))
            return dict(type="ember", x=x, y=r.uniform(0, h) if init else h + 10, r=r.uniform(1.2, 3.2),
                        vy=-r.uniform(18, 60), sw=r.uniform(6, 22), ph=r.uniform(0, 6.3), a=r.uniform(0.4, 0.9))
        if k == "hearts":
            return dict(type="heart", x=x, y=r.uniform(0, h) if init else h + 30, r=r.uniform(8, 28),
                        vy=-r.uniform(22, 62), sw=r.uniform(8, 28), ph=r.uniform(0, 6.3), fr=r.uniform(0.5, 1.2),
                        col=r.choice(PALETTES["hearts"]), a=r.uniform(0.35, 0.85), rot=r.uniform(-0.4, 0.4))
        if k in ("fireworks", "july"):
            pal = PALETTES["july" if k == "july" else "fireworks"]
            return dict(type="confetti", x=x, y=r.uniform(0, h) if init else -10, w=r.uniform(4, 9), l=r.uniform(8, 16),
                        vy=r.uniform(40, 95), sw=r.uniform(10, 34), ph=r.uniform(0, 6.3), fr=r.uniform(0.6, 1.6),
                        col=r.choice(pal), a=r.uniform(0.6, 0.95), spin=r.uniform(2, 6))
        if k == "clover":
            return dict(type="clover", x=x, y=r.uniform(0, h) if init else -20, r=r.uniform(7, 17),
                        vy=r.uniform(26, 70), sw=r.uniform(10, 30), ph=r.uniform(0, 6.3), fr=r.uniform(0.4, 1.0),
                        col=r.choice(PALETTES["clover"]), a=r.uniform(0.5, 0.9), rot=r.uniform(0, 6.3), spin=r.uniform(-1, 1))
        return dict(type="leaf", x=x, y=r.uniform(0, h) if init else -20, r=r.uniform(6, 15), vy=r.uniform(30, 80),
                    sw=r.uniform(16, 46), ph=r.uniform(0, 6.3), fr=r.uniform(0.5, 1.2), col=r.choice(PALETTES["leaves"]),
                    a=r.uniform(0.55, 0.95), rot=r.uniform(0, 6.3), spin=r.uniform(-2, 2))

    # ---------------------------------------------------------------- motion
    def step(self, dt: float) -> None:
        if not self.items and not self.w:
            return
        dt = min(dt, 0.1)
        self.t += dt
        w, h = self.w, self.h
        for i, it in enumerate(self.items):
            ty = it["type"]
            if ty == "bokeh":
                it["x"] += it["vx"] * dt
                if it["x"] < -60: it["x"] = w + 60
                if it["x"] > w + 60: it["x"] = -60
            elif ty == "bat":
                it["x"] += it["vx"] * dt
                if it["vx"] > 0 and it["x"] > w + 60: it["x"] = -60
                if it["vx"] < 0 and it["x"] < -60: it["x"] = w + 60
            else:
                it["y"] += it.get("vy", 0) * dt
                it["ph"] += it.get("fr", 1.0) * dt
                it["x"] += math.sin(it["ph"]) * it.get("sw", 0) * dt
                if "rot" in it: it["rot"] += it.get("spin", 0) * dt
                gone = it["y"] < -40 if it.get("vy", 1) < 0 else it["y"] > h + 40
                if gone:
                    self.items[i] = self._new()
                elif it["x"] < -40 or it["x"] > w + 40:
                    it["x"] %= w
        if self.kind in ("fireworks", "july"):
            self.next_burst -= dt
            if self.next_burst <= 0:
                self._burst()
                self.next_burst = self.rng.uniform(0.7, 1.6)
            for s in self.sparks:
                s["vy"] += 95 * dt
                s["x"] += s["vx"] * dt
                s["y"] += s["vy"] * dt
                s["vx"] *= 0.985
                s["life"] -= dt
            self.sparks = [s for s in self.sparks if s["life"] > 0]

    def _burst(self) -> None:
        r = self.rng
        cx, cy = r.uniform(self.w * 0.12, self.w * 0.88), r.uniform(self.h * 0.1, self.h * 0.5)
        pal = PALETTES["july" if self.kind == "july" else "fireworks"]
        c1, c2 = r.choice(pal), r.choice(pal)
        n = r.randint(30, 46)
        speed = r.uniform(110, 210)
        for j in range(n):
            a = j / n * 6.2832 + r.uniform(-0.05, 0.05)
            v = speed * r.uniform(0.55, 1.0)
            self.sparks.append(dict(x=cx, y=cy, vx=math.cos(a) * v, vy=math.sin(a) * v, life=r.uniform(1.0, 1.7),
                                    max=1.7, col=c1 if j % 2 else c2))

    # ---------------------------------------------------------------- drawing
    def paint(self, p: QPainter) -> None:
        if not self.w:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        if self.kind == "halloween":
            self._moon(p)
        for it in self.items:
            getattr(self, "_p_" + it["type"])(p, it)
        for s in self.sparks:
            a = max(0.0, min(1.0, s["life"] / 0.9))
            col = _c(s["col"], a)
            p.setPen(QPen(col, 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s["x"], s["y"]), QPointF(s["x"] - s["vx"] * 0.045, s["y"] - s["vy"] * 0.045))
        p.restore()

    def _moon(self, p: QPainter) -> None:
        cx, cy, r = self.w * 0.86, self.h * 0.2, min(self.w, self.h) * 0.11
        g = QRadialGradient(cx, cy, r * 3.2)
        g.setColorAt(0, _c("#ffb347", 0.38))
        g.setColorAt(0.35, _c("#ff8c1a", 0.14))
        g.setColorAt(1, _c("#ff8c1a", 0.0))
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), r * 3.2, r * 3.2)
        p.setBrush(_c("#ffd9a0", 0.32))
        p.drawEllipse(QPointF(cx, cy), r, r)

    def _p_flake(self, p, it):
        p.setBrush(_c("#ffffff", it["a"]))
        r = it["r"]
        if r > 3.3:
            p.setPen(QPen(_c("#ffffff", it["a"]), 1.2, Qt.SolidLine, Qt.RoundCap))
            for k in range(3):
                a = it["ph"] * 0.5 * it["spin"] + k * math.pi / 3
                dx, dy = math.cos(a) * r * 1.5, math.sin(a) * r * 1.5
                p.drawLine(QPointF(it["x"] - dx, it["y"] - dy), QPointF(it["x"] + dx, it["y"] + dy))
            p.setPen(Qt.NoPen)
        else:
            p.drawEllipse(QPointF(it["x"], it["y"]), r, r)

    def _p_bokeh(self, p, it):
        a = 0.05 + 0.15 * (0.5 + 0.5 * math.sin(self.t * it["sp"] * 2 + it["ph"]))
        g = QRadialGradient(it["x"], it["y"], it["r"])
        g.setColorAt(0, _c(it["col"], a * 1.6))
        g.setColorAt(0.8, _c(it["col"], a))
        g.setColorAt(1, _c(it["col"], 0.0))
        p.setBrush(g)
        p.drawEllipse(QPointF(it["x"], it["y"]), it["r"], it["r"])

    def _p_ember(self, p, it):
        flick = 0.6 + 0.4 * math.sin(self.t * 7 + it["ph"] * 3)
        g = QRadialGradient(it["x"], it["y"], it["r"] * 3)
        g.setColorAt(0, _c("#ffb347", it["a"] * flick))
        g.setColorAt(1, _c("#ff6a00", 0.0))
        p.setBrush(g)
        p.drawEllipse(QPointF(it["x"], it["y"]), it["r"] * 3, it["r"] * 3)

    def _p_bat(self, p, it):
        flap = math.sin(self.t * 11 + it["ph"])
        y = it["y"] + math.sin(self.t * 1.4 + it["ph"]) * it["by"]
        s = it["s"] * 16
        dirn = 1 if it["vx"] > 0 else -1
        p.save()
        p.translate(it["x"], y)
        p.scale(dirn, 1)
        p.setBrush(_c("#8a5cc4", 0.85))
        for side in (-1, 1):
            w = QPainterPath()
            w.moveTo(0, 0)
            w.quadTo(side * s * 0.9, -s * (0.9 + 0.7 * flap), side * s * 1.9, -s * (0.2 + 0.9 * flap))
            w.quadTo(side * s * 1.5, s * 0.25, side * s * 1.05, s * 0.15)
            w.quadTo(side * s * 0.75, s * 0.55, side * s * 0.45, s * 0.2)
            w.quadTo(side * s * 0.2, s * 0.5, 0, s * 0.3)
            w.closeSubpath()
            p.drawPath(w)
        p.setBrush(_c("#b48be8", 0.95))
        p.drawEllipse(QPointF(0, 0), s * 0.28, s * 0.4)
        p.restore()

    def _p_heart(self, p, it):
        r = it["r"]
        path = self._heart.get(round(r))
        if path is None:
            path = self._heart[round(r)] = heart_path(round(r) * 1.0)
        p.save()
        p.translate(it["x"], it["y"])
        p.rotate(math.degrees(it["rot"] + math.sin(it["ph"]) * 0.25))
        p.setBrush(_c(it["col"], it["a"]))
        p.drawPath(path)
        p.restore()

    def _p_confetti(self, p, it):
        p.save()
        p.translate(it["x"], it["y"])
        p.rotate(math.degrees(it["ph"] * it["spin"]))
        squash = abs(math.cos(it["ph"] * 1.7))
        p.setBrush(_c(it["col"], it["a"]))
        p.drawRect(QRectF(-it["w"] / 2, -it["l"] / 2 * (0.25 + 0.75 * squash), it["w"], it["l"] * (0.25 + 0.75 * squash)))
        p.restore()

    def _p_clover(self, p, it):
        r = it["r"]
        p.save()
        p.translate(it["x"], it["y"])
        p.rotate(math.degrees(it["rot"]))
        p.setBrush(_c(it["col"], it["a"]))
        for k in range(4):
            a = k * math.pi / 2 + math.pi / 4
            p.drawEllipse(QPointF(math.cos(a) * r * 0.55, math.sin(a) * r * 0.55), r * 0.55, r * 0.55)
        p.setPen(QPen(_c(it["col"], it["a"]), max(1.0, r * 0.14), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(0, 0), QPointF(r * 0.4, r * 1.3))
        p.restore()

    def _p_leaf(self, p, it):
        r = round(it["r"])
        path = self._leaf.get(r)
        if path is None:
            path = self._leaf[r] = leaf_path(float(r))
        p.save()
        p.translate(it["x"], it["y"])
        p.rotate(math.degrees(it["rot"]))
        p.scale(0.45 + 0.55 * abs(math.cos(it["ph"] * 1.3)), 1.0)
        p.setBrush(_c(it["col"], it["a"]))
        p.drawPath(path)
        p.restore()
