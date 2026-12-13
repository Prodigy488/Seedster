"""Generate assets/wirelime.ico and .png from the logo mark (run: python make_icon.py)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter

from wirelime.logo import draw_mark

app = QGuiApplication([])
S = 256
img = QImage(S, S, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
draw_mark(p, QRectF(30, 30, S - 60, S - 60))
p.end()
img.save("assets/wirelime.ico")
img.save("assets/wirelime.png")
print("icon written", os.path.getsize("assets/wirelime.ico"))
