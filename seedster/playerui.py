"""Seedster's built-in player: a play bar for music and a window for video, plus the track chooser."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor
from PySide6.QtMultimedia import QAudioBuffer, QAudioBufferOutput, QAudioFormat, QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QSlider, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import player as external
from .equi import EqOutput, EqPopup
from .stream import VIDEO_EXT
from .visualizer import Visualizer


def fmt_time(ms: int) -> str:
    s = max(0, int(ms // 1000))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def track_name(path: str) -> str:
    return os.path.splitext(os.path.basename(path.replace("\\", "/")))[0]


def folder_name(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    return parts[-2] if len(parts) > 2 else (parts[0] if len(parts) == 2 else "")


# ------------------------------------------------------------------ controller
class PlayerController(QObject):
    """Owns the media player and the queue. The bar and the video window only show and drive it."""

    changed = Signal()          # state, title or position changed
    track_changed = Signal()
    closed = Signal()
    audio_chunk = Signal(object, str, int, int)     # raw PCM, format code, channels, sample rate

    _FMT = {QAudioFormat.SampleFormat.UInt8: "B", QAudioFormat.SampleFormat.Int16: "h",
            QAudioFormat.SampleFormat.Int32: "i", QAudioFormat.SampleFormat.Float: "f"}

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.engine = win.engine
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(float(win.cfg.get("volume", 0.8)))
        self.player.setAudioOutput(self.audio)
        self.tap = QAudioBufferOutput(self)          # a copy of what is playing, for the visualizer
        self.player.setAudioBufferOutput(self.tap)
        self.tap.audioBufferReceived.connect(self._tapped)
        self.tid = ""
        self.queue: list[dict] = []
        self.pos = -1
        self.keep = False
        self.save_path: str | None = None
        self.title = ""
        self.url = ""
        self.error = ""
        self._first_url: str | None = None
        self._prefetched = -1
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(lambda _d: self.changed.emit())
        self.player.playbackStateChanged.connect(lambda _s: self.changed.emit())
        self.player.mediaStatusChanged.connect(self._on_status)
        self.player.errorOccurred.connect(self._on_error)
        self.eq_out = EqOutput(self)

    def _tapped(self, buf: QAudioBuffer) -> None:
        f = buf.format()
        code = self._FMT.get(f.sampleFormat())
        if code:
            self.audio_chunk.emit(buf.constData(), code, f.channelCount(), f.sampleRate())

    # -- queue
    def play_queue(self, tid: str, files: list[dict], first_url: str | None, keep: bool,
                   save_path: str | None, title: str) -> None:
        self._release_old(tid)
        self.tid, self.queue, self.keep, self.save_path, self.title = tid, list(files), keep, save_path, title
        self._first_url = first_url
        self.pos = -1
        self._go(0)

    def _release_old(self, new_tid: str) -> None:
        old = self.tid
        if old and old != new_tid and old in self.engine.temp_streams:
            self.player.stop()
            self.engine.remove(old, True)

    @property
    def current(self) -> dict | None:
        return self.queue[self.pos] if 0 <= self.pos < len(self.queue) else None

    @property
    def is_video(self) -> bool:
        cur = self.current
        return bool(cur and cur["path"].lower().endswith(VIDEO_EXT))

    @property
    def is_temp(self) -> bool:
        return self.tid in self.engine.temp_streams

    def _go(self, pos: int) -> None:
        if not 0 <= pos < len(self.queue):
            return
        self.pos = pos
        self.error = ""
        self._prefetched = -1
        f = self.queue[pos]
        try:
            if f.get("local"):                      # a file from the Library tabs: just play it from disk
                self.url = QUrl.fromLocalFile(f["path"]).toString()
            elif pos == 0 and self._first_url:
                self.url, self._first_url = self._first_url, None
            else:
                self.url = self.engine.start_stream(self.tid, f["index"], self.save_path, self.keep)
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            self.changed.emit()
            return
        self.player.setSource(QUrl(self.url))
        self.eq_out.flush()
        self.track_changed.emit()
        self.player.play()
        self.changed.emit()

    def jump(self, pos: int) -> None:
        if pos != self.pos:
            self._go(pos)

    def next(self) -> None:
        if self.pos + 1 < len(self.queue):
            self._go(self.pos + 1)

    def prev(self) -> None:
        if self.player.position() > 4000 or self.pos == 0:
            self.player.setPosition(0)
        else:
            self._go(self.pos - 1)

    def toggle(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def seek(self, ms: int) -> None:
        self.player.setPosition(int(ms))
        self.eq_out.flush()

    def set_volume(self, v: float) -> None:
        self.audio.setVolume(max(0.0, min(1.0, v)))
        self.eq_out.set_volume(v)
        self.win.cfg["volume"] = round(self.audio.volume(), 2)

    # -- events
    def _on_position(self, ms: int) -> None:
        self.changed.emit()
        dur = self.player.duration()
        nxt = self.pos + 1
        if self.tid and dur > 0 and ms > dur * 0.55 and nxt < len(self.queue) and self._prefetched != nxt:
            self._prefetched = nxt
            try:
                self.engine.prefetch(self.tid, self.queue[nxt]["index"])
            except Exception:  # noqa: BLE001
                pass

    def _on_status(self, status) -> None:
        if status == QMediaPlayer.EndOfMedia:
            if self.pos + 1 < len(self.queue):
                self.next()
            else:
                self.changed.emit()

    def _on_error(self, _err, text: str) -> None:
        self.error = text or "This file can't be played here."
        self.changed.emit()

    # -- actions
    def keep_it(self) -> None:
        if self.is_temp:
            self.engine.keep_stream(self.tid)
            self.keep = True
            self.changed.emit()
            self.win.statusBar().showMessage("Saving this file to your download folder as it plays.", 8000)

    def open_external(self) -> None:
        if not self.url:
            return
        try:
            how = external.play(self.url, self.title, self.win.cfg.get("player", ""))
        except Exception as e:  # noqa: BLE001
            self.error = f"Couldn't open another player: {e}"
            self.changed.emit()
            return
        self.player.pause()
        self.win.statusBar().showMessage(f"Opened in {how}.", 8000)

    def close(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        tid, was_temp = self.tid, self.is_temp
        self.tid, self.queue, self.pos, self.url, self.error = "", [], -1, "", ""
        if was_temp:
            self.engine.remove(tid, True)
            self.win.statusBar().showMessage("Stream stopped. Nothing was saved.", 6000)
        self.closed.emit()


# ------------------------------------------------------------------ song list popup
class QueuePopup(QFrame):
    """The list of songs (or episodes) in what is playing; click one to jump straight to it."""

    def __init__(self, ctl: "PlayerController", parent: QWidget):
        super().__init__(parent, Qt.Popup)
        self.ctl = ctl
        self.setObjectName("queuepop")
        self._shown_pos = -2
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.head = QLabel("")
        self.head.setObjectName("trackname")
        self.list = QListWidget()
        self.list.setObjectName("queue")
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.itemClicked.connect(lambda it: ctl.jump(self.list.row(it)))
        lay.addWidget(self.head)
        lay.addWidget(self.list, 1)
        ctl.changed.connect(self.sync)

    def sync(self) -> None:
        c = self.ctl
        if not self.isVisible():
            return
        n = len(c.queue)
        if self.list.count() != n:
            self.list.clear()
            for i, f in enumerate(c.queue):
                self.list.addItem(f"{i + 1:>2}.   {track_name(f['path'])}")
            self._shown_pos = -2
        if c.pos != self._shown_pos:
            self._shown_pos = c.pos
            for i in range(n):
                it = self.list.item(i)
                text = f"{i + 1:>2}.   {track_name(c.queue[i]['path'])}"
                it.setText(("▶  " + text.strip()) if i == c.pos else text)
                f = it.font()
                f.setBold(i == c.pos)
                it.setFont(f)
            if 0 <= c.pos < n:
                self.list.setCurrentRow(c.pos)
                self.list.scrollToItem(self.list.item(c.pos), QListWidget.PositionAtCenter)
        self.head.setText(f"Song list  ·  {c.pos + 1} of {n}" if n else "Song list")

    def show_above(self, anchor: QWidget) -> None:
        self.list.clear()
        self.setVisible(False)
        self.resize(400, min(460, 90 + 30 * max(len(self.ctl.queue), 1)))
        top_right = anchor.mapToGlobal(anchor.rect().topRight())
        self.move(top_right.x() - self.width() + 1, top_right.y() - self.height() - 8)
        self.show()
        self.sync()


# ------------------------------------------------------------------ controls
class Controls(QWidget):
    """Transport buttons, seek bar and volume. Two copies exist (play bar and video window) and stay in sync."""

    def __init__(self, ctl: PlayerController, with_title: bool):
        super().__init__()
        self.ctl = ctl
        self._seeking = False
        self.setObjectName("controls")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        def btn(text: str, tip: str, fn, name: str = "ctl") -> QPushButton:
            b = QPushButton(text)
            b.setObjectName(name)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False: fn())
            return b

        self.prev = btn("⏮", "Previous track (or restart)", ctl.prev)
        self.play = btn("▶", "Play / pause", ctl.toggle, "ctlplay")
        self.nxt = btn("⏭", "Next track", ctl.next)
        self.title = QLabel("")
        self.title.setObjectName("trackname")
        self.title.setMinimumWidth(120)
        self.sub = QLabel("")
        self.sub.setObjectName("muted")
        self.elapsed = QLabel("0:00")
        self.elapsed.setObjectName("muted")
        self.total = QLabel("0:00")
        self.total.setObjectName("muted")
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.setFocusPolicy(Qt.NoFocus)
        self.seek.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek.sliderReleased.connect(self._seek_done)
        self.seek.sliderMoved.connect(lambda v: self.elapsed.setText(fmt_time(v)))
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(84)
        self.vol.setFocusPolicy(Qt.NoFocus)
        self.vol.setToolTip("Volume")
        self.vol.setValue(int(ctl.audio.volume() * 100))
        self.vol.valueChanged.connect(lambda v: ctl.set_volume(v / 100))
        self.queue_btn = btn("☰  Songs", "Show the song list and pick one", self.show_queue, "ctltext")
        self.popup: QueuePopup | None = None
        self.eq_btn = btn("EQ", "Equalizer: bass, treble and presets for your music", self.show_eq, "ctltext")
        self.eq_popup: EqPopup | None = None
        self.keep = btn("Save", "Keep this file in your download folder instead of deleting it when you stop",
                        ctl.keep_it, "ctltext")
        self.ext = btn("Other player", "Open this stream in VLC / your external player instead", ctl.open_external,
                       "ctltext")
        self.close_btn = btn("✕", "Stop and close", ctl.close)
        self.msg = QLabel("")
        self.msg.setObjectName("muted")
        self.msg.setWordWrap(True)

        if with_title:
            names = QVBoxLayout()
            names.setSpacing(0)
            names.addWidget(self.title)
            names.addWidget(self.sub)
            box = QWidget()
            box.setObjectName("namebox")
            box.setLayout(names)
            box.setFixedWidth(260)
            lay.addWidget(box)
        for w in (self.prev, self.play, self.nxt, self.elapsed):
            lay.addWidget(w)
        lay.addWidget(self.seek, 1)
        for w in (self.total, self.vol, self.eq_btn, self.queue_btn, self.keep, self.ext, self.close_btn):
            lay.addWidget(w)
        self.with_title = with_title
        ctl.changed.connect(self.refresh)
        self.refresh()

    def show_eq(self):
        if self.eq_popup is None:
            self.eq_popup = EqPopup(self.ctl.eq_out, self.window())
        if self.eq_popup.isVisible():
            self.eq_popup.hide()
        else:
            self.eq_popup.show_above(self.eq_btn)

    def show_queue(self):
        if self.popup is None:
            self.popup = QueuePopup(self.ctl, self.window())
        if self.popup.isVisible():
            self.popup.hide()
        else:
            self.popup.show_above(self.queue_btn)

    def _seek_done(self):
        self._seeking = False
        self.ctl.seek(self.seek.value())

    def refresh(self):
        c = self.ctl
        playing = c.player.playbackState() == QMediaPlayer.PlayingState
        self.play.setText("⏸" if playing else "▶")
        dur = c.player.duration()
        if not self._seeking:
            self.seek.setRange(0, max(dur, 0))
            self.seek.setValue(c.player.position())
            self.elapsed.setText(fmt_time(c.player.position()))
        self.total.setText(fmt_time(dur))
        cur = c.current
        n = len(c.queue)
        self.play.setEnabled(bool(cur))
        self.close_btn.setEnabled(bool(cur))
        self.seek.setEnabled(bool(cur))
        if not cur and self.with_title:
            self.title.setText("Nothing playing")
            self.sub.setText("Pick a result and press Stream")
        self.prev.setEnabled(bool(cur))
        self.nxt.setEnabled(c.pos + 1 < n)
        self.queue_btn.setVisible(n > 1)
        if n > 1:
            self.queue_btn.setText(f"☰  Songs {c.pos + 1}/{n}")
        on = c.eq_out.on and c.eq_out.eq.active()
        self.eq_btn.setText("● EQ" if on else "EQ")
        self.eq_btn.setToolTip("Equalizer is ON (click to change)" if on else "Equalizer: bass, treble and presets for your music")
        self.keep.setVisible(c.is_temp)
        self.ext.setVisible(bool(c.error))
        if cur and self.with_title:
            self.title.setText(track_name(cur["path"]))
            where = folder_name(cur["path"])
            self.sub.setText((f"{where}  ·  " if where else "") + (f"{c.pos + 1} of {n}" if n > 1 else ("from your library" if cur.get("local") else "streaming")))
        if c.error:
            self.sub.setText(c.error[:90])


# ------------------------------------------------------------------ audio / transport bar
class PlayBar(QFrame):
    """Always-visible bar along the bottom of the main window. Drives music and video alike."""

    def __init__(self, ctl: PlayerController):
        super().__init__()
        self.setObjectName("playbar")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        self.visual = Visualizer(ctl)
        self.controls = Controls(ctl, True)
        lay.addWidget(self.visual, 0, Qt.AlignHCenter)
        lay.addWidget(self.controls)
        ctl.changed.connect(self._sync)
        self._sync()

    def _sync(self):
        """Show the bars only while there is music; video has its own picture."""
        c = self.visual.ctl
        show = bool(c.current) and not c.is_video and self.visual.enabled
        self.visual.setVisible(show)
        self.visual.wake()


# ------------------------------------------------------------------ video: docked box or floating window
class VideoSurface(QVideoWidget):
    """The one video widget. It lives in the dock (attached) or in the floating window (detached)."""

    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.setStyleSheet("background:#000;")
        self.setMinimumSize(160, 90)

    def mouseDoubleClickEvent(self, e):
        self.ui.toggle_full()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.ui.ctl.toggle()

    def mouseMoveEvent(self, e):
        self.ui.cursor_moved()
        super().mouseMoveEvent(e)


class VideoDock(QFrame):
    """Lower-right panel of the main window: queue (or info) on top, video underneath."""

    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.setObjectName("videodock")
        self.setMinimumWidth(300)
        self.resize(420, 400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.heading = QLabel("NOW PLAYING")
        self.heading.setObjectName("filterhead")
        head.addWidget(self.heading, 1)
        for text, tip, fn in (("⧉", "Pop the video out into its own window", ui.detach),
                              ("⛶", "Full screen", lambda: ui.toggle_full(force=True)),
                              ("✕", "Stop and close", ui.ctl.close)):
            b = QPushButton(text)
            b.setObjectName("ctl")
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, f=fn: f())
            head.addWidget(b)
        lay.addLayout(head)
        self.title = QLabel("")
        self.title.setObjectName("trackname")
        self.title.setWordWrap(True)
        self.stats = QLabel("")
        self.stats.setObjectName("muted")
        self.queue = QListWidget()
        self.queue.setObjectName("queue")
        self.queue.itemDoubleClicked.connect(lambda it: ui.ctl.jump(self.queue.row(it)))
        lay.addWidget(self.title)
        lay.addWidget(self.stats)
        lay.addWidget(self.queue, 1)
        self.holder = QWidget()
        self.holder.setObjectName("videoholder")
        self.hl = QVBoxLayout(self.holder)
        self.hl.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.holder)
        self._fit()

    def _fit(self):
        self.holder.setFixedHeight(max(110, int(self.holder.width() * 9 / 16)) if self.holder.width() > 50 else 210)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


class VideoWindow(QWidget):
    """Floating video window (used when the video is popped out)."""

    def __init__(self, ui):
        super().__init__(ui.win, Qt.Window)
        self.ui = ui
        self.setWindowTitle("Seedster — Now playing")
        self.resize(960, 600)
        self.setObjectName("videowin")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.bar = QFrame()
        self.bar.setObjectName("playbar")
        bl = QVBoxLayout(self.bar)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(2)
        top = QHBoxLayout()
        self.name = QLabel("")
        self.name.setObjectName("trackname")
        dock = QPushButton("⧉ Dock")
        dock.setObjectName("ctltext")
        dock.setToolTip("Put the video back in the main window")
        dock.setFocusPolicy(Qt.NoFocus)
        dock.clicked.connect(lambda: ui.attach())
        top.addWidget(self.name, 1)
        top.addWidget(dock)
        bl.addLayout(top)
        self.controls = Controls(ui.ctl, False)
        bl.addWidget(self.controls)
        self.lay.addWidget(self.bar)

    def keyPressEvent(self, e):
        k = e.key()
        self.ui.cursor_moved()
        if k == Qt.Key_Escape and self.isFullScreen():
            self.ui.toggle_full()
        elif k == Qt.Key_F:
            self.ui.toggle_full()
        elif k == Qt.Key_Space:
            self.ui.ctl.toggle()
        elif k == Qt.Key_Right:
            self.ui.ctl.seek(self.ui.ctl.player.position() + 10000)
        elif k == Qt.Key_Left:
            self.ui.ctl.seek(self.ui.ctl.player.position() - 10000)
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        # closing the floating window docks the video again; the ✕ on the dock or the bar stops playback
        e.ignore()
        self.ui.attach()


class PlayerUI(QObject):
    """Glue: the bar is always there; video goes to the dock (default) or a floating window."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.ctl = PlayerController(win)
        self.bar = PlayBar(self.ctl)
        self.surface = VideoSurface(self)
        self.surface.setMouseTracking(True)
        self.dock = VideoDock(self)
        self.window = VideoWindow(self)
        self.detached = False
        self.dock.hide()
        self.ctl.player.setVideoOutput(self.surface)
        self.dock.hl.addWidget(self.surface)
        self.ctl.track_changed.connect(self._layout)
        self.ctl.changed.connect(self._refresh)
        self.ctl.closed.connect(self._hide_all)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._maybe_hide_bar)
        # The video widget does not always report mouse movement, so in full screen the cursor is watched directly.
        self._poll = QTimer(self)
        self._poll.setInterval(80)
        self._poll.timeout.connect(self._poll_cursor)
        self._last_pos = None
        self._stats = QTimer(self)
        self._stats.timeout.connect(self._update_stats)
        self._stats.start(1000)

    # -- placement
    def _layout(self):
        if self.ctl.is_video:
            self.window.show() if self.detached else self.dock.show()
            if self.detached:
                self.window.raise_()
        else:
            self.dock.hide()
            self.window.hide()
        self._refresh()

    def _refresh(self):
        c = self.ctl
        cur = c.current
        if not cur:
            return
        n = len(c.queue)
        label = track_name(cur["path"]) + (f"   ·   {c.pos + 1} of {n}" if n > 1 else "")
        self.window.name.setText(c.error[:140] if c.error else label)
        self.dock.title.setText(track_name(cur["path"]))
        q = self.dock.queue
        if q.count() != n or (n and q.item(0).text() != track_name(c.queue[0]["path"])):
            q.clear()
            for f in c.queue:
                q.addItem(track_name(f["path"]))
        q.setVisible(n > 1)
        if 0 <= c.pos < q.count():
            q.blockSignals(True)
            q.setCurrentRow(c.pos)
            q.blockSignals(False)

    def _update_stats(self):
        c = self.ctl
        if not c.tid or not c.is_video:
            return
        try:
            peers, rate = self.win.engine.stream_stats(c.tid)
        except Exception:  # noqa: BLE001
            return
        self.dock.stats.setText(f"{peers} peers · ↓ {fmt_size(rate)}/s" + ("  ·  not saved" if c.is_temp else ""))

    def detach(self):
        if self.detached:
            return
        self.detached = True
        self.window.lay.insertWidget(0, self.surface, 1)
        self.dock.hide()
        if self.ctl.is_video:
            self.window.show()

    def attach(self):
        if self.window.isFullScreen():
            self.window.showNormal()
        self._leave_full()
        self.detached = False
        self.dock.hl.addWidget(self.surface)
        self.window.hide()
        if self.ctl.is_video:
            self.dock.show()

    def toggle_full(self, force: bool = False):
        if not self.detached:
            self.detach()
        w = self.window
        if w.isFullScreen():
            w.showNormal()
            self._leave_full()
        else:
            w.showFullScreen()
            self._last_pos = QCursor.pos()
            self._poll.start()
            self._hide_timer.start(2500)

    def _leave_full(self):
        """Back to a normal window: the bar and the mouse pointer always return."""
        self._poll.stop()
        self._hide_timer.stop()
        self.window.bar.show()
        self.window.unsetCursor()
        self.surface.unsetCursor()

    def _poll_cursor(self):
        pos = QCursor.pos()
        if pos != self._last_pos:
            self._last_pos = pos
            self.cursor_moved()

    def cursor_moved(self):
        if self.window.isFullScreen():
            self.window.bar.show()
            self.window.unsetCursor()
            self.surface.unsetCursor()
            self._hide_timer.start(2500)

    def _maybe_hide_bar(self):
        w = self.window
        if not w.isFullScreen():
            return
        if w.bar.underMouse() or (w.controls.popup is not None and w.controls.popup.isVisible()):     # still using the controls: keep them
            self._hide_timer.start(1500)
            return
        w.bar.hide()
        w.setCursor(Qt.BlankCursor)
        self.surface.setCursor(Qt.BlankCursor)

    def _hide_all(self):
        self.dock.hide()
        if self.window.isFullScreen():
            self.window.showNormal()
        self._leave_full()
        self.window.hide()
        self._refresh()

    def play(self, tid, files, first_url, keep, save_path, title) -> None:
        self.ctl.play_queue(tid, files, first_url, keep, save_path, title)

    def shutdown(self) -> None:
        self.ctl.player.stop()
        self.window.hide()


# ------------------------------------------------------------------ chooser
class TrackPicker(QDialog):
    """Lets you choose what to play from a torrent that holds many tracks or episodes."""

    def __init__(self, parent, name: str, pool: list[dict]):
        super().__init__(parent)
        self.pool = pool
        self.queue: list[dict] = []
        kind = "videos" if pool and pool[0]["path"].lower().endswith(VIDEO_EXT) else "tracks"
        self.setWindowTitle("Choose what to stream")
        self.resize(640, 520)
        self.setModal(True)
        head = QLabel(name)
        head.setObjectName("h1")
        head.setWordWrap(True)
        hint = QLabel(f"{len(pool)} {kind} in this torrent. Tick the ones you want (tick an album to take all of it) and "
                      f"press Play checked, or double-click one to play it and everything after it. "
                      f"Nothing is downloaded except what you play.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by name…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Name", "Size"])
        self.tree.setRootIsDecorated(True)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().resizeSection(1, 90)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.itemSelectionChanged.connect(self._sel)
        common = self._strip_prefix(pool)
        groups: dict[str, QTreeWidgetItem] = {}
        for f in pool:
            rel = f["path"].replace("\\", "/")
            if common:
                rel = rel[len(common):]
            parts = rel.split("/")
            parent = self.tree.invisibleRootItem()
            for i in range(len(parts) - 1):
                key = "/".join(parts[:i + 1])
                if key not in groups:
                    g = QTreeWidgetItem(parent, [parts[i], ""])
                    g.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
                    g.setCheckState(0, Qt.Unchecked)
                    groups[key] = g
                parent = groups[key]
            it = QTreeWidgetItem(parent, [track_name(parts[-1]), fmt_size(f["size"])])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked)
            it.setData(0, Qt.UserRole, f["index"])
            it.setData(0, Qt.UserRole + 1, rel.lower())   # the filter matches folder names too
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        self.tree.expandAll()
        self.leaves = [self.tree.itemFromIndex(ix) for ix in self._leaf_indexes()]
        self.tree.itemChanged.connect(lambda *_: self._sel())   # only now that the track list exists
        self.play_sel = QPushButton("Play checked")
        self.play_sel.setObjectName("primary")
        self.play_sel.setEnabled(False)
        self.play_sel.clicked.connect(self._play_selected)
        all_btn = QPushButton("Check all")
        all_btn.clicked.connect(lambda: self._check_all(True))
        none_btn = QPushButton("Clear")
        none_btn.clicked.connect(lambda: self._check_all(False))
        self.count = QLabel("")
        self.count.setObjectName("muted")
        self.play_all = QPushButton("Play all")
        self.play_all.clicked.connect(self._play_all)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(all_btn)
        row.addWidget(none_btn)
        row.addWidget(self.count)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.play_sel)
        row.addWidget(self.play_all)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        for w in (head, hint, self.filter):
            lay.addWidget(w)
        lay.addWidget(self.tree, 1)
        lay.addLayout(row)

    @staticmethod
    def _strip_prefix(pool: list[dict]) -> str:
        tops = {f["path"].replace("\\", "/").split("/")[0] for f in pool}
        return next(iter(tops)) + "/" if len(tops) == 1 and all("/" in f["path"].replace("\\", "/") for f in pool) else ""

    def _leaf_indexes(self):
        out = []

        def walk(item):
            for i in range(item.childCount()):
                c = item.child(i)
                if c.childCount():
                    walk(c)
                else:
                    out.append(self.tree.indexFromItem(c))

        walk(self.tree.invisibleRootItem())
        return out

    def _apply_filter(self, text: str):
        t = text.strip().lower()
        for it in self.leaves:
            it.setHidden(bool(t) and t not in (it.data(0, Qt.UserRole + 1) or it.text(0).lower()))
        for i in range(self.tree.topLevelItemCount()):
            self._hide_empty(self.tree.topLevelItem(i))

    def _hide_empty(self, item) -> bool:
        if not item.childCount():
            return not item.isHidden()
        any_visible = False
        for i in range(item.childCount()):
            any_visible |= self._hide_empty(item.child(i))
        item.setHidden(not any_visible)
        return any_visible

    def _checked(self):
        return [it for it in self._visible_leaves() if it.checkState(0) == Qt.Checked]

    def _check_all(self, on: bool):
        self.tree.blockSignals(True)
        for it in self._visible_leaves():
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        for i in range(self.tree.topLevelItemCount()):
            self._refresh_group(self.tree.topLevelItem(i))
        self.tree.blockSignals(False)
        self._sel()

    def _refresh_group(self, item):
        if not item.childCount():
            return item.checkState(0)
        states = {self._refresh_group(item.child(i)) for i in range(item.childCount())}
        st = Qt.Checked if states == {Qt.Checked} else Qt.Unchecked if states == {Qt.Unchecked} else Qt.PartiallyChecked
        item.setCheckState(0, st)
        return st

    def _sel(self):
        n = len(self._checked())
        highlighted = any(it.data(0, Qt.UserRole) is not None for it in self.tree.selectedItems())
        self.count.setText(f"{n} checked" if n else "")
        self.play_sel.setEnabled(n > 0 or highlighted)
        self.play_sel.setText(f"Play checked ({n})" if n else "Play selected")

    def _file(self, index: int) -> dict:
        return next(f for f in self.pool if f["index"] == index)

    def _visible_leaves(self):
        return [it for it in self.leaves if not it.isHidden()]

    def _finish(self, items: list[QTreeWidgetItem]):
        self.queue = [self._file(it.data(0, Qt.UserRole)) for it in items]
        if self.queue:
            self.accept()

    def _double(self, item, _col):
        if item.data(0, Qt.UserRole) is None:
            return
        leaves = self._visible_leaves()
        if item in leaves:
            self._finish(leaves[leaves.index(item):])

    def _play_selected(self):
        picked = self._checked() or [it for it in self._visible_leaves() if it.isSelected()]
        if self._checked():
            return self._finish(picked)
        if len(picked) == 1:
            leaves = self._visible_leaves()
            picked = leaves[leaves.index(picked[0]):]
        self._finish(picked)

    def _play_all(self):
        self._finish(self._visible_leaves())
