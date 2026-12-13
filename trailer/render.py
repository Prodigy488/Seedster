"""Renders the Seedster trailer from the real app: screenshots of its own windows, animated and cut to the track.

    python render.py stills <out_dir> <t> [<t> ...]     -> PNG frames at those times (seconds)
    python render.py video  <out.mp4>                    -> the finished trailer with the soundtrack
"""
from __future__ import annotations

import math
import os
import random
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp(prefix="wl-trailer-")
os.environ["APPDATA"] = TMP

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QUrl, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import QApplication

W, H, FPS = 1920, 1080, 30
BEAT = 60 / 120
BAR = BEAT * 4
DURATION = 70.0
LIME, CYAN, WHITE = QColor("#b6f23a"), QColor("#38d6ff"), QColor("#f4f8ff")


# ------------------------------------------------------------------ easing and helpers
def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def lerp(a, b, t): return a + (b - a) * t
def out_cubic(t): t = clamp(t); return 1 - (1 - t) ** 3
def in_cubic(t): t = clamp(t); return t ** 3
def in_out(t): t = clamp(t); return 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2
def out_back(t, s=1.70158): t = clamp(t) - 1; return 1 + (s + 1) * t ** 3 + s * t ** 2
def out_expo(t): t = clamp(t); return 1 if t >= 1 else 1 - 2 ** (-10 * t)
def with_alpha(c: QColor, a: float) -> QColor: c = QColor(c); c.setAlphaF(clamp(a)); return c


class Audio:
    """The soundtrack, used to drive the visuals: a spectrum per frame and a kick pulse."""

    def __init__(self, path: Path):
        from seedster.visualizer import Spectrum
        w = wave.open(str(path))
        self.rate, self.n = w.getframerate(), w.getnframes()
        self.pcm = array("h")
        self.pcm.frombytes(w.readframes(self.n))
        self.spec = Spectrum(48, 40.0, 15000.0)
        self.last = -1
        self.levels = [0.0] * 48

    def at(self, frame: int) -> list[float]:
        if frame != self.last:
            t = frame / FPS
            end = int(t * self.rate)
            chunk = self.pcm[max(0, end - 512) * 2:end * 2]
            self.spec.buf.clear()
            self.spec.rate = self.rate
            if len(chunk) > 256:
                self.spec.feed(chunk.tobytes(), "h", 2, self.rate)
            n = len(self.spec.levels)
            self.levels = [clamp(v * (0.62 + 0.95 * i / n)) for i, v in enumerate(self.spec.step(True))]
            self.last = frame
        return self.levels

    def bass(self, frame: int) -> float:
        lv = self.at(frame)
        return sum(lv[:7]) / 7


def beat_pulse(t: float, speed: float = 7.0) -> float:
    return math.exp(-((t % BEAT) / BEAT) * speed)


# ------------------------------------------------------------------ fonts and text
def font(px: float, weight=QFont.Bold, family="Bahnschrift") -> QFont:
    f = QFont(family)
    f.setPixelSize(int(px))
    f.setWeight(weight)
    return f


def text_w(txt: str, f: QFont) -> float:
    return QFontMetricsF(f).horizontalAdvance(txt)


def draw_text(p: QPainter, txt: str, x: float, y: float, f: QFont, color: QColor, align="l", glow: float = 0.0) -> None:
    """y is the baseline."""
    w = text_w(txt, f)
    if align == "c": x -= w / 2
    elif align == "r": x -= w
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)          # variable fonts overlap their contours
    path.addText(x, y, f, txt)
    if glow > 0:
        for r, a in ((14, .06), (8, .10), (4, .16)):
            p.setPen(QPen(with_alpha(color, a * glow), r, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)


def kinetic(p: QPainter, txt: str, x: float, y: float, px: float, t: float, delay: float = 0.0, color=WHITE,
            align="l", glow=0.0, stagger=0.035, rise=70.0, weight=QFont.Bold, hold_out: float | None = None) -> None:
    """Letters rise and fade in one after another with a little overshoot; optional exit near hold_out."""
    f = font(px, weight)
    total = text_w(txt, f)
    cx = x - (total / 2 if align == "c" else total if align == "r" else 0)
    for i, ch in enumerate(txt):
        lt = t - delay - i * stagger
        a = out_cubic(lt / 0.28)
        if hold_out is not None:
            a *= 1 - in_cubic((t - hold_out) / 0.25)
        if a <= 0.001:
            cx += text_w(ch, f)
            continue
        dy = (1 - out_back(lt / 0.45)) * rise
        p.save()
        p.setOpacity(p.opacity() * a)
        draw_text(p, ch, cx, y + dy, f, color, "l", glow)
        p.restore()
        cx += text_w(ch, f)


def shadowed_card(p: QPainter, img: QImage, rect: QRectF, radius: float = 22, alpha: float = 1.0, glow: QColor | None = None) -> None:
    p.save()
    p.setPen(Qt.NoPen)
    for i in range(14, 0, -1):                       # soft shadow built from stacked rounded rects
        grow = i * 3.2
        p.setBrush(QColor(0, 0, 0, int(7 * alpha)))
        p.drawRoundedRect(rect.adjusted(-grow, -grow * .5 + 14, grow, grow * 1.1 + 14), radius + grow * .6, radius + grow * .6)
    if glow:
        for i in range(8, 0, -1):
            p.setBrush(with_alpha(glow, .018 * alpha))
            p.drawRoundedRect(rect.adjusted(-i * 4, -i * 4, i * 4, i * 4), radius + i * 3, radius + i * 3)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.setClipPath(path)
    p.setOpacity(p.opacity() * alpha)
    p.drawImage(rect, img)
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, int(40 * alpha)), 1.5))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect, radius, radius)
    p.restore()


# ------------------------------------------------------------------ the app, captured
def make_art(title: str, seed: int, w: int, h: int, sub: str = "") -> QImage:
    """Invented poster / cover artwork for the demo library (nothing here is a real film, show or record)."""
    rng = random.Random(seed)
    img = QImage(w, h, QImage.Format_ARGB32)
    q = QPainter(img)
    q.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    h1, h2 = rng.randrange(360), rng.randrange(360)
    g = QLinearGradient(0, 0, w * 0.4, h)
    g.setColorAt(0, QColor.fromHsv(h1, 200, 120))
    g.setColorAt(1, QColor.fromHsv(h2, 220, 40))
    q.fillRect(0, 0, w, h, g)
    sun = QRadialGradient(w * rng.uniform(.3, .7), h * 0.42, w * 0.5)
    sun.setColorAt(0, QColor.fromHsv((h1 + 40) % 360, 120, 255, 200))
    sun.setColorAt(1, QColor.fromHsv(h1, 200, 120, 0))
    q.fillRect(0, 0, w, h, sun)
    q.setPen(Qt.NoPen)
    for k in range(7):                                         # a skyline of dark bars
        bw = w / 7
        bh = rng.uniform(.12, .36) * h
        q.setBrush(QColor(8, 10, 24, 230))
        q.drawRect(QRectF(k * bw, h * 0.72 - bh + h * 0.1, bw + 1, bh + h * 0.3))
    f = font(max(18, int(w / 9)))
    words = title.upper().split()
    lines, cur = [], ""
    for wd in words:
        if text_w((cur + " " + wd).strip(), f) > w * 0.86 and cur:
            lines.append(cur); cur = wd
        else:
            cur = (cur + " " + wd).strip()
    lines.append(cur)
    y = h * 0.14
    for ln in lines:
        draw_text(q, ln, w / 2, y + f.pixelSize() * 0.8, f, QColor("#f4f8ff"), "c", glow=0.3)
        y += f.pixelSize() * 1.1
    if sub:
        draw_text(q, sub, w / 2, h - 14, font(max(12, int(w / 22))), QColor(255, 255, 255, 190), "c")
    q.end()
    return img


def png_bytes(img: QImage) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    b = QBuffer(ba)
    b.open(QIODevice.WriteOnly)
    img.save(b, "PNG")
    return bytes(ba)


def id3_mp3(path: Path, title: str, artist: str, album: str, track: int, art: bytes) -> None:
    import struct

    def ss(n): return bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127])

    def frame(fid, body): return fid.encode() + struct.pack(">I", len(body)) + b"\x00\x00" + body
    body = (frame("TIT2", b"\x03" + title.encode()) + frame("TPE1", b"\x03" + artist.encode())
            + frame("TALB", b"\x03" + album.encode()) + frame("TRCK", b"\x00" + str(track).encode())
            + frame("APIC", b"\x00image/png\x00\x03front\x00" + art))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"ID3\x03\x00\x00" + ss(len(body)) + body + b"\xff\xfb" * 4000)


def sparse(path: Path, size: int = 40 * 1024 * 1024) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


MOVIES = [("Neon Horizon", 2021), ("Chrome Hearts", 2019), ("Last Signal", 2023), ("Afterglow", 2018),
          ("Midnight Circuit", 2022), ("Static Bloom", 2020), ("Glass Harbor", 2017), ("Orbit Lane", 2024)]
SHOWS = [("Night Shift", 3), ("Pixel Ranch", 2), ("The Long Winter", 2)]
ALBUMS = [("Aurora Static", "Electric Light", ["Overture", "Night Drive", "Afterglow", "Skyline"]),
          ("Aurora Static", "Chrome Hearts", ["Signal", "Wireline", "Lime Light"]),
          ("Mira Sol", "Midnight Circuit", ["Neon Rain", "Last Train", "Glass Harbor", "Orbit"]),
          ("The Wave Riders", "Afterglow", ["Tidal", "Static Bloom", "Harbor Lights"])]


class Assets:
    def __init__(self):
        from seedster import config
        from seedster.app import MainWindow
        from seedster.engine import Engine
        from seedster.sources import Result
        self.app = QApplication.instance() or QApplication([])
        cfg = config.load()
        cfg["engine"].update(port=36990, dht=False, save_path=TMP + "/dl")
        cfg["save_locations"] = ["D:/Music", "E:/Movies", "F:/Podcasts"]
        cfg["fetch_art"] = False                      # the demo library uses its own invented artwork, nothing is looked up
        cfg["sources"] += [{"id": "x1", "name": "Knaben", "type": "auto", "enabled": True, "url": "http://x/{query}", "options": {}},
                           {"id": "x2", "name": "Nyaa", "type": "rss", "enabled": True, "url": "http://y/{query}", "options": {}}]
        self.cfg = cfg
        self.win = w = MainWindow(cfg, Engine(cfg["engine"], config.app_dir() / "state", TMP + "/dl"))
        w.timer.stop()
        w.chat_page.timer.stop()
        w.resize(1280, 760)
        w.show()
        w.apply_theme("Black Glass")
        R = Result
        sp = w.search_page
        sp.query.setText("neon nights")
        sp.query_shown, sp.gen, sp.pending = "neon nights", 1, 1
        sp._results(1, cfg["sources"][0], [
            R("Neon Nights - Synthwave Collection (2024) [FLAC]", "The Pirate Bay", "magnet:?xt=urn:btih:a1", 640_000_000, 1204, 33, "104"),
            R("Neon Nights S01 1080p WEB-DL", "Knaben", "magnet:?xt=urn:btih:a2", 8_800_000_000, 890, 112, "205"),
            R("Neon Nights - Live in Tokyo (Concert Film)", "BT4G", "magnet:?xt=urn:btih:a3", 3_100_000_000, 420, 31, "299"),
            R("Neon Nights Wallpapers Pack 4K", "Torrents-CSV", "magnet:?xt=urn:btih:a4", 410_000_000, 360, 8, "603"),
            R("Neon Nights (2019) 1080p BluRay x264", "Knaben", "magnet:?xt=urn:btih:a5", 2_400_000_000, 288, 40, "207"),
            R("Neon Nights Original Soundtrack", "Nyaa", "magnet:?xt=urn:btih:a6", 190_000_000, 154, 9, "Audio - Lossless"),
            R("Neon Nights - Making of Documentary", "Knaben", "magnet:?xt=urn:btih:a7", 1_300_000_000, 97, 12, ""),
        ])
        sp.pending = 0
        sp.table.selectRow(0)
        sp.cats.list.setCurrentRow(0)
        self.pump()

    def pump(self, n=12):
        for _ in range(n):
            self.app.processEvents()

    def backdrop(self, size: QSize, a="#18305a", b="#5a2a6a") -> QImage:
        img = QImage(size, QImage.Format_ARGB32)
        p = QPainter(img)
        g = QLinearGradient(0, 0, size.width(), size.height())
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        p.fillRect(img.rect(), g)
        p.end()
        return img

    def snap(self, widget, scale: float = 1.5) -> QImage:                       # noqa: D401
        """Paint the widget through a scaled painter so text and edges are crisp at video size."""
        self.pump()
        img = QImage(int(widget.width() * scale), int(widget.height() * scale), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        q.scale(scale, scale)
        widget.render(q, QPoint(0, 0))
        q.end()
        return img.convertToFormat(QImage.Format_ARGB32)

    def shot(self, widget, glass=True) -> QImage:
        img = self.snap(widget)
        if not glass:
            return img
        bg = self.backdrop(img.size())
        p = QPainter(bg)
        p.drawImage(0, 0, img)
        p.end()
        return bg

    def wait(self, secs: float) -> None:
        t0 = time.time()
        while time.time() - t0 < secs:
            self.app.processEvents()
            time.sleep(0.01)

    def build_library(self) -> None:
        """Movies, TV, Music pages filled from a real (invented) folder tree; posters and covers are generated."""
        from seedster import library
        from seedster import covers as cv
        w = self.win
        media = Path(TMP) / "media"
        cache = w.library.covers.cache
        for i, (title, year) in enumerate(MOVIES):
            sparse(media / "Films" / f"{title.replace(' ', '.')}.{year}.1080p.BluRay.x264-GRP.mkv")
            cache.save(cv.movie_key(title, year), png_bytes(make_art(title, 100 + i, 300, 450, str(year))))
        for i, (show, seasons) in enumerate(SHOWS):
            cache.save(cv.show_key(show), png_bytes(make_art(show, 200 + i, 300, 450)))
            for s_ in range(1, seasons + 1):
                for e_ in range(1, 5):
                    sparse(media / "Shows" / show / f"Season {s_}" / f"{show.replace(' ', '.')}.S{s_:02d}E{e_:02d}.720p.mkv")
        for i, (artist, album, songs) in enumerate(ALBUMS):
            art = png_bytes(make_art(album, 300 + i, 300, 300, artist))
            for n, song in enumerate(songs, 1):
                id3_mp3(media / "Music" / artist / album / f"{n:02d} {song}.mp3", song, artist, album, n, art)
        w.cfg["save_locations"] = [str(media)]
        w.library.data = library.scan([str(media)])
        w.library.scanned = time.time()
        w.library.changed.emit()
        self.lib = {}
        for row, key in ((2, "movies"), (3, "tv"), (4, "music")):
            w.nav.setCurrentRow(row)
            self.wait(1.6)
            w.library_pages[row - 2].note.setText("Showing what is in your linked folders: D:/Movies, D:/Shows, D:/Music.")
            if key != "movies":
                page = w.library_pages[1 if key == "tv" else 2]
                page.tree.expandAll()
                self.wait(0.5)
            self.lib[key] = self.shot(w)
        w.nav.setCurrentRow(0)

    def build(self) -> None:
        w = self.win
        from seedster.playerui import TrackPicker
        self.search = self.shot(w)
        # a few more search images with different rows selected, to animate the selection
        sp = w.search_page
        self.search_sel = []
        for row in (0, 2, 5):
            sp.table.selectRow(row)
            self.search_sel.append(self.shot(w))
        # track picker with growing ticks
        pool = [{"path": f"Neon Nights/Disc 1/{i + 1:02d} {n}.flac", "index": i, "size": 30_000_000 + i * 1_100_000}
                for i, n in enumerate(["Overture", "Night Drive", "Afterglow", "Electric Light", "Chrome Hearts",
                                       "Skyline", "Last Train", "Neon Rain"][:8])]
        self.pickers = []
        dlg = TrackPicker(w, "Neon Nights - Synthwave Collection", pool)
        dlg.show()
        for k in (0, 2, 3, 5, 7):
            for i, it in enumerate(dlg.leaves):
                it.setCheckState(0, Qt.Checked if i < k else Qt.Unchecked)
            dlg.tree.expandAll()
            self.pump()
            self.pickers.append(self.snap(dlg))
        dlg.close()
        # settings with several folders
        w.nav.setCurrentRow(8)
        sp_ = w.settings_page
        sp_.locs.clear()
        for f in ("D:/Music", "E:/Movies", "F:/Podcasts"):
            sp_.locs.addItem(f)
        sp_.folder.setText("D:/Downloads")
        self.settings = self.shot(w)
        # settings, scrolled to the newer options
        from PySide6.QtWidgets import QScrollArea
        sc = sp_.findChildren(QScrollArea)[0]
        sc.verticalScrollBar().setValue(int(sc.verticalScrollBar().maximum() * 0.55))
        self.pump()
        self.settings2 = self.shot(w)
        sc.verticalScrollBar().setValue(0)
        # downloads
        w.nav.setCurrentRow(1)

        def st(i, n, p, state, down=0):
            return dict(id=str(i) * 40, name=n, size=900_000_000, done=int(9e8 * p), progress=p, down=down, up=0, seeds=14,
                        peers=21, state=state, paused=False, error="", eta=420 if down else 0, has_meta=True, save_path=TMP,
                        queue=i - 1, ratio=0.4, sequential=False, forced=False, limit_down=0, limit_up=0)
        self.downloads = []
        for ps in ((0.18, 0.62, 1.0), (0.46, 0.91, 1.0)):
            rows = [st(1, "Neon Nights - Synthwave Collection [FLAC]", ps[0], "Downloading", 8_400_000),
                    st(2, "Neon Nights Wallpapers Pack 4K", ps[1], "Downloading", 5_100_000),
                    st(3, "Neon Nights Original Soundtrack", ps[2], "Seeding")]
            for v in w.download_views:
                v.update_rows(rows)
            self.downloads.append(self.shot(w))
        # chat, message by message
        w.nav.setCurrentRow(7)
        cp = w.chat_page
        cp.c.update(nick="NeonFox", joined=True)
        cp.nick.setText("NeonFox")
        cp._sync_ui()
        cp.timer.stop()
        import time as _t
        now = _t.time()
        convo = [("waveRider", "anyone know a good lossless jazz source?"), ("Mira", "try Sites > Browse popular, then Add all"),
                 ("kite", "hello from Lisbon! :)"), ("NeonFox", "that visualizer is so smooth"),
                 ("ByteBard", "Black Glass is the best theme, fight me"), ("Sol", "how do I add another download folder?"),
                 ("NeonFox", "Settings > Other download folders"), ("Sol", "perfect, thank you!")]
        cp.room.msgs.clear()
        self.chat = []
        for i, (nick, text) in enumerate(convo):
            cp.room.msgs[f"{i + 1:06x}"] = (now - (len(convo) - i) * 40, nick, text)
            cp._sig = None
            cp._render()
            cp.status.setText("Connected to the network (143 nodes) · sending 0 · 8 messages in the last half hour")
            self.chat.append(self.shot(w))
        # everyone has their own colour; then NeonFox picks new ones
        theirs = {"waveRider": "#38d6ff", "Mira": "#ffb347", "kite": "#c792ff", "ByteBard": "#7dff9a", "Sol": "#ff7a7a"}
        for i, (nick, _t2) in enumerate(convo):
            if nick in theirs:
                cp.room.colors[f"{i + 1:06x}"] = theirs[nick]
        self.chat_picks = [("#ff6ec7", "Pink"), ("#38d6ff", "Cyan"), ("#ffd166", "Gold"), ("#b6f23a", "Lime")]
        self.chat_colored = []
        for hexc, _n in self.chat_picks:
            for mid in ("000004", "000007"):
                cp.room.colors[mid] = hexc
            cp._sig = None
            cp._render()
            self.chat_colored.append(self.shot(w))
        # theme montage
        w.nav.setCurrentRow(0)
        from seedster.themes import THEMES
        self.themes = {}
        for name in THEMES:
            w.apply_theme(name)
            self.pump()
            frames = [self.shot(w, glass=bool(THEMES[name].get("glass")))]
            if THEMES[name].get("holiday") and w.root.fx is not None:       # the animated ones: a second moment in time
                for _ in range(26):
                    w.root.fx.step(0.05)
                frames.append(self.shot(w, glass=bool(THEMES[name].get("glass"))))
            self.themes[name] = frames
        w.apply_theme("Black Glass")
        self.build_library()
        # play bar
        c = w.player_ui.ctl
        c.queue = [{"path": "Neon Nights/Disc 1/04 Electric Light.flac", "index": 3, "size": 1}] * 8
        c.pos = 3
        c.changed.emit()
        w.player_ui.bar.visual.hide()
        w.player_ui.bar.visual.setVisible(False)
        self.playbar = self.shot(w.player_ui.bar)
        # the equalizer panel, through a few presets
        ctl = w.player_ui.ctl
        bar = w.player_ui.bar.controls
        bar.show_eq()
        pop = bar.eq_popup
        self.eq_pops = []
        self.eq_names = ["Bass boost", "Rock", "Vocal", "Electronic"]
        for name in self.eq_names:
            pop._apply(name)
            self.pump()
            self.eq_pops.append(self.snap(pop, 2.0))
        pop.hide()
        ctl.changed.emit()
        self.pump()
        self.playbar_eq = self.shot(w.player_ui.bar)
        ctl.eq_out.set_on(False)
        # the VPN window, off and on
        from seedster import vpn as vpnmod
        from seedster.app import VpnDialog
        w.vpns = [vpnmod.Vpn("a", "Mullvad VPN", "app", ("mullvad",), ["x"], ["y"], "C:/x.exe"),
                  vpnmod.Vpn("b", "Proton VPN", "app", ("proton",), None, None, "C:/p.exe", vpnmod.NO_SWITCH_NOTE)]
        w.cfg["vpn"] = {"choice": "a"}
        self.vpn_dlg, self.vpn_win = [], []
        for on in (False, True):
            vpnmod.status = (lambda *a, _on=on, **k: vpnmod.VpnStatus(_on, ["Mullvad"] if _on else []))
            w.vpn_refresh()
            self.pump()
            dlg = VpnDialog(w)
            dlg.show()
            self.pump()
            self.vpn_dlg.append(self.snap(dlg, 2.0))
            dlg.close()
            w.nav.setCurrentRow(0)
            self.vpn_win.append(self.shot(w))
        # the logo, rendered through the real widget at any scale
        from seedster.logo import LogoWidget
        self.logo = LogoWidget(300)
        self.logo.show()
        self.pump()


# ------------------------------------------------------------------ background
STARS = [(random.Random(i).random(), random.Random(i + 99).random(), 0.3 + random.Random(i + 7).random() * 1.7,
          0.2 + random.Random(i + 3).random()) for i in range(70)]


def background(p: QPainter, t: float, aud: Audio, frame: int, tint: QColor | None = None) -> None:
    bass = aud.bass(frame)
    pulse = beat_pulse(t) * (0.5 if 7.4 < t < 28.0 or 35.4 < t < 64.0 else 0.15)
    g = QLinearGradient(0, 0, 0, H)
    g.setColorAt(0, QColor("#04060e"))
    g.setColorAt(1, QColor("#0a1024"))
    p.fillRect(0, 0, W, H, g)
    # two drifting glows that swell with the bass
    for k, (col, ph) in enumerate(((LIME, 0.0), (CYAN, 2.2))):
        cx = W * (0.25 + 0.5 * k) + math.sin(t * 0.35 + ph) * 260
        cy = H * (0.35 + 0.3 * k) + math.cos(t * 0.3 + ph) * 120
        r = 620 + 260 * bass + 160 * pulse
        rg = QRadialGradient(cx, cy, r)
        rg.setColorAt(0, with_alpha(tint or col, 0.22 + 0.2 * bass))
        rg.setColorAt(1, with_alpha(tint or col, 0))
        p.fillRect(0, 0, W, H, rg)
    # perspective floor grid, scrolling toward the viewer on the beat
    horizon = H * 0.62
    p.setPen(QPen(with_alpha(CYAN, 0.16 + 0.1 * pulse), 1.4))
    scroll = (t * 0.9) % 1.0
    for i in range(14):
        z = (i + scroll) / 14
        y = horizon + (H - horizon) * z * z
        p.drawLine(0, int(y), W, int(y))
    for i in range(-16, 17):
        x1 = W / 2 + i * 34
        x2 = W / 2 + i * 330
        p.drawLine(int(x1), int(horizon), int(x2), H)
    # stars
    p.setPen(Qt.NoPen)
    for sx, sy, sz, sp in STARS:
        y = (sy - t * 0.012 * sp) % 1.0
        tw = 0.5 + 0.5 * math.sin(t * 2 + sx * 40)
        p.setBrush(QColor(255, 255, 255, int(40 + 90 * tw * sp)))
        p.drawEllipse(QPointF(sx * W, y * H * 0.64), sz, sz)


def eq_strip(p: QPainter, aud: Audio, frame: int, y: float, height: float, alpha: float = 0.9) -> None:
    lv = aud.at(frame)
    n = len(lv)
    bw, gap = 14.0, 6.0
    x0 = (W - (n * bw + (n - 1) * gap)) / 2
    p.save()
    p.setPen(Qt.NoPen)
    for i, v in enumerate(lv):
        h = max(4.0, v * height)
        g = QLinearGradient(0, y, 0, y - h)
        g.setColorAt(0, with_alpha(CYAN, .55 * alpha))
        g.setColorAt(1, with_alpha(LIME, alpha))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(x0 + i * (bw + gap), y - h, bw, h), 4, 4)
        p.setBrush(with_alpha(CYAN, .12 * alpha))                          # reflection
        p.drawRoundedRect(QRectF(x0 + i * (bw + gap), y + 6, bw, h * 0.28), 4, 4)
    p.restore()


def flash(p: QPainter, amount: float, color=WHITE) -> None:
    if amount > 0.01:
        p.fillRect(0, 0, W, H, with_alpha(color, amount))


# ------------------------------------------------------------------ scenes: each draws one moment of the trailer
SAFE_BOTTOM = 1030      # the whole app window stays above this line, with room for the drift and zoom


def card(p, img, t, dur, cx, top, width, enter=0.7, glow=CYAN, drift=1.0, tilt=0.0, pulse=0.0):
    """A screenshot card that flies in, then slowly drifts (Ken Burns) until the scene ends.
    It is shrunk if needed so the whole window stays inside the frame. Returns a function that maps a point in
    the screenshot to the screen, for highlights."""
    grow = 1 + 0.03 * drift                     # the most the slow zoom ever adds
    h_full = img.height() * width / img.width()
    avail = SAFE_BOTTOM - top - 30 * drift
    if h_full * grow > avail:
        width *= avail / (h_full * grow)
    k = out_expo(t / enter)
    s = width / img.width()
    h = img.height() * s
    sc = (0.86 + 0.14 * k) * (1 + 0.03 * drift * (t / dur)) * (1 + 0.012 * pulse)
    y = top + (1 - k) * 260 - 30 * drift * (t / dur)
    p.save()
    p.translate(cx, y + h / 2)
    p.scale(sc, sc)
    if tilt:
        p.rotate(tilt * (1 - k) * 2 - tilt * 0.3 * (t / dur))
    p.setOpacity(p.opacity() * clamp(k * 1.4))
    shadowed_card(p, img, QRectF(-width / 2, -h / 2, width, h), 20, 1.0, with_alpha(glow, 1))
    p.restore()
    return lambda ix, iy: (cx + (ix * s - width / 2) * sc, y + h / 2 + (iy * s - h / 2) * sc, s * sc)


def headline(p, t, small, big, color=LIME, big_px=112, x=110, y=210):
    kinetic(p, small.upper(), x + 4, y - big_px * 0.92, 30, t, 0.05, with_alpha(WHITE, .75), stagger=0.02, rise=30)
    kinetic(p, big, x, y, big_px, t, 0.12, WHITE, glow=0.7, stagger=0.03)
    # a lime underline that draws itself
    w = text_w(big, font(big_px)) * 0.28
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(x, y + 22, w * out_expo((t - 0.5) / 0.5), 8), 4, 4)


def scene_logo(p, t, A, aud, frame, dur=4.0):
    k = out_back((t - 0.1) / 0.9, 1.4)
    p.save()
    p.translate(W / 2, H / 2 - 10)
    s = 3.9 * (0.55 + 0.45 * k) * (1 + 0.03 * t / dur)
    p.scale(s, s)
    p.setOpacity(clamp(t / 0.5))
    A.logo.phase = t * 3.2
    A.logo.level = clamp(0.2 + t / dur * 0.9)
    A.logo.render(p, QPoint(-150, -37))
    p.restore()
    # light ribbons sweeping across at the start
    sweep = out_expo((t - 0.0) / 1.2)
    if sweep < 1:
        g = QLinearGradient(W * (sweep * 1.4 - 0.3), 0, W * (sweep * 1.4), 0)
        g.setColorAt(0, with_alpha(LIME, 0)); g.setColorAt(.6, with_alpha(CYAN, .35 * (1 - sweep))); g.setColorAt(1, with_alpha(WHITE, 0))
        p.fillRect(0, 0, W, H, g)
    kinetic(p, "torrents · streaming · chat — in one app", W / 2, H / 2 + 210, 38, t, 1.5, with_alpha(WHITE, .8), "c", stagger=0.02, rise=26)


def scene_search(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Every site. One search.", "Find anything.")
    sel = A.search_sel[min(2, int(max(0, t - 1.4) / 0.75))]
    img = A.search if t < 1.4 else sel
    card(p, img, t, dur, W / 2 + 80, 270, 1480, pulse=beat_pulse(t) * 0.6)
    # little "results" chips popping in
    for i, (txt, col) in enumerate((("5 sites", LIME), ("seeder + size filters", CYAN), ("instant", WHITE))):
        lt = t - 1.0 - i * 0.18
        a = out_back(lt / 0.5)
        if a > 0:
            f = font(34)
            wv = text_w(txt, f) + 52
            p.save()
            p.translate(1560 - i * 0.0, 120 + i * 78)
            p.scale(a, a)
            p.setBrush(with_alpha(col, .16)); p.setPen(QPen(with_alpha(col, .8), 2))
            p.drawRoundedRect(QRectF(-wv / 2, -30, wv, 60), 30, 30)
            draw_text(p, txt, 0, 12, f, col, "c")
            p.restore()


def scene_picker(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Albums, your way", "Tick the songs.", CYAN)
    idx = min(4, int(max(0, t - 0.6) / 0.62))
    cur, prev = A.pickers[idx], A.pickers[max(0, idx - 1)]
    lt = (max(0, t - 0.6) % 0.62) / 0.2
    img = QImage(cur.size(), QImage.Format_ARGB32)
    q = QPainter(img)
    q.drawImage(0, 0, prev)
    q.setOpacity(clamp(lt))
    q.drawImage(0, 0, cur)
    q.end()
    card(p, img, t, dur, W / 2 + 330, 230, 1100, glow=LIME, tilt=-2, pulse=beat_pulse(t) * 0.5)
    kinetic(p, "tick one. tick all.", 130, 430, 44, t, 0.9, with_alpha(WHITE, .8), stagger=0.025, rise=30)
    kinetic(p, "Play checked  →", 130, 500, 44, t, 1.2, LIME, stagger=0.025, rise=30)


def scene_music(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Built-in player", "See your music.", LIME)
    lv = aud.at(frame)
    # big mirrored spectrum
    n = len(lv)
    bw, gap = 26.0, 9.0
    x0 = (W - (n * bw + (n - 1) * gap)) / 2
    base = 700
    p.setPen(Qt.NoPen)
    grow = out_expo(t / 0.8)
    for i, v in enumerate(lv):
        h = max(6.0, v * 420 * grow)
        g = QLinearGradient(0, base - h, 0, base)
        g.setColorAt(0, LIME); g.setColorAt(1, with_alpha(CYAN, .7))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(x0 + i * (bw + gap), base - h, bw, h), 8, 8)
        p.setBrush(with_alpha(CYAN, .14))
        p.drawRoundedRect(QRectF(x0 + i * (bw + gap), base + 10, bw, h * .34), 8, 8)
    card(p, A.playbar, t, dur, W / 2, 830, 1500, enter=0.6, glow=LIME, drift=0.2)
    kinetic(p, "Songs download in full as you play.", W / 2, 810, 38, t, 1.0, with_alpha(WHITE, .85), "c", stagger=0.02, rise=24)


def scene_folders(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Your music, your folders", "Save anywhere.", CYAN)
    first = t < 1.9
    to = card(p, A.downloads[0 if t < 1.0 else 1] if first else A.settings, t if first else t - 1.9, 1.9 if first else dur - 1.9,
              W / 2 + 100, 280, 1460, enter=0.7 if first else 0.5, glow=CYAN, drift=0.3)
    if not first:
        pulse = 0.5 + 0.5 * math.sin((t - 1.9) * 9)
        p.setPen(QPen(with_alpha(LIME, .5 + .4 * pulse), 4))
        p.setBrush(Qt.NoBrush)
        x0, y0, sc = to(310, 221)
        p.drawRoundedRect(QRectF(x0, y0, 1598 * sc, 163 * sc), 16, 16)
    kinetic(p, "D:/Music   E:/Movies   F:/Podcasts", W - 110, 150, 40, t, 1.0, with_alpha(WHITE, .85), "r", stagger=0.02, rise=30)


def pill(p, txt, cx, cy, col, px=44, k=1.0):
    f = font(px)
    wv = text_w(txt, f) + 64
    p.save()
    p.translate(cx, cy)
    p.scale(max(0.0, k), max(0.0, k))
    p.setBrush(with_alpha(col, .17)); p.setPen(QPen(with_alpha(col, .9), 3))
    p.drawRoundedRect(QRectF(-wv / 2, -px * 0.95, wv, px * 1.9), px * 0.95, px * 0.95)
    draw_text(p, txt, 0, px * 0.36, f, WHITE, "c", glow=.35)
    p.restore()


def scene_stream(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Press Stream on any file", "Play it now.", CYAN)
    to = card(p, A.downloads[0 if t < 2.0 else 1], t, dur, W / 2 + 120, 290, 1400, glow=LIME, drift=0.5, pulse=beat_pulse(t) * 0.5)
    k = out_back((t - 0.9) / 0.5)
    pulse = 0.5 + 0.5 * math.sin(t * 8)
    pill(p, "▶  STREAMING FIRST", 1500, 150, LIME, 40, k)
    kinetic(p, "the rest keeps downloading", W - 110, 240, 38, t, 1.3, with_alpha(WHITE, .85), "r", stagger=0.02, rise=24)
    # the streamed row gets a glowing outline
    x0, y0, sc = to(344, 313)
    p.setPen(QPen(with_alpha(LIME, .45 + .4 * pulse), 4))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x0, y0, 1340 * sc, 50 * sc), 10, 10)


def scene_eq(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Make it sound right", "Built-in EQ.", LIME)
    idx = min(3, int(max(0.0, t - 0.5) / 0.85))
    card(p, A.eq_pops[idx], t, dur, W / 2 + 80, 300, 1000, enter=0.6, glow=CYAN, drift=0.4, pulse=beat_pulse(t) * 0.5)
    pill(p, A.eq_names[idx], 1560, 200, CYAN, 44, out_back((t - 0.3) / 0.4))
    kinetic(p, "10 bands · 9 presets", 130, 470, 40, t, 0.9, with_alpha(WHITE, .85), stagger=0.02, rise=24)
    card(p, A.playbar_eq, t, dur, W / 2, 900, 1400, enter=0.6, glow=LIME, drift=0.1)


def library_scene(p, t, A, key, small, big, color, note, dur=4.0, aud=None):
    headline(p, t, small, big, color)
    card(p, A.lib[key], t, dur, W / 2 + 120, 285, 1440, glow=color, drift=0.6, tilt=-1.0, pulse=beat_pulse(t) * 0.5)
    kinetic(p, note, W - 110, 150, 36, t, 1.0, with_alpha(WHITE, .85), "r", stagger=0.02, rise=24)


def scene_movies(p, t, A, aud, frame, dur=4.0):
    library_scene(p, t, A, "movies", "Your library, as posters", "Movies.", LIME, "posters found for you · play right there")


def scene_tv(p, t, A, aud, frame, dur=4.0):
    library_scene(p, t, A, "tv", "Shows by season", "TV Shows.", CYAN, "every episode, in order · one click to binge")


def scene_libmusic(p, t, A, aud, frame, dur=4.0):
    library_scene(p, t, A, "music", "Artist · album · cover art", "Music, organised.", LIME, "plus an Images tab for your pictures")


def scene_vpn(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Know you're covered", "VPN, one click.", CYAN)
    state = 0 if t < 1.9 else 1
    card(p, A.vpn_win[state], t, dur, 720, 300, 1160, enter=0.7, glow=LIME, drift=0.5)
    card(p, A.vpn_dlg[state], max(0.0, t - 0.35), dur, W - 430, 330, 620, enter=0.6, glow=CYAN, drift=0.3)
    kinetic(p, "finds the VPNs on your PC", W - 110, 150, 38, t, 1.0, with_alpha(WHITE, .85), "r", stagger=0.02, rise=24)
    kinetic(p, "pauses downloads if it drops", W - 110, 206, 38, t, 1.3, with_alpha(WHITE, .85), "r", stagger=0.02, rise=24)


def scene_features(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "And a whole lot more", "Power tools.", LIME, 104)
    items = [("Seeder & size filters", LIME), ("Pause / Resume all", CYAN), ("System tray", LIME), ("Finish pop-ups", CYAN),
             ("Speed schedule", LIME), ("Proxy & encryption", CYAN), ("Sleep / shut down when done", LIME),
             ("Start with Windows", CYAN), ("Faster downloads", LIME), ("Smoother streaming", CYAN)]
    f = font(46)
    x, y, row = 120, 430, 0
    for i, (name, col) in enumerate(items):
        wv = text_w(name, f) + 76
        if x + wv > W - 100:
            x, y = 120 + (row % 2) * 70, y + 125
            row += 1
        a = out_back((t - 0.4 - i * 0.14) / 0.5)
        if a > 0:
            pill(p, name, x + wv / 2, y + math.sin(t * 2 + i) * 5, col, 46, a)
        x += wv + 30


def scene_categories(p, t, A, aud, frame, dur=4.0):
    headline(p, t, "Organised for you", "Every kind of media.", LIME, 104)
    cats = [("Movies", LIME), ("TV", CYAN), ("Video", LIME), ("Music", CYAN), ("Games", LIME), ("Software", CYAN),
            ("Books", LIME), ("Anime", CYAN), ("Images", LIME), ("Other", CYAN)]
    f = font(50)
    rng = random.Random(4)
    x, y, row = 120, 460, 0
    for i, (name, col) in enumerate(cats):
        wv = text_w(name, f) + 76
        if x + wv > W - 100:
            x, y = 120 + (row % 2) * 70, y + 130
            row += 1
        lt = t - 0.5 - i * 0.12
        a = out_back(lt / 0.55)
        if a > 0:
            p.save()
            p.translate(x + wv / 2, y)
            ang = (1 - clamp(lt / 0.55)) * rng.uniform(-14, 14)
            p.rotate(ang)
            p.scale(a, a)
            p.translate(0, math.sin(t * 2 + i) * 6)
            p.setBrush(with_alpha(col, .17)); p.setPen(QPen(with_alpha(col, .9), 3))
            p.drawRoundedRect(QRectF(-wv / 2, -50, wv, 100), 50, 50)
            draw_text(p, name, 0, 18, f, WHITE, "c", glow=.4)
            p.restore()
        x += wv + 30
    kinetic(p, "NEW:  Video  ·  Images", W / 2, 860, 84, t, 1.9, LIME, "c", glow=1.0, stagger=0.035)
    if t > 2.6:
        u = out_expo((t - 2.6) / 0.6)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(LIME, .9))
        p.drawRoundedRect(QRectF(W / 2 - 330 * u, 890, 660 * u, 8), 4, 4)


def network_bg(p, t, alpha=1.0):
    rng = random.Random(11)
    pts = [(rng.random() * W, rng.random() * H, rng.random() * 6.28) for _ in range(46)]
    cur = [(x + math.cos(t * 0.5 + ph) * 40, y + math.sin(t * 0.4 + ph) * 40) for x, y, ph in pts]
    for i, a in enumerate(cur):
        for j in range(i + 1, len(cur)):
            b = cur[j]
            d = math.hypot(a[0] - b[0], a[1] - b[1])
            if d < 260:
                p.setPen(QPen(with_alpha(CYAN, (1 - d / 260) * .35 * alpha), 1.5))
                p.drawLine(QPointF(*a), QPointF(*b))
    p.setPen(Qt.NoPen)
    for i, (x, y) in enumerate(cur):
        r = 4 + 3 * (0.5 + 0.5 * math.sin(t * 3 + i))
        p.setBrush(with_alpha(LIME, .85 * alpha))
        p.drawEllipse(QPointF(x, y), r, r)
    # a packet travelling along the links
    for k in range(6):
        a, b = cur[(k * 7) % len(cur)], cur[(k * 7 + 3) % len(cur)]
        u = (t * 0.7 + k * .17) % 1
        p.setBrush(with_alpha(WHITE, .9 * alpha))
        p.drawEllipse(QPointF(lerp(a[0], b[0], u), lerp(a[1], b[1], u)), 5, 5)


def scene_chat(p, t, A, aud, frame, dur=8.0):
    network_bg(p, t)
    headline(p, t, "No server. No sign-up.", "Chat with everyone.", CYAN, 100)
    n = int(clamp((t - 0.8) / 0.42, 0, 7.99))
    start = 4.4                                     # then NeonFox changes colour
    picks = A.chat_picks
    ci = int(clamp((t - start) / 0.85, 0, len(picks) - 0.01)) if t >= start else -1
    img = A.chat_colored[ci] if ci >= 0 else A.chat[n]
    to = card(p, img, t, dur, W / 2 + 120, 300, 1420, enter=0.8, glow=LIME, drift=0.6, pulse=beat_pulse(t) * 0.4)
    if ci < 0:
        kinetic(p, "a public room over the BitTorrent network", 114, 250, 36, t, 0.9, with_alpha(WHITE, .8), stagger=0.02, rise=24)
        return
    # colour swatches under the headline, the active one ringed
    lt = t - start
    kinetic(p, "Pick your own colour.", W - 110, 130, 44, lt, 0.0, with_alpha(WHITE, .9), "r", stagger=0.02, rise=24)
    for i, (hexc, name) in enumerate(picks):
        cx, cy = W - 110 - 26 - (len(picks) - 1 - i) * 76, 205
        col = QColor(hexc)
        on = i == ci
        k = out_back((lt - i * 0.1) / 0.4)
        p.save()
        p.translate(cx, cy)
        p.scale(max(0.0, k) * (1.25 if on else 1.0), max(0.0, k) * (1.25 if on else 1.0))
        p.setPen(QPen(WHITE, 4) if on else Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(0, 0), 26, 26)
        p.restore()
    # ring the "Your color" button
    x0, y0, sc = to(1590, 168)
    pulse = 0.5 + 0.5 * math.sin(lt * 9)
    p.setPen(QPen(with_alpha(LIME, .5 + .4 * pulse), 4))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x0, y0, 150 * sc, 56 * sc), 12, 12)


_PLAIN = ["Black Glass", "Glass Lime", "Midnight", "Sunset", "Ocean", "Rose", "Hacker", "Light"]
_HOLI = ["Christmas", "Halloween", "Valentine", "Winter", "Fourth of July", "New Year", "St Patrick's", "Autumn"]
THEME_ORDER = [x for pair in zip(_PLAIN, _HOLI) for x in pair]          # a plain one, an animated holiday one, and so on


def scene_themes(p, t, A, aud, frame, dur=8.0):
    k = int(t / BEAT)
    name = THEME_ORDER[k % len(THEME_ORDER)]
    frames = A.themes.get(name) or next((v for kk, v in A.themes.items() if kk.lower().startswith(name.lower()[:5])), None)
    img = frames[(int(t * 4)) % len(frames)]
    lt = (t % BEAT) / BEAT
    # each cut punches in on the beat, then settles
    zoom = 1.0 + 0.09 * math.exp(-lt * 6) + 0.02 * (t / dur)
    p.save()
    p.translate(W / 2, H / 2 + 50)
    p.scale(zoom, zoom)
    ang = (1 if k % 2 else -1) * 1.2 * math.exp(-lt * 5)
    p.rotate(ang)
    w_ = 1230
    s = w_ / img.width()
    shadowed_card(p, img, QRectF(-w_ / 2, -img.height() * s / 2, w_, img.height() * s), 24, 1.0, with_alpha(LIME if k % 2 else CYAN, 1))
    p.restore()
    # RGB-split flash at each cut
    fl = math.exp(-lt * 9)
    flash(p, fl * 0.35)
    p.setOpacity(1)
    kinetic(p, "19 THEMES", 110, 150, 96, t, 0.0, WHITE, glow=.8, stagger=0.03)
    if name in _HOLI:
        pill(p, "ANIMATED", W / 2 + 40, 130, LIME if k % 2 else CYAN, 34, 1.0)
    draw_text(p, name.upper(), W - 110, 150, font(64), LIME if k % 2 else CYAN, "r", glow=.8)


def scene_words(p, t, A, aud, frame, dur=4.0):
    words = [("SEARCH", LIME), ("STREAM", CYAN), ("DOWNLOAD", LIME), ("CHAT", CYAN)]
    k = int(t / (BEAT * 2))
    word, col = words[min(k, 3)]
    lt = (t % (BEAT * 2)) / (BEAT * 2)
    s = 1.0 + 0.18 * (1 - out_expo(lt / 0.35)) + 0.04 * lt
    p.save()
    p.translate(W / 2, H / 2 - 40)
    p.scale(s, s)
    f = font(280)
    for off, c in ((-9, with_alpha(CYAN, .55)), (9, with_alpha(LIME, .55))):    # chromatic edges on the hit
        p.setOpacity(math.exp(-lt * 7) * .8)
        draw_text(p, word, off, 100, f, c, "c")
    p.setOpacity(1 - in_cubic((lt - 0.85) / 0.15))
    draw_text(p, word, 0, 100, f, col, "c", glow=1.0)
    p.restore()
    eq_strip(p, aud, frame, 940, 300)


def scene_end(p, t, A, aud, frame, dur=6.0):
    k = out_back((t - 0.1) / 0.9, 1.3)
    p.save()
    p.translate(W / 2, H / 2 - 70)
    s = 3.7 * (0.6 + 0.4 * k) * (1 + 0.025 * t / dur)
    p.scale(s, s)
    p.setOpacity(clamp(t / 0.4))
    A.logo.phase = 20 + t * 3.0
    A.logo.level = 0.9
    A.logo.render(p, QPoint(-150, -37))
    p.restore()
    kinetic(p, "Download. Stream. Chat.", W / 2, H / 2 + 150, 64, t, 0.7, WHITE, "c", glow=.6, stagger=0.03)
    kinetic(p, "Movies · TV · Music · Images · EQ · VPN", W / 2, H / 2 + 196, 30, t, 1.1, with_alpha(CYAN, .9), "c", stagger=0.015, rise=18)
    kinetic(p, "Only download what you have the right to share.", W / 2, H / 2 + 230, 30, t, 1.5, with_alpha(WHITE, .7), "c", stagger=0.012, rise=20)
    kinetic(p, "Seedster for Windows", W / 2, H / 2 + 300, 34, t, 2.1, LIME, "c", stagger=0.02, rise=20)
    eq_strip(p, aud, frame, 990, 150, 0.55)


SCENES = [  # (start, end, function, transition into the NEXT scene)
    (0.0, 4.0, scene_logo, "whip"),
    (4.0, 8.0, scene_search, "zoom"),
    (8.0, 12.0, scene_picker, "stripe"),
    (12.0, 16.0, scene_stream, "whip"),
    (16.0, 20.0, scene_music, "glitch"),
    (20.0, 24.0, scene_eq, "zoom"),
    (24.0, 28.0, scene_movies, "whip"),
    (28.0, 32.0, scene_tv, "zoom"),
    (32.0, 36.0, scene_libmusic, "flash"),
    (36.0, 40.0, scene_vpn, "stripe"),
    (40.0, 44.0, scene_features, "zoom"),
    (44.0, 52.0, scene_chat, "flash"),
    (52.0, 60.0, scene_themes, "glitch"),
    (60.0, 64.0, scene_words, "zoom"),
    (64.0, 70.0, scene_end, None),
]
TRANS = 0.42


class Renderer:
    def __init__(self):
        self.app = QApplication.instance() or QApplication([])
        self.A = Assets()
        self.A.build()
        self.aud = Audio(HERE / "track.wav")
        self.canvas = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        self.layer_a = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        self.layer_b = QImage(W, H, QImage.Format_ARGB32_Premultiplied)

    def _scene_into(self, img: QImage, idx: int, t: float, frame: int) -> None:
        s, e, fn, _ = SCENES[idx]
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        tint = None
        background(p, t, self.aud, frame, tint)
        fn(p, t - s, self.A, self.aud, frame, e - s)
        p.end()

    def frame(self, frame: int) -> QImage:
        t = frame / FPS
        idx = max(i for i, (s, e, _f, _t) in enumerate(SCENES) if s <= t + 1e-6)
        s, e, fn, tr = SCENES[idx]
        out = self.canvas
        # the transition runs across the boundary: the last TRANS of this scene into the first TRANS of the next
        into_next = tr is not None and t > e - TRANS
        self._scene_into(self.layer_a, idx, t, frame)
        if not into_next:
            out.fill(Qt.black)
            q = QPainter(out)
            q.drawImage(0, 0, self.layer_a)
            q.end()
        else:
            self._scene_into(self.layer_b, idx + 1, t, frame)
            u = clamp((t - (e - TRANS)) / TRANS)
            out.fill(Qt.black)
            q = QPainter(out)
            q.setRenderHints(QPainter.SmoothPixmapTransform)
            self._transition(q, tr, u)
            q.end()
        # global finishing: vignette, beat flash on drops, and fades in/out
        q = QPainter(out)
        vg = QRadialGradient(W / 2, H / 2, H * 0.95)
        vg.setColorAt(0.55, QColor(0, 0, 0, 0))
        vg.setColorAt(1.0, QColor(0, 0, 0, 120))
        q.fillRect(0, 0, W, H, vg)
        for drop in (8.0, 36.0):
            if drop <= t < drop + 0.4:
                q.fillRect(0, 0, W, H, with_alpha(WHITE, 0.55 * (1 - (t - drop) / 0.4)))
        if t < 0.5:
            q.fillRect(0, 0, W, H, QColor(0, 0, 0, int(255 * (1 - t / 0.5))))
        if t > DURATION - 1.4:
            q.fillRect(0, 0, W, H, QColor(0, 0, 0, int(255 * clamp((t - (DURATION - 1.4)) / 1.4))))
        q.end()
        return out

    def _transition(self, q: QPainter, kind: str, u: float) -> None:
        a, b = self.layer_a, self.layer_b
        if kind == "whip":                       # slide with a motion-blur smear
            e = in_out(u)
            for i in range(7):
                o = i / 6 * 0.06
                q.setOpacity(1.0 if i == 0 else 0.22)
                q.drawImage(int(-W * clamp(e - o)), 0, a)
            for i in range(7):
                o = i / 6 * 0.06
                q.setOpacity(1.0 if i == 0 else 0.22)
                q.drawImage(int(W * (1 - clamp(e + o * 0))) - int(W * o * (1 - e)), 0, b)
        elif kind == "zoom":                     # punch through the old scene into the new one
            e = in_cubic(u) if u < .5 else 1
            q.save()
            q.translate(W / 2, H / 2)
            sa = 1 + 1.6 * in_cubic(u)
            q.setOpacity(1 - clamp((u - 0.35) / 0.4))
            q.scale(sa, sa)
            q.drawImage(-W // 2, -H // 2, a)
            q.restore()
            q.save()
            q.translate(W / 2, H / 2)
            sb = lerp(0.62, 1.0, out_cubic(u))
            q.setOpacity(clamp((u - 0.2) / 0.5))
            q.scale(sb, sb)
            q.drawImage(-W // 2, -H // 2, b)
            q.restore()
        elif kind == "stripe":                   # a diagonal lime light-wave wipes the scene away
            q.drawImage(0, 0, a)
            path = QPainterPath()
            x = lerp(-0.4, 1.4, out_cubic(u)) * W
            skew = 380
            path.moveTo(x, 0); path.lineTo(x - W * 2, 0); path.lineTo(x - W * 2 - skew, H); path.lineTo(x - skew, H); path.closeSubpath()
            q.save()
            q.setClipPath(path)
            q.drawImage(0, 0, b)
            q.restore()
            g = QLinearGradient(x - skew * .5 - 70, 0, x - skew * .5 + 70, 0)
            g.setColorAt(0, with_alpha(LIME, 0)); g.setColorAt(.5, with_alpha(WHITE, .9)); g.setColorAt(1, with_alpha(CYAN, 0))
            q.fillRect(QRectF(x - skew - 70, 0, 200 + skew, H), g)
        elif kind == "glitch":                   # RGB-split slices
            rng = random.Random(int(u * 40))
            q.drawImage(0, 0, a if u < 0.5 else b)
            for _ in range(9):
                y = rng.randrange(0, H - 80)
                h = rng.randrange(20, 120)
                dx = int(rng.uniform(-90, 90) * math.sin(u * math.pi))
                src = b if (u > 0.5) == (rng.random() < 0.3) else a
                q.drawImage(QRectF(dx, y, W, h), src, QRectF(0, y, W, h))
            q.setCompositionMode(QPainter.CompositionMode_Plus)
            q.setOpacity(0.35 * math.sin(u * math.pi))
            q.drawImage(14, 0, a if u < .5 else b)
            q.setCompositionMode(QPainter.CompositionMode_SourceOver)
        else:                                    # "flash": a white-hot cut
            q.drawImage(0, 0, a if u < 0.5 else b)
            q.setOpacity(1)
            q.fillRect(0, 0, W, H, with_alpha(WHITE, math.sin(u * math.pi) * 0.9))


# ------------------------------------------------------------------ outputs
def stills(out_dir: str, times: list[float]) -> None:
    r = Renderer()
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for t in times:
        f = int(t * FPS)
        for k in range(max(0, f - 3), f):          # let the spectrum smoothing settle
            r.frame(k)
        r.frame(f).convertToFormat(QImage.Format_RGB32).save(f"{out_dir}/t{t:06.2f}.png")
        print("saved", t, flush=True)


def video(out_path: str) -> None:
    from PySide6.QtMultimedia import (QAudioBuffer, QAudioBufferInput, QAudioFormat, QMediaCaptureSession, QMediaFormat,
                                      QMediaRecorder, QVideoFrame, QVideoFrameFormat, QVideoFrameInput)
    r = Renderer()
    app = r.app
    if os.path.exists(out_path):
        os.remove(out_path)
    sess = QMediaCaptureSession()
    vin = QVideoFrameInput(QVideoFrameFormat(QSize(W, H), QVideoFrameFormat.PixelFormat.Format_BGRA8888))
    fmt = QAudioFormat()
    fmt.setSampleRate(r.aud.rate); fmt.setChannelCount(2); fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    ain = QAudioBufferInput(fmt)
    sess.setVideoFrameInput(vin)
    sess.setAudioBufferInput(ain)
    rec = QMediaRecorder()
    sess.setRecorder(rec)
    mf = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
    mf.setVideoCodec(QMediaFormat.VideoCodec.H264)
    mf.setAudioCodec(QMediaFormat.AudioCodec.AAC)
    rec.setMediaFormat(mf)
    rec.setOutputLocation(QUrl.fromLocalFile(out_path))
    rec.setVideoFrameRate(FPS)
    if os.environ.get("WL_WEB"):                       # a small copy that can live in the git repo and play inline
        rec.setEncodingMode(QMediaRecorder.EncodingMode.AverageBitRateEncoding)
        rec.setVideoBitRate(3_000_000)
        rec.setAudioBitRate(128_000)
    else:
        rec.setQuality(QMediaRecorder.Quality.VeryHighQuality)
    rec.errorOccurred.connect(lambda e, s: print("recorder error:", s, flush=True))
    total_frames = int(DURATION * FPS)
    chunk = 1024
    total_chunks = min(r.aud.n, int(DURATION * r.aud.rate)) // chunk
    st = {"v": 0, "a": 0, "t0": time.time()}

    def feed_v():
        while st["v"] < total_frames:
            img = r.frame(st["v"])
            img = img.convertToFormat(QImage.Format_ARGB32)
            fr = QVideoFrame(img)
            fr.setStartTime(int(st["v"] * 1e6 / FPS))
            fr.setEndTime(int((st["v"] + 1) * 1e6 / FPS))
            if not vin.sendVideoFrame(fr):
                return
            st["v"] += 1
            if st["v"] % 60 == 0:
                print(f"frame {st['v']}/{total_frames}  {time.time() - st['t0']:.0f}s", flush=True)

    def feed_a():
        while st["a"] < total_chunks:
            i0 = st["a"] * chunk
            data = r.aud.pcm[i0 * 2:(i0 + chunk) * 2].tobytes()
            if not ain.sendAudioBuffer(QAudioBuffer(data, fmt, int(i0 * 1e6 / r.aud.rate))):
                return
            st["a"] += 1

    vin.readyToSendVideoFrame.connect(feed_v)
    ain.readyToSendAudioBuffer.connect(feed_a)

    def check():
        if st["v"] >= total_frames and st["a"] >= total_chunks:
            rec.stop()
            QTimer.singleShot(2500, app.quit)
            tm.stop()
    tm = QTimer()
    tm.timeout.connect(check)
    tm.start(300)
    rec.record()
    QTimer.singleShot(100, feed_v)
    QTimer.singleShot(100, feed_a)
    app.exec()
    print("done", out_path, os.path.getsize(out_path) if os.path.exists(out_path) else "missing", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "stills":
        stills(sys.argv[2], [float(x) for x in sys.argv[3:]])
    else:
        video(sys.argv[2])
    os._exit(0)
