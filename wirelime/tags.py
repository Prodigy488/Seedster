"""Song details (title, artist, album, track number, cover picture) read straight from the files.

MP3 (ID3), FLAC and M4A/AAC are understood. Anything unreadable just returns nothing, and the caller falls back to the
folder and file names, so a strange file can never break the Music tab."""
from __future__ import annotations

import os
import re
import struct

COVER_NAMES = ("cover", "folder", "front", "album", "albumart", "albumartsmall", "thumb")
COVER_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_MAX_ART = 12 * 1024 * 1024


def _text(enc: int, b: bytes) -> str:
    try:
        if enc == 0:
            s = b.decode("latin-1")
        elif enc == 1:
            s = b.decode("utf-16")
        elif enc == 2:
            s = b.decode("utf-16-be")
        else:
            s = b.decode("utf-8")
    except UnicodeDecodeError:
        s = b.decode("latin-1", "replace")
    return s.split("\x00")[0].strip()


def _syncsafe(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def _num(s: str) -> int:
    m = re.match(r"\d+", s or "")
    return int(m.group()) if m else 0


def _id3(f, art: bool) -> dict:
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3":
        return {}
    ver = head[3]
    end = 10 + _syncsafe(head[6:10])
    if head[5] & 0x40 and ver >= 3:                       # extended header: skip it
        ext = f.read(4)
        f.seek((_syncsafe(ext) if ver == 4 else struct.unpack(">I", ext)[0]) - (4 if ver == 4 else 0), 1)
    out: dict = {}
    ids = {"TIT2": "title", "TPE1": "artist", "TALB": "album", "TRCK": "track", "TPE2": "albumartist",
           "TT2": "title", "TP1": "artist", "TAL": "album", "TRK": "track", "TP2": "albumartist"}
    while f.tell() + 10 <= end:
        if ver == 2:
            h = f.read(6)
            if len(h) < 6 or h[0] == 0:
                break
            fid, sz = h[:3].decode("latin-1"), int.from_bytes(h[3:6], "big")
        else:
            h = f.read(10)
            if len(h) < 10 or h[0] == 0:
                break
            fid = h[:4].decode("latin-1")
            sz = _syncsafe(h[4:8]) if ver == 4 else struct.unpack(">I", h[4:8])[0]
        if sz <= 0 or f.tell() + sz > end + 1:
            break
        if fid in ids and sz < 4096:
            body = f.read(sz)
            if body:
                out[ids[fid]] = _text(body[0], body[1:])
        elif art and fid in ("APIC", "PIC") and sz < _MAX_ART and "art" not in out:
            body = f.read(sz)
            enc, rest = body[0], body[1:]
            rest = rest[3:] if fid == "PIC" else (rest.split(b"\x00", 1)[1] if b"\x00" in rest else b"")
            rest = rest[1:]                                        # picture type
            term = b"\x00\x00" if enc in (1, 2) else b"\x00"
            k = rest.find(term)
            while enc in (1, 2) and k != -1 and k % 2:
                k = rest.find(term, k + 1)
            if k != -1 and len(rest) - k > 100:
                out["art"] = rest[k + len(term):]
        else:
            f.seek(sz, 1)
        if not art and {"title", "artist", "album", "track"} <= out.keys():
            break
    return out


def _flac(f, art: bool) -> dict:
    if f.read(4) != b"fLaC":
        return {}
    out: dict = {}
    while True:
        h = f.read(4)
        if len(h) < 4:
            break
        last, typ, ln = h[0] & 0x80, h[0] & 0x7F, int.from_bytes(h[1:4], "big")
        if typ == 4:
            b = f.read(ln)
            try:
                p = 0
                vl = struct.unpack("<I", b[p:p + 4])[0]
                p += 4 + vl
                cnt = struct.unpack("<I", b[p:p + 4])[0]
                p += 4
                for _ in range(cnt):
                    cl = struct.unpack("<I", b[p:p + 4])[0]
                    kv = b[p + 4:p + 4 + cl].decode("utf-8", "replace")
                    p += 4 + cl
                    k, _, v = kv.partition("=")
                    k = k.lower()
                    key = {"title": "title", "artist": "artist", "album": "album", "tracknumber": "track",
                           "albumartist": "albumartist"}.get(k)
                    if key:
                        out[key] = v.strip()
            except (struct.error, IndexError):
                pass
        elif typ == 6 and art and ln < _MAX_ART:
            b = f.read(ln)
            try:
                p = 4
                ml = struct.unpack(">I", b[p:p + 4])[0]
                p += 4 + ml
                dl = struct.unpack(">I", b[p:p + 4])[0]
                p += 4 + dl + 16
                dn = struct.unpack(">I", b[p:p + 4])[0]
                out.setdefault("art", b[p + 4:p + 4 + dn])
            except (struct.error, IndexError):
                pass
        else:
            f.seek(ln, 1)
        if last:
            break
    return out


def _mp4(f, art: bool) -> dict:
    """Walk moov > udta > meta > ilst for the name, artist, album and cover."""
    out: dict = {}
    names = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album", b"aART": "albumartist"}

    def atoms(buf: bytes, start: int, end: int):
        i = start
        while i + 8 <= end:
            sz, typ = struct.unpack(">I4s", buf[i:i + 8])
            hdr = 8
            if sz == 1 and i + 16 <= end:
                sz, hdr = struct.unpack(">Q", buf[i + 8:i + 16])[0], 16
            if sz == 0:
                sz = end - i
            if sz < hdr:
                return
            yield typ, i + hdr, min(i + sz, end)
            i += sz

    size = os.fstat(f.fileno()).st_size
    # the tags sit in moov, which is usually at the front but sometimes at the very end of the file
    pos = 0
    moov = None
    while pos + 8 <= size:
        f.seek(pos)
        h = f.read(8)
        if len(h) < 8:
            break
        sz, typ = struct.unpack(">I4s", h)
        if sz == 1:
            sz = struct.unpack(">Q", f.read(8))[0]
        elif sz == 0:
            sz = size - pos
        if sz < 8:
            break
        if typ == b"moov":
            if sz > 32 * 1024 * 1024:
                return out
            f.seek(pos)
            moov = f.read(sz)
            break
        pos += sz
    if not moov:
        return out
    for t1, s1, e1 in atoms(moov, 8, len(moov)):
        if t1 != b"udta":
            continue
        for t2, s2, e2 in atoms(moov, s1, e1):
            if t2 != b"meta":
                continue
            for t3, s3, e3 in atoms(moov, s2 + 4, e2):
                if t3 != b"ilst":
                    continue
                for t4, s4, e4 in atoms(moov, s3, e3):
                    for t5, s5, e5 in atoms(moov, s4, e4):
                        if t5 != b"data":
                            continue
                        val = moov[s5 + 8:e5]
                        if t4 in names:
                            out[names[t4]] = val.decode("utf-8", "replace").strip()
                        elif t4 == b"trkn" and len(val) >= 4:
                            out["track"] = str(struct.unpack(">H", val[2:4])[0])
                        elif t4 == b"covr" and art and len(val) < _MAX_ART:
                            out.setdefault("art", val)
    return out


def read_tags(path: str, art: bool = False) -> dict:
    """{'title','artist','album','albumartist','track'(int),'art'(bytes, only when asked)} - missing keys are left out."""
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            if ext == ".mp3":
                t = _id3(f, art)
            elif ext == ".flac":
                t = _flac(f, art)
            elif ext in (".m4a", ".aac", ".mp4"):
                t = _mp4(f, art)
            else:
                t = {}
    except (OSError, ValueError, struct.error):
        return {}
    if "track" in t:
        t["track"] = _num(t["track"])
    return {k: v for k, v in t.items() if v}


def folder_cover(folder: str) -> str | None:
    """A cover.jpg / folder.png style picture sitting next to the songs."""
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    best = None
    for n in names:
        base, ext = os.path.splitext(n)
        if ext.lower() in COVER_EXT and base.lower() in COVER_NAMES:
            rank = COVER_NAMES.index(base.lower())
            if best is None or rank < best[0]:
                best = (rank, n)
    return os.path.join(folder, best[1]) if best else None


def cover_bytes(path: str) -> bytes | None:
    """The best picture for a song: one embedded in the file, else the folder's cover image."""
    pic = read_tags(path, art=True).get("art")
    if pic:
        return pic
    c = folder_cover(os.path.dirname(path))
    if c:
        try:
            if os.path.getsize(c) < _MAX_ART:
                with open(c, "rb") as f:
                    return f.read()
        except OSError:
            return None
    return None


def from_filename(stem: str) -> tuple[str, str, int]:
    """'03 - Artist - Title' / 'Artist - Title' / '03. Title' -> (artist, title, track)."""
    track = 0
    m = re.match(r"^\s*(\d{1,3})\s*[-._)]\s*(.+)$", stem)
    if m:
        track, stem = int(m.group(1)), m.group(2)
    m = re.match(r"^\s*(.+?)\s+-\s+(.+?)\s*$", stem)
    if m:
        return m.group(1).strip(), m.group(2).strip(), track
    return "", stem.strip(), track
