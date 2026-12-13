"""Stage -> choose files -> commit, plus URL / page resolution.  No internet needed."""
import functools
import http.server
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import libtorrent as lt  # noqa: E402

from wirelime.engine import Engine, EngineError  # noqa: E402


def make_multi_torrent(folder: Path, out: Path) -> None:
    fs = lt.file_storage()
    lt.add_files(fs, str(folder))
    ct = lt.create_torrent(fs, piece_size=32 * 1024)
    lt.set_piece_hashes(ct, str(folder.parent))
    out.write_bytes(lt.bencode(ct.generate()))


def wait(pred, secs=60):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.4)
    return False


class StagingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wl-stage-"))
        self.src = self.root / "pack"
        self.src.mkdir()
        self.data = {"keep.bin": os.urandom(300_000), "skip.bin": os.urandom(300_000), "also.bin": os.urandom(100_000)}
        for n, d in self.data.items():
            (self.src / n).write_bytes(d)
        self.tfile = self.root / "pack.torrent"
        make_multi_torrent(self.src, self.tfile)
        self.engines = []

    def tearDown(self):
        for e in self.engines:
            e.shutdown(1)

    def engine(self, port, name):
        e = Engine({"port": port, "dht": False}, self.root / name, str(self.root / (name + "-dl")))
        self.engines.append(e)
        return e

    def test_magnet_staging_picks_files(self):
        seed = self.engine(36901, "seed")
        tid = seed.add(str(self.tfile), save_path=str(self.root))  # seeds from ./pack
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        magnet = seed.magnet(tid)

        leech = self.engine(36902, "leech")
        ltid = leech.stage(magnet)
        self.assertEqual(leech.statuses(), [], "staged torrents must be hidden from the downloads list")
        leech._find(ltid).connect_peer(("127.0.0.1", 36901))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30), "metadata never arrived")
        info = leech.stage_info(ltid)
        real = [f for f in info["files"] if not f["pad"]]  # libtorrent adds hidden padding files
        self.assertEqual(sorted(f["path"].split(os.sep)[-1] for f in real),
                         ["also.bin", "keep.bin", "skip.bin"])
        wanted = [(not f["pad"]) and not f["path"].endswith("skip.bin") for f in info["files"]]
        dest = self.root / "chosen"
        time.sleep(1)
        self.assertFalse(any(dest.rglob("*")) if dest.exists() else False)
        leech.commit(ltid, str(dest), wanted)
        leech._find(ltid).connect_peer(("127.0.0.1", 36901))
        self.assertTrue(wait(lambda: leech.statuses() and leech.statuses()[0]["progress"] >= 1.0, 60),
                        f"stalled: {leech.statuses()}")
        got = {p.name: p.read_bytes() for p in dest.rglob("*") if p.is_file() and not p.name.startswith(".")}
        self.assertEqual(got.get("keep.bin"), self.data["keep.bin"])
        self.assertEqual(got.get("also.bin"), self.data["also.bin"])
        self.assertNotIn("skip.bin", got, "an unticked file was downloaded")

    def test_discard_and_duplicate(self):
        e = self.engine(36903, "d")
        tid = e.stage(str(self.tfile))
        with self.assertRaises(EngineError):
            e.stage(str(self.tfile))
        e.discard(tid)
        self.assertEqual(e.statuses(), [])
        self.assertIsNone(e.stage_info(tid))
        e.stage(str(self.tfile))  # can be staged again after discard

    def test_url_and_page_with_magnet(self):
        e = self.engine(36904, "u")
        (self.root / "page.html").write_text(
            '<html><a href="magnet:?xt=urn:btih:' + "ab" * 20 + '&amp;dn=Hello">get</a></html>')
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(self.root))
        handler.log_message = lambda *a, **k: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            t1 = e.stage(base + "/pack.torrent")
            self.assertTrue(e.stage_info(t1)["has_meta"])
            t2 = e.stage(base + "/page.html")
            self.assertEqual(t2, "ab" * 20)
            with self.assertRaises(EngineError):
                e.stage(base + "/nothing.html")  # 404 -> friendly error
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
