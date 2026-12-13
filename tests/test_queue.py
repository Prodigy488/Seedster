"""The download queue, forced starts, priorities, per-torrent limits and the details data."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import libtorrent as lt  # noqa: E402

from seedster.engine import Engine  # noqa: E402
from tests.test_staging import make_multi_torrent, wait  # noqa: E402


def state_of(e, tid):
    return next(s for s in e.statuses() if s["id"] == tid)


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wl-queue2-"))
        self.torrents = []
        for n in range(3):
            d = self.root / f"item{n}"
            d.mkdir()
            (d / "data.bin").write_bytes(os.urandom(400_000))
            (d / "extra.txt").write_bytes(os.urandom(50_000))
            make_multi_torrent(d, self.root / f"item{n}.torrent")
            self.torrents.append(str(self.root / f"item{n}.torrent"))
        self.cfg = {"port": 36961, "dht": False, "max_downloads": 1}
        self.eng = Engine(self.cfg, self.root / "state", str(self.root / "dl"))

    def tearDown(self):
        self.eng.shutdown(1)

    def test_queue_limits_active_downloads_and_force_start_overrides(self):
        e = self.eng
        # no seed exists, so nothing finishes: the first torrent occupies the only slot
        ids = []
        for t in self.torrents:
            tid = e.add(t, save_path=str(self.root / "dl"))
            ids.append(tid)
        self.assertTrue(wait(lambda: sum(1 for s in e.statuses() if s["state"] == "Queued") == 2, 15),
                        [s["state"] for s in e.statuses()])
        e.move_in_queue(ids[2], "top")
        self.assertTrue(wait(lambda: state_of(e, ids[2])["queue"] == 0, 5))
        e.force_start(ids[1])
        self.assertTrue(wait(lambda: state_of(e, ids[1])["state"] != "Queued", 8))
        self.assertTrue(state_of(e, ids[1])["forced"])

    def test_limits_sequential_recheck_and_priorities(self):
        e = self.eng
        tid = e.add(self.torrents[0], save_path=str(self.root / "dl"))
        e.set_limits(tid, 120, 30)
        s = state_of(e, tid)
        self.assertEqual((s["limit_down"], s["limit_up"]), (120 * 1024, 30 * 1024))
        e.set_sequential(tid, True)
        self.assertTrue(state_of(e, tid)["sequential"])
        e.set_sequential(tid, False)
        self.assertFalse(state_of(e, tid)["sequential"])
        files = e.files_info(tid)
        self.assertEqual(len(files), 2)
        e.set_file_priority(tid, [files[1]["index"]], 0)
        self.assertTrue(wait(lambda: [f["priority"] for f in e.files_info(tid)] == [4, 0], 5), e.files_info(tid))
        e.recheck(tid)          # must not raise
        e.reannounce(tid)
        self.assertIsInstance(e.trackers_info(tid), list)
        self.assertIsInstance(e.peers_info(tid), list)

    def test_alt_speed_swaps_the_session_limits(self):
        e = self.eng
        e.apply_settings({**self.cfg, "down_kib": 0, "up_kib": 0, "alt_down_kib": 40, "alt_up_kib": 8})
        e.set_alt_speed(True)
        sett = e.session.get_settings()
        self.assertEqual((sett["download_rate_limit"], sett["upload_rate_limit"]), (40 * 1024, 8 * 1024))
        e.set_alt_speed(False)
        self.assertEqual(e.session.get_settings()["download_rate_limit"], 0)


if __name__ == "__main__":
    unittest.main()
