"""Small vector icons drawn in code, so they follow the theme colours and need no image files."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def make_icon(kind: str, color: str, accent: str | None = None, size: int = 32) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c, a = QColor(color), QColor(accent or color)
    s = size / 32.0
    p.scale(s, s)
    pen = QPen(c, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == "search":
        p.setPen(QPen(a, 3, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(QRectF(5, 4, 17, 17))
        p.setPen(QPen(c, 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(20, 20), QPointF(28, 28))
    elif kind == "download":
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        path = QPainterPath()
        path.moveTo(11, 4); path.lineTo(21, 4); path.lineTo(21, 14); path.lineTo(27, 14)
        path.lineTo(16, 26); path.lineTo(5, 14); path.lineTo(11, 14); path.closeSubpath()
        p.drawPath(path)
        p.setBrush(c)
        p.drawRect(QRectF(5, 27, 22, 3))
    elif kind == "sites":
        p.drawEllipse(QRectF(4, 4, 24, 24))
        p.drawEllipse(QRectF(10, 4, 12, 24))
        p.drawLine(QPointF(4, 16), QPointF(28, 16))
        p.setPen(QPen(a, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, 9.5), QPointF(25, 9.5))
        p.drawLine(QPointF(7, 22.5), QPointF(25, 22.5))
    elif kind == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(4, 5, 24, 17), 5, 5)
        path.moveTo(11, 22); path.lineTo(10, 28); path.lineTo(17, 22)
        p.drawPath(path)
        p.setPen(QPen(a, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(10, 11), QPointF(22, 11))
        p.drawLine(QPointF(10, 16), QPointF(18, 16))
    elif kind == "settings":
        p.setPen(QPen(c, 2.6))
        for y, x in ((8, 10), (16, 21), (24, 13)):
            p.drawLine(QPointF(4, y), QPointF(28, y))
            p.setBrush(a)
            p.drawEllipse(QPointF(x, y), 3.4, 3.4)
    elif kind == "movies":
        p.drawRoundedRect(QRectF(4, 6, 24, 20), 3, 3)
        p.setPen(QPen(c, 2.0))
        for y in (10, 16, 22):
            p.drawPoint(QPointF(7, y)); p.drawPoint(QPointF(25, y))
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        path = QPainterPath()
        path.moveTo(13, 11); path.lineTo(21, 16); path.lineTo(13, 21); path.closeSubpath()
        p.drawPath(path)
    elif kind == "tv":
        p.drawRoundedRect(QRectF(4, 9, 24, 16), 3, 3)
        p.setPen(QPen(a, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(11, 3), QPointF(16, 8)); p.drawLine(QPointF(21, 3), QPointF(16, 8))
        p.setPen(QPen(c, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(10, 29), QPointF(22, 29))
    elif kind == "music":
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        p.drawEllipse(QRectF(5, 20, 10, 8))
        p.drawEllipse(QRectF(18, 17, 10, 8))
        p.setPen(QPen(c, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(14.5, 23), QPointF(14.5, 6)); p.drawLine(QPointF(27.5, 20), QPointF(27.5, 4))
        p.drawLine(QPointF(14.5, 6), QPointF(27.5, 4))
    elif kind == "images":
        p.drawRoundedRect(QRectF(4, 6, 24, 20), 3, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        p.drawEllipse(QRectF(9, 10, 5, 5))
        path = QPainterPath()
        path.moveTo(5, 25); path.lineTo(13, 17); path.lineTo(18, 22); path.lineTo(22, 18); path.lineTo(27, 25); path.closeSubpath()
        p.drawPath(path)
    elif kind == "stop":
        p.setPen(QPen(c, 2.6))
        p.drawEllipse(QRectF(4, 4, 24, 24))
        p.setPen(QPen(a, 3.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(11, 11), QPointF(21, 21))
        p.drawLine(QPointF(21, 11), QPointF(11, 21))
    elif kind == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(8, 6, 6, 20), 2, 2)
        p.drawRoundedRect(QRectF(18, 6, 6, 20), 2, 2)
    elif kind == "resume":
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        path = QPainterPath()
        path.moveTo(9, 5); path.lineTo(26, 16); path.lineTo(9, 27); path.closeSubpath()
        p.drawPath(path)
    elif kind == "playsongs":                       # a filled disc with a play triangle: "play what's inside"
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        p.drawEllipse(QRectF(2, 2, 28, 28))
        p.setBrush(QColor("#06121c"))
        path = QPainterPath()
        path.moveTo(12, 9); path.lineTo(23, 16); path.lineTo(12, 23); path.closeSubpath()
        p.drawPath(path)
    elif kind == "folder":
        p.setPen(QPen(c, 2.4))
        p.setBrush(a.lighter(150) if a.lightness() < 120 else a)
        path = QPainterPath()
        path.moveTo(3, 9); path.lineTo(12, 9); path.lineTo(15, 12); path.lineTo(29, 12)
        path.lineTo(29, 26); path.lineTo(3, 26); path.closeSubpath()
        p.drawPath(path)
    elif kind == "launch":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(3, 6, 26, 18), 3, 3)
        p.setBrush(a)
        path = QPainterPath()
        path.moveTo(13, 10); path.lineTo(21, 15); path.lineTo(13, 20); path.closeSubpath()
        p.drawPath(path)
        p.setBrush(c)
        p.drawRect(QRectF(10, 26, 12, 2.5))
    elif kind == "clear":
        p.setPen(QPen(c, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(6, 9), QPointF(26, 9))
        p.drawRect(QRectF(10, 4, 12, 5))
        path = QPainterPath()
        path.moveTo(8, 9); path.lineTo(10, 28); path.lineTo(22, 28); path.lineTo(24, 9)
        p.drawPath(path)
        p.setPen(QPen(a, 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(14, 13), QPointF(14, 24))
        p.drawLine(QPointF(18, 13), QPointF(18, 24))
    elif kind == "add":
        p.setPen(QPen(a, 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(16, 6), QPointF(16, 26))
        p.drawLine(QPointF(6, 16), QPointF(26, 16))
    p.end()
    return QIcon(pm)
