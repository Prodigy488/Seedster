"""Library tabs: Movies, TV Shows, Music and Images, built only from what is already in your linked folders."""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMenu, QPushButton, QTableWidget,
                               QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import config, covers, tags
from .stream import AUDIO_EXT, VIDEO_EXT

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff")
KINDS = ("movies", "tv", "music", "images")
GRID = ("images", "movies")          # shown as pictures
TREE = ("music", "tv")               # shown as an expandable list
TITLES = {"movies": "Movies", "tv": "TV Shows", "music": "Music", "images": "Images"}
EMPTY = {
    "movies": "No movies yet. Videos you download into your linked folders show up here.",
    "tv": "No TV shows yet. Episodes (S01E02, 1x02, “Season 1”…) in your linked folders show up here.",
    "music": "No music yet. Songs you download into your linked folders show up here.",
    "images": "No images yet. Pictures in your linked folders show up here.",
}
SKIP_DIRS = {"$recycle.bin", "system volume information", "node_modules", ".git", "appdata"}
MAX_FILES = 30000
MAX_DEPTH = 8
MIN_VIDEO = 8 * 1024 * 1024        # smaller videos are trailers / samples / clips, not something to browse
_TV = re.compile(r"(\bs\d{1,2}[ ._-]?e\d{1,3}\b|\b\d{1,2}x\d{2,3}\b|\bseason[ ._-]?\d+\b|\bepisode[ ._-]?\d+\b|\bs\d{2}\b)", re.I)
_SAMPLE = re.compile(r"(^|[ ._\-\[(])sample([ ._\-\])]|$)", re.I)


def classify(path: str) -> str | None:
    p = path.replace("\\", "/").lower()
    ext = os.path.splitext(p)[1]
    if ext in AUDIO_EXT:
        return "music"
    if ext in IMAGE_EXT:
        return "images"
    if ext in VIDEO_EXT:
        # the folder names count too: "Show/Season 2/Pilot.mkv" is a show even though the file name says nothing
        return "tv" if _TV.search(p) else "movies"
    return None


def describe_song(full: str, root: str) -> dict:
    """Artist / album / title / track for a song: from its tags, else from the folders and file name."""
    stem = os.path.splitext(os.path.basename(full))[0]
    t = tags.read_tags(full)
    f_artist, f_title, f_track = tags.from_filename(stem)
    parts = os.path.relpath(os.path.dirname(full), root).replace("\\", "/").split("/")
    parts = [x for x in parts if x and x != "."]
    d_album = parts[-1] if parts else ""
    d_artist = parts[-2] if len(parts) >= 2 else ""
    artist = t.get("albumartist") or t.get("artist") or f_artist or d_artist or "Unknown artist"
    album = t.get("album") or d_album or "Unknown album"
    return {"title": t.get("title") or f_title or stem, "artist": artist, "album": album,
            "track": t.get("track") or f_track or 0, "song_artist": t.get("artist") or f_artist or artist}


def scan(folders: list[str], limit: int = MAX_FILES) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    seen: set[str] = set()
    total = 0
    for root in folders:
        if not root or not os.path.isdir(root):
            continue
        base_depth = root.rstrip("\\/").count(os.sep)
        for cur, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            if cur.count(os.sep) - base_depth >= MAX_DEPTH:
                dirs[:] = []
            for f in files:
                kind = classify(f if (cur == root) else os.path.join(os.path.relpath(cur, root), f))
                if not kind:
                    continue
                full = os.path.join(cur, f)
                key = os.path.normcase(os.path.abspath(full))
                if key in seen:
                    continue
                try:
                    stt = os.stat(full)
                except OSError:
                    continue
                if f.lower().endswith(".part") or stt.st_size == 0:
                    continue
                if kind in ("movies", "tv") and (stt.st_size < MIN_VIDEO or _SAMPLE.search(f)):
                    continue
                seen.add(key)
                item = {"path": full, "name": os.path.splitext(f)[0], "folder": os.path.basename(cur),
                        "size": stt.st_size, "mtime": stt.st_mtime, "kind": kind}
                if kind == "music":
                    item.update(describe_song(full, root))
                elif kind == "movies":
                    title, year = covers.clean_movie(os.path.splitext(f)[0])
                    if cur != root and title.lower() in ("movie", "video", "film", "") or len(title) < 2:
                        title, year = covers.clean_movie(os.path.basename(cur))      # "Dune (2021)/video.mkv"
                    item.update(title=title, year=year)
                elif kind == "tv":
                    dirs_ = [x for x in os.path.relpath(cur, root).replace("\\", "/").split("/") if x and x != "."]
                    show, season, ep = covers.parse_episode(os.path.splitext(f)[0], dirs_ or [os.path.basename(root)])
                    item.update(show=show, season=season, episode=ep)
                out[kind].append(item)
                total += 1
                if total >= limit:
                    return out
    return out


def library_folders(cfg: dict, default: str = "") -> list[str]:
    seen: list[str] = []
    for f in [default or (cfg.get("engine") or {}).get("save_path", "")] + list(cfg.get("save_locations", [])):
        if f and os.path.normcase(os.path.normpath(f)) not in [os.path.normcase(os.path.normpath(x)) for x in seen]:
            seen.append(f)
    return seen


class CoverFetcher(QObject):
    """Looks posters up one at a time (politely, with a pause between lookups) and saves them for next time."""
    got = Signal(str, str)           # cache key, picture file

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.cache = covers.CoverCache(config.app_dir() / "covers")
        self._queue: list[tuple[str, str, str, int]] = []
        self._queued: set[str] = set()
        self._lock = threading.Lock()
        self._running = False

    def enabled(self) -> bool:
        return bool(self.win.cfg.get("fetch_art", True))

    def have(self, key: str) -> str | None:
        return self.cache.have(key)

    def request(self, key: str, kind: str, name: str, year: int = 0) -> None:
        if not self.enabled() or self.cache.known_missing(key) or self.cache.have(key):
            return
        with self._lock:
            if key in self._queued:
                return
            self._queued.add(key)
            self._queue.append((key, kind, name, year))
            if self._running:
                return
            self._running = True
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        import urllib.error
        throttled = 0
        while True:
            with self._lock:
                if not self._queue or not self.enabled():
                    self._queue.clear()
                    self._queued.clear()
                    self._running = False
                    return
                key, kind, name, year = self._queue.pop(0)
            try:
                data = covers.find_movie_poster(name, year) if kind == "movie" else covers.find_show_poster(name)
                if data and not QImage.fromData(data).isNull():
                    self.got.emit(key, self.cache.save(key, data))
                else:
                    self.cache.miss(key)
                throttled = 0
            except urllib.error.HTTPError as e:
                if e.code == 429 and throttled < 2:           # asked to slow down: wait and try this one again
                    throttled += 1
                    with self._lock:
                        self._queue.insert(0, (key, kind, name, year))
                    time.sleep(60)
                    continue
                with self._lock:                               # give up for now; it is tried again next time
                    self._queue.clear()
                    self._queued.clear()
                    self._running = False
                return
            except Exception:  # noqa: BLE001  (offline, timeout...)
                with self._lock:
                    self._queue.clear()
                    self._queued.clear()
                    self._running = False
                return
            with self._lock:
                self._queued.discard(key)
            time.sleep(1.2)


class LibraryIndex(QObject):
    """Scans the linked folders on a background thread and hands the four lists to the pages."""
    changed = Signal()

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.data: dict[str, list[dict]] = {k: [] for k in KINDS}
        self.scanned = 0.0
        self.busy = False
        self._again = False
        self.covers = CoverFetcher(win)
        self._done.connect(self._finish)

    def folders(self) -> list[str]:
        return library_folders(self.win.cfg, self.win.engine.save_path)

    def stale(self, secs: float = 90) -> bool:
        return not self.scanned or time.time() - self.scanned > secs

    def refresh(self) -> None:
        if self.busy:
            self._again = True
            return
        self.busy = True
        folders = self.folders()

        def work():
            try:
                res = scan(folders)
            except Exception:  # noqa: BLE001
                res = {k: [] for k in KINDS}
            self._done.emit(res)

        threading.Thread(target=work, daemon=True).start()

    _done = Signal(object)

    def _finish(self, res) -> None:
        self.data = res
        self.scanned = time.time()
        self.busy = False
        self.changed.emit()
        if self._again:
            self._again = False
            self.refresh()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "—"


class _Item(QTableWidgetItem):
    """Sorts by a number (size, date) while showing text."""

    def __init__(self, text: str, key):
        super().__init__(text)
        self.key = key

    def __lt__(self, other):
        k = getattr(other, "key", None)
        return self.key < k if k is not None else super().__lt__(other)


def reveal(path: str) -> None:
    path = os.path.normpath(path)
    if os.name == "nt" and os.path.exists(path):
        subprocess.Popen(f'explorer /select,"{path}"')
    elif os.path.isdir(os.path.dirname(path)):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


# ------------------------------------------------------------------ the pages
class LibraryPage(QWidget):
    def __init__(self, win, kind: str):
        super().__init__()
        self.win, self.kind = win, kind
        self.index: LibraryIndex = win.library
        self.rows: list[dict] = []
        title = QLabel(TITLES[kind])
        title.setObjectName("h1")
        self.count = QLabel("")
        self.count.setObjectName("muted")
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(f"Filter {TITLES[kind].lower()}…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._fill)
        link = QPushButton("Link a folder…")
        link.setToolTip("Add a folder to look in. It is also offered as a download folder.")
        link.clicked.connect(self.link_folder)
        again = QPushButton("Refresh")
        again.clicked.connect(self.index.refresh)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)

        head = QHBoxLayout()
        head.addWidget(title)
        head.addWidget(self.count)
        head.addStretch(1)
        head.addWidget(self.filter, 1)
        head.addWidget(link)
        head.addWidget(again)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 8)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addWidget(self.note)

        if kind in GRID:
            self.grid = QListWidget()
            self.grid.setViewMode(QListView.IconMode)
            self.grid.setResizeMode(QListView.Adjust)
            self.grid.setMovement(QListView.Static)
            poster = kind == "movies"
            self.grid.setIconSize(QSize(120, 180) if poster else QSize(150, 110))
            self.grid.setGridSize(QSize(152, 252) if poster else QSize(176, 150))
            self.grid.setWordWrap(True)
            self.grid.setUniformItemSizes(True)
            self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
            act = (lambda *_: self.play_selected()) if poster else self._open_image
            self.grid.itemActivated.connect(act)
            self.grid.itemDoubleClicked.connect(act)
            self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
            self.grid.customContextMenuRequested.connect(self._menu)
            lay.addWidget(self.grid, 1)
            self._thumbs = QTimer(self)
            self._thumbs.setInterval(15)
            self._thumbs.timeout.connect(self._thumb_step)
            self._todo: list[int] = []
            if poster:
                self._add_play_bar(lay)
        elif kind in TREE:
            self.tree = QTreeWidget()
            self.tree.setHeaderLabels(["Artist / album / song" if kind == "music" else "Show / season / episode",
                                       "Size", "Added"])
            self.tree.setColumnCount(3)
            self.tree.header().setStretchLastSection(False)
            self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
            self.tree.setColumnWidth(1, 110)
            self.tree.setColumnWidth(2, 110)
            self.tree.setIconSize(QSize(46, 46) if kind == "music" else QSize(46, 68))
            self.tree.setAlternatingRowColors(True)
            self.tree.setUniformRowHeights(False)
            self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
            self.tree.itemDoubleClicked.connect(lambda *_: self.play_selected())
            self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
            self.tree.customContextMenuRequested.connect(self._menu)
            lay.addWidget(self.tree, 1)
            self._art_todo: list[QTreeWidgetItem] = []
            self._art_timer = QTimer(self)
            self._art_timer.setInterval(20)
            self._art_timer.timeout.connect(self._art_step)
            self._add_play_bar(lay)
        else:
            cols = ["Name", "Folder", "Size", "Added"]
            self.table = QTableWidget(0, len(cols))
            self.table.setHorizontalHeaderLabels(cols)
            self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.table.setAlternatingRowColors(True)
            self.table.setShowGrid(False)
            self.table.verticalHeader().setVisible(False)
            self.table.verticalHeader().setDefaultSectionSize(34)
            self.table.horizontalHeader().setHighlightSections(False)
            self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            self.table.setColumnWidth(1, 200)
            self.table.setColumnWidth(2, 90)
            self.table.setColumnWidth(3, 110)
            self.table.setSortingEnabled(True)
            self.table.doubleClicked.connect(lambda _i: self.play_selected())
            self.table.setContextMenuPolicy(Qt.CustomContextMenu)
            self.table.customContextMenuRequested.connect(self._menu)
            lay.addWidget(self.table, 1)
            self._add_play_bar(lay)
        self._by_key: dict[str, list] = {}
        self.index.changed.connect(self._fill)
        self.index.covers.got.connect(self._cover_ready)
        self._fill()

    def _add_play_bar(self, lay) -> None:
        bar = QHBoxLayout()
        play = QPushButton("Play")
        play.setObjectName("primary")
        play.clicked.connect(self.play_selected)
        shuffle = QPushButton("Play all")
        shuffle.clicked.connect(self.play_all)
        show = QPushButton("Show in folder")
        show.clicked.connect(self.show_selected)
        for b in (play, shuffle, show):
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)

    # -- data
    def showEvent(self, e):          # noqa: N802
        super().showEvent(e)
        if self.index.stale() and not self.index.busy:
            self.index.refresh()

    def link_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Link a folder")
        if d:
            self.win.remember_folder(os.path.normpath(d))
            self.win.settings_page.locs.addItem(os.path.normpath(d))
            self.index.refresh()

    def _fill(self) -> None:
        q = self.filter.text().strip().lower()
        rows = [r for r in self.index.data.get(self.kind, []) if q in (r["name"] + " " + r["folder"]).lower()]
        rows.sort(key=lambda r: r["name"].lower())
        self.rows = rows
        total = len(self.index.data.get(self.kind, []))
        self.count.setText(f"{total} found" if not q else f"{len(rows)} of {total}")
        folders = self.index.folders()
        if self.index.busy and not total:
            self.note.setText("Looking through your linked folders…")
        elif not total:
            self.note.setText(EMPTY[self.kind] + "  Looking in: " + (", ".join(folders) or "no folder yet") + ".")
        else:
            self.note.setText("Showing what is in your linked folders: " + ", ".join(folders) + ".")
        if self.kind == "images":
            self._fill_grid()
        elif self.kind == "music":
            self._fill_music()
        elif self.kind == "movies":
            self._fill_posters()
        elif self.kind == "tv":
            self._fill_tv()
        else:
            self._fill_table()

    def _fill_music(self) -> None:
        """Artist > album > songs in track order, with each album's cover picture when there is one."""
        tr = self.tree
        self._art_timer.stop()
        tr.clear()
        self._art_todo = []
        bold = QFont(tr.font())
        bold.setBold(True)
        by_artist: dict[str, dict[str, list[dict]]] = {}
        for r in self.rows:
            by_artist.setdefault(r["artist"], {}).setdefault(r["album"], []).append(r)
        for artist in sorted(by_artist, key=lambda a: (a == "Unknown artist", a.lower())):
            albums = by_artist[artist]
            n_songs = sum(len(v) for v in albums.values())
            a_item = QTreeWidgetItem([artist, f"{n_songs} song{'s' if n_songs != 1 else ''}", ""])
            a_item.setFont(0, bold)
            a_item.setData(0, Qt.UserRole, None)
            tr.addTopLevelItem(a_item)
            for album in sorted(albums, key=str.lower):
                songs = sorted(albums[album], key=lambda r: (r["track"] or 999, r["title"].lower()))
                al = QTreeWidgetItem([album, f"{len(songs)} song{'s' if len(songs) != 1 else ''}", ""])
                al.setFont(0, bold)
                al.setSizeHint(0, QSize(100, 52))
                al.setData(0, Qt.UserRole + 1, songs[0]["path"])
                a_item.addChild(al)
                self._art_todo.append(al)
                for r in songs:
                    label = (f"{r['track']:02d}  " if r["track"] else "") + r["title"]
                    if r["song_artist"] != artist:
                        label += f"   —  {r['song_artist']}"
                    it = QTreeWidgetItem([label, human_size(r["size"]), time.strftime("%d %b %Y", time.localtime(r["mtime"]))])
                    it.setData(0, Qt.UserRole, r["path"])
                    it.setToolTip(0, r["path"])
                    al.addChild(it)
            a_item.setExpanded(len(by_artist) <= 6 or bool(self.filter.text().strip()))
            if a_item.isExpanded():
                for k in range(a_item.childCount()):
                    a_item.child(k).setExpanded(bool(self.filter.text().strip()) or len(self.rows) <= 150)
        self._art_timer.start()

    # -- posters for movies and shows
    def _placeholder(self, text: str, w: int, h: int) -> QPixmap:
        pm = QPixmap(w, h)
        pm.fill(QColor(60, 66, 80))
        p = QPainter(pm)
        p.setPen(QColor(200, 205, 220))
        f = p.font()
        f.setPointSize(10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(pm.rect().adjusted(8, 8, -8, -8), Qt.AlignCenter | Qt.TextWordWrap, text)
        p.end()
        return pm

    def _poster_icon(self, path: str, w: int, h: int) -> QIcon | None:
        img = QImage(path)
        if img.isNull():
            return None
        sc = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        return QIcon(QPixmap.fromImage(sc.copy((sc.width() - w) // 2, (sc.height() - h) // 2, w, h)))

    def _track(self, key: str, holder, kind: str, name: str, year: int) -> None:
        """Use the saved poster now if there is one, else ask for it and fill it in when it arrives."""
        self._by_key.setdefault(key, []).append(holder)
        got = self.index.covers.have(key)
        if got:
            self._cover_ready(key, got)
        else:
            self.index.covers.request(key, kind, name, year)

    def _cover_ready(self, key: str, path: str) -> None:
        for h in self._by_key.get(key, []):
            try:
                if isinstance(h, QTreeWidgetItem):
                    ic = self._poster_icon(path, 46, 68)
                    if ic:
                        h.setIcon(0, ic)
                else:
                    ic = self._poster_icon(path, 120, 180)
                    if ic:
                        h.setIcon(ic)
            except RuntimeError:           # the row was cleared while the picture was on its way
                pass

    def _fill_posters(self) -> None:
        g = self.grid
        g.clear()
        self._by_key = {}
        for r in self.rows:
            label = r["title"] + (f" ({r['year']})" if r["year"] else "")
            it = QListWidgetItem(QIcon(self._placeholder(r["title"], 120, 180)), label)
            it.setData(Qt.UserRole, r["path"])
            it.setToolTip(r["path"])
            it.setSizeHint(QSize(152, 252))
            g.addItem(it)
            self._track(covers.movie_key(r["title"], r["year"]), it, "movie", r["title"], r["year"])

    def _fill_tv(self) -> None:
        tr = self.tree
        tr.clear()
        self._by_key = {}
        bold = QFont(tr.font())
        bold.setBold(True)
        shows: dict[str, list[dict]] = {}
        for r in self.rows:
            shows.setdefault(r["show"], []).append(r)
        for show in sorted(shows, key=lambda x: (x == "Unknown show", x.lower())):
            eps = shows[show]
            top = QTreeWidgetItem([show, f"{len(eps)} episode{'s' if len(eps) != 1 else ''}", ""])
            top.setFont(0, bold)
            top.setSizeHint(0, QSize(100, 74))
            top.setIcon(0, QIcon(self._placeholder(show, 46, 68)))
            tr.addTopLevelItem(top)
            self._track(covers.show_key(show), top, "show", show, 0)
            by_season: dict[int, list[dict]] = {}
            for r in eps:
                by_season.setdefault(r["season"], []).append(r)
            for season in sorted(by_season):
                lst = sorted(by_season[season], key=lambda r: (r["episode"] or 999, r["name"].lower()))
                sn = QTreeWidgetItem([f"Season {season}" if season else "Episodes", f"{len(lst)}", ""])
                sn.setFont(0, bold)
                top.addChild(sn)
                for r in lst:
                    label = (f"{r['episode']:02d}  " if r["episode"] else "") + r["name"]
                    it = QTreeWidgetItem([label, human_size(r["size"]),
                                          time.strftime("%d %b %Y", time.localtime(r["mtime"]))])
                    it.setData(0, Qt.UserRole, r["path"])
                    it.setToolTip(0, r["path"])
                    sn.addChild(it)
            top.setExpanded(len(shows) <= 4 or bool(self.filter.text().strip()))

    def _art_step(self) -> None:
        for _ in range(3):
            if not self._art_todo:
                self._art_timer.stop()
                return
            al = self._art_todo.pop(0)
            try:
                data = tags.cover_bytes(al.data(0, Qt.UserRole + 1))
            except Exception:  # noqa: BLE001
                data = None
            if not data:
                continue
            img = QImage.fromData(data)
            if not img.isNull():
                al.setIcon(0, QIcon(QPixmap.fromImage(img.scaled(46, 46, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))))

    def _music_songs(self, item: QTreeWidgetItem) -> list[str]:
        """Every song under an artist or album row, or the song itself."""
        p = item.data(0, Qt.UserRole)
        if p:
            return [p]
        out: list[str] = []
        for i in range(item.childCount()):
            out += self._music_songs(item.child(i))
        return out

    def _fill_table(self) -> None:
        t = self.table
        t.setSortingEnabled(False)
        t.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            a = _Item(r["name"], r["name"].lower())
            a.setData(Qt.UserRole, r["path"])
            a.setToolTip(r["path"])
            t.setItem(i, 0, a)
            t.setItem(i, 1, _Item(r["folder"], r["folder"].lower()))
            t.setItem(i, 2, _Item(human_size(r["size"]), r["size"]))
            t.setItem(i, 3, _Item(time.strftime("%d %b %Y", time.localtime(r["mtime"])), r["mtime"]))
        t.setSortingEnabled(True)
        t.sortByColumn(0, Qt.AscendingOrder)

    def _fill_grid(self) -> None:
        self._thumbs.stop()
        g = self.grid
        g.clear()
        blank = QPixmap(150, 110)
        blank.fill(Qt.transparent)
        for r in self.rows:
            it = QListWidgetItem(QIcon(blank), r["name"])
            it.setData(Qt.UserRole, r["path"])
            it.setToolTip(r["path"])
            it.setSizeHint(QSize(176, 150))
            g.addItem(it)
        self._todo = list(range(len(self.rows)))
        self._thumbs.start()

    def _thumb_step(self) -> None:
        for _ in range(6):
            if not self._todo:
                self._thumbs.stop()
                return
            i = self._todo.pop(0)
            it = self.grid.item(i)
            if it is None:
                continue
            rd = QImageReader(it.data(Qt.UserRole))
            rd.setAutoTransform(True)
            sz = rd.size()
            if sz.isValid():
                rd.setScaledSize(sz.scaled(150, 110, Qt.KeepAspectRatio))
            img = rd.read()
            if not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))

    # -- actions
    def _paths(self) -> list[str]:
        if self.kind in TREE:
            out: list[str] = []
            for it in self.tree.selectedItems():
                for p in self._music_songs(it):
                    if p not in out:
                        out.append(p)
            return out
        if self.kind in GRID:
            return [i.data(Qt.UserRole) for i in self.grid.selectedItems()]
        return [self.table.item(r, 0).data(Qt.UserRole) for r in sorted({i.row() for i in self.table.selectedItems()})]

    def _ordered(self) -> list[str]:
        """Paths in the order the list is showing them (it may be sorted by size or date)."""
        if self.kind in GRID:
            return [self.grid.item(i).data(Qt.UserRole) for i in range(self.grid.count())]
        if self.kind in TREE:
            out: list[str] = []
            for i in range(self.tree.topLevelItemCount()):
                out += self._music_songs(self.tree.topLevelItem(i))
            return out
        return [self.table.item(r, 0).data(Qt.UserRole) for r in range(self.table.rowCount())]

    def play_selected(self) -> None:
        sel = self._paths()
        if not sel:
            return self.win.statusBar().showMessage("Pick something to play first.", 4000)
        order = self._ordered()
        first = sel[0]
        picked = self.tree.selectedItems() if self.kind in TREE else []
        if self.kind == "movies":
            queue = sel                                           # a film plays on its own
        elif self.kind in TREE and len(picked) == 1 and picked[0].data(0, Qt.UserRole) is None:
            queue = sel                                           # an artist, album, show or season: just that, in order
        elif self.kind in TREE and len(sel) == 1 and first in order:
            # one song or episode: carry on through the rest of its album / show
            ctx = picked[0].parent() if self.kind == "music" else (picked[0].parent().parent() if picked[0].parent() is not None else None)
            songs = self._music_songs(ctx) if ctx is not None else [first]
            queue = songs[songs.index(first):] if first in songs else [first]
        else:
            # one item: play it and everything after it; several: play just those, in list order
            queue = [p for p in order if p in set(sel)] if len(sel) > 1 else order[order.index(first):]
        self.play(queue)

    def play_all(self) -> None:
        self.play(self._ordered())

    def play(self, paths: list[str]) -> None:
        paths = [p for p in paths if os.path.exists(p)]
        if not paths:
            return self.win.statusBar().showMessage("That file is no longer there. Press Refresh.", 5000)
        if self.win.cfg.get("player_mode", "builtin") != "builtin":
            QDesktopServices.openUrl(QUrl.fromLocalFile(paths[0]))
            return
        self.win.play_local(paths, TITLES[self.kind])

    def show_selected(self) -> None:
        sel = self._paths()
        if sel:
            reveal(sel[0])

    def _open_image(self, _item=None) -> None:
        paths = [self.grid.item(i).data(Qt.UserRole) for i in range(self.grid.count())]
        cur = self.grid.currentItem()
        if cur is not None:
            ImageViewer(self.win, paths, paths.index(cur.data(Qt.UserRole))).exec()

    def _menu(self, pos) -> None:
        w = self.grid if self.kind in GRID else (self.tree if self.kind in TREE else self.table)
        if not self._paths():
            return
        m = QMenu(self)
        if self.kind == "images":
            m.addAction("Open", self._open_image)
        else:
            m.addAction("Play", self.play_selected)
        m.addAction("Show in folder", self.show_selected)
        m.addAction("Open with the default app", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._paths()[0])))
        m.exec(w.viewport().mapToGlobal(pos))


class ImageViewer(QDialog):
    """Full-size picture with Left / Right to move through the folder's images and Esc to close."""

    def __init__(self, win, paths: list[str], pos: int):
        super().__init__(win)
        self.paths, self.pos = paths, pos
        self.resize(1000, 700)
        self.label = QLabel(alignment=Qt.AlignCenter)
        self.label.setMinimumSize(100, 100)
        self.caption = QLabel("")
        self.caption.setObjectName("muted")
        self.caption.setAlignment(Qt.AlignCenter)
        prev, nxt = QPushButton("◀"), QPushButton("▶")
        prev.clicked.connect(lambda: self.step(-1))
        nxt.clicked.connect(lambda: self.step(1))
        row = QHBoxLayout()
        row.addWidget(prev)
        row.addWidget(self.caption, 1)
        row.addWidget(nxt)
        lay = QVBoxLayout(self)
        lay.addWidget(self.label, 1)
        lay.addLayout(row)
        self._show()

    def _show(self) -> None:
        p = self.paths[self.pos]
        rd = QImageReader(p)
        rd.setAutoTransform(True)
        img = rd.read()
        self.setWindowTitle(os.path.basename(p))
        self.caption.setText(f"{os.path.basename(p)}   ({self.pos + 1} of {len(self.paths)})")
        self._img = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        self._fit()

    def _fit(self) -> None:
        if self._img.isNull():
            self.label.setText("This picture can't be shown.")
        else:
            self.label.setPixmap(self._img.scaled(self.label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def step(self, d: int) -> None:
        self.pos = (self.pos + d) % len(self.paths)
        self._show()

    def resizeEvent(self, e):         # noqa: N802
        super().resizeEvent(e)
        if hasattr(self, "_img"):
            self._fit()

    def keyPressEvent(self, e):       # noqa: N802
        if e.key() in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Space):
            self.step(1)
        elif e.key() in (Qt.Key_Left, Qt.Key_Up):
            self.step(-1)
        else:
            super().keyPressEvent(e)
