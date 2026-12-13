"""Loopback transfer between two engines.  Uses no internet."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import libtorrent as lt  # noqa: E402

from seedster.engine import Engine, EngineError  # noqa: E402


def make_torrent(src_file: Path, out: Path) -> None:
    fs = lt.file_storage()
    lt.add_files(fs, str(src_file))
    ct = lt.create_torrent(fs, piece_size=64 * 1024)
    lt.set_piece_hashes(ct, str(src_file.parent))
    out.write_bytes(lt.bencode(ct.generate()))


class EngineTest(unittest.TestCase):
    def test_transfer_and_resume(self):
        root = Path(tempfile.mkdtemp(prefix="wl-test-"))
        seed_dir, dl_dir = root / "seed", root / "dl"
        seed_dir.mkdir(); dl_dir.mkdir()
        payload = os.urandom(4 * 1024 * 1024)
        f = seed_dir / "payload.bin"
        f.write_bytes(payload)
        tfile = root / "payload.torrent"
        make_torrent(f, tfile)

        cfg = lambda port: {"port": port, "dht": False, "save_path": str(root / "unused")}
        a = Engine(cfg(36881), root / "stateA", str(root / "unused"))
        b = Engine(cfg(36882), root / "stateB", str(root / "unused"))
        try:
            ta = a.add(str(tfile), save_path=str(seed_dir))
            tb = b.add(str(tfile), save_path=str(dl_dir))
            self.assertEqual(ta, tb)
            with self.assertRaises(EngineError):
                b.add(str(tfile), save_path=str(dl_dir))  # duplicate
            time.sleep(1.5)
            b._find(tb).connect_peer(("127.0.0.1", 36881))
            deadline = time.time() + 60
            st = None
            while time.time() < deadline:
                st = b.statuses()[0]
                if st["progress"] >= 1.0:
                    break
                time.sleep(0.5)
            self.assertGreaterEqual(st["progress"], 1.0, f"stalled at {st}")
            self.assertEqual((dl_dir / "payload.bin").read_bytes(), payload)

            # pause / resume
            b.pause(tb); time.sleep(0.5)
            self.assertEqual(b.statuses()[0]["state"], "Paused")
            b.resume(tb)
            self.assertIn("magnet:", b.magnet(tb))

            # restart keeps the torrent
            b.shutdown()
            b2 = Engine(cfg(36883), root / "stateB", str(root / "unused"))
            try:
                time.sleep(1)
                names = [s["name"] for s in b2.statuses()]
                self.assertEqual(names, ["payload.bin"])
                b2.remove(tb)
                self.assertEqual(b2.statuses(), [])
            finally:
                b2.shutdown(2)
        finally:
            a.shutdown(2)

    def test_bad_inputs(self):
        root = Path(tempfile.mkdtemp(prefix="wl-test-"))
        e = Engine({"port": 36884, "dht": False}, root / "s", str(root / "d"))
        try:
            with self.assertRaises(EngineError):
                e.add("not a torrent")
            with self.assertRaises(EngineError):
                e.add("ftp://example.com/x.torrent")
        finally:
            e.shutdown(1)


if __name__ == "__main__":
    unittest.main()
