"""Stream a file from a torrent while it downloads.

A tiny web server on 127.0.0.1 hands the file to any media player (VLC, mpv, Windows Media Player...). When the
player asks for a byte range, the server asks libtorrent for exactly those pieces first and waits until they have
arrived, so playing, pausing and skipping around all work before the download has finished.
"""
from __future__ import annotations

import mimetypes
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VIDEO_EXT = (".mkv", ".mp4", ".avi", ".mov", ".wmv", ".m4v", ".webm", ".ts", ".flv", ".mpg", ".mpeg", ".m2ts")
AUDIO_EXT = (".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".aac")
CHUNK = 256 * 1024
PIECE_WAIT = 90.0  # give up on a piece that never arrives


class StreamServer:
    def __init__(self, engine):
        self.engine = engine
        self._last: dict[str, int] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_HEAD(self):
                outer._serve(self, head=True)

            def do_GET(self):
                outer._serve(self, head=False)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="wl-stream").start()

    def url(self, tid: str, index: int, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/s/{tid}/{index}/{urllib.parse.quote(os.path.basename(name))}"

    def close(self):
        try:
            self.httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _serve(self, req: BaseHTTPRequestHandler, head: bool) -> None:
        parts = req.path.split("?")[0].split("/")
        try:
            tid, index = parts[2], int(parts[3])
            h = self.engine._find(tid)
            ti = h.torrent_file() if h else None
            if ti is None:
                raise LookupError
            fs = ti.files()
            size = fs.file_size(index)
        except Exception:  # noqa: BLE001 - unknown torrent or file
            req.send_error(404)
            return
        start, end = 0, size - 1
        rng = req.headers.get("Range")
        partial = False
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a == "":                       # suffix range: last N bytes
                    start = max(0, size - int(b))
                else:
                    start = int(a)
                    end = int(b) if b else size - 1
                partial = True
            except ValueError:
                req.send_error(400)
                return
        end = min(end, size - 1)
        if start >= size or start > end:
            req.send_response(416)
            req.send_header("Content-Range", f"bytes */{size}")
            req.send_header("Content-Length", "0")
            req.end_headers()
            return
        ctype = mimetypes.guess_type(fs.file_path(index))[0] or "application/octet-stream"
        req.send_response(206 if partial else 200)
        req.send_header("Content-Type", ctype)
        req.send_header("Accept-Ranges", "bytes")
        req.send_header("Content-Length", str(end - start + 1))
        if partial:
            req.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        req.end_headers()
        if head:
            return
        try:
            self._send_range(req, h, ti, index, start, end)
        except (BrokenPipeError, ConnectionError, OSError, TimeoutError):
            pass  # the player closed the connection (it skipped, or stopped)

    def _want(self, h, ti, index: int, pos: int, skip: int = 0) -> None:
        """Ask for the pieces from ``pos`` onward first, most urgent first."""
        try:
            tid = str(h.info_hashes().get_best())
            self.engine.stream_window(tid, index, pos)
            last = self._last.get(tid)
            if last is None or abs(pos - last) > 24 * 1024 * 1024:   # a real seek: forget the old plan
                h.clear_piece_deadlines()
            self._last[tid] = pos
            first = ti.map_file(index, pos, 1).piece
            count = max(6, min(40, (16 * 1024 * 1024) // max(ti.piece_length(), 1)))
            for n in range(skip, count):               # the first few are requested by _send_range itself
                if first + n < ti.num_pieces():
                    h.set_piece_deadline(first + n, 120 * (n + 1))
        except Exception:  # noqa: BLE001
            pass

    def _send_range(self, req, h, ti, index: int, start: int, end: int) -> None:
        """Send the bytes, always keeping the next few pieces already on their way so the player never waits on us."""
        tid = str(h.info_hashes().get_best())
        eng = self.engine
        pos = start
        plen = max(ti.piece_length(), 1)
        look = max(2, min(6, (24 * 1024 * 1024) // plen))        # pieces requested ahead of the one being sent
        self._want(h, ti, index, pos, look)
        last_piece = ti.map_file(index, end, 1).piece
        pending: dict[int, list] = {}
        sent = 0
        try:
            while pos <= end:
                loc = ti.map_file(index, pos, 1)
                piece, offset = loc.piece, loc.start
                for rank, p in enumerate(range(piece, min(piece + look, last_piece + 1))):
                    if p not in pending:
                        slot = eng.request_piece(tid, p, 150 + 250 * rank)
                        if slot is None:
                            raise TimeoutError
                        pending[p] = slot
                data = eng.take_piece(tid, piece, pending.pop(piece), PIECE_WAIT)
                if data is None:
                    raise TimeoutError
                take = min(len(data) - offset, end - pos + 1)
                req.wfile.write(data[offset:offset + take])
                pos += take
                sent += 1
                if sent % 6 == 0:
                    self._want(h, ti, index, pos, look)
        finally:
            for p in pending:                      # the player left (a seek or stop): forget what it no longer needs
                eng.drop_piece(tid, p)
