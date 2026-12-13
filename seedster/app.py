"""Seedster main window and dialogs (PySide6)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QSize, QStringListModel, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (QAction, QBrush, QColor, QCursor, QDesktopServices, QFont, QGuiApplication, QKeySequence, QLinearGradient, QPainter, QPen,
                           QActionGroup, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QCompleter, QDoubleSpinBox, QTabWidget, QGridLayout, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QProgressBar, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QSystemTrayIcon, QTimeEdit, QTableWidget, QTableWidgetItem, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import APP_NAME, __version__, config
from .catalog import CATALOG, catalog_cfg, is_added
from .lock import AdultLock, valid_pin
from .engine import Engine, playable_pool
from .stream import AUDIO_EXT, VIDEO_EXT
from .playerui import PlayerUI, TrackPicker
from .library import LibraryIndex, LibraryPage
from . import chat as chatmod
from . import discover
from .icons import make_icon
from .logo import LogoWidget
from . import glass, player
from . import vpn as vpnmod
from .automation import WHEN_DONE, autostart_command, autostart_enabled, in_window, parse_hhmm, power_command, set_autostart
from .sources import CATEGORIES, TYPE_LABELS, cached_search, health_stars, make_source
from .fx import Fx
from .themes import DEFAULT_THEME, THEMES, mix, stylesheet


# ------------------------------------------------------------------ helpers
def fmt_size(n: float) -> str:
    if not n or n < 0:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "—"


def fmt_speed(n: float) -> str:
    return "—" if n < 1 else fmt_size(n) + "/s"


def fmt_eta(s: float) -> str:
    if s is None or s < 0:
        return "—"
    s = int(s)
    if s >= 86400:
        return f"{s // 86400}d {s % 86400 // 3600}h"
    if s >= 3600:
        return f"{s // 3600}h {s % 3600 // 60}m"
    if s >= 60:
        return f"{s // 60}m {s % 60}s"
    return f"{s}s"


def stars(n: int | None) -> str:
    return "—" if n is None else "★" * n + "☆" * (5 - n)


def resource_path(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


class Bridge(QObject):
    """Lets worker threads run a callable on the GUI thread."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run)

    @Slot(object)
    def _run(self, fn):
        fn()


_bridge: Bridge | None = None


def background(fn, ok=None, err=None):
    global _bridge
    if _bridge is None:
        _bridge = Bridge()

    def work():
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001 - shown to the user
            if err:
                _bridge.call.emit(lambda e=e: err(e))
            return
        if ok:
            _bridge.call.emit(lambda: ok(result))

    threading.Thread(target=work, daemon=True).start()


class NumItem(QTableWidgetItem):
    """Table item that sorts by a number but shows text."""

    def __init__(self, text: str, value: float):
        super().__init__(text)
        self._v = value
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        return self._v < getattr(other, "_v", 0)


class ProgressDelegate(QStyledItemDelegate):
    def paint(self, p: QPainter, opt, idx):
        v = float(idx.data(Qt.UserRole) or 0.0)
        app = QApplication.instance()
        col = lambda k: QColor(app.property(k) or "#888")  # noqa: E731
        # Let the view draw the row background (selection, alternating colours) first.
        base = QStyleOptionViewItem(opt)
        self.initStyleOption(base, idx)
        base.text = ""
        style = opt.widget.style() if opt.widget else app.style()
        style.drawControl(QStyle.CE_ItemViewItem, base, p, opt.widget)
        bh = max(12, min(16, opt.rect.height() - 6))    # tall enough that the percentage sits inside the bar
        r = opt.rect.adjusted(6, (opt.rect.height() - bh) // 2, -6, -(opt.rect.height() - bh + 1) // 2)
        p.save()
        f = p.font()
        f.setPointSizeF(8.5)
        p.setFont(f)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(col("wl_card"))
        p.drawRoundedRect(r, 5, 5)
        text = f"{v * 100:.1f}%"
        p.setPen(col("wl_text"))
        p.drawText(r, Qt.AlignCenter, text)
        if v > 0:
            fill = r.adjusted(0, 0, -int(r.width() * (1 - min(v, 1.0))), 0)
            p.setClipRect(fill)
            p.setPen(Qt.NoPen)
            p.setBrush(col("wl_accent"))
            p.drawRoundedRect(r, 5, 5)
            p.setPen(col("wl_on_accent"))
            p.drawText(r, Qt.AlignCenter, text)
        p.restore()


def make_table(headers: list[str], row_h: int = 34) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(row_h)
    t.horizontalHeader().setHighlightSections(False)
    return t


def page_title(text: str) -> QLabel:
    t = QLabel(text)
    t.setObjectName("h1")
    return t


# ------------------------------------------------------------------ add-download window
class FolderCombo(QComboBox):
    """An editable list of the download folders the person has used or saved."""

    def __init__(self, folders: list[str], current: str):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setToolTip("Pick one of your saved folders, type a path, or press Browse for a new one")
        seen: list[str] = []
        for f in [current] + list(folders):
            if f and f.lower() not in [x.lower() for x in seen]:
                seen.append(f)
        self.addItems(seen)
        self.setCurrentText(current)

    def text(self) -> str:
        return self.currentText()

    def setText(self, t: str) -> None:
        if self.findText(t) < 0:
            self.insertItem(0, t)
        self.setCurrentText(t)


class AddTorrentDialog(QDialog):
    """qBittorrent-style window: pick the folder and which files to download."""

    def __init__(self, win: "MainWindow", tid: str, hint: str = ""):
        super().__init__(win)
        self.win, self.engine, self.tid = win, win.engine, tid
        self.loaded = False
        self.files: list[dict] = []
        self.started = time.monotonic()
        self.setWindowTitle("Add download")
        self.resize(660, 560)
        self.setModal(True)

        self.name = QLabel(hint or "Getting torrent details…")
        self.name.setObjectName("h1")
        self.name.setWordWrap(True)
        self.info = QLabel("Retrieving file list from peers…")
        self.info.setObjectName("muted")
        self.folder = FolderCombo(win.cfg.get("save_locations", []),
                                  win.cfg["engine"].get("save_path") or config.default_save_path())
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File", "Size"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 100)
        self.tree.itemChanged.connect(self._update_total)
        all_btn = QPushButton("Select all")
        all_btn.clicked.connect(lambda: self._set_all(True))
        none_btn = QPushButton("Select none")
        none_btn.clicked.connect(lambda: self._set_all(False))
        sel = QHBoxLayout()
        sel.addWidget(all_btn)
        sel.addWidget(none_btn)
        sel.addStretch(1)

        self.start = QCheckBox("Start downloading right away")
        self.start.setChecked(True)
        self.ok = QPushButton("Download")
        self.ok.setObjectName("primary")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        self.stream_btn = QPushButton("Stream")
        self.stream_btn.setToolTip("Play it while it downloads (the selected file, or the biggest video)")
        self.stream_btn.setEnabled(False)
        self.stream_btn.clicked.connect(self._stream)
        self.stream_req = False
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.start)
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.stream_btn)
        bottom.addWidget(self.ok)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(self.name)
        lay.addWidget(self.info)
        form = QFormLayout()
        form.addRow("Save to", row)
        lay.addLayout(form)
        lay.addWidget(self.tree, 1)
        lay.addLayout(sel)
        lay.addLayout(bottom)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(400)
        self.poll()

    def _stream(self):
        self.stream_req = True
        self.accept()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save to", self.folder.text())
        if d:
            self.folder.setText(d)

    def _set_all(self, on: bool):
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_total()

    def poll(self):
        info = self.engine.stage_info(self.tid)
        if info is None:
            self.reject()
            return
        if not info["has_meta"]:
            secs = int(time.monotonic() - self.started)
            self.info.setText(f"Retrieving file list from peers… {info['peers']} peer(s) connected, {secs}s"
                              + ("  — this can take a minute for rare torrents." if secs > 15 else ""))
            return
        if self.loaded:
            return
        self.loaded = True
        self.timer.stop()
        self.files = info["files"]
        self.name.setText(info["name"])
        self.tree.blockSignals(True)
        for f in self.files:
            if f["pad"]:
                continue
            it = QTreeWidgetItem([f["path"].replace("\\", "/"), fmt_size(f["size"])])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked)
            it.setData(0, Qt.UserRole, f["index"])
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self._update_total()

    def _update_total(self, *_):
        sizes = {f["index"]: f["size"] for f in self.files}
        n = total = 0
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.checkState(0) == Qt.Checked:
                n += 1
                total += sizes[it.data(0, Qt.UserRole)]
        shown = self.tree.topLevelItemCount()
        self.info.setText(f"{n} of {shown} file(s) selected · {fmt_size(total)} to download")
        self.ok.setEnabled(n > 0)
        self.stream_btn.setEnabled(shown > 0)

    def done(self, result: int):
        self.timer.stop()
        if result == QDialog.Accepted and self.loaded and self.stream_req:
            cur = self.tree.currentItem()
            idx = cur.data(0, Qt.UserRole) if cur else self.engine.pick_stream_file(self.tid)
            super().done(result)
            self.win.stream_existing(self.tid, self.name.text(), idx, self.folder.text().strip())
            return
        if result == QDialog.Accepted and self.loaded:
            chosen = {self.tree.topLevelItem(i).data(0, Qt.UserRole)
                      for i in range(self.tree.topLevelItemCount())
                      if self.tree.topLevelItem(i).checkState(0) == Qt.Checked}
            wanted = [(f["index"] in chosen) for f in self.files]
            try:
                self.engine.commit(self.tid, self.folder.text().strip(), wanted, self.start.isChecked())
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Couldn't start download", str(e))
                self.engine.discard(self.tid)
                result = QDialog.Rejected
            else:
                self.win.remember_folder(self.folder.text().strip())
                self.win.nav.setCurrentRow(1)
                self.win.tick()
        else:
            self.engine.discard(self.tid)
            result = QDialog.Rejected
        super().done(result)


class StreamDialog(QDialog):
    """Waits for a torrent to be ready, picks the movie or song, buffers a little and opens your player."""

    def __init__(self, win: "MainWindow", tid: str, title: str = "", index: int | None = None,
                 save_path: str | None = None, keep: bool | None = None):
        super().__init__(win)
        self.win, self.engine, self.tid, self.index = win, win.engine, tid, index
        keep = win.cfg.get("stream_keep", False) if keep is None else keep
        self.save_path = save_path or win.cfg["engine"].get("save_path") or None
        self.keep = keep
        self.title, self.started, self.head_at = title, time.monotonic(), None
        self.launched = False
        self.queue: list[dict] = []
        self._asked = False
        self.setWindowTitle("Stream")
        self.setMinimumWidth(480)
        self.setModal(True)
        self.name = QLabel(title or "Getting ready to stream…")
        self.name.setObjectName("h1")
        self.name.setWordWrap(True)
        self.info = QLabel("Finding peers…")
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        self.play_now = QPushButton("Play now")
        self.play_now.setObjectName("primary")
        self.play_now.setToolTip("Open the player right away. It will pause and wait for data if it catches up.")
        self.play_now.setEnabled(False)
        self.play_now.clicked.connect(self._launch)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(self.name)
        lay.addWidget(self.info)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel)
        row.addWidget(self.play_now)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(250)
        self.poll()

    def _fail(self, text: str):
        self.timer.stop()
        QMessageBox.warning(self, "Can't stream this", text)
        self.reject()

    def poll(self):
        secs = int(time.monotonic() - self.started)
        if self.index is None:
            info = self.engine.stage_info(self.tid)
            if info is None:
                return self._fail("That torrent is no longer available.")
            if not info["has_meta"]:
                self.info.setText(f"Finding peers… {info['peers']} connected, {secs}s"
                                  + ("  — rare torrents can take a minute." if secs > 15 else ""))
                if secs > 150:
                    self._fail("No peers answered. Try another result with more seeders.")
                return
            if not self._asked:
                self._asked = True
                pool = playable_pool(info["files"])
                if len(pool) > 1:   # an album, a season, a discography: let the person choose
                    self.timer.stop()
                    self.name.setText(info["name"])
                    QTimer.singleShot(0, lambda: self._choose(info["name"], pool))
                    return
                self.queue = pool
            if self.queue and all(f["path"].lower().endswith(AUDIO_EXT) for f in self.queue):
                # songs you pick are downloaded in full, in order, so they never stall while playing
                self.keep = True
                self.engine.queue_download(self.tid, [f["index"] for f in self.queue])
            self.index = self.queue[0]["index"] if self.queue else self.engine.pick_stream_file(self.tid)
            if self.index is None:
                return self._fail("There's nothing in this torrent that can be played.")
            self.name.setText(info["name"])
            fpath = next(f["path"] for f in info["files"] if f["index"] == self.index)
            self.info.setText(f"Playing: {fpath.replace(chr(92), '/')}"
                              + ("" if self.keep else "  (stream only — nothing is saved)"))
            try:
                self.url = self.engine.start_stream(self.tid, self.index, self.save_path, self.keep)
            except Exception as e:  # noqa: BLE001
                return self._fail(str(e))
            self.win.statusBar().showMessage("Streaming — it shows up in Downloads while it plays.", 8000)
            self.started = time.monotonic()
            self.play_now.setEnabled(True)
            if self.win.cfg.get("stream_instant", False):
                self._launch()
            return
        if not hasattr(self, "url"):
            try:
                self.url = self.engine.start_stream(self.tid, self.index, self.save_path, self.keep)
            except Exception as e:  # noqa: BLE001
                return self._fail(str(e))
            self.play_now.setEnabled(True)
            if self.win.cfg.get("stream_instant", False):
                return self._launch()
        st = self.engine.stream_status(self.tid, self.index)
        self.bar.setValue(int(st["pct"] * 100))
        if not st["head"]:
            self.info.setText(f"Buffering the start… {int(st['pct'] * 100)}%  ({secs}s)")
            if secs > 180:
                self._fail("Not enough peers to stream this right now.")
            return
        if self.head_at is None:
            self.head_at = time.monotonic()
        # the end of the file helps some formats start; don't wait for it for long
        if st["tail"] or time.monotonic() - self.head_at > 6:
            self._launch()

    def _choose(self, name: str, pool: list[dict]):
        dlg = TrackPicker(self, name, pool)
        if dlg.exec() != QDialog.Accepted or not dlg.queue:
            return self.reject()
        self.queue = dlg.queue
        if all(f["path"].lower().endswith(AUDIO_EXT) for f in self.queue):
            self.keep = True
            self.engine.queue_download(self.tid, [f["index"] for f in self.queue])
        self.started = time.monotonic()
        self.timer.start(250)
        self.poll()

    def _files_to_play(self) -> list[dict]:
        if self.queue:
            return self.queue
        info = self.engine.stage_info(self.tid) or {"files": []}
        return [f for f in info["files"] if f["index"] == self.index][:1]

    def _launch(self):
        """Open the player now (also what 'Play now' does, without waiting for the buffer)."""
        if self.launched or not hasattr(self, "url"):
            return
        self.timer.stop()
        self.launched = True
        if self.win.cfg.get("player_mode", "builtin") == "builtin":
            self.win.player_ui.play(self.tid, self._files_to_play(), self.url, self.keep, self.save_path,
                                    self.name.text() or self.title)
            self.win.statusBar().showMessage(
                "Playing in Seedster. " + ("It keeps downloading in Downloads." if self.keep else
                                           "Nothing is saved: it's deleted when you stop it or close Seedster."), 15000)
            self.accept()
            return
        try:
            how = player.play(self.url, self.title, self.win.cfg.get("player", ""))
        except Exception as e:  # noqa: BLE001
            self.launched = False
            return self._fail(f"Couldn't open a media player: {e}\n\nStream address (paste it into any player "
                              f"with Open Network Stream):\n{self.url}")
        self.win.statusBar().showMessage(
            f"Streaming in {how}. " + ("It keeps downloading in Downloads." if self.keep else
                                      "Nothing is saved: it's deleted when you stop it or close Seedster."), 15000)
        self.accept()

    def done(self, result: int):
        self.timer.stop()
        if result != QDialog.Accepted and not self.launched and self.tid in self.engine.staged:
            self.engine.discard(self.tid)
        super().done(result)


class LinkDialog(QDialog):
    """Paste a magnet link or a .torrent address: add it, or stream it."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.setWindowTitle("Add a magnet link or torrent address")
        self.setMinimumWidth(560)
        self.action = ""
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("magnet:?xt=…   or   https://site/file.torrent   (one per line is fine too)")
        clip = QGuiApplication.clipboard().text().strip()
        if clip.lower().startswith(("magnet:", "http://", "https://")):
            self.edit.setText(clip.splitlines()[0])
        info = QLabel("Add opens the file list so you can choose what to download. Stream plays it while it downloads.")
        info.setObjectName("muted")
        info.setWordWrap(True)
        add, stream, cancel = QPushButton("Add"), QPushButton("Stream"), QPushButton("Cancel")
        add.setObjectName("primary")
        add.clicked.connect(lambda: self._go("add"))
        stream.clicked.connect(lambda: self._go("stream"))
        cancel.clicked.connect(self.reject)
        self.edit.returnPressed.connect(lambda: self._go("add"))
        row = QHBoxLayout()
        row.addStretch(1)
        for b in (cancel, stream, add):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(page_title("Add a link"))
        lay.addWidget(self.edit)
        lay.addWidget(info)
        lay.addLayout(row)

    def _go(self, what: str):
        if self.edit.text().strip():
            self.action = what
            self.accept()

    def link(self) -> str:
        return self.edit.text().strip()


# ------------------------------------------------------------------ source editor
PRESETS = [
    # (label, type, url, options, help)
    ("Any website (auto-detect)", "auto", "", {},
     "Just paste the site's address (like https://site.example) and press OK. Seedster finds the site's "
     "search by itself and checks it works. If you already have a search results address, use "
     "{query} where the search word goes. Works on sites that don't block apps."),
    ("Prowlarr (on this PC)", "json",
     "http://localhost:9696/api/v1/search?apikey=YOUR_API_KEY&query={query}",
     {"results_path": "", "title": "title", "link": "magnetUrl,downloadUrl", "size": "size",
      "seeds": "seeders", "leeches": "leechers"},
     "Searches every indexer you set up in Prowlarr at once, including sites that block apps. "
     "Replace YOUR_API_KEY with the key from Prowlarr → Settings → General."),
    ("Jackett (on this PC)", "rss",
     "http://localhost:9117/api/v2.0/indexers/all/results/torznab/api?apikey=YOUR_API_KEY&t=search&q={query}",
     {}, "Searches all indexers in Jackett. Replace YOUR_API_KEY with the key shown at the top of Jackett."),
    ("Torznab / RSS feed", "rss", "", {},
     "Any Torznab or RSS search feed URL, with {query} where the search text goes."),
    ("JSON API", "json", "", {},
     "A JSON search API with {query} in the URL. Map the fields below; paths use dots (data.items.0.name)."),
    ("Regex scraper (advanced)", "html", "", {},
     "A search page URL with {query} and a regular expression with named groups (?P<title>…) and "
     "(?P<link>…), optionally (?P<size>…), (?P<seeds>…), (?P<leeches>…)."),
]
JSON_FIELDS = (("results_path", "Results path"), ("title", "Title field"), ("link", "Link field(s)"),
               ("size", "Size field"), ("seeds", "Seeds field"), ("leeches", "Leechers field"),
               ("kind", "Type field"), ("link_template", "Link template"))


class SourceDialog(QDialog):
    def __init__(self, parent, src: dict | None = None, prefill_url: str = ""):
        super().__init__(parent)
        self.src = src
        self.setWindowTitle("Edit site" if src else "Add a site")
        self.setMinimumWidth(660)
        o = (src or {}).get("options", {})
        self.preset = QComboBox()
        for p in PRESETS:
            self.preset.addItem(p[0])
        if src:
            idx = next((i for i, p in enumerate(PRESETS) if p[1] == src["type"]), 0)
            self.preset.setCurrentIndex(idx)
        self.name = QLineEdit((src or {}).get("name", ""))
        self.name.setPlaceholderText("Name shown in results, e.g. My Tracker")
        self.url = QLineEdit((src or {}).get("url", "") or prefill_url)
        if prefill_url and not src:
            host = re.sub(r"^https?://(www\.)?", "", prefill_url).split("/")[0]
            self.name.setText(host)
        self.example = QLineEdit()
        self.example.setPlaceholderText("Only if the URL above has no {query}: the word you searched for")
        self.help = QLabel()
        self.help.setObjectName("muted")
        self.help.setWordWrap(True)
        self.f = {k: QLineEdit(o.get(k, "")) for k, _ in JSON_FIELDS}
        self.f["link_template"].setPlaceholderText("magnet:?xt=urn:btih:{info_hash}&dn={title_q}")
        self.regex = QPlainTextEdit(o.get("row_regex", ""))
        self.regex.setFixedHeight(90)
        self.test_btn = QPushButton("Test")
        self.test_btn.clicked.connect(self.test)
        self.test_msg = QLabel("")
        self.test_msg.setObjectName("muted")
        self.test_msg.setWordWrap(True)

        self.show_map = QCheckBox("Show the field mapping (advanced — the defaults usually work)")
        self.show_map.setChecked(bool(src and src["type"] == "json"))
        self.show_map.toggled.connect(lambda _on: self._toggle(False))
        self.form = QFormLayout()
        self.form.addRow("Kind", self.preset)
        self.form.addRow("", self.help)
        self.form.addRow("Name", self.name)
        self.form.addRow("Search URL", self.url)
        self.form.addRow("Example word", self.example)
        self.form.addRow("", self.show_map)
        for k, label in JSON_FIELDS:
            self.form.addRow(label, self.f[k])
        self.form.addRow("Row regex", self.regex)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.test_btn)
        bottom.addWidget(self.test_msg, 1)
        bottom.addWidget(buttons)
        holder = QWidget()
        holder.setLayout(self.form)
        self.scroll = QScrollArea()
        self.scroll.setWidget(holder)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay = QVBoxLayout(self)
        lay.addWidget(self.scroll, 1)
        lay.addLayout(bottom)
        self._last_preset_url = ""
        self.preset.currentIndexChanged.connect(lambda _i: self._toggle(True))
        self._toggle(src is None)

    def _kind(self) -> str:
        return PRESETS[self.preset.currentIndex()][1]

    def _toggle(self, apply_defaults: bool):
        label, kind, url, opts, help_ = PRESETS[self.preset.currentIndex()]
        self.help.setText(help_)
        if apply_defaults:
            if not self.url.text().strip() or self.url.text() == self._last_preset_url:
                self.url.setText(url)
            self._last_preset_url = url
            if kind == "json":
                for k, w in self.f.items():
                    if not w.text().strip():
                        w.setText(opts.get(k, ""))
        self.url.setPlaceholderText("Just the site's address (https://site.example) — Seedster finds the search")
        for w in self.f.values():
            self.form.setRowVisible(w, kind == "json" and self.show_map.isChecked())
        self.form.setRowVisible(self.show_map, kind == "json")
        self.form.setRowVisible(self.regex, kind == "html")
        self.form.setRowVisible(self.example, kind != "internet_archive")
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        """Size the window to its content, but never bigger than the screen, and keep it fully on screen."""
        screen = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        holder = self.scroll.widget()
        holder.adjustSize()
        want_h = holder.sizeHint().height() + 90
        h = min(want_h, int(screen.height() * 0.88))
        w = min(max(self.width(), 680), screen.width() - 40)
        self.resize(w, h)
        g = self.frameGeometry()
        x = min(max(g.x(), screen.left() + 10), max(screen.right() - g.width() - 10, screen.left()))
        y = min(max(g.y(), screen.top() + 10), max(screen.bottom() - g.height() - 10, screen.top()))
        self.move(x, y)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._fit)

    def _needs_discovery(self) -> bool:
        url = self.url.text().strip()
        return bool(url) and "{query}" not in url and not self.example.text().strip() \
            and self._kind() in ("auto", "rss")

    def _discover(self, then):
        """The user pasted just a site address: find the search address for them."""
        self.test_btn.setEnabled(False)
        self.test_msg.setText("Looking for this site's search…")

        def ok(cfg):
            self.test_btn.setEnabled(True)
            self.url.setText(cfg["url"])
            self.preset.setCurrentIndex(next(i for i, p in enumerate(PRESETS) if p[1] == cfg["type"]))
            if not self.name.text().strip() or self.name.text() == re.sub(r"^https?://(www\.)?", "", self.url.text()).split("/")[0]:
                self.name.setText(cfg["name"])
            self.test_msg.setText(f"Found the search ({cfg.get('_found', 0)} test results).")
            then()

        def failed(e):
            self.test_btn.setEnabled(True)
            self.test_msg.setText(str(e).splitlines()[0])

        background(lambda: discover.discover(self.url.text()), ok, failed)

    def _clean_url(self) -> str:
        url = self.url.text().strip()
        if not url:
            raise ValueError("Enter the site's search URL")
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        if "{query}" not in url:
            ex = self.example.text().strip()
            if ex and ex in url:
                url = url.replace(ex, "{query}", 1)
            else:
                raise ValueError(
                    "Put {query} in the URL where the search word goes, for example\n"
                    "https://site.example/search/{query}/1/\n\n"
                    "Or paste a real search URL and type the word you searched for into “Example word”.")
        return url

    def _build(self) -> dict:
        kind = self._kind()
        if not self.name.text().strip():
            raise ValueError("Give the site a name")
        url = self._clean_url()
        opts = {}
        if kind == "json":
            opts = {k: w.text().strip() for k, w in self.f.items() if w.text().strip()}
            if not (opts.get("link") or opts.get("link_template")):
                raise ValueError("Set either a link field or a link template")
        elif kind == "html":
            rx = re.compile(self.regex.toPlainText())
            if not {"title", "link"} <= set(rx.groupindex):
                raise ValueError("The regex needs (?P<title>…) and (?P<link>…) groups")
            opts = {"row_regex": self.regex.toPlainText()}
        old = self.src or {}
        return {"id": old.get("id") or config.new_source_id(), "name": self.name.text().strip(),
                "type": kind, "enabled": old.get("enabled", True), "builtin": False, "url": url, "options": opts}

    def test(self):
        if self._needs_discovery():
            return self._discover(self.test)
        try:
            cfg = self._build()
        except (ValueError, re.error) as e:
            self.test_msg.setText(str(e).splitlines()[0])
            return
        self.test_btn.setEnabled(False)
        self.test_msg.setText("Searching for “linux”…")

        def done(res):
            self.test_btn.setEnabled(True)
            first = res[0] if res else None
            self.test_msg.setText(f"Works: {len(res)} result(s). First: {first.title[:60]}" if first
                                  else "The page loaded but no torrents were found.")

        def failed(e):
            self.test_btn.setEnabled(True)
            self.test_msg.setText(f"Failed: {e}")

        background(lambda: make_source(cfg).search("linux", 10), done, failed)

    def _accept(self):
        if self._needs_discovery():
            return self._discover(self._accept)
        try:
            self._cfg = self._build()
        except (ValueError, re.error) as e:
            QMessageBox.warning(self, "Check this site", str(e))
            return
        self.accept()

    def result_source(self, _existing=None) -> dict:
        return self._cfg


class CatalogDialog(QDialog):
    """Popular sites you can add with one click, or any site by pasting its address."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Popular sites")
        self.setMinimumWidth(640)
        intro = QLabel("Tick the sites you want and press Add. You can change this any time in the Sites tab. "
                       "Only search for and download content you have the right to share.")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        self.table = make_table(["Site", "What it is"])
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 190)
        self.table.setWordWrap(True)
        self.entries = []
        for e in CATALOG:
            row = self.table.rowCount()
            self.table.insertRow(row)
            added = is_added(win.cfg["sources"], e)
            name = QTableWidgetItem(e["name"] + ("  ✓ added" if added else ""))
            name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if not added else Qt.NoItemFlags)
            name.setCheckState(Qt.Unchecked if not added else Qt.Checked)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QTableWidgetItem(e["blurb"]))
            self.entries.append(e)
        self.table.setFixedHeight(46 * max(len(CATALOG), 1) + 40)

        self.address = QLineEdit()
        self.address.setPlaceholderText("Or paste any site's address, e.g. https://site.example — Seedster sets up the search")
        add_addr = QPushButton("Add this site")
        add_addr.clicked.connect(self._add_address)
        addr_row = QHBoxLayout()
        addr_row.addWidget(self.address, 1)
        addr_row.addWidget(add_addr)
        blocked = QLabel("Sites that block apps (1337x, RARBG-style trackers…) can't be searched directly. "
                         "Add Prowlarr or Jackett under “Add your own site” and Seedster can search them through it.")
        blocked.setObjectName("muted")
        blocked.setWordWrap(True)
        self.msg = QLabel("")
        self.msg.setObjectName("muted")
        self.msg.setWordWrap(True)
        add = QPushButton("Add selected")
        add.setObjectName("primary")
        add.clicked.connect(self._add_selected)
        add_all = QPushButton("Add all")
        add_all.setToolTip("Tick every site in the list and add them")
        add_all.clicked.connect(self._add_all)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.msg, 1)
        bottom.addWidget(close)
        bottom.addWidget(add_all)
        bottom.addWidget(add)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(page_title("Popular sites"))
        lay.addWidget(intro)
        lay.addWidget(self.table)
        lay.addLayout(addr_row)
        lay.addWidget(blocked)
        lay.addLayout(bottom)

    def _add_all(self):
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it.flags() & Qt.ItemIsUserCheckable:
                it.setCheckState(Qt.Checked)
        self._add_selected()

    def _add_selected(self):
        added = []
        for row, e in enumerate(self.entries):
            it = self.table.item(row, 0)
            if it.flags() & Qt.ItemIsUserCheckable and it.checkState() == Qt.Checked and not is_added(self.win.cfg["sources"], e):
                cfg = catalog_cfg(e)
                self.win.cfg["sources"].append(cfg)
                added.append(cfg)
        if not added:
            self.msg.setText("Tick at least one site first.")
            return
        self.win.sources_changed()
        self.win.statusBar().showMessage(f"Added {', '.join(c['name'] for c in added)}. Checking they respond…", 8000)
        for cfg in added:
            background(lambda cfg=cfg: make_source(cfg).search("linux", 3),
                       ok=lambda r, cfg=cfg: self.win.statusBar().showMessage(f"{cfg['name']} is working.", 8000),
                       err=lambda e, cfg=cfg: self.win.statusBar().showMessage(
                           f"{cfg['name']} didn't answer: {e}", 15000))
        self.accept()

    def _add_address(self):
        url = self.address.text().strip()
        if not url:
            self.msg.setText("Paste a site's search address first.")
            return
        self.accept()
        self.win.add_custom_site(url)


# ------------------------------------------------------------------ pages
class FilterPanel(QWidget):
    """A coloured title bar over a short list, like the filter boxes in the old file-sharing clients."""

    def __init__(self, title: str):
        super().__init__()
        self.head = QLabel(title.upper())
        self.head.setObjectName("filterhead")
        hf = self.head.font()
        hf.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
        self.head.setFont(hf)
        self.list = QListWidget()
        self.list.setObjectName("filter")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.head)
        lay.addWidget(self.list, 1)

    def value(self) -> str:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else "All"

    def set_rows(self, rows: list[tuple[str, str]]):
        """rows = [(key, label)]; keeps the current choice if it still exists."""
        keep = self.value()
        self.list.blockSignals(True)
        have = {self.list.item(i).data(Qt.UserRole): self.list.item(i) for i in range(self.list.count())}
        for key, label in rows:
            if key in have:
                have[key].setText(label)
            else:
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, key)
                self.list.addItem(it)
                have[key] = it
        keys = [k for k, _ in rows]
        for i in reversed(range(self.list.count())):
            if self.list.item(i).data(Qt.UserRole) not in keys:
                self.list.takeItem(i)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == keep:
                self.list.setCurrentRow(i)
                break
        else:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)


class SearchPage(QWidget):
    COLS = ["Name", "Site", "Category", "Size", "Seeds", "Leech", "Quality"]

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.gen = 0
        self.pending = 0
        self.errors: list[str] = []
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search for anything — or paste a magnet link or .torrent address here")
        self.query.returnPressed.connect(self.search)
        self.history = QStringListModel(win.cfg.get("history", []), self)
        comp = QCompleter(self.history, self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        self.query.setCompleter(comp)
        self.sites_btn = QToolButton()
        self.sites_btn.setPopupMode(QToolButton.InstantPopup)
        self.sites_btn.setToolTip("Choose which sites to search")
        self.sites_menu = QMenu(self.sites_btn)
        self.sites_btn.setMenu(self.sites_menu)
        self.go = QPushButton("Search")
        self.go.setObjectName("primary")
        self.go.clicked.connect(self.search)

        # left: filters
        self.cats = FilterPanel("Category")
        self.cats.list.currentRowChanged.connect(self.apply_filter)
        self.site_filter = FilterPanel("Site")
        self.site_filter.list.currentRowChanged.connect(self.apply_filter)
        self.cats.set_rows([("All", "All")] + [(c, c) for c in CATEGORIES])
        self.site_filter.set_rows([("All", "All")])
        flabel = QLabel("Filter Results:")
        flabel.setObjectName("filterlabel")
        left = QWidget()
        left.setFixedWidth(200)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(6)
        ll.addWidget(flabel)
        ll.addWidget(self.cats, 3)
        ll.addWidget(self.site_filter, 2)

        # right: result tab, notice, table, actions
        self.tab = QLabel("Results")
        self.tab.setObjectName("resulttab")
        self.banner = QLabel("Only search for and download content you have the right to share.")
        self.banner.setObjectName("banner")
        self.table = make_table(self.COLS, 26)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 110), (2, 80), (3, 80), (4, 60), (5, 60), (6, 100)):
            self.table.setColumnWidth(c, w)
            h.setSectionResizeMode(c, QHeaderView.Interactive)
        h.moveSection(6, 0)  # quality stars first, like the old clients
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(4, Qt.DescendingOrder)     # most seeders first, always
        self.shown, self.adult_hidden = 0, 0
        # hidden rows are tracked by position, so re-apply the filter after the user re-sorts
        h.sortIndicatorChanged.connect(lambda *_: QTimer.singleShot(0, self.apply_filter))
        self.table.doubleClicked.connect(self.download)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        only_ia = len(self.win.cfg["sources"]) <= 1
        self.status = QLabel("Type something and press Enter. Double-click a result to download it."
                             + ("  Want more places to search? Sites ▾ → Browse popular sites." if only_ia else ""))
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.dl = QToolButton()
        self.dl.setObjectName("action")
        self.dl.setText("Download")
        self.dl.setProperty("primary", True)
        self.dl.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.dl.clicked.connect(self.download)
        self.stop_btn = QToolButton()
        self.stop_btn.setObjectName("action")
        self.stop_btn.setText("Stop Search")
        self.stop_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.stream_btn = QToolButton()
        self.stream_btn.setObjectName("action")
        self.stream_btn.setText("Stream")
        self.stream_btn.setProperty("primary", True)
        self.stream_btn.setToolTip("Play the selected result while it downloads")
        self.stream_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.stream_btn.clicked.connect(self.stream)
        self.link_btn = QToolButton()
        self.link_btn.setObjectName("action")
        self.link_btn.setText("Add Link")
        self.link_btn.setToolTip("Add or stream a magnet link or .torrent address")
        self.link_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.link_btn.clicked.connect(lambda: self.win.add_link_dialog())
        self.add_btn = QToolButton()
        self.add_btn.setObjectName("action")
        self.add_btn.setText("Add Site")
        self.add_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.add_btn.clicked.connect(lambda: self.win.open_catalog())
        for b in (self.dl, self.stream_btn, self.link_btn, self.stop_btn, self.add_btn):
            b.setIconSize(QSize(30, 30))
        actions = QHBoxLayout()
        actions.addWidget(self.status, 1)
        actions.addWidget(self.dl)
        actions.addWidget(self.stream_btn)
        actions.addWidget(self.link_btn)
        actions.addWidget(self.stop_btn)
        actions.addWidget(self.add_btn)

        tabrow = QHBoxLayout()
        tabrow.setSpacing(0)
        tabrow.addWidget(self.tab)
        tabrow.addStretch(1)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addLayout(tabrow)
        rl.addWidget(self.banner)
        rl.addWidget(self.table, 1)
        rl.addLayout(actions)

        upper = QWidget()
        ul = QHBoxLayout(upper)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(10)
        ul.addWidget(left)
        ul.addWidget(right, 1)

        self.downloads = DownloadsPage(win, compact=True)
        top = QHBoxLayout()
        top.addWidget(self.query, 1)
        top.addWidget(self.sites_btn)
        self.min_seeds = QComboBox()
        for label, v in (("Any seeders", 0), ("1+ seeders", 1), ("5+ seeders", 5), ("20+ seeders", 20), ("100+ seeders", 100)):
            self.min_seeds.addItem(label, v)
        self.min_seeds.setToolTip("Hide results with fewer seeders than this: fewer seeders means slower or stuck downloads")
        self.size_pick = QComboBox()
        for label, v in (("Any size", ""), ("Under 1 GB", "s"), ("1–10 GB", "m"), ("Over 10 GB", "l")):
            self.size_pick.addItem(label, v)
        self.min_seeds.setCurrentIndex(max(0, self.min_seeds.findData(win.cfg.get("filter_seeds", 0))))
        self.size_pick.setCurrentIndex(max(0, self.size_pick.findData(win.cfg.get("filter_size", ""))))
        self.min_seeds.currentIndexChanged.connect(self._filters_changed)
        self.size_pick.currentIndexChanged.connect(self._filters_changed)
        top.addWidget(self.min_seeds)
        top.addWidget(self.size_pick)
        top.addWidget(self.go)
        self.split = QSplitter(Qt.Vertical)
        self.split.addWidget(upper)
        self.split.addWidget(self.downloads)
        self.downloads.setMinimumHeight(190)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 3)
        self.split.setSizes([430, 230])
        self.split.setChildrenCollapsible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(8)
        lay.addLayout(top)
        lay.addWidget(self.split, 1)
        self.refresh_scope()
        self.refresh_icons()

    def refresh_icons(self):
        app = QApplication.instance()
        text, acc = app.property("wl_text") or "#ccc", app.property("wl_accent") or "#a6e22e"
        on = app.property("wl_on_accent") or "#000000"
        self.dl.setIcon(make_icon("download", on, on))
        self.stream_btn.setIcon(make_icon("resume", on, on))
        self.link_btn.setIcon(make_icon("add", text, acc))
        self.stop_btn.setIcon(make_icon("stop", text, acc))
        self.add_btn.setIcon(make_icon("sites", text, acc))
        self.downloads.refresh_icons()

    def refresh_scope(self):
        """Rebuild the Sites menu: one tick box per site, plus shortcuts to add more."""
        m = self.sites_menu
        m.clear()
        for s in self.win.cfg["sources"]:
            a = m.addAction(s["name"])
            a.setCheckable(True)
            a.setChecked(s.get("enabled", True))
            a.toggled.connect(lambda on, sid=s["id"]: self.win.set_source_enabled(sid, on))
        m.addSeparator()
        m.addAction("Search every site except the Internet Archive", lambda: self.win.select_sites(True))
        m.addAction("Search every site", lambda: self.win.select_sites(False))
        m.addSeparator()
        m.addAction("Browse popular sites…", self.win.open_catalog)
        m.addAction("Add your own site…", lambda: self.win.add_custom_site())
        if len(self.win.cfg["sources"]) > 1:  # drop the first-run tip once they have added sites
            self.status.setText(self.status.text().split("  Want more places")[0])
        self.update_sites_label()

    def update_sites_label(self):
        on = sum(1 for s in self.win.cfg["sources"] if s.get("enabled", True))
        self.sites_btn.setText(f"Sites ({on}) ▾")

    def search(self):
        q = self.query.text().strip()
        if not q:
            return
        if self.win.looks_like_torrent_link(q):   # a pasted magnet link or .torrent address: just add it
            self.query.clear()
            self.win.add_link(q)
            return
        hist = [h for h in self.win.cfg.get("history", []) if h.lower() != q.lower()]
        self.win.cfg["history"] = ([q] + hist)[:40]
        self.history.setStringList(self.win.cfg["history"])
        srcs = [s for s in self.win.cfg["sources"] if s.get("enabled", True)]
        if not srcs:
            self.status.setText("No sites ticked. Open the Sites menu next to the search box and tick one.")
            return
        self.gen += 1
        gen = self.gen
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicator(4, Qt.DescendingOrder)   # each search starts with the best-seeded
        self.table.setRowCount(0)
        self.pending, self.errors = len(srcs), []
        self.shown = 0
        self.site_filter.set_rows([("All", "All")])
        self.query_shown = q
        self.apply_filter()
        self.stop_btn.setEnabled(True)
        self.status.setText(f"Searching {len(srcs)} site(s)…")
        for s in srcs:
            background(lambda s=s: cached_search(s, q),
                       ok=lambda res, s=s: self._results(gen, s, res),
                       err=lambda e, s=s: self._failed(gen, s, e))

    def stop(self):
        if self.pending > 0:
            self.gen += 1  # late answers are ignored
            self.pending = 0
            self.go.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self.status.setText(f"Search stopped. {self.shown} results shown.")

    def _results(self, gen, src, results):
        if gen != self.gen:
            return
        t = self.table
        accent = QBrush(QColor(QApplication.instance().property("wl_accent") or "#a6e22e"))
        t.setSortingEnabled(False)
        for r in results:
            row = t.rowCount()
            t.insertRow(row)
            name = QTableWidgetItem(r.title)
            name.setData(Qt.UserRole, r.link)
            name.setToolTip(r.title)
            cat = r.category
            name.setData(Qt.UserRole + 1, cat)
            name.setData(Qt.UserRole + 2, r.source)
            t.setItem(row, 0, name)
            t.setItem(row, 1, QTableWidgetItem(r.source))
            cat_item = QTableWidgetItem(cat)
            cat_item.setToolTip(f"The site calls this “{r.kind}”" if r.kind else "Guessed from the title")
            t.setItem(row, 2, cat_item)
            t.setItem(row, 3, NumItem(fmt_size(r.size), r.size))
            seeds = NumItem("—" if r.seeds is None else f"{r.seeds:,}", -1 if r.seeds is None else r.seeds)
            if r.seeds:
                seeds.setForeground(accent)
            t.setItem(row, 4, seeds)
            t.setItem(row, 5, NumItem("—" if r.leeches is None else f"{r.leeches:,}",
                                      -1 if r.leeches is None else r.leeches))
            hs = health_stars(r.seeds, r.leeches)
            health = NumItem(stars(hs), -1 if hs is None else hs)
            health.setToolTip("How likely this is to download well, based on seeders and leechers")
            t.setItem(row, 6, health)
        t.setSortingEnabled(True)
        self.apply_filter()
        self._done(gen)

    def _filters_changed(self, *_):
        self.win.cfg["filter_seeds"] = self.min_seeds.currentData() or 0
        self.win.cfg["filter_size"] = self.size_pick.currentData() or ""
        self.apply_filter()

    def _extra_ok(self, r: int) -> bool:
        """The seeders and size filters."""
        t = self.table
        need = self.min_seeds.currentData() or 0
        if need and getattr(t.item(r, 4), "_v", -1) < need:
            return False
        band = self.size_pick.currentData()
        if band:
            b = getattr(t.item(r, 3), "_v", 0)
            gb = 1024 ** 3
            if b and ((band == "s" and b >= gb) or (band == "m" and not gb <= b <= 10 * gb) or (band == "l" and b <= 10 * gb)):
                return False
        return True

    def reset_category(self):
        self.cats.list.blockSignals(True)
        self.cats.list.setCurrentRow(0)
        self.cats.list.blockSignals(False)

    def apply_filter(self, *_):
        """Show only the chosen category and site. Adult results stay hidden unless asked for."""
        want_cat, want_site = self.cats.value(), self.site_filter.value()
        lock = self.win.lock
        if want_cat == "Adult" and lock.locked and not getattr(self, "_asking", False):
            self._asking = True
            try:
                ok = self.win.unlock_adult(self)
            finally:
                self._asking = False
            if not ok:
                self.reset_category()
                want_cat = "All"
        elif want_cat == "Adult" and lock.locked:
            want_cat = "All"
        t = self.table
        cat_counts = {c: 0 for c in CATEGORIES}
        site_counts: dict[str, int] = {}
        shown = adult_hidden = 0
        total = 0
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            if item is None:
                continue
            cat, site = item.data(Qt.UserRole + 1), item.data(Qt.UserRole + 2)
            if not self._extra_ok(r):
                t.setRowHidden(r, True)
                total += 1
                continue
            site_ok = want_site in ("All", site)
            cat_ok = (cat == want_cat) if want_cat != "All" else cat != "Adult"
            if site_ok:
                cat_counts[cat] = cat_counts.get(cat, 0) + 1
            if cat_ok:
                site_counts[site] = site_counts.get(site, 0) + 1
            if want_cat == "All" and cat == "Adult" and site_ok:
                adult_hidden += 1
            t.setRowHidden(r, not (site_ok and cat_ok))
            shown += site_ok and cat_ok
            total += 1
        all_n = sum(n for c, n in cat_counts.items() if c != "Adult")
        def cat_label(c):
            if c == "Adult" and lock.locked:
                return "Adult 🔒"
            return f"{c} ({cat_counts[c]})" if total else c
        self.cats.set_rows([("All", f"All ({all_n})" if total else "All")] + [(c, cat_label(c)) for c in CATEGORIES])
        names = sorted({t.item(r, 0).data(Qt.UserRole + 2) for r in range(t.rowCount()) if t.item(r, 0)})
        self.site_filter.set_rows([("All", "All")] + [(n, f"{n} ({site_counts.get(n, 0)})") for n in names])
        self.shown, self.adult_hidden = shown, adult_hidden
        q = getattr(self, "query_shown", "")
        self.tab.setText(f"{q} ({shown})" if q else "Results")
        if self.pending <= 0 and total:
            self._summary()

    def _summary(self):
        msg = f"{self.shown} results shown."
        if self.adult_hidden and self.win.lock.locked:
            msg += f" {self.adult_hidden} adult result(s) hidden — they need your PIN."
        elif self.adult_hidden:
            msg += f" {self.adult_hidden} adult result(s) hidden — pick “Adult” under Category to see them."
        if self.errors:
            msg += "  Problems — " + "  |  ".join(self.errors)
        self.status.setText(msg)

    def _failed(self, gen, src, e):
        if gen != self.gen:
            return
        self.errors.append(f"{src['name']}: {e}")
        self._done(gen)

    def _done(self, gen):
        self.pending -= 1
        if self.pending > 0:
            self.status.setText(f"{self.shown} results so far… ({self.pending} site(s) still searching)")
            return
        self.go.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.table.rowCount():
            self._summary()
        else:
            self.status.setText("No results." + ("  Problems — " + "  |  ".join(self.errors) if self.errors else ""))

    def _links(self) -> list[tuple[str, str]]:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [(self.table.item(r, 0).text(), self.table.item(r, 0).data(Qt.UserRole)) for r in rows]

    def stream(self, *_):
        items = self._links()
        if not items:
            self.status.setText("Select a result to stream first.")
            return
        self.win.stream_link(items[0][1], items[0][0])

    def download(self, *_):
        items = self._links()
        if not items:
            self.status.setText("Select one or more results first.")
            return
        for title, link in items:
            self.win.add_link(link, title)

    def _menu(self, pos):
        items = self._links()
        if not items:
            return
        m = QMenu(self)
        m.addAction("Download…", self.download)
        m.addAction("Stream", self.stream)
        m.addAction("Copy link", lambda: QGuiApplication.clipboard().setText("\n".join(l for _, l in items)))
        m.exec(self.table.viewport().mapToGlobal(pos))


class VpnDialog(QDialog):
    """Pick one of the VPNs found on this PC, see whether it is on, and switch it on or off."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("VPN")
        self.setMinimumWidth(540)
        intro = QLabel("Seedster looks for the VPNs installed on this PC. Pick yours to switch it on or off from here, and "
                       "the VPN: on / off light in the bottom bar shows whether one is connected. Seedster never sees your "
                       "VPN password; it only presses the VPN's own connect and disconnect.")
        intro.setWordWrap(True)
        self.combo = QComboBox()
        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        self.on_btn = QPushButton("Turn VPN on")
        self.on_btn.setObjectName("primary")
        self.off_btn = QPushButton("Turn VPN off")
        self.open_btn = QPushButton("Open its app")
        self.scan_btn = QPushButton("Scan again")
        self.guard = QCheckBox("Only download while my VPN is on (pause everything if it drops)")
        self.guard.setChecked(bool(win.cfg.get("vpn", {}).get("pause_on_drop")))
        self.guard_note = QLabel("This pauses your downloads the moment no VPN is connected and resumes them when it is back. "
                                 "It is a pause, not a firewall: for stronger protection use your VPN's own kill switch too.")
        self.guard_note.setObjectName("muted")
        self.guard_note.setWordWrap(True)
        row = QHBoxLayout()
        for b in (self.on_btn, self.off_btn, self.open_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.scan_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addWidget(QLabel("Your VPN"))
        lay.addWidget(self.combo)
        lay.addWidget(self.state)
        lay.addWidget(self.note)
        lay.addLayout(row)
        lay.addSpacing(6)
        lay.addWidget(self.guard)
        lay.addWidget(self.guard_note)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)
        self.on_btn.clicked.connect(lambda: self._switch(True))
        self.off_btn.clicked.connect(lambda: self._switch(False))
        self.open_btn.clicked.connect(self._open)
        self.scan_btn.clicked.connect(self._scan)
        self.combo.currentIndexChanged.connect(self._chosen)
        self.guard.toggled.connect(self._guard)
        self._fill()
        win.vpn_changed.connect(self._refresh)
        if not win.vpns:
            self._scan()
        self._refresh()

    def _fill(self):
        self.combo.blockSignals(True)
        self.combo.clear()
        for v in self.win.vpns:
            self.combo.addItem(v.name, v.id)
        want = self.win.cfg.get("vpn", {}).get("choice", "")
        i = self.combo.findData(want)
        self.combo.setCurrentIndex(i if i >= 0 else 0)
        self.combo.blockSignals(False)
        if not self.win.vpns:
            self.combo.addItem("No VPN found yet — press “Scan again”", "")

    def _current(self):
        return next((v for v in self.win.vpns if v.id == self.combo.currentData()), None)

    def _chosen(self, *_):
        v = self._current()
        if v:
            self.win.cfg.setdefault("vpn", {})["choice"] = v.id
            config.save(self.win.cfg)
        self._refresh()

    def _guard(self, on: bool):
        self.win.cfg.setdefault("vpn", {})["pause_on_drop"] = on
        config.save(self.win.cfg)
        self.win.vpn_refresh()

    def _refresh(self, *_):
        v = self._current()
        st = vpnmod.status()
        self.state.setText(("<b style='color:#3ddc84'>A VPN is connected</b> — " + ", ".join(st.names)) if st.on else
                           "<b style='color:#ff7b7b'>No VPN is connected</b> — your real address is visible to peers.")
        self.note.setText((v.note if v and not v.can_switch else "") or "")
        self.on_btn.setEnabled(bool(v and v.can_switch))
        self.off_btn.setEnabled(bool(v and v.can_switch))
        self.open_btn.setEnabled(bool(v and v.exe))

    def _scan(self):
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Scanning…")
        self.win.scan_vpns(self._scanned)

    def _scanned(self):
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Scan again")
        self._fill()
        self._refresh()

    def _switch(self, on: bool):
        v = self._current()
        if not v:
            return
        self.state.setText("Working…")
        self.win.switch_vpn(v, on)

    def _open(self):
        v = self._current()
        if v and not vpnmod.open_app(v):
            QMessageBox.information(self, "VPN", "Couldn't open that app.")


class ValueCombo(QComboBox):
    """A drop-down of ready-made choices for a number, with "Custom…" for anything else."""

    def __init__(self, options: list[tuple[str, float]], fmt, ask: tuple[str, str, float, float], cast=int):
        super().__init__()
        self._fmt, self._ask, self._cast = fmt, ask, cast
        for label, v in options:
            self.addItem(label, v)
        self.addItem("Custom…", None)
        self._last = 0
        self.activated.connect(self._picked)

    def _picked(self, i: int):
        if self.itemData(i) is not None:
            self._last = i
            return
        title, label, lo, hi = self._ask
        cur = self._cast(self.itemData(self._last) or 0)
        if self._cast is int:
            v, ok = QInputDialog.getInt(self, title, label, int(cur), int(lo), int(hi))
        else:
            v, ok = QInputDialog.getDouble(self, title, label, float(cur), lo, hi, 1)
        if ok:
            self.setValue(v)
        else:
            self.setCurrentIndex(self._last)

    def value(self):
        v = self.currentData()
        return self._cast(v if v is not None else 0)

    def setValue(self, v) -> None:
        v = self._cast(v)
        for i in range(self.count() - 1):
            if self.itemData(i) == v:
                self.setCurrentIndex(i)
                self._last = i
                return
        pos = 0
        while pos < self.count() - 1 and (self.itemData(pos) or 0) < v:
            pos += 1                       # keep the list in order; unlimited (0) stays first
        self.insertItem(max(pos, 1), self._fmt(v), v)
        self.setCurrentIndex(max(pos, 1))
        self._last = self.currentIndex()


def _speed_label(kib) -> str:
    return "No limit" if not kib else (f"{kib / 1024:g} MiB/s" if kib >= 1024 else f"{kib:g} KiB/s")


def speed_combo(unlimited: bool = True) -> ValueCombo:
    steps = [32, 64, 128, 256, 512, 1024, 2048, 5120, 10240, 20480, 51200, 102400]
    opts = ([("No limit", 0)] if unlimited else []) + [(_speed_label(k), k) for k in steps]
    return ValueCombo(opts, _speed_label, ("Speed limit", "KiB per second:", 1, 10_000_000))


def queue_combo() -> ValueCombo:
    return ValueCombo([("No limit", 0)] + [(f"{n} at a time", n) for n in (1, 2, 3, 4, 5, 6, 8, 10, 15, 20)],
                      lambda n: f"{n} at a time", ("Downloads at a time", "How many:", 1, 100))


def ratio_combo() -> ValueCombo:
    return ValueCombo([("Keep seeding", 0.0)] + [(f"Ratio {r:g}", r) for r in (0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0)],
                      lambda r: f"Ratio {r:g}", ("Stop seeding at ratio", "Ratio:", 0.1, 1000.0), float)


def minutes_label(m) -> str:
    return "No time limit" if not m else (f"{m // 60} h" if m % 60 == 0 and m >= 60 else f"{m} min")


def seedtime_combo() -> ValueCombo:
    return ValueCombo([("No time limit", 0)] + [(minutes_label(m), m) for m in (30, 60, 120, 240, 480, 720, 1440, 2880)],
                      minutes_label, ("Stop seeding after", "Minutes:", 1, 1_000_000))


def ask_pin(parent, title: str, text: str):
    pin, ok = QInputDialog.getText(parent, title, text, QLineEdit.Password)
    return pin.strip() if ok else None


class PinForm(QWidget):
    """Two password boxes (PIN and repeat) with the checks a new PIN needs."""

    def __init__(self):
        super().__init__()
        self.a, self.b = QLineEdit(), QLineEdit()
        for box, ph in ((self.a, "4 to 12 digits"), (self.b, "Type it again")):
            box.setEchoMode(QLineEdit.Password)
            box.setMaxLength(12)
            box.setPlaceholderText(ph)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("New PIN", self.a)
        form.addRow("Repeat PIN", self.b)

    def pin(self) -> tuple:
        """(pin, "") when fine, otherwise (None, what is wrong)."""
        a, b = self.a.text().strip(), self.b.text().strip()
        if not valid_pin(a):
            return None, "A PIN is 4 to 12 digits (numbers only)."
        if a != b:
            return None, "The two PINs don't match."
        return a, ""


class PinDialog(QDialog):
    def __init__(self, parent, title: str = "Set a PIN"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.form = PinForm()
        self.err = QLabel("")
        self.err.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Choose a PIN. You'll need it to see adult results.\nWrite it down: it can't be recovered."))
        lay.addWidget(self.form)
        lay.addWidget(self.err)
        lay.addWidget(bb)
        self.value = None

    def _ok(self):
        pin, why = self.form.pin()
        if pin is None:
            self.err.setText(why)
            return
        self.value = pin
        self.accept()


class SetupWizard(QDialog):
    """First-run tour of the choices people otherwise miss. Everything here is also in Settings."""
    STEPS = 8

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Welcome to Seedster")
        self.resize(660, 560)
        cfg, e = win.cfg, win.cfg["engine"]
        s = win.settings_page
        self.stack = QStackedWidget()

        def page(title, intro, *items):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setSpacing(12)
            lay.addWidget(page_title(title))
            if intro:
                lab = QLabel(intro)
                lab.setWordWrap(True)
                lab.setObjectName("muted")
                lay.addWidget(lab)
            for it in items:
                lay.addLayout(it) if hasattr(it, "addWidget") else lay.addWidget(it)
            lay.addStretch(1)
            self.stack.addWidget(w)
            return lay

        # 1 welcome
        hello = QLabel("Seedster searches torrent sites, downloads, and streams music and video while it downloads.\n\n"
                       "This takes about a minute and covers the choices people most often want to make: where files go, "
                       "how it looks, speed limits, which sites to search, chat, and an optional PIN lock for adult "
                       "results.\n\nEverything can be changed later in Settings, and you can run this again from "
                       "Help → Setup wizard.\n\nOnly search for and download content you have the right to share.")
        hello.setWordWrap(True)
        page("Welcome to Seedster", "", hello)
        # 2 folders
        self.folder = QLineEdit(s.folder.text())
        fb = QPushButton("Browse…")
        fb.clicked.connect(lambda: self._pick_folder(self.folder))
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(fb)
        self.locs = QListWidget()
        self.locs.setMaximumHeight(120)
        for i in range(s.locs.count()):
            self.locs.addItem(s.locs.item(i).text())
        addl, dell = QPushButton("Add another folder…"), QPushButton("Remove")
        addl.clicked.connect(self._add_loc)
        dell.clicked.connect(lambda: [self.locs.takeItem(self.locs.row(i)) for i in self.locs.selectedItems()])
        lrow = QHBoxLayout()
        lrow.addWidget(addl)
        lrow.addWidget(dell)
        lrow.addStretch(1)
        page("Where should downloads go?", "Your main folder is used by default. Add more if you keep music, movies "
             "and software in different places: you can pick one each time you download.",
             QLabel("Main download folder"), frow, QLabel("Other folders to choose from"), self.locs, lrow)
        # 3 look
        self.theme = QComboBox()
        self.theme.addItems(list(THEMES))
        self.theme.setCurrentText(cfg.get("theme", DEFAULT_THEME))
        self.theme.currentTextChanged.connect(s.theme.setCurrentText)      # applies live so you can see it
        self.visual = QCheckBox("Show the music visualizer on the play bar")
        self.visual.setChecked(bool(cfg.get("visualizer", True)))
        page("Pick a look", "The window changes as you choose.", QLabel("Theme"), self.theme, self.visual)
        # 4 speed
        self.down, self.up = speed_combo(), speed_combo()
        self.down.setValue(int(e.get("down_kib", 0)))
        self.up.setValue(int(e.get("up_kib", 0)))
        self.maxdl = queue_combo()
        self.maxdl.setValue(int(e.get("max_downloads", 5)))
        self.ratio, self.seedmin = ratio_combo(), seedtime_combo()
        self.ratio.setValue(float(e.get("seed_ratio", 0)))
        self.seedmin.setValue(int(e.get("seed_minutes", 0)))
        self.altdown, self.altup = speed_combo(False), speed_combo(False)
        self.altdown.setValue(int(e.get("alt_down_kib", 50)))
        self.altup.setValue(int(e.get("alt_up_kib", 10)))
        sf = QFormLayout()
        sf.setVerticalSpacing(10)
        for lab, w in (("Max download speed", self.down), ("Max upload speed", self.up),
                       ("Downloads at a time", self.maxdl), ("Stop seeding at ratio", self.ratio),
                       ("Stop seeding after", self.seedmin), ("Alt speed: download", self.altdown),
                       ("Alt speed: upload", self.altup)):
            sf.addRow(lab, w)
        page("Speed and queue", "Limits keep Seedster from using all of your connection. The rest of your "
             "downloads wait in a queue. “Alt speed” is a slower mode you switch on from the status bar.", sf)
        # 5 sites
        self.sites = QListWidget()
        self.sites.setObjectName("sitepick")
        self._site_entries = [c for c in CATALOG if not is_added(cfg["sources"], c)]
        for c in self._site_entries:
            it = QListWidgetItem(f"{c['name']} — {c['blurb']}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.sites.addItem(it)
        note = "" if self._site_entries else "All the popular sites are already added."
        page("Which sites should I search?", "Ticked sites are added to your search. You can add more any time under "
             "Tools → Browse popular sites." + (f"\n{note}" if note else ""), self.sites)
        # 6 chat
        self.nick = QLineEdit(cfg.get("chat", {}).get("nick", ""))
        self.nick.setMaxLength(chatmod.MAX_NICK)
        self.nick.setPlaceholderText("Pick a nickname")
        self.join = QCheckBox("Join the global chat now")
        self.join.setChecked(bool(cfg.get("chat", {}).get("joined", False)))
        page("Global chat", "A public room for everyone using Seedster, with no server. It isn't moderated or private, "
             "so don't share personal details. Joining shares your address with the BitTorrent network, just like "
             "downloading does. It's fine to skip this.", QLabel("Nickname"), self.nick, self.join)
        # 7 adult lock
        self.lock_on = QCheckBox("Hide adult results behind a PIN")
        self.pinform = PinForm()
        already = win.lock.enabled
        self.lock_on.setChecked(False)
        self.pinform.setEnabled(False)
        self.lock_on.toggled.connect(self.pinform.setEnabled)
        if already:
            self.lock_on.setVisible(False)
            self.pinform.setVisible(False)
        why = QLabel("A PIN is already set. Change or remove it in Settings." if already else "")
        why.setWordWrap(True)
        page("Adult content lock", "Adult results are already kept out of normal searches. A PIN also stops anyone "
             "else on this PC from turning them on: it asks for the PIN each time Seedster starts and you open the "
             "Adult category. Write the PIN down; it can't be recovered. It's a household lock, not strong security.",
             self.lock_on, self.pinform, why)
        # 8 finish
        dflt = QPushButton("Make Seedster my default torrent app…")
        dflt.clicked.connect(s._default_app)
        fin = QLabel("That's everything. Tips:\n• Paste a magnet link into the search box, or press Ctrl+L.\n"
                     "• Double-click a download to open its folder.\n• Right-click a download for queue, speed "
                     "limit, details and more.")
        fin.setWordWrap(True)
        self.err = QLabel("")
        self.err.setWordWrap(True)
        page("All set", "", fin, dflt, self.err)

        self.step = QLabel("")
        self.step.setObjectName("muted")
        self.skip = QPushButton("Skip setup")
        self.back = QPushButton("Back")
        self.next = QPushButton("Next")
        self.next.setObjectName("primary")
        self.skip.clicked.connect(self._skip)
        self.back.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        row = QHBoxLayout()
        row.addWidget(self.skip)
        row.addWidget(self.step, 1, Qt.AlignCenter)
        row.addWidget(self.back)
        row.addWidget(self.next)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.addWidget(self.stack, 1)
        lay.addLayout(row)
        self._show(0)

    def _pick_folder(self, edit: QLineEdit):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", edit.text())
        if d:
            edit.setText(d)

    def _add_loc(self):
        d = QFileDialog.getExistingDirectory(self, "Add a download folder", self.folder.text())
        if d and not any(self.locs.item(i).text().lower() == d.lower() for i in range(self.locs.count())):
            self.locs.addItem(d)

    def _show(self, i: int):
        self.stack.setCurrentIndex(i)
        self.step.setText(f"Step {i + 1} of {self.STEPS}")
        self.back.setEnabled(i > 0)
        self.next.setText("Finish" if i == self.STEPS - 1 else "Next")

    def _go(self, d: int):
        i = self.stack.currentIndex()
        if d > 0 and i == 6 and self.lock_on.isChecked() and not self.win.lock.enabled:
            pin, why = self.pinform.pin()
            if pin is None:
                QMessageBox.warning(self, "Adult content lock", why + "\nUntick the box to skip the lock.")
                return
        if d > 0 and i == self.STEPS - 1:
            self._finish()
            return
        self._show(min(max(i + d, 0), self.STEPS - 1))

    def _skip(self):
        self.win.cfg["setup_done"] = __version__
        config.save(self.win.cfg)
        self.reject()

    def closeEvent(self, ev):
        if not self.win.cfg.get("setup_done"):
            self.win.cfg["setup_done"] = __version__
            config.save(self.win.cfg)
        super().closeEvent(ev)

    def _finish(self):
        win, s = self.win, self.win.settings_page
        s.folder.setText(self.folder.text().strip())
        s.locs.clear()
        for i in range(self.locs.count()):
            s.locs.addItem(self.locs.item(i).text())
        s.visual.setChecked(self.visual.isChecked())
        for mine, theirs in ((self.down, s.down), (self.up, s.up), (self.maxdl, s.maxdl), (self.ratio, s.ratio),
                             (self.seedmin, s.seedmin), (self.altdown, s.altdown), (self.altup, s.altup)):
            theirs.setValue(mine.value())
        s.save()
        added = []
        for k, c in enumerate(self._site_entries):
            if self.sites.item(k).checkState() == Qt.Checked and not is_added(win.cfg["sources"], c):
                src = catalog_cfg(c)
                win.cfg["sources"].append(src)
                added.append(src)
        if added:
            win.sources_changed()
        nick = chatmod.clean(self.nick.text(), chatmod.MAX_NICK)
        if nick:
            win.chat_page.nick.setText(nick)
            win.cfg["chat"]["nick"] = nick
            if self.join.isChecked() and not win.chat_page.timer.isActive():
                win.chat_page._toggle_join()
        if self.lock_on.isChecked() and not self.win.lock.enabled:
            pin, _ = self.pinform.pin()
            if pin:
                win.lock.set_pin(pin)
                win.search_page.apply_filter()
                win.settings_page.lock_ui()
        win.cfg["setup_done"] = __version__
        config.save(win.cfg)
        self.accept()


class DetailsDialog(QDialog):
    """Everything about one download: general facts, its files (with priorities), peers and trackers."""
    PRIOS = (("Skip", 0), ("Normal", 4), ("High", 6), ("Maximum", 7))

    def __init__(self, win: "MainWindow", tid: str):
        super().__init__(win)
        self.win, self.tid = win, tid
        self.setWindowTitle("Download details")
        self.resize(820, 560)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.tabs = QTabWidget()
        # general
        self.gen = QLabel()
        self.gen.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.gen.setWordWrap(True)
        self.gen.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        gen_page = QWidget()
        QVBoxLayout(gen_page).addWidget(self.gen)
        # files
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["Name", "Size", "Done", "Priority"])
        self.files.setRootIsDecorated(False)
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._file_menu)
        self.files.setColumnWidth(0, 430)
        self.files.setToolTip("Right-click to skip a file or give it a higher priority")
        # peers
        self.peers = make_table(["Address", "Client", "Progress", "Down", "Up"], 26)
        self.peers.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        # trackers
        self.trk = make_table(["Tracker", "Status", "Seeds"], 26)
        self.trk.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.trk.setColumnWidth(1, 260)
        add = QPushButton("Add tracker…")
        add.clicked.connect(self._add_tracker)
        trk_page = QWidget()
        tl = QVBoxLayout(trk_page)
        tl.addWidget(self.trk, 1)
        tl.addWidget(add, 0, Qt.AlignLeft)
        for w, name in ((gen_page, "General"), (self.files, "Files"), (self.peers, "Peers"), (trk_page, "Trackers")):
            self.tabs.addTab(w, name)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self._file_sig = None
        self.refresh()

    def _stat(self):
        return next((s for s in self.win.engine.statuses() if s["id"] == self.tid), None)

    def refresh(self):
        s = self._stat()
        if not s:
            self.close()
            return
        self.setWindowTitle(f"Details: {s['name']}")
        lim = lambda v: "no limit" if not v else fmt_speed(v)
        self.gen.setText(
            f"<h3>{s['name']}</h3>"
            f"<p><b>Status:</b> {s['state']}{' (forced)' if s['forced'] else ''}<br>"
            f"<b>Progress:</b> {s['progress'] * 100:.1f}%  ({fmt_size(s['done'])} of {fmt_size(s['size'])})<br>"
            f"<b>Speed:</b> ↓ {fmt_speed(s['down'])}   ↑ {fmt_speed(s['up'])}<br>"
            f"<b>Seeds / peers:</b> {s['seeds']} / {s['peers']}<br>"
            f"<b>Share ratio:</b> {s['ratio']:.2f}<br>"
            f"<b>Limits:</b> down {lim(s['limit_down'])}, up {lim(s['limit_up'])}<br>"
            f"<b>Queue position:</b> {s['queue'] + 1 if s['queue'] >= 0 else '—'}<br>"
            f"<b>In order (sequential):</b> {'yes' if s['sequential'] else 'no'}<br>"
            f"<b>Saved in:</b> {s['save_path']}</p>")
        tab = self.tabs.currentIndex()
        if tab == 1:
            self._fill_files()
        elif tab == 2:
            peers = sorted(self.win.engine.peers_info(self.tid), key=lambda p: -p["down"])
            self.peers.setRowCount(len(peers))
            for r, p in enumerate(peers):
                for c, v in enumerate((p["ip"], p["client"], f"{p['progress'] * 100:.0f}%", fmt_speed(p["down"]),
                                       fmt_speed(p["up"]))):
                    self.peers.setItem(r, c, QTableWidgetItem(v))
        elif tab == 3:
            trs = self.win.engine.trackers_info(self.tid)
            self.trk.setRowCount(len(trs))
            for r, t in enumerate(trs):
                status = t["message"] or ("not contacted yet" if not t["fails"] else f"{t['fails']} failures")
                for c, v in enumerate((t["url"], status, str(t["seeds"]) if t["seeds"] >= 0 else "—")):
                    self.trk.setItem(r, c, QTableWidgetItem(v))

    def _fill_files(self):
        files = self.win.engine.files_info(self.tid)
        names = {p: n for n, p in self.PRIOS}
        sel = {self.files.itemFromIndex(i).data(0, Qt.UserRole) for i in self.files.selectedIndexes()}
        sig = tuple(f["index"] for f in files)
        if sig != self._file_sig:
            self.files.clear()
            for f in files:
                it = QTreeWidgetItem([f["path"], "", "", ""])
                it.setData(0, Qt.UserRole, f["index"])
                self.files.addTopLevelItem(it)
            self._file_sig = sig
        for k, f in enumerate(files):
            it = self.files.topLevelItem(k)
            it.setText(1, fmt_size(f["size"]))
            it.setText(2, f"{(f['done'] / f['size'] * 100 if f['size'] else 100):.0f}%")
            it.setText(3, names.get(f["priority"], str(f["priority"])))

    def _file_menu(self, pos):
        idx = [self.files.itemFromIndex(i).data(0, Qt.UserRole) for i in self.files.selectionModel().selectedRows()]
        if not idx:
            return
        m = QMenu(self)
        for label, prio in self.PRIOS:
            m.addAction(label, lambda _=False, p=prio: (self.win.engine.set_file_priority(self.tid, idx, p), self._fill_files()))
        m.exec(self.files.viewport().mapToGlobal(pos))

    def _add_tracker(self):
        url, ok = QInputDialog.getText(self, "Add tracker", "Tracker address (udp:// or http://):")
        if ok and url.strip():
            self.win.engine.add_tracker(self.tid, url)
            self.refresh()


class DownloadsPage(QWidget):
    COLS = ["Name", "Size", "Progress", "Down", "Up", "Seeds / Peers", "ETA", "Status", "Queue", "Ratio"]

    def __init__(self, win: "MainWindow", compact: bool = False):
        super().__init__()
        self.win = win
        self.compact = compact
        win.download_views.append(self)
        self.rows: dict[str, int] = {}
        self.expanded: set[str] = set()
        self.table = make_table(self.COLS, 24 if compact else 34)
        self.table.setItemDelegateForColumn(2, ProgressDelegate(self.table))
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 90), (2, 170), (3, 90), (4, 90), (5, 110), (6, 80), (7, 150), (8, 60), (9, 60)):
            self.table.setColumnWidth(c, w)
            h.setSectionResizeMode(c, QHeaderView.Interactive)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.clicked.connect(self._clicked)            # the ▸ arrow opens the list of files inside
        self.table.doubleClicked.connect(self._double_clicked)   # double-click a download to open it, a song to play it
        QShortcut(QKeySequence.Delete, self.table, activated=self._remove_ask, context=Qt.WidgetShortcut)
        self.empty = QLabel("Nothing downloading yet. Search for something, or add a magnet link."
                            if not compact else "Downloads appear here.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)

        def btn(text, fn, primary=False):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if primary:
                b.setObjectName("primary")
            return b

        def tool(text, kind, fn):
            b = QToolButton()
            b.setObjectName("action")
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setIconSize(QSize(26, 26))
            b.clicked.connect(fn)
            self._tools.append((b, kind))
            return b

        self._tools: list[tuple[QToolButton, str]] = []
        lay = QVBoxLayout(self)
        if compact:
            h = self.table.horizontalHeader()
            h.moveSection(7, 2)            # Name, Size, Status, Progress, Speed, Time
            for hidden in (4, 5, 8, 9):
                self.table.setColumnHidden(hidden, True)
            self.table.horizontalHeaderItem(3).setText("Speed")
            self.table.horizontalHeaderItem(6).setText("Time")
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            title = QLabel("Downloads")
            title.setObjectName("filterlabel")
            lay.addWidget(title)
            lay.addWidget(self.table, 1)
            lay.addWidget(self.empty)
            bar = QHBoxLayout()
            bar.addStretch(1)
            for text, kind, fn in (("Play songs", "playsongs", self._play),
                                   ("Pause", "pause", lambda: self._each(self.win.engine.pause)),
                                   ("Resume", "resume", lambda: self._each(self.win.engine.resume)),
                                   ("Launch", "launch", self._launch),
                                   ("Explore", "folder", self._open_folder),
                                   ("Remove", "clear", self._remove_ask),
                                   ("Clear Inactive", "clear", self._clear_inactive)):
                bar.addWidget(tool(text, kind, fn))
            bar.addStretch(1)
            lay.addLayout(bar)
        else:
            bar = QHBoxLayout()
            bar.addWidget(btn("Add link…", self.win.add_link_dialog, True))
            bar.addWidget(btn("Add .torrent…", self.win.add_file_dialog))
            play = btn("▶  Play songs / video", self._play, True)
            play.setToolTip("Pick a download below, then press this to see the songs or videos inside and play them here")
            bar.addWidget(play)
            bar.addStretch(1)
            bar.addWidget(btn("Details…", self._details))
            bar.addWidget(btn("▲", lambda: self._queue("up")))
            bar.addWidget(btn("▼", lambda: self._queue("down")))
            bar.addWidget(btn("Force start", lambda: self._each(self.win.engine.force_start)))
            bar.addWidget(btn("Pause", lambda: self._each(self.win.engine.pause)))
            bar.addWidget(btn("Resume", lambda: self._each(self.win.engine.resume)))
            bar.addWidget(btn("Remove", self._remove_ask))
            bar.itemAt(bar.count() - 7).widget().setToolTip("Peers, trackers and the files inside")
            bar.itemAt(bar.count() - 6).widget().setToolTip("Move up the download queue")
            bar.itemAt(bar.count() - 5).widget().setToolTip("Move down the download queue")
            bar.itemAt(bar.count() - 4).widget().setToolTip("Start now, ignoring the queue limit")
            all_row = QHBoxLayout()                        # a second row, so no button is squeezed on a narrow window
            all_row.addStretch(1)
            all_row.addWidget(btn("Pause all", self.win.pause_all))
            all_row.addWidget(btn("Resume all", self.win.resume_all))
            lay.setContentsMargins(20, 18, 20, 14)
            lay.addWidget(page_title("Downloads"))
            hint = QLabel("To play: click ▸ next to a download to see its songs, then double-click one. Or select it and press “▶ Play songs / video”.")
            lay.addWidget(hint)
            lay.addLayout(bar)
            lay.addLayout(all_row)
            lay.addWidget(self.table, 1)
            lay.addWidget(self.empty)
        self.refresh_icons()

    def refresh_icons(self):
        app = QApplication.instance()
        text, acc = app.property("wl_text") or "#ccc", app.property("wl_accent") or "#a6e22e"
        for b, kind in self._tools:
            b.setIcon(make_icon(kind, text, acc))

    def _launch(self):
        ids = self.selected_ids()[:1]
        for s in self.win.engine.statuses():
            if s["id"] in ids:
                target = os.path.join(s["save_path"], s["name"])
                QDesktopServices.openUrl(QUrl.fromLocalFile(target if os.path.exists(target) else s["save_path"]))

    def _clear_inactive(self):
        """Take finished downloads off the list (their files stay on disk)."""
        for s in self.win.engine.statuses():
            if s["progress"] >= 1.0:
                self.win.engine.remove(s["id"], False)
        self.win.tick()

    # -- files inside a download (the little ▸ / ▾ drop-down)
    ARROW_W = 26

    def _file_tag(self, row: int):
        it = self.table.item(row, 0)
        tag = it.data(Qt.UserRole + 1) if it else None
        return tag if isinstance(tag, tuple) else None

    def _reindex(self):
        t = self.table
        self.rows = {t.item(r, 0).data(Qt.UserRole): r for r in range(t.rowCount())
                     if isinstance(t.item(r, 0).data(Qt.UserRole), str)}

    def _collapse(self, tid: str):
        r = self.rows.get(tid)
        if r is None:
            return
        while r + 1 < self.table.rowCount() and self._file_tag(r + 1):
            self.table.removeRow(r + 1)

    @staticmethod
    def _is_media(path: str) -> bool:
        return path.lower().endswith(AUDIO_EXT + VIDEO_EXT)

    def _expand(self, tid: str):
        t = self.table
        r = self.rows.get(tid)
        if r is None:
            return
        files = [f for f in self.win.engine.files_info(tid)]
        muted = QBrush(QColor(QApplication.instance().property("wl_muted") or "#888"))
        if not files:
            files = [None]
        for k, f in enumerate(files):
            row = r + 1 + k
            t.insertRow(row)
            for c in range(10):
                t.setItem(row, c, QTableWidgetItem())
            name = t.item(row, 0)
            if f is None:
                name.setText("      (the file list isn't available yet)")
                name.setData(Qt.UserRole + 1, ("none", tid, -1))
                name.setForeground(muted)
                continue
            parts = f["path"].replace("\\", "/").split("/")
            shown = "/".join(parts[1:]) if len(parts) > 1 else parts[0]
            media = self._is_media(f["path"])
            name.setText(("      ♪  " if media else "         ") + shown)
            name.setToolTip("Double-click to play" if media else "Double-click to show it in its folder")
            name.setData(Qt.UserRole + 1, ("file", tid, f["index"]))
            if not media:
                name.setForeground(muted)
            self._fill_file_row(row, f)

    def _fill_file_row(self, row: int, f: dict):
        t = self.table
        frac = (f["done"] / f["size"]) if f["size"] else 1.0
        t.item(row, 1).setText(fmt_size(f["size"]))
        t.item(row, 2).setData(Qt.UserRole, frac)
        t.item(row, 7).setText("Ready" if frac >= 0.999 else ("Skipped" if f["priority"] == 0 else f"{frac * 100:.0f}%"))

    def _toggle(self, tid: str):
        if tid in self.expanded:
            self.expanded.discard(tid)
            self._collapse(tid)
        else:
            self.expanded.add(tid)
            self._expand(tid)
        self._reindex()
        self._label_arrows()

    def _label_arrows(self):
        for tid, r in self.rows.items():
            it = self.table.item(r, 0)
            base = it.data(Qt.UserRole + 2) or ""
            it.setText(("▾  " if tid in self.expanded else "▸  ") + base)

    def _refresh_children(self):
        for tid in list(self.expanded):
            r = self.rows.get(tid)
            if r is None:
                continue
            files = self.win.engine.files_info(tid)
            kids = []
            k = r + 1
            while k < self.table.rowCount() and self._file_tag(k):
                kids.append(k)
                k += 1
            ids = [self._file_tag(k)[2] for k in kids]
            if ids != ([f["index"] for f in files] or [-1]):
                self._collapse(tid)
                self._expand(tid)
                self._reindex()
                continue
            for k, f in zip(kids, files):
                self._fill_file_row(k, f)

    def _clicked(self, index):
        r = index.row()
        if index.column() != 0 or self._file_tag(r):
            return
        vr = self.table.visualRect(index)
        x = self.table.viewport().mapFromGlobal(QCursor.pos()).x() - vr.left()
        tid = self.table.item(r, 0).data(Qt.UserRole)
        if x < self.ARROW_W and isinstance(tid, str):
            self._toggle(tid)

    def _double_clicked(self, index):
        r = index.row()
        tag = self._file_tag(r)
        if tag is None:
            vr = self.table.visualRect(self.table.model().index(r, 0))
            x = self.table.viewport().mapFromGlobal(QCursor.pos()).x() - vr.left()
            tid = self.table.item(r, 0).data(Qt.UserRole)
            if x >= self.ARROW_W and isinstance(tid, str):
                self._toggle(tid)
            return
        kind, tid, idx = tag
        if kind == "file":
            self._play_file(tid, idx)

    def _status_of(self, tid: str):
        return next((s for s in self.win.engine.statuses() if s["id"] == tid), None)

    def _play_file(self, tid: str, idx: int):
        """Play this song or video and, like an album, the ones after it."""
        st = self._status_of(tid)
        files = self.win.engine.files_info(tid)
        chosen = next((f for f in files if f["index"] == idx), None)
        if not st or not chosen:
            return
        if not self._is_media(chosen["path"]):
            return self._reveal(os.path.join(st["save_path"], chosen["path"]))
        pool = playable_pool(files)
        order = [f["index"] for f in pool]
        queue = pool[order.index(idx):] if idx in order else [chosen]
        self.win.play_download_files(tid, st["name"], st["save_path"], queue, pool or queue)

    def _reveal(self, target: str):
        target = os.path.normpath(target)
        if os.name == "nt" and os.path.exists(target):
            import subprocess
            subprocess.Popen(f'explorer /select,"{target}"')    # quoted by hand: see _open_folder
        elif os.path.isdir(os.path.dirname(target)):
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(target)))
        else:
            self.win.statusBar().showMessage("That file isn't downloaded yet.", 5000)

    def selected_ids(self) -> list[str]:
        out = []
        for r in sorted({i.row() for i in self.table.selectedItems()}):
            it = self.table.item(r, 0)
            tag = self._file_tag(r)
            tid = tag[1] if tag else it.data(Qt.UserRole)
            if isinstance(tid, str) and tid not in out:
                out.append(tid)
        return out

    def _each(self, fn):
        for tid in self.selected_ids():
            fn(tid)

    def _remove_ask(self):
        """Remove with a tick box for the downloaded data (ticked by default if it isn't finished)."""
        ids = self.selected_ids()
        if not ids:
            return
        stat = {s["id"]: s for s in self.win.engine.statuses()}
        unfinished = any(stat[i]["progress"] < 1.0 for i in ids if i in stat)
        box = QMessageBox(self)
        box.setWindowTitle("Remove download")
        box.setIcon(QMessageBox.Question)
        box.setText(f"Remove {len(ids)} download(s) from Seedster?")
        cb = QCheckBox("Also delete the downloaded data from my disk")
        cb.setChecked(unfinished)
        box.setCheckBox(cb)
        box.setInformativeText("The data of an unfinished download is partial and usually not useful."
                               if unfinished else "The finished files stay on disk unless you tick the box.")
        remove = box.addButton("Remove", QMessageBox.AcceptRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is remove:
            self._remove(cb.isChecked(), ask=False)

    def _remove(self, delete_files: bool, ask: bool = True):
        ids = self.selected_ids()
        if not ids:
            return
        if delete_files and ask:
            ok = QMessageBox.question(self, "Delete files",
                                      f"Remove {len(ids)} download(s) and delete the downloaded files?")
            if ok != QMessageBox.Yes:
                return
        for tid in ids:
            self.win.engine.remove(tid, delete_files)
        self.update_rows(self.win.engine.statuses())

    def _queue(self, where: str):
        ids = self.selected_ids()
        for tid in (reversed(ids) if where in ("top", "down") else ids):
            self.win.engine.move_in_queue(tid, where)
        self.win.tick()

    def _details(self):
        for tid in self.selected_ids()[:1]:
            self.win.show_details(tid)

    def _limits(self):
        ids = self.selected_ids()
        if not ids:
            return
        cur = next((s for s in self.win.engine.statuses() if s["id"] == ids[0]), None)
        d = QDialog(self)
        d.setWindowTitle("Speed limits for this download")
        form = QFormLayout(d)
        dn, up = speed_combo(), speed_combo()
        dn.setValue(max(0, cur["limit_down"] // 1024 if cur else 0))
        up.setValue(max(0, cur["limit_up"] // 1024 if cur else 0))
        form.addRow("Download", dn)
        form.addRow("Upload", up)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        form.addRow(bb)
        if d.exec() == QDialog.Accepted:
            for tid in ids:
                self.win.engine.set_limits(tid, dn.value(), up.value())

    def _set_location(self):
        ids = self.selected_ids()
        stat = {s["id"]: s for s in self.win.engine.statuses()}
        if not ids or ids[0] not in stat:
            return
        d = QFileDialog.getExistingDirectory(self, "Move the files to", stat[ids[0]]["save_path"])
        if d:
            for tid in ids:
                self.win.engine.set_location(tid, d)
            self.win.remember_folder(d)

    def _play(self):
        """Show the songs or videos inside the selected download and play them in Seedster."""
        ids = self.selected_ids()
        if not ids:
            self.win.statusBar().showMessage("Click a download first, then press Play.", 5000)
            return
        self.win.stream_selected_download(ids[0])

    def _menu(self, pos):
        ids = self.selected_ids()
        if not ids:
            return
        m = QMenu(self)
        tag = self._file_tag(self.table.rowAt(pos.y()))
        if tag and tag[0] == "file":
            fpath = next((f["path"] for f in self.win.engine.files_info(tag[1]) if f["index"] == tag[2]), "")
            if self._is_media(fpath):
                m.addAction("▶  Play this (and the ones after it)", lambda: self._play_file(tag[1], tag[2]))
            m.addAction("Show this file in its folder", lambda: self._reveal(os.path.join(
                (self._status_of(tag[1]) or {"save_path": ""})["save_path"], fpath)))
            m.addSeparator()
        m.addAction("Details…", self._details)
        m.addSeparator()
        m.addAction("▶  Play / choose songs…", self._play)
        temp = [s for s in self.win.engine.statuses() if s["id"] in ids and s.get("temp")]
        if temp:
            m.addAction("Keep this download (save it)", lambda: [self.win.engine.keep_stream(s["id"]) for s in temp])
            m.addAction("Stop streaming and delete", lambda: self._remove(True, ask=False))
        m.addSeparator()
        m.addAction("Pause", lambda: self._each(self.win.engine.pause))
        m.addAction("Resume", lambda: self._each(self.win.engine.resume))
        m.addAction("Force start (ignore the queue)", lambda: self._each(self.win.engine.force_start))
        qm = m.addMenu("Queue position")
        for label, where in (("Move to top", "top"), ("Move up", "up"), ("Move down", "down"), ("Move to bottom", "bottom")):
            qm.addAction(label, lambda _=False, w=where: self._queue(w))
        m.addSeparator()
        seq = m.addAction("Download in order (sequential)")
        seq.setCheckable(True)
        first = next((s for s in self.win.engine.statuses() if s["id"] == ids[0]), None)
        seq.setChecked(bool(first and first["sequential"]))
        seq.triggered.connect(lambda on: self._each(lambda t: self.win.engine.set_sequential(t, on)))
        m.addAction("Limit speed…", self._limits)
        m.addAction("Force recheck", lambda: self._each(self.win.engine.recheck))
        m.addAction("Force reannounce", lambda: self._each(self.win.engine.reannounce))
        m.addAction("Set location…", self._set_location)
        m.addSeparator()
        m.addAction("Open folder", self._open_folder)
        m.addAction("Copy magnet link", lambda: QGuiApplication.clipboard().setText(
            "\n".join(self.win.engine.magnet(t) for t in ids)))
        m.addSeparator()
        m.addAction("Remove…", self._remove_ask)
        m.addAction("Remove and delete files", lambda: self._remove(True))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _open_folder(self):
        """Open the folder and, where the file or folder exists, have Explorer highlight it."""
        for tid in self.selected_ids()[:1]:
            for s in self.win.engine.statuses():
                if s["id"] != tid:
                    continue
                target = os.path.normpath(os.path.join(s["save_path"], s["name"]))
                folder = os.path.normpath(s["save_path"])
                if os.name == "nt" and os.path.exists(target):
                    import subprocess
                    # One string, quoted by hand: a list makes Python wrap the whole "/select,path" in quotes,
                    # which Explorer doesn't understand, so it falls back to opening Documents.
                    subprocess.Popen(f'explorer /select,"{target}"')
                elif os.path.isdir(folder):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
                else:
                    self.win.statusBar().showMessage(f"The folder {folder} doesn't exist yet.", 6000)

    def update_rows(self, statuses: list[dict]):
        t = self.table
        ids = {s["id"] for s in statuses}
        for tid in [i for i in self.rows if i not in ids]:
            self.expanded.discard(tid)
            self._collapse(tid)
            self._reindex()
            if tid in self.rows:
                t.removeRow(self.rows[tid])
            self._reindex()
        self._reindex()
        for s in statuses:
            row = self.rows.get(s["id"])
            if row is None:
                row = t.rowCount()
                t.insertRow(row)
                self.rows[s["id"]] = row
                name = QTableWidgetItem()
                name.setData(Qt.UserRole, s["id"])
                t.setItem(row, 0, name)
                for c in range(1, 10):
                    t.setItem(row, c, QTableWidgetItem())
            t.item(row, 0).setData(Qt.UserRole + 2, s["name"])
            t.item(row, 0).setText(("▾  " if s["id"] in self.expanded else "▸  ") + s["name"])
            t.item(row, 0).setToolTip((s["error"] or s["name"]) + "\nClick ▸ (or double-click) to see the files inside")
            t.item(row, 1).setText(fmt_size(s["size"]) if s["has_meta"] else "—")
            t.item(row, 2).setData(Qt.UserRole, s["progress"])
            t.item(row, 3).setText(fmt_speed(s["down"]))
            t.item(row, 4).setText(fmt_speed(s["up"]))
            t.item(row, 5).setText(f"{s['seeds']} / {s['peers']}")
            t.item(row, 6).setText(fmt_eta(s["eta"]))
            t.item(row, 7).setText(("Forced · " if s["forced"] and s["state"] != "Seeding" else "") + s["state"])
            t.item(row, 8).setText(str(s["queue"] + 1) if s["queue"] >= 0 and s["progress"] < 1 else "—")
            t.item(row, 9).setText(f"{s['ratio']:.2f}" if s["ratio"] else "—")
        self._reindex()
        self._refresh_children()
        self.empty.setVisible(t.rowCount() == 0)
        t.viewport().update()


class SourcesPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.table = make_table(["Site", "Kind", "Search URL"])
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(1, 190)
        self.table.itemChanged.connect(self._toggled)
        self.table.doubleClicked.connect(self.edit)
        self.note = QLabel(
            "These are the sites Seedster searches. Tick a site to include it. The Internet Archive is "
            "built in. Click “Add site” to add your own: paste a search URL and press Test. Only search "
            "for and download content you have the right to share.")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        self.msg = QLabel("")
        self.msg.setObjectName("muted")
        self.msg.setWordWrap(True)

        def btn(text, fn, primary=False):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if primary:
                b.setObjectName("primary")
            return b

        bar = QHBoxLayout()
        bar.addWidget(btn("Browse popular sites…", self.win.open_catalog, True))
        bar.addWidget(btn("Add your own…", self.add))
        bar.addWidget(btn("Edit…", self.edit))
        bar.addWidget(btn("Test", self.test))
        bar.addStretch(1)
        bar.addWidget(btn("Remove", self.remove))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.addWidget(page_title("Sites"))
        lay.addWidget(self.note)
        lay.addLayout(bar)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.msg)
        self.reload()

    def reload(self):
        t = self.table
        t.blockSignals(True)
        t.setRowCount(0)
        for s in self.win.cfg["sources"]:
            row = t.rowCount()
            t.insertRow(row)
            name = QTableWidgetItem(s["name"] + ("  (built in)" if s.get("builtin") else ""))
            name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            name.setCheckState(Qt.Checked if s.get("enabled", True) else Qt.Unchecked)
            name.setData(Qt.UserRole, s["id"])
            t.setItem(row, 0, name)
            t.setItem(row, 1, QTableWidgetItem(TYPE_LABELS.get(s["type"], s["type"])))
            t.setItem(row, 2, QTableWidgetItem(s.get("url") or "https://archive.org/advancedsearch.php"))
        t.blockSignals(False)

    def _current(self) -> dict | None:
        r = self.table.currentRow()
        if r < 0:
            return None
        sid = self.table.item(r, 0).data(Qt.UserRole)
        return next((s for s in self.win.cfg["sources"] if s["id"] == sid), None)

    def _changed(self):
        config.save(self.win.cfg)
        self.reload()
        self.win.search_page.refresh_scope()

    def _toggled(self, item):
        if item.column() != 0:
            return
        sid = item.data(Qt.UserRole)
        for s in self.win.cfg["sources"]:
            if s["id"] == sid:
                s["enabled"] = item.checkState() == Qt.Checked
        config.save(self.win.cfg)
        self.win.search_page.refresh_scope()

    def add(self):
        d = SourceDialog(self)
        if d.exec():
            self.win.cfg["sources"].append(d.result_source())
            self._changed()

    def edit(self, *_):
        s = self._current()
        if not s:
            return
        if s.get("builtin"):
            self.msg.setText("The built-in site can be switched on or off, but not edited.")
            return
        d = SourceDialog(self, s)
        if d.exec():
            self.win.cfg["sources"][self.win.cfg["sources"].index(s)] = d.result_source()
            self._changed()

    def remove(self):
        s = self._current()
        if not s:
            return
        if s.get("builtin"):
            self.msg.setText("The built-in site can't be removed — untick it to switch it off.")
            return
        if QMessageBox.question(self, "Remove site", f"Remove “{s['name']}”?") == QMessageBox.Yes:
            self.win.cfg["sources"].remove(s)
            self._changed()

    def test(self):
        s = self._current()
        if not s:
            return
        self.msg.setText(f"Testing {s['name']}…")
        background(lambda: make_source(s).search("linux", 5),
                   ok=lambda r: self.msg.setText(f"{s['name']}: OK, {len(r)} result(s)."),
                   err=lambda e: self.msg.setText(f"{s['name']}: failed — {e}"))


class SettingsPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        e = win.cfg["engine"]
        self.folder = QLineEdit(e.get("save_path") or config.default_save_path())
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(int(e.get("port", 6881)))
        self.dht = QCheckBox("Use DHT (finds more peers, needed for magnet links without trackers)")
        self.dht.setChecked(bool(e.get("dht", True)))
        self.down = speed_combo()
        self.down.setValue(int(e.get("down_kib", 0)))
        self.maxdl = queue_combo()
        self.maxdl.setValue(int(e.get("max_downloads", 5)))
        self.maxdl.setToolTip("The rest wait in the queue (Downloads → Queue) until a slot is free")
        self.ratio = ratio_combo()
        self.ratio.setValue(float(e.get("seed_ratio", 0)))
        self.ratio.setToolTip("Stop seeding a finished download once you have uploaded this many times its size")
        self.seedmin = seedtime_combo()
        self.seedmin.setValue(int(e.get("seed_minutes", 0)))
        self.altdown = speed_combo(False)
        self.altdown.setValue(int(e.get("alt_down_kib", 50)))
        self.altup = speed_combo(False)
        self.altup.setValue(int(e.get("alt_up_kib", 10)))
        self.up = speed_combo()
        self.up.setValue(int(e.get("up_kib", 0)))
        self.theme = QComboBox()
        self.theme.addItems(list(THEMES))
        self.theme.setCurrentText(win.cfg.get("theme", DEFAULT_THEME))
        self.theme.currentTextChanged.connect(win.apply_theme)
        self.animate = QCheckBox("Animate the holiday themes (snow, hearts, fireworks…)")
        self.animate.setChecked(bool(win.cfg.get("animate", True)))
        self.animate.toggled.connect(self._animate_toggled)
        self.tray_close = QCheckBox("Keep Seedster running in the tray when I close the window")
        self.tray_close.setChecked(bool(win.cfg.get("close_to_tray", False)))
        self.tray_start = QCheckBox("Start hidden in the tray")
        self.tray_start.setChecked(bool(win.cfg.get("start_in_tray", False)))
        self.notify_cb = QCheckBox("Show a pop-up when a download finishes")
        self.notify_cb.setChecked(bool(win.cfg.get("notify", True)))
        self.art_cb = QCheckBox("Fetch posters for Movies and TV Shows online (sends only the title to Wikipedia / TVmaze)")
        self.art_cb.setChecked(bool(win.cfg.get("fetch_art", True)))
        self.upd_cb = QCheckBox("Check GitHub for a new Seedster version when it starts (sends nothing about you)")
        self.upd_cb.setChecked(bool(win.cfg.get("check_updates", True)))
        self.autostart_cb = QCheckBox("Start Seedster when I sign in to Windows")
        self.autostart_cb.setChecked(autostart_enabled())
        if autostart_command() is None:
            self.autostart_cb.setEnabled(False)
            self.autostart_cb.setToolTip("Available in the installed version of Seedster")
        sc = win.cfg.get("schedule", {})
        self.sched_on = QCheckBox("Use my Alt speed limits automatically between")
        self.sched_on.setChecked(bool(sc.get("on")))
        self.sched_from = QTimeEdit()
        self.sched_to = QTimeEdit()
        for w_, key, d in ((self.sched_from, "start", "22:00"), (self.sched_to, "end", "07:00")):
            w_.setDisplayFormat("HH:mm")
            m = parse_hhmm(sc.get(key, d))
            w_.setTime(w_.time().fromString(f"{m // 60:02d}:{m % 60:02d}", "HH:mm"))
        self.proxy_type = QComboBox()
        self.proxy_type.addItem("No proxy", "")
        self.proxy_type.addItem("SOCKS5", "socks5")
        self.proxy_type.addItem("HTTP", "http")
        self.proxy_type.setCurrentIndex(max(0, self.proxy_type.findData(e.get("proxy_type", ""))))
        self.proxy_host = QLineEdit(str(e.get("proxy_host", "")))
        self.proxy_host.setPlaceholderText("address, e.g. 127.0.0.1")
        self.proxy_port = QSpinBox()
        self.proxy_port.setRange(1, 65535)
        self.proxy_port.setValue(int(e.get("proxy_port", 1080) or 1080))
        self.encrypt = QCheckBox("Only connect to peers that use encryption (more private; a few peers can't connect)")
        self.encrypt.setChecked(bool(e.get("encrypt", False)))
        self.vpn_btn = QPushButton("VPN: choose, turn on or off…")
        self.vpn_btn.clicked.connect(win.show_vpn)
        self.player_mode = QComboBox()
        self.player_mode.addItems(["Inside Seedster (play bar and video window)", "My external player (VLC, mpv…)"])
        self.player_mode.setCurrentIndex(0 if win.cfg.get("player_mode", "builtin") == "builtin" else 1)
        self.player_edit = QLineEdit(win.cfg.get("player", ""))
        self.player_edit.setPlaceholderText("Leave empty to use VLC, mpv or your default media player")
        pbrowse = QPushButton("Browse…")
        pbrowse.clicked.connect(self._browse_player)
        prow = QHBoxLayout()
        prow.addWidget(self.player_edit, 1)
        prow.addWidget(pbrowse)
        self.stream_keep = QCheckBox("Save what I stream to my download folder (otherwise streams are deleted when you stop)")
        self.stream_keep.setChecked(bool(win.cfg.get("stream_keep", False)))
        self.visual = QCheckBox("Show the music visualizer on the play bar")
        self.visual.setChecked(bool(win.cfg.get("visualizer", True)))
        self.stream_instant = QCheckBox("Start playing straight away — don't wait for buffering (the player waits for data itself)")
        self.stream_instant.setChecked(bool(win.cfg.get("stream_instant", False)))
        self.default_btn = QPushButton("Make Seedster my default torrent app…")
        self.default_btn.clicked.connect(self._default_app)
        self.default_note = QLabel("Opens Windows' Default apps page. Pick Seedster for “magnet” links and for "
                                   "“.torrent” files — Windows only lets you make that choice yourself. "
                                   "This works once Seedster is installed with its setup program.")
        self.default_note.setObjectName("muted")
        self.default_note.setWordWrap(True)
        save = QPushButton("Save settings")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        self.msg = QLabel("")
        self.msg.setObjectName("muted")

        form = QFormLayout()
        form.setVerticalSpacing(14)
        form.addRow("Theme", self.theme)
        form.addRow("", self.animate)
        form.addRow("", self.tray_close)
        form.addRow("", self.tray_start)
        form.addRow("", self.notify_cb)
        form.addRow("", self.art_cb)
        form.addRow("", self.upd_cb)
        form.addRow("", self.autostart_cb)
        form.addRow("Default download folder", row)
        self.locs = QListWidget()
        self.locs.setMaximumHeight(96)
        self.locs.setToolTip("Folders offered when you download, e.g. one for music, one for movies")
        for f in win.cfg.get("save_locations", []):
            self.locs.addItem(f)
        add_loc = QPushButton("Add folder…")
        add_loc.clicked.connect(self._add_location)
        del_loc = QPushButton("Remove")
        del_loc.clicked.connect(lambda: [self.locs.takeItem(self.locs.row(i)) for i in self.locs.selectedItems()])
        loc_btns = QVBoxLayout()
        loc_btns.addWidget(add_loc)
        loc_btns.addWidget(del_loc)
        loc_btns.addStretch(1)
        loc_row = QHBoxLayout()
        loc_row.addWidget(self.locs, 1)
        loc_row.addLayout(loc_btns)
        form.addRow("Other download folders", loc_row)
        form.addRow("Listen port", self.port)
        form.addRow("Max download", self.down)
        form.addRow("Max upload", self.up)
        form.addRow("Alt speed: download", self.altdown)
        form.addRow("Alt speed: upload", self.altup)
        form.addRow("Download queue", self.maxdl)
        form.addRow("Stop seeding at ratio", self.ratio)
        form.addRow("Stop seeding after", self.seedmin)
        srow = QHBoxLayout()
        srow.addWidget(self.sched_on)
        srow.addWidget(self.sched_from)
        srow.addWidget(QLabel("and"))
        srow.addWidget(self.sched_to)
        srow.addStretch(1)
        form.addRow("Speed schedule", srow)
        prow2 = QHBoxLayout()
        prow2.addWidget(self.proxy_type)
        prow2.addWidget(self.proxy_host, 1)
        prow2.addWidget(QLabel("port"))
        prow2.addWidget(self.proxy_port)
        form.addRow("Proxy", prow2)
        form.addRow("", self.encrypt)
        form.addRow("VPN", self.vpn_btn)
        form.addRow("", self.dht)
        form.addRow("Play streams in", self.player_mode)
        form.addRow("External player", prow)
        form.addRow("", self.stream_keep)
        form.addRow("", self.stream_instant)
        form.addRow("", self.visual)
        self.lock_set = QPushButton("Set PIN…")
        self.lock_change = QPushButton("Change PIN…")
        self.lock_off = QPushButton("Turn off…")
        self.lock_now = QPushButton("Lock now")
        self.lock_set.clicked.connect(self._lock_set)
        self.lock_change.clicked.connect(self._lock_change)
        self.lock_off.clicked.connect(self._lock_off)
        self.lock_now.clicked.connect(self._lock_now)
        self.lock_note = QLabel("")
        self.lock_note.setObjectName("muted")
        self.lock_note.setWordWrap(True)
        lock_row = QHBoxLayout()
        for b_ in (self.lock_set, self.lock_change, self.lock_off, self.lock_now):
            lock_row.addWidget(b_)
        lock_row.addStretch(1)
        self.clear_hist = QPushButton("Clear search history")
        self.clear_hist.setToolTip("Forget the searches suggested under the search box")
        self.clear_hist.clicked.connect(win.clear_history)
        form.addRow("Search history", self.clear_hist)
        form.addRow("Adult content lock", lock_row)
        form.addRow("", self.lock_note)
        self.lock_ui()
        form.addRow("Default app", self.default_btn)
        form.addRow("", self.default_note)
        about = QLabel(f"{APP_NAME} {__version__} · built-in torrent engine: libtorrent. "
                       "Seedster is a download client; it does not host or index content.")
        about.setObjectName("muted")
        about.setWordWrap(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.addWidget(page_title("Settings"))
        lay.addLayout(form)
        lay.addWidget(save, 0, Qt.AlignLeft)
        lay.addWidget(self.msg)
        lay.addStretch(1)
        lay.addWidget(about)
        scroll = QScrollArea()          # the page scrolls instead of squashing its rows on a small window
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _add_location(self):
        d = QFileDialog.getExistingDirectory(self, "Add a download folder", self.folder.text())
        if d and not any(self.locs.item(i).text().lower() == d.lower() for i in range(self.locs.count())):
            self.locs.addItem(d)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Download folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _animate_toggled(self, on: bool):
        self.win.cfg["animate"] = on
        self.win.root.set_theme(THEMES.get(self.win.cfg.get("theme"), THEMES[DEFAULT_THEME]), on)

    def _browse_player(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a media player", "", "Programs (*.exe)")
        if f:
            self.player_edit.setText(f)

    def lock_ui(self):
        lk = self.win.lock
        self.lock_set.setVisible(not lk.enabled)
        for b_ in (self.lock_change, self.lock_off):
            b_.setVisible(lk.enabled)
        self.lock_now.setVisible(lk.enabled and lk.unlocked)
        self.lock_note.setText(
            "Adult results are hidden from normal searches. Set a PIN to also stop others from showing them."
            if not lk.enabled else
            "Adult results are unlocked until you press Lock now or close Seedster." if lk.unlocked else
            "Locked: the Adult category needs your PIN.")

    def _lock_set(self):
        d = PinDialog(self)
        if d.exec() and d.value:
            self.win.lock.set_pin(d.value)
            config.save(self.win.cfg)
            self.win.search_page.apply_filter()
            self.lock_ui()

    def _need_pin(self, why: str) -> bool:
        lk = self.win.lock
        wait = lk.wait_seconds()
        if wait:
            QMessageBox.information(self, "Adult content lock", f"Too many wrong tries. Try again in {wait} seconds.")
            return False
        pin = ask_pin(self, "Adult content lock", why)
        if pin is None:
            return False
        ok, wait = lk.verify(pin)
        if not ok:
            QMessageBox.warning(self, "Adult content lock",
                                f"Too many wrong tries. Try again in {wait} seconds." if wait else "That PIN isn't right.")
        return ok

    def _lock_change(self):
        if not self._need_pin("Enter your current PIN:"):
            return
        d = PinDialog(self, "Change PIN")
        if d.exec() and d.value:
            self.win.lock.set_pin(d.value)
            config.save(self.win.cfg)
            self.win.search_page.reset_category()
            self.win.search_page.apply_filter()
            self.lock_ui()

    def _lock_off(self):
        if self._need_pin("Enter your PIN to turn the lock off:"):
            self.win.cfg.pop("adult_lock", None)
            self.win.lock.unlocked = False
            config.save(self.win.cfg)
            self.win.search_page.apply_filter()
            self.lock_ui()

    def _lock_now(self):
        self.win.lock.relock()
        self.win.search_page.reset_category()
        self.win.search_page.apply_filter()
        self.lock_ui()

    def _default_app(self):
        QDesktopServices.openUrl(QUrl("ms-settings:defaultapps?registeredAppUser=Seedster"))

    def save(self):
        e = self.win.cfg["engine"]
        e.update(save_path=self.folder.text().strip(), port=self.port.value(), dht=self.dht.isChecked(),
                 down_kib=self.down.value(), up_kib=self.up.value(), max_downloads=self.maxdl.value(),
                 seed_ratio=self.ratio.value(), seed_minutes=self.seedmin.value(),
                 alt_down_kib=self.altdown.value(), alt_up_kib=self.altup.value(),
                 proxy_type=self.proxy_type.currentData() or "", proxy_host=self.proxy_host.text().strip(),
                 proxy_port=self.proxy_port.value(), encrypt=self.encrypt.isChecked())
        c = self.win.cfg
        c["close_to_tray"], c["start_in_tray"] = self.tray_close.isChecked(), self.tray_start.isChecked()
        c["notify"] = self.notify_cb.isChecked()
        was_art = bool(c.get("fetch_art", True))
        c["fetch_art"] = self.art_cb.isChecked()
        c["check_updates"] = self.upd_cb.isChecked()
        if c["fetch_art"] and not was_art:
            self.win.library.refresh()
        c["schedule"] = {"on": self.sched_on.isChecked(), "start": self.sched_from.time().toString("HH:mm"),
                         "end": self.sched_to.time().toString("HH:mm")}
        self.win._sched_state = None
        if self.autostart_cb.isEnabled() and self.autostart_cb.isChecked() != autostart_enabled():
            if not set_autostart(self.autostart_cb.isChecked()):
                self.msg.setText("Couldn't change the start-up setting.")
        self.win.cfg["save_locations"] = [self.locs.item(i).text() for i in range(self.locs.count())]
        self.win.cfg["theme"] = self.theme.currentText()
        self.win.cfg["animate"] = self.animate.isChecked()
        self.win.cfg["player"] = self.player_edit.text().strip()
        self.win.cfg["player_mode"] = "builtin" if self.player_mode.currentIndex() == 0 else "external"
        self.win.cfg["stream_keep"] = self.stream_keep.isChecked()
        self.win.cfg["stream_instant"] = self.stream_instant.isChecked()
        self.win.cfg["visualizer"] = self.visual.isChecked()
        vz = self.win.player_ui.bar.visual
        vz.enabled = self.visual.isChecked()
        self.win.player_ui.bar._sync()
        try:
            self.win.engine.apply_settings(e)
        except OSError as ex:
            self.msg.setText(f"Couldn't use that folder: {ex}")
            return
        config.save(self.win.cfg)
        self.msg.setText("Saved.")


# ------------------------------------------------------------------ main window
class ChatPage(QWidget):
    """The global room: a public chat carried by the BitTorrent DHT, no server involved."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        c = win.cfg.setdefault("chat", {})
        c.setdefault("nick", "")
        c.setdefault("muted", [])
        c.setdefault("filter", True)
        c.setdefault("joined", False)
        c.setdefault("color", "")
        self.c = c
        self.room = chatmod.ChatRoom(win.engine)
        win.engine.dht_sink = self.room.on_alert
        self._sig = None
        self._n = 0

        note = QLabel("A public room for everyone using Seedster, carried over the BitTorrent network with no server. "
                      "It is not moderated or private: don't share personal details. Messages take 10–30 seconds to "
                      "arrive and only the last half hour is kept. Right-click a message to mute that nickname.")
        note.setWordWrap(True)
        self.nick = QLineEdit(c["nick"])
        self.nick.setMaxLength(chatmod.MAX_NICK)
        self.nick.setPlaceholderText("Pick a nickname")
        self.nick.setFixedWidth(200)
        self.join = QPushButton()
        self.join.clicked.connect(self._toggle_join)
        self.filter = QCheckBox("Hide bad language")
        self.filter.setChecked(bool(c["filter"]))
        self.filter.toggled.connect(self._filter_changed)
        self.color_btn = QPushButton("Your color")
        self.color_btn.setToolTip("Pick the color your messages show up in, for everyone using Seedster")
        self.color_btn.clicked.connect(self._pick_color)
        self.muted_btn = QPushButton()
        self.muted_btn.clicked.connect(self._manage_muted)
        top = QHBoxLayout()
        top.addWidget(QLabel("Nickname"))
        top.addWidget(self.nick)
        top.addWidget(self.join)
        top.addStretch(1)
        top.addWidget(self.filter)
        top.addWidget(self.color_btn)
        top.addWidget(self.muted_btn)

        self.view = QListWidget()
        self.view.setObjectName("chatview")
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)     # click, Ctrl/Shift-click, then Ctrl+C
        self.view.setWordWrap(True)
        QShortcut(QKeySequence.Copy, self.view, activated=lambda: self._copy(False), context=Qt.WidgetShortcut)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        self.box = QLineEdit()
        self.box.setMaxLength(chatmod.MAX_TEXT)
        self.box.setPlaceholderText("Say something to everyone…")
        self.box.returnPressed.connect(self._send)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self._send)
        bottom = QHBoxLayout()
        bottom.addWidget(self.box, 1)
        bottom.addWidget(self.send_btn)
        self.status = QLabel("")
        self.status.setObjectName("muted")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.addWidget(page_title("Chat"))
        lay.addWidget(note)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        lay.addLayout(bottom)
        lay.addWidget(self.status)

        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self._tick)
        self._sync_ui()
        if c["joined"] and c["nick"]:
            self.timer.start()
            self._tick()

    # -- state
    def _sync_ui(self):
        joined = self.timer.isActive() or (self.c["joined"] and bool(self.c["nick"]))
        self.join.setText("Leave chat" if joined else "Join chat")
        self.nick.setEnabled(not joined)
        self.box.setEnabled(joined)
        self.send_btn.setEnabled(joined)
        self.box.setPlaceholderText("Say something to everyone…" if joined else "Join the chat to talk")
        self.muted_btn.setText(f"Muted ({len(self.c['muted'])})")
        if not joined:
            self.status.setText("Not connected. Pick a nickname and press Join chat — joining shares your address "
                                "with the BitTorrent network, just like downloading does.")

    def _toggle_join(self):
        if self.timer.isActive():
            self.timer.stop()
            self.c["joined"] = False
        else:
            nick = chatmod.clean(self.nick.text(), chatmod.MAX_NICK)
            if not nick:
                self.status.setText("Type a nickname first.")
                return
            self.c["nick"], self.c["joined"] = nick, True
            self.nick.setText(nick)
            self.timer.start()
            self._tick()
        config.save(self.win.cfg)
        self._sync_ui()

    def _filter_changed(self, on: bool):
        self.c["filter"] = bool(on)
        config.save(self.win.cfg)
        self._sig = None
        self._render()

    def _send(self):
        mid, why = self.room.send(self.c["nick"], self.box.text(), self.c["color"])
        if mid:
            self.box.clear()
            self._sig = None
            self._render()
        elif why:
            self.status.setText(why)

    def _tick(self):
        self._n += 1
        if self._n % 3 == 1:
            self.win.engine.dht_post_stats()
        self.room.tick()
        self._render()

    # -- display
    def _render(self):
        muted = {m.lower() for m in self.c["muted"]}
        rows = [r for r in self.room.recent() if r[2].lower() not in muted]
        sig = (tuple(r[0] for r in rows), self.c["filter"], len(muted), self.win.cfg.get("theme"),
               tuple(self.room.colors.get(r[0], "") for r in rows))
        n = self.room.dht_nodes
        pend = self.room.pending()
        self.status.setText(
            ("✔ Connected" + (f" ({n} nodes)" if n else "") if self.room.connected
             else f"Connecting to the network… ({n} nodes so far)")
            + (f" · sending {pend}…" if pend else "") + f" · {len(rows)} messages in the last half hour")
        if sig == self._sig:
            return
        self._sig = sig
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        keep = {i.data(Qt.UserRole + 2) for i in self.view.selectedItems()}
        self.view.clear()
        mine = self.c["nick"].lower()
        th = THEMES.get(self.win.cfg.get("theme"), THEMES[DEFAULT_THEME])
        bg, also = th["bg"], ("#6f7378" if th.get("glass") else "")   # glass shows whatever is behind the window
        for mid, ts, nick, text in rows:
            shown = chatmod.censor(text) if self.c["filter"] else text
            it = QListWidgetItem(f"{time.strftime('%H:%M', time.localtime(ts))}  {nick}:  {shown}")
            it.setData(Qt.UserRole, nick)
            it.setData(Qt.UserRole + 1, shown)
            it.setData(Qt.UserRole + 2, mid)
            col = chatmod.readable(self.room.colors.get(mid, ""), bg, also=also)
            if col:
                it.setForeground(QBrush(QColor(col)))
            if nick.lower() == mine:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.view.addItem(it)
            if mid in keep:
                it.setSelected(True)
        if at_end:
            self.view.scrollToBottom()

    PALETTE = (("Lime", "#a6e22e"), ("Sky", "#4cc9f0"), ("Orange", "#ff9f1c"), ("Pink", "#ff6ec7"),
               ("Red", "#ff5d5d"), ("Purple", "#b388ff"), ("Teal", "#2ec4b6"), ("Yellow", "#ffe066"),
               ("Blue", "#6c8cff"), ("White", "#ffffff"))

    def _pick_color(self):
        from PySide6.QtGui import QIcon, QPixmap
        from PySide6.QtWidgets import QColorDialog
        m = QMenu(self)
        for name, hex_ in self.PALETTE:
            pm = QPixmap(14, 14)
            pm.fill(QColor(hex_))
            m.addAction(QIcon(pm), name, lambda _=False, h=hex_: self._set_color(h))
        m.addSeparator()

        def custom():
            c = QColorDialog.getColor(QColor(self.c["color"] or "#a6e22e"), self, "Your chat color")
            if c.isValid():
                self._set_color(c.name())
        m.addAction("Custom…", custom)
        m.addAction("Default (theme color)", lambda: self._set_color(""))
        m.exec(self.color_btn.mapToGlobal(self.color_btn.rect().bottomLeft()))

    def _set_color(self, hex_: str):
        self.c["color"] = chatmod.clean_color(hex_)
        config.save(self.win.cfg)
        self.color_btn.setStyleSheet(f"QPushButton {{ color: {self.c['color']}; }}" if self.c["color"] else "")
        self.status.setText("Your messages will show in this color from now on." if self.c["color"]
                            else "Your messages use the theme color.")

    def _copy(self, text_only: bool, everything: bool = False):
        """Put chat lines on the clipboard: the selected ones (or all of them)."""
        items = ([self.view.item(i) for i in range(self.view.count())] if everything
                 else sorted(self.view.selectedItems(), key=self.view.row))
        if not items:
            return
        QGuiApplication.clipboard().setText("\n".join(
            (i.data(Qt.UserRole + 1) if text_only else i.text()) for i in items))
        self.status.setText(f"Copied {len(items)} message{'s' if len(items) != 1 else ''}.")

    def _menu(self, pos):
        it = self.view.itemAt(pos)
        if it and not it.isSelected():
            self.view.clearSelection()
            it.setSelected(True)
        m = QMenu(self)
        if it:
            m.addAction("Copy message", lambda: self._copy(False))
            m.addAction("Copy text only", lambda: self._copy(True))
        if self.view.count():
            m.addAction("Copy all messages", lambda: self._copy(False, True))
        nick = it.data(Qt.UserRole) if it else ""
        if it and nick.lower() != self.c["nick"].lower():
            m.addSeparator()
            m.addAction(f"Mute {nick}", lambda: self._mute(nick))
        if m.actions():
            m.exec(self.view.viewport().mapToGlobal(pos))

    def _mute(self, nick: str):
        if nick.lower() not in [x.lower() for x in self.c["muted"]]:
            self.c["muted"].append(nick)
            config.save(self.win.cfg)
        self._sync_ui()
        self._render()

    def _manage_muted(self):
        if not self.c["muted"]:
            QMessageBox.information(self, "Muted", "Nobody is muted. Right-click a message to mute its sender.")
            return
        pick, ok = QInputDialog.getItem(self, "Muted nicknames", "Unmute:", self.c["muted"], 0, False)
        if ok and pick:
            self.c["muted"] = [m for m in self.c["muted"] if m != pick]
            config.save(self.win.cfg)
            self._sync_ui()
            self._sig = None
            self._render()


class Nav(QListWidget):
    """Sidebar navigation: section labels and pages. Pages are addressed by number, headers are skipped."""
    pageChanged = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("nav")
        self.setIconSize(QSize(22, 22))
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)     # only a very short window needs it
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSpacing(0)
        self.rows: list[int] = []
        self.headers: list[QListWidgetItem] = []
        super().currentRowChanged.connect(self._row)

    def add_header(self, text: str) -> None:
        it = QListWidgetItem(text.upper())
        it.setFlags(Qt.NoItemFlags)
        f = QFont("Bahnschrift", 8)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
        it.setFont(f)
        it.setSizeHint(QSize(100, 26))
        self.addItem(it)
        self.headers.append(it)

    def add_page(self, label: str) -> None:
        it = QListWidgetItem(label)
        it.setSizeHint(QSize(100, 36))
        self.addItem(it)
        self.rows.append(self.count() - 1)

    def page_item(self, page: int) -> QListWidgetItem:
        return self.item(self.rows[page])

    def setCurrentRow(self, page: int) -> None:  # noqa: N802  (callers pass a page number)
        super().setCurrentRow(self.rows[page])

    def _row(self, row: int) -> None:
        if row in self.rows:
            self.pageChanged.emit(self.rows.index(row))


class RootWidget(QWidget):
    """The window's backdrop: a two-colour split gradient, and for the holiday themes a gentle animation behind the
    controls (the pages are see-through, so it shows through wherever there is no panel)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("glassroot")
        self.t: dict = {}
        self.glass = False
        self.fx: Fx | None = None
        self.animate = True
        self._last = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    def set_theme(self, t: dict, animate: bool) -> None:
        self.t, self.glass, self.animate = t, bool(t.get("glass")), animate
        kind = t.get("fx")
        if kind and (self.fx is None or self.fx.kind != kind):
            self.fx = Fx(kind)
            self.fx.resize(self.width(), self.height())
        elif not kind:
            self.fx = None
        if self.fx and animate:
            self._last = time.monotonic()
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def _tick(self) -> None:
        win = self.window()
        if not self.isVisible() or win.isMinimized():
            self._last = time.monotonic()
            return
        now = time.monotonic()
        self.fx.step(now - self._last)
        self._last = now
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fx:
            self.fx.resize(self.width(), self.height())

    def paintEvent(self, e):
        if not self.t:
            return
        t, w, h = self.t, self.width(), self.height()
        p = QPainter(self)
        if self.glass:
            left = QColor(mix(t["accent"], t["bg"], 0.13))
            right = QColor(t.get("bg2", t["bg"]))
            left.setAlpha(150)
            right.setAlpha(150)
        else:
            left, right = QColor(t["bg"]), QColor(t.get("bg2", t["bg"]))
        g = QLinearGradient(0, 0, w, h * 0.45)             # a soft diagonal seam, not a hard edge
        g.setColorAt(0.0, left)
        g.setColorAt(0.36, left)
        g.setColorAt(0.64, right)
        g.setColorAt(1.0, right)
        p.setCompositionMode(QPainter.CompositionMode_Source if self.glass else QPainter.CompositionMode_SourceOver)
        p.fillRect(self.rect(), g)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if self.glass:                                       # the old smoked-glass shading, darker toward the bottom
            v = QLinearGradient(0, 0, 0, h)
            v.setColorAt(0, QColor(0, 0, 0, 0))
            v.setColorAt(1, QColor(0, 0, 0, 90))
            p.fillRect(self.rect(), v)
        if self.fx:
            self.fx.paint(p)
        p.end()


class MainWindow(QMainWindow):
    vpn_changed = Signal()

    def __init__(self, cfg: dict, engine: Engine):
        super().__init__()
        self.cfg, self.engine = cfg, engine
        self.lock = AdultLock(cfg)
        self._add_queue: list[tuple[str, str]] = []
        self._adding = False
        self._dialog: AddTorrentDialog | None = None
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(cfg["window"]["w"], cfg["window"]["h"])
        self.setMinimumSize(QSize(900, 560))

        self.download_views: list[DownloadsPage] = []
        self.logo = LogoWidget(196)
        self.nav = Nav()
        self.nav_kinds = ("search", "download", "movies", "tv", "music", "images", "sites", "chat", "settings")
        self.nav.add_header("Discover")
        self.nav.add_page("Search")
        self.nav.add_header("Library")
        self.nav.add_page("Downloads")
        for k_ in ("Movies", "TV Shows", "Music", "Images"):
            self.nav.add_page(k_)
        self.nav.add_header("More")
        self.nav.add_page("Sites")
        self.nav.add_page("Chat")
        self.nav.add_page("Settings")
        self.side_add = QPushButton("＋  Add magnet or link")
        self.side_add.setObjectName("primary")
        self.side_add.setToolTip("Paste a magnet link or .torrent address (Ctrl+L)")
        self.side_add.clicked.connect(lambda: self.add_link_dialog())
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(212)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 12, 10, 12)
        sl.setSpacing(6)
        sl.addWidget(self.logo, 0, Qt.AlignHCenter)
        sl.addWidget(self.nav, 1)
        sl.addWidget(self.side_add)

        self.stack = QStackedWidget()
        self.search_page = SearchPage(self)
        self.downloads_page = DownloadsPage(self)
        self.sources_page = SourcesPage(self)
        self.chat_page = ChatPage(self)
        self.settings_page = SettingsPage(self)
        self.library = LibraryIndex(self)
        self.library_pages = [LibraryPage(self, k_) for k_ in ("movies", "tv", "music", "images")]
        for p_ in (self.search_page, self.downloads_page, *self.library_pages, self.sources_page, self.chat_page,
                   self.settings_page):
            self.stack.addWidget(p_)
        self.nav.pageChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        central = RootWidget()
        self.root = central
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.player_ui = PlayerUI(self)
        body = QSplitter(Qt.Horizontal)
        body.setChildrenCollapsible(False)
        body.addWidget(self.stack)
        body.addWidget(self.player_ui.dock)
        body.setStretchFactor(0, 1)
        body.setStretchFactor(1, 0)
        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(0)
        main_row.addWidget(side)
        main_row.addWidget(body, 1)
        lay.addLayout(main_row, 1)
        lay.addWidget(self.player_ui.bar)
        central.setObjectName("glassroot")
        self.setCentralWidget(central)
        self._glass_on = False

        self.speed = QLabel("↓ —   ↑ —")
        self.turtle = QPushButton("Alt speed: off")
        self.turtle.setCheckable(True)
        self.turtle.setObjectName("ctltext")
        self.turtle.setToolTip("Switch to your slower alternative speed limits (set in Settings)")
        self.turtle.clicked.connect(self._toggle_turtle)
        self.vpn_btn = QPushButton("VPN: …")
        self.vpn_btn.setObjectName("ctltext")
        self.vpn_btn.setToolTip("Is a VPN connected? Click to pick your VPN and switch it on or off")
        self.vpn_btn.clicked.connect(self.show_vpn)
        self.statusBar().addPermanentWidget(self.vpn_btn)
        self.statusBar().addPermanentWidget(self.turtle)
        self.statusBar().addPermanentWidget(self.speed)
        self.statusBar().showMessage(f"{APP_NAME} {__version__} ready")

        def act(menu, text, fn, shortcut=None):
            ac = QAction(text, self)
            ac.triggered.connect(lambda _=False: fn())
            if shortcut:
                ac.setShortcut(shortcut)
            menu.addAction(ac)
            return ac

        filem = self.menuBar().addMenu("&File")
        act(filem, "Add magnet link…", self.add_link_dialog, "Ctrl+L")
        act(filem, "Add .torrent file…", self.add_file_dialog, "Ctrl+O")
        filem.addSeparator()
        act(filem, "Exit", self.quit_app, "Ctrl+Q")
        view = self.menuBar().addMenu("&View")
        theme_menu = view.addMenu("Theme")
        holiday_menu = None
        for name, th_ in THEMES.items():
            a_ = QAction(name, self)
            a_.triggered.connect(lambda _=False, n=name: self._pick_theme(n))
            if th_.get("holiday"):
                if holiday_menu is None:
                    theme_menu.addSeparator()
                    holiday_menu = theme_menu.addMenu("Holiday (animated)")
                holiday_menu.addAction(a_)
            else:
                theme_menu.addAction(a_)
        navm = self.menuBar().addMenu("&Navigation")
        for i, label in enumerate(("Search", "Downloads", "Movies", "TV Shows", "Music", "Images", "Sites", "Chat",
                                   "Settings")):
            act(navm, label, lambda i=i: self.nav.setCurrentRow(i), f"Ctrl+{i + 1}")
        tools = self.menuBar().addMenu("&Tools")
        act(tools, "Browse popular sites…", self.open_catalog)
        act(tools, "Clear search history", self.clear_history)
        act(tools, "Add your own site…", self.add_custom_site)
        tools.addSeparator()
        act(tools, "Pause all downloads", self.pause_all)
        act(tools, "Resume all downloads", self.resume_all)
        act(tools, "VPN…", self.show_vpn)
        wd = tools.addMenu("When all downloads finish")
        grp = QActionGroup(self)
        self._wd_actions = {}
        for key, label in (("", "Do nothing"), *WHEN_DONE.items()):
            a_ = wd.addAction(label)
            a_.setCheckable(True)
            a_.setActionGroup(grp)
            a_.setChecked(key == "")
            a_.triggered.connect(lambda _=False, k=key: self._set_when_done(k))
            self._wd_actions[key] = a_
        helpm = self.menuBar().addMenu("&Help")
        act(helpm, "Setup wizard…", self.run_setup)
        act(helpm, "Check for updates…", lambda: self.check_updates(True))
        act(helpm, "About Seedster", lambda: QMessageBox.about(
            self, "About Seedster",
            f"<b>Seedster {__version__}</b><br>Search torrent sites and download, in one place.<br><br>"
            "Only search for and download content you have the right to share."))
        self.menuBar().setNativeMenuBar(False)

        if cfg.get("ui_version", 0) < 2:    # 0.7: the new Black Glass look becomes the default once
            cfg["theme"], cfg["ui_version"] = DEFAULT_THEME, 2
        self.apply_theme(cfg.get("theme", DEFAULT_THEME))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.save_timer = QTimer(self)
        self.save_timer.timeout.connect(self.engine.request_resume_data)
        self.save_timer.start(5 * 60 * 1000)
        self._quitting = False
        self.when_done = ""
        self._wd_busy = self._wd_pending = False
        self._sched_state = None
        self.vpns: list = []
        self._vpn_held: list[str] = []
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(QApplication.windowIcon(), self)
            self.tray.setToolTip(APP_NAME)
            tm = QMenu()
            tm.addAction("Show Seedster", self.show_from_tray)
            tm.addAction("Pause all", self.pause_all)
            tm.addAction("Resume all", self.resume_all)
            tm.addSeparator()
            tm.addAction("Quit", self.quit_app)
            self._tray_menu = tm
            self.tray.setContextMenu(tm)
            self.tray.activated.connect(lambda r: self.show_from_tray()
                                        if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
            self.tray.show()
        self.vpn_timer = QTimer(self)
        self.vpn_timer.timeout.connect(self.vpn_refresh)
        self.vpn_timer.start(4000)
        self.vpn_refresh()
        self.tick()

    # -- glass
    def _set_glass(self, on: bool):
        """Black Glass needs a see-through window with Windows' blur behind it; other themes are solid."""
        if on == self._glass_on:
            return
        self._glass_on = on
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
        self.setAttribute(Qt.WA_TranslucentBackground, on)
        if was_visible:
            self.show()  # showEvent turns the blur on or off

    def showEvent(self, e):
        super().showEvent(e)
        glass.apply(int(self.winId()), self._glass_on)

    # -- themes
    def _pick_theme(self, name: str):
        self.settings_page.theme.setCurrentText(name)  # triggers apply_theme
        config.save(self.cfg)

    def _combo_arrow(self, t: dict) -> str:
        """A small chevron in the theme's text colour, so drop-downs look like drop-downs."""
        from PySide6.QtGui import QPixmap
        pm = QPixmap(24, 16)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(t["text"]), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(4, 4), QPointF(12, 12), QPointF(20, 4)])
        p.end()
        path = config.app_dir() / "chevron.png"
        pm.save(str(path))
        url = str(path).replace("\\", "/")
        return (f'QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; '
                f'width: 30px; border: none; }} QComboBox::down-arrow {{ image: url("{url}"); width: 12px; height: 8px; }}')

    def apply_theme(self, name: str):
        if name not in THEMES:
            name = DEFAULT_THEME
        t = THEMES[name]
        self.cfg["theme"] = name
        app = QApplication.instance()
        for k, v in (("wl_card", t["border"]), ("wl_text", t["text"]),
                     ("wl_accent", t["accent"]), ("wl_on_accent", t["on_accent"])):
            app.setProperty(k, v)
        self._set_glass(bool(t.get("glass")))
        self.root.set_theme(t, bool(self.cfg.get("animate", True)))
        app.setStyleSheet(stylesheet(t) + self._combo_arrow(t))
        self.logo.update()
        self.player_ui.bar.visual.set_colors(t["accent"], t.get("accent2", t["text"]))
        for i, kind in enumerate(self.nav_kinds):
            self.nav.page_item(i).setIcon(make_icon(kind, t["text"], t["accent"]))
        for h in self.nav.headers:
            h.setForeground(QColor(t["muted"]))
        self.search_page.refresh_icons()
        for v in self.download_views:
            v.table.viewport().update()

    # -- periodic work
    def tick(self):
        st = self.engine.statuses()
        for v in self.download_views:
            v.update_rows(st)
        down, up = sum(s["down"] for s in st), sum(s["up"] for s in st)
        active = sum(1 for s in st if s["state"] in ("Downloading", "Getting metadata"))
        self.speed.setText(f"{active} active   ↓ {fmt_speed(down)}   ↑ {fmt_speed(up)}")
        self.logo.set_level(min(1.0, (down + up) / (20 * 1024 * 1024)), active > 0)
        self._schedule_tick()
        self._when_done_tick(st)
        for kind, text in self.engine.poll_alerts():
            if kind == "finished":
                self.statusBar().showMessage(f"Finished: {text}", 15000)
                QApplication.alert(self)
                self.notify("Download finished", text)
                self.library.refresh()
            elif kind == "error":
                self.statusBar().showMessage(f"Error: {text}", 15000)

    # -- adding downloads: stage -> add window -> commit
    def add_link(self, link: str, title: str = ""):
        self._add_queue.append((link, title))
        self._pump_adds()

    def _pump_adds(self):
        if self._adding or not self._add_queue:
            return
        self._adding = True
        link, title = self._add_queue.pop(0)
        self.statusBar().showMessage("Contacting peers…", 5000)
        background(lambda: self.engine.stage(link),
                   ok=lambda tid: self._show_add(tid, title),
                   err=self._add_failed)

    def _show_add(self, tid: str, title: str):
        self._dialog = AddTorrentDialog(self, tid, title)
        self._dialog.finished.connect(self._add_done)
        self._dialog.open()
        self.raise_()
        self.activateWindow()

    def _add_failed(self, e: Exception):
        self._adding = False
        msg = str(e)
        self.statusBar().showMessage(msg, 10000)
        QMessageBox.warning(self, "Couldn't add download", msg)
        self._pump_adds()

    def _add_done(self, _result):
        self._adding = False
        self._dialog = None
        self._pump_adds()

    # -- sites
    def sources_changed(self):
        config.save(self.cfg)
        self.sources_page.reload()
        self.search_page.refresh_scope()

    def set_source_enabled(self, sid: str, on: bool):
        for s in self.cfg["sources"]:
            if s["id"] == sid:
                s["enabled"] = on
        config.save(self.cfg)
        self.sources_page.reload()
        self.search_page.update_sites_label()  # keep the menu open while ticking several

    def first_run(self):
        if not self.cfg.get("setup_done"):
            QTimer.singleShot(500, self.run_setup)
        if self.cfg.get("check_updates", True) and "SEEDSTER_INSTANCE" not in os.environ:
            QTimer.singleShot(6000, lambda: self.check_updates(False))

    def check_updates(self, manual: bool):
        """Ask GitHub whether a newer release exists. Quiet at start-up unless there is one."""
        from . import updater

        def found(info):
            if info:
                self.show_update(info)
            elif manual:
                QMessageBox.information(self, "Check for updates", f"You have the latest version ({__version__}).")

        def failed(e):
            if manual:
                QMessageBox.warning(self, "Check for updates", f"Could not reach GitHub:\n{e}")

        background(lambda: updater.check(__version__), found, failed)

    def show_update(self, info: dict):
        from . import updater
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setText(f"<b>Seedster {info['version']} is available</b> (you have {__version__}).")
        if info["notes"]:
            box.setInformativeText(info["notes"][:600])
        install = box.addButton("Download and install" if info["url"] and sys.platform.startswith("win")
                                else "Open download page", QMessageBox.AcceptRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not install:
            return
        if not (info["url"] and sys.platform.startswith("win")):
            QDesktopServices.openUrl(QUrl(info["page"]))
            return
        self.statusBar().showMessage("Downloading the update…")

        def done(path):
            self.statusBar().showMessage("Installing the update…", 5000)
            subprocess.Popen([path, "-s1"], close_fds=True,           # -s1: no extractor window
                             env=dict(os.environ, SEEDSTER_QUIET="1"))   # the setup script skips its wizard and keeps the old folder
            self.quit_app()

        def failed(e):
            self.statusBar().clearMessage()
            QMessageBox.warning(self, "Update", f"The update could not be installed:\n{e}")

        background(lambda: updater.download(info), done, failed)

    def run_setup(self):
        SetupWizard(self).exec()

    def unlock_adult(self, parent=None) -> bool:
        """Ask for the PIN if the adult lock is on. True when adult results may be shown."""
        if not self.lock.locked:
            return True
        parent = parent or self
        wait = self.lock.wait_seconds()
        if wait:
            QMessageBox.information(parent, "Adult content lock", f"Too many wrong tries. Try again in {wait} seconds.")
            return False
        pin = ask_pin(parent, "Adult content lock", "Enter your PIN:")
        if pin is None:
            return False
        ok, wait = self.lock.unlock(pin)
        if not ok:
            QMessageBox.warning(parent, "Adult content lock",
                                f"Too many wrong tries. Try again in {wait} seconds." if wait else "That PIN isn't right.")
        return ok

    # -- tray, pause all, notifications
    def show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self._quitting = True
        self.close()

    def notify(self, title: str, text: str):
        if self.tray and self.tray.isVisible() and self.cfg.get("notify", True) and not self.isActiveWindow():
            self.tray.showMessage(title, text, QSystemTrayIcon.Information, 7000)

    def pause_all(self):
        for s in self.engine.statuses():
            self.engine.pause(s["id"])
        self.tick()

    def resume_all(self):
        for s in self.engine.statuses():
            self.engine.resume(s["id"])
        self._vpn_held = []
        self.tick()

    # -- speed schedule
    def _schedule_tick(self):
        sc = self.cfg.get("schedule") or {}
        if not sc.get("on"):
            self._sched_state = None
            return
        now = time.localtime()
        want = in_window(now.tm_hour * 60 + now.tm_min, parse_hhmm(sc.get("start"), 22 * 60), parse_hhmm(sc.get("end"), 7 * 60))
        if want != self._sched_state:
            first = self._sched_state is None
            self._sched_state = want
            if want or not first:                       # at start-up, only switch on; never undo what the user chose
                self.turtle.setChecked(want)
                self._toggle_turtle(want)
                self.statusBar().showMessage("Scheduled slow speeds are on." if want else "Scheduled slow speeds are off.", 8000)

    # -- when all downloads finish
    def _set_when_done(self, key: str):
        self.when_done = key
        self._wd_busy = self._wd_pending = False
        if key:
            self.statusBar().showMessage(f"When every download is finished: {WHEN_DONE[key].lower()}.", 8000)

    def _when_done_tick(self, st):
        if not self.when_done or self._wd_pending:
            return
        unfinished = [s for s in st if s["progress"] < 1.0 and not s.get("paused") and not s.get("error")]
        if unfinished:
            self._wd_busy = True
        elif self._wd_busy:
            self._wd_pending = True
            self._countdown_when_done()

    def _countdown_when_done(self):
        key = self.when_done
        left = [60]
        box = QMessageBox(QMessageBox.Warning, "Downloads finished", "", QMessageBox.Cancel, self)
        box.setDefaultButton(QMessageBox.Cancel)
        timer = QTimer(box)

        def text():
            box.setText(f"Every download is finished.\n\n{WHEN_DONE[key]} in {left[0]} seconds. Press Cancel to stop that.")

        def beat():
            left[0] -= 1
            if left[0] <= 0:
                timer.stop()
                box.done(0)
                self._run_when_done(key)
            else:
                text()

        def cancelled(*_):
            timer.stop()
            self._wd_actions[""].setChecked(True)
            self._set_when_done("")

        box.rejected.connect(lambda: cancelled() if left[0] > 0 else None)
        timer.timeout.connect(beat)
        text()
        timer.start(1000)
        box.open()

    def _run_when_done(self, key: str):
        self._set_when_done("")
        self._wd_actions[""].setChecked(True)
        cmd = power_command(key)
        if cmd:
            import subprocess
            try:
                subprocess.Popen(cmd, creationflags=0x08000000 if os.name == "nt" else 0)
            except OSError as ex:
                QMessageBox.warning(self, "Seedster", f"Couldn't do that: {ex}")
                return
        if key in ("close", "shutdown"):
            self.quit_app()

    # -- VPN
    def current_vpn(self):
        want = self.cfg.get("vpn", {}).get("choice", "")
        return next((v for v in self.vpns if v.id == want), None)

    def scan_vpns(self, done=None):
        def ok(found):
            self.vpns = found
            if done:
                done()
            self.vpn_refresh()
        background(vpnmod.scan, ok=ok, err=lambda e: (done() if done else None))

    def show_vpn(self):
        VpnDialog(self).exec()

    def switch_vpn(self, v, on: bool):
        def ok(res):
            good, msg = res
            self.statusBar().showMessage(msg, 10000)
            if not good:
                QMessageBox.information(self, "VPN", msg)
            QTimer.singleShot(2500, self.vpn_refresh)
            QTimer.singleShot(7000, self.vpn_refresh)
        background(lambda: vpnmod.switch(v, on), ok=ok, err=lambda e: self.statusBar().showMessage(str(e), 8000))

    def vpn_refresh(self):
        st = vpnmod.status()
        self.vpn_btn.setText(st.text)
        self.vpn_btn.setStyleSheet("color:#3ddc84; font-weight:700;" if st.on else "color:#ff8a8a; font-weight:700;")
        self.vpn_btn.setToolTip(("Connected through " + ", ".join(st.names) + ". " if st.on else "No VPN is connected. ")
                                + "Click to pick your VPN and switch it on or off.")
        guard = bool(self.cfg.get("vpn", {}).get("pause_on_drop"))
        if guard and not st.on and not self._vpn_held:
            held = [s["id"] for s in self.engine.statuses() if not s.get("paused")]
            for tid in held:
                self.engine.pause(tid)
            if held:
                self._vpn_held = held
                self.statusBar().showMessage("VPN is off: downloads are paused until it is back.", 15000)
                self.notify("VPN dropped", "Downloads are paused until your VPN is back.")
        elif self._vpn_held and (st.on or not guard):
            for tid in self._vpn_held:
                self.engine.resume(tid)
            self._vpn_held = []
            self.statusBar().showMessage("VPN is back: downloads resumed.", 10000)
        self.vpn_changed.emit()

    def _toggle_turtle(self, on: bool):
        self.engine.set_alt_speed(on)
        self.turtle.setText("Alt speed: ON" if on else "Alt speed: off")

    def show_details(self, tid: str):
        d = DetailsDialog(self, tid)
        d.show()
        self._details_open = getattr(self, "_details_open", [])
        self._details_open.append(d)

    def remember_folder(self, path: str) -> None:
        """Keep the folders people actually download to, newest first, so they can pick them again."""
        if not path:
            return
        locs = [p for p in self.cfg.get("save_locations", []) if p.lower() != path.lower()]
        self.cfg["save_locations"] = ([path] + locs)[:12]
        config.save(self.cfg)

    def clear_history(self):
        self.cfg["history"] = []
        self.search_page.history.setStringList([])
        config.save(self.cfg)
        self.statusBar().showMessage("Search history cleared.", 6000)

    def select_sites(self, skip_archive: bool):
        for s in self.cfg["sources"]:
            s["enabled"] = not (skip_archive and s.get("type") == "internet_archive")
        config.save(self.cfg)
        self.sources_page.reload()
        self.search_page.update_sites_label()
        self.search_page.refresh_scope()

    def open_catalog(self):
        CatalogDialog(self).exec()

    def add_custom_site(self, url: str = ""):
        url = url.strip()
        if url and "{query}" not in url:
            self.auto_add_site(url)
            return
        d = SourceDialog(self, prefill_url=url)
        if d.exec():
            self.cfg["sources"].append(d.result_source())
            self.sources_changed()
            self.nav.setCurrentRow(6)

    def auto_add_site(self, url: str):
        """Given only a site's address, find its search, check it works and add it."""
        self.statusBar().showMessage(f"Setting up {url} — looking for its search…")

        def ok(cfg):
            found = cfg.pop("_found", 0)
            cfg["id"] = config.new_source_id()
            self.cfg["sources"].append(cfg)
            self.sources_changed()
            self.statusBar().showMessage(f"Added {cfg['name']}: search works ({found} test results).", 12000)

        def failed(e):
            self.statusBar().clearMessage()
            if isinstance(e, ValueError):
                d = SourceDialog(self, prefill_url=url)
            else:
                QMessageBox.information(self, "Couldn't set this site up automatically", str(e) +
                                        "\n\nYou can still add it by hand next.")
                d = SourceDialog(self, prefill_url=url)
            if d.exec():
                self.cfg["sources"].append(d.result_source())
                self.sources_changed()

        background(lambda: discover.discover(url), ok, failed)

    def add_link_dialog(self):
        d = LinkDialog(self)
        if d.exec() and d.link():
            (self.stream_link if d.action == "stream" else self.add_link)(d.link())

    @staticmethod
    def looks_like_torrent_link(text: str) -> bool:
        t = text.strip().lower()
        return t.startswith("magnet:") or (t.startswith(("http://", "https://")) and t.split("?")[0].endswith(".torrent"))

    def stream_link(self, link: str, title: str = ""):
        """Stage a link (fetch its file list only), then stream the biggest video in it."""
        self.statusBar().showMessage("Contacting peers…", 5000)

        def ok(tid):
            StreamDialog(self, tid, title).open()

        background(lambda: self.engine.stage(link), ok,
                   lambda e: QMessageBox.warning(self, "Couldn't stream", str(e)))

    def stream_existing(self, tid: str, title: str = "", index: int | None = None, save_path: str | None = None):
        StreamDialog(self, tid, title, index, save_path).open()

    def play_download_files(self, tid: str, name: str, save_path: str, queue: list[dict], pool: list[dict]):
        """Play files that are part of a download you already have (or are getting), the first now, the rest after."""
        if not queue:
            return
        try:
            if all(f["path"].lower().endswith(AUDIO_EXT) for f in pool):
                self.engine.queue_download(tid, [f["index"] for f in pool])     # finish the whole album too
            url = self.engine.start_stream(tid, queue[0]["index"], save_path, True)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Can't play this", str(e))
            return
        if self.cfg.get("player_mode", "builtin") == "builtin":
            self.player_ui.play(tid, queue, url, True, save_path, name)
            self.statusBar().showMessage("Playing in Seedster.", 8000)
        else:
            try:
                player.play(url, name, self.cfg.get("player", ""))
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Can't open a player", str(e))

    def play_local(self, paths: list[str], title: str = "") -> None:
        """Play files that are already on disk (the Library tabs), the first now and the rest after it."""
        queue = [{"index": -1, "path": p, "local": True} for p in paths]
        self.player_ui.play("", queue, None, True, None, title)
        self.statusBar().showMessage("Playing in Seedster.", 6000)

    def stream_selected_download(self, tid: str):
        for st in self.engine.statuses():
            if st["id"] == tid:
                self.stream_existing(tid, st["name"])

    def add_file_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open .torrent files", "", "Torrent files (*.torrent)")
        for f in files:
            self.add_link(f)

    def handle_args(self, args: list[str]):
        for a in args:
            if a.lower().startswith(("magnet:", "http://", "https://")) or (a.lower().endswith(".torrent") and os.path.isfile(a)):
                self.add_link(a)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # -- drag and drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        links = [u.toLocalFile() if u.isLocalFile() else u.toString() for u in md.urls()] or md.text().split()
        self.handle_args([l for l in links if l])

    # -- shutdown
    def paintEvent(self, e):
        # A see-through window keeps whatever was painted before unless it is wiped first; without this,
        # text and selections in the glass themes smear over their old pixels.
        if self._glass_on:
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(e.rect(), Qt.transparent)
            p.end()
        super().paintEvent(e)

    def closeEvent(self, e):
        if (not self._quitting and self.cfg.get("close_to_tray") and self.tray is not None and self.tray.isVisible()
                and not QGuiApplication.isSavingSession()):
            e.ignore()
            self.hide()
            if not self.cfg.get("tray_tip_shown"):
                self.cfg["tray_tip_shown"] = True
                self.tray.showMessage(APP_NAME, "Still running here. Click the icon to open it, or right-click → Quit.",
                                      QSystemTrayIcon.Information, 6000)
            return
        self.timer.stop()
        self.vpn_timer.stop()
        if self.tray:
            self.tray.hide()
        self.player_ui.shutdown()
        self.player_ui.window.hide()
        self.cfg["window"] = {"w": self.width(), "h": self.height()}
        config.save(self.cfg)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.engine.shutdown()
        finally:
            QApplication.restoreOverrideCursor()
        e.accept()
