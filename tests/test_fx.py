import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class FxTests(unittest.TestCase):
    def test_every_holiday_theme_has_a_known_animation_and_two_colours(self):
        from seedster.fx import KINDS
        from seedster.themes import THEMES
        holiday = {n: t for n, t in THEMES.items() if t.get("holiday")}
        self.assertGreaterEqual(len(holiday), 8)
        for n, t in holiday.items():
            self.assertIn(t["fx"], KINDS, n)
        for n, t in THEMES.items():
            self.assertIn("bg2", t, n)                      # every theme is a split-colour theme

    def test_each_animation_steps_and_paints(self):
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from seedster.fx import KINDS, Fx
        for kind in KINDS:
            fx = Fx(kind, seed=1)
            fx.resize(800, 500)
            img = QImage(800, 500, QImage.Format_ARGB32)
            img.fill(0)
            for _ in range(120):
                fx.step(1 / 30)
            p = QPainter(img)
            fx.paint(p)
            p.end()
            self.assertTrue(fx.items, kind)
            self.assertLess(len(fx.items) + len(fx.sparks), 400, kind)     # stays light
            self.assertTrue(any(img.pixel(x, y) >> 24 for x in range(0, 800, 7) for y in range(0, 500, 7)), kind)


if __name__ == "__main__":
    unittest.main()
