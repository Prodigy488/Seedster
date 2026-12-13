import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wirelime import library, tags  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 300


def ss(n):
    return bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127])


def frame(fid, body):
    return fid.encode() + struct.pack(">I", len(body)) + b"\x00\x00" + body


def make_mp3(path: Path, title, artist, album, track, art=True):
    body = frame("TIT2", b"\x03" + title.encode()) + frame("TPE1", b"\x03" + artist.encode()) \
        + frame("TALB", b"\x03" + album.encode()) + frame("TRCK", b"\x00" + track.encode())
    if art:
        body += frame("APIC", b"\x00image/png\x00\x03front\x00" + PNG)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"ID3\x03\x00\x00" + ss(len(body)) + body + b"\xff\xfb" * 500)


def make_flac(path: Path, **kv):
    vendor = b"t"
    com = b"".join(struct.pack("<I", len(x)) + x for x in (f"{k.upper()}={v}".encode() for k, v in kv.items()))
    vc = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(kv)) + com
    pic = struct.pack(">I", 3) + struct.pack(">I", 9) + b"image/png" + struct.pack(">I", 0) + struct.pack(">IIII", 1, 1, 24, 0) \
        + struct.pack(">I", len(PNG)) + PNG
    blocks = b"\x04" + len(vc).to_bytes(3, "big") + vc + b"\x86" + len(pic).to_bytes(3, "big") + pic
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fLaC" + blocks + b"\x00" * 100)


class TagTests(unittest.TestCase):
    def test_mp3_and_flac_tags_and_cover(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "a.mp3"
            make_mp3(m, "Bohemian Rhapsody", "Queen", "A Night at the Opera", "11/12")
            t = tags.read_tags(str(m), art=True)
            self.assertEqual((t["title"], t["artist"], t["album"], t["track"]), ("Bohemian Rhapsody", "Queen", "A Night at the Opera", 11))
            self.assertEqual(t["art"], PNG)
            self.assertNotIn("art", tags.read_tags(str(m)))
            f = Path(d) / "b.flac"
            make_flac(f, title="Song", artist="Band", album="LP", tracknumber="3")
            t = tags.read_tags(str(f), art=True)
            self.assertEqual((t["title"], t["artist"], t["album"], t["track"]), ("Song", "Band", "LP", 3))
            self.assertEqual(t["art"], PNG)

    def test_garbage_and_missing_files_are_harmless(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.mp3"
            bad.write_bytes(b"ID3\x03\x00\x00" + ss(5000) + b"\xff" * 50)
            self.assertEqual(tags.read_tags(str(bad)), {})
            self.assertEqual(tags.read_tags(str(Path(d) / "nope.flac")), {})
            self.assertEqual(tags.read_tags(str(bad.with_suffix(".txt"))), {})

    def test_folder_cover_and_filename_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "Cover.JPG").write_bytes(b"x" * 10)
            (Path(d) / "other.jpg").write_bytes(b"x")
            self.assertTrue(tags.folder_cover(d).lower().endswith("cover.jpg"))
        self.assertEqual(tags.from_filename("03 - Pink Floyd - Time"), ("Pink Floyd", "Time", 3))
        self.assertEqual(tags.from_filename("Daft Punk - One More Time"), ("Daft Punk", "One More Time", 0))
        self.assertEqual(tags.from_filename("07. Just A Title"), ("", "Just A Title", 7))

    def test_library_organizes_music_by_artist_and_album(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_mp3(root / "x" / "1.mp3", "One", "Queen", "Opera", "1", art=False)       # tags win over folders
            (root / "Pink Floyd" / "The Wall").mkdir(parents=True)
            (root / "Pink Floyd" / "The Wall" / "02 - Another Brick.mp3").write_bytes(b"\xff\xfb" * 500)   # folders
            (root / "Someone - Loose Song.mp3").write_bytes(b"\xff\xfb" * 500)            # file name only
            songs = {s["title"]: s for s in library.scan([str(root)])["music"]}
            self.assertEqual((songs["One"]["artist"], songs["One"]["album"]), ("Queen", "Opera"))
            s = songs["Another Brick"]
            self.assertEqual((s["artist"], s["album"], s["track"]), ("Pink Floyd", "The Wall", 2))
            self.assertEqual(songs["Loose Song"]["artist"], "Someone")


if __name__ == "__main__":
    unittest.main()
