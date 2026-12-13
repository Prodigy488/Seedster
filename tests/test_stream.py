"""Streaming: a player-style range request is served while the torrent is still downloading."""
import http.client
import itertools
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import libtorrent as lt  # noqa: E402

from wirelime.engine import Engine  # noqa: E402
from tests.test_staging import make_multi_torrent, wait  # noqa: E402


_ports = itertools.count(37100, 4)      # fresh ports for each run of a test (subclasses run inherited tests again)


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wl-stream-"))
        src = self.root / "show"
        src.mkdir()
        self.video = os.urandom(6_000_000)
        (src / "episode.mkv").write_bytes(self.video)
        (src / "readme.txt").write_bytes(b"hello" * 100)
        (src / "sample.mp4").write_bytes(os.urandom(100_000))
        make_multi_torrent(src, self.root / "show.torrent")
        self.engines = []

    def tearDown(self):
        for e in self.engines:
            e.shutdown(1)

    def engine(self, port, name):
        e = Engine({"port": port, "dht": False}, self.root / name, str(self.root / (name + "-dl")))
        self.engines.append(e)
        return e

    def test_stream_range_while_downloading(self):
        seed = self.engine(36911, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        leech = self.engine(36912, "leech")
        ltid = leech.stage(seed.magnet(tid))
        leech._find(ltid).connect_peer(("127.0.0.1", 36911))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30))
        idx = leech.pick_stream_file(ltid)
        info = leech.stage_info(ltid)
        self.assertTrue(info["files"][idx]["path"].endswith("episode.mkv"), "should pick the biggest video")
        url = leech.start_stream(ltid, idx)
        leech._find(ltid).connect_peer(("127.0.0.1", 36911))
        self.assertTrue(wait(lambda: leech.stream_status(ltid, idx)["head"], 40), "start of file never buffered")
        host, rest = url[len("http://"):].split("/", 1)
        conn = http.client.HTTPConnection(host, timeout=60)
        conn.request("GET", "/" + rest, headers={"Range": "bytes=3000000-3100000"})
        r = conn.getresponse()
        body = r.read()
        self.assertEqual(r.status, 206)
        self.assertEqual(r.getheader("Content-Range"), f"bytes 3000000-3100000/{len(self.video)}")
        self.assertEqual(body, self.video[3000000:3100001], "served bytes must match the original")
        conn.request("GET", "/" + rest, headers={"Range": "bytes=-1000"})  # a player asks for the end first
        r2 = conn.getresponse()
        self.assertEqual(r2.read(), self.video[-1000:])
        conn.request("HEAD", "/" + rest)
        r3 = conn.getresponse(); r3.read()
        self.assertEqual(int(r3.getheader("Content-Length")), len(self.video))
        others = [s for s in leech.statuses()]
        self.assertTrue(others, "streamed torrent should appear in the downloads list")
        self.assertEqual(leech.stream_status("nope", 0)["pct"], 0.0)

    def test_whole_file_streams_in_order_and_intact(self):
        p0 = next(_ports)
        p1 = next(_ports)
        seed = self.engine(p0, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        leech = self.engine(p1, "leech")
        ltid = leech.stage(seed.magnet(tid))
        leech._find(ltid).connect_peer(("127.0.0.1", p0))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30))
        idx = leech.pick_stream_file(ltid)
        url = leech.start_stream(ltid, idx)
        leech._find(ltid).connect_peer(("127.0.0.1", p0))
        host, rest = url[len("http://"):].split("/", 1)
        conn = http.client.HTTPConnection(host, timeout=90)
        t0 = time.time()
        conn.request("GET", "/" + rest)
        r = conn.getresponse()
        body = r.read()
        self.assertEqual(r.status, 200)
        self.assertEqual(body, self.video, "every byte, in order")
        self.assertLess(time.time() - t0, 60)
        self.assertEqual(leech._reads, {}, "no piece request may be left behind")

    def test_streaming_a_download_in_progress_does_not_cancel_the_rest(self):
        p0 = next(_ports)
        p1 = next(_ports)
        p2 = next(_ports)
        seed = self.engine(p0, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        leech = self.engine(p1, "leech")
        ltid = leech.stage(seed.magnet(tid))
        leech._find(ltid).connect_peer(("127.0.0.1", p0))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30))
        n = len(leech.stage_info(ltid)["files"])
        leech.commit(ltid, str(self.root / "got"), [True] * n, True)        # an ordinary download of everything
        idx = leech.pick_stream_file(ltid)
        leech.start_stream(ltid, idx, str(self.root / "got"), True)
        h = leech._find(ltid)
        prios = list(h.get_file_priorities())
        self.assertEqual(prios[idx], 7, "the streamed file goes first")
        pads = {f["index"] for f in leech.stage_info(ltid)["files"] if f["pad"]}
        self.assertTrue(all(p == 4 for i, p in enumerate(prios) if i != idx and i not in pads),
                        f"the rest must keep downloading: {prios}")
        self.assertFalse(h.flags() & lt.torrent_flags.sequential_download, "the whole download must not turn sequential")
        leech._find(ltid).connect_peer(("127.0.0.1", p0))
        self.assertTrue(wait(lambda: leech.statuses()[0]["progress"] >= 1.0, 60), "every file, not just the streamed one")
        # a download added only to stream still downloads just that file
        other = self.engine(p2, "other")
        otid = other.stage(seed.magnet(tid))
        other._find(otid).connect_peer(("127.0.0.1", p0))
        self.assertTrue(wait(lambda: other.stage_info(otid)["has_meta"], 30))
        other.start_stream(otid, other.pick_stream_file(otid), str(self.root / "got2"), True)
        opads = {f["index"] for f in other.stage_info(otid)["files"] if f["pad"]}
        self.assertEqual(sum(1 for i, p in enumerate(other._find(otid).get_file_priorities()) if p and i not in opads), 1)

    def test_network_settings(self):
        e = Engine({"port": 36915, "dht": False, "proxy_type": "socks5", "proxy_host": "127.0.0.1", "proxy_port": 9050,
                    "encrypt": True}, self.root / "net", str(self.root / "net-dl"))
        self.engines.append(e)
        got = e.session.get_settings()
        self.assertEqual((got["proxy_type"], got["proxy_hostname"], got["proxy_port"]), (2, "127.0.0.1", 9050))
        self.assertEqual((got["out_enc_policy"], got["in_enc_policy"]), (0, 0))
        e.apply_settings({"port": 36915, "dht": False})
        got = e.session.get_settings()
        self.assertEqual((got["proxy_type"], got["out_enc_policy"]), (0, 1))     # no host: no proxy; default: preferred
        self.assertGreaterEqual(got["connections_limit"], 800)

    def test_unknown_stream_is_404(self):
        e = self.engine(36913, "x")
        from wirelime.stream import StreamServer
        srv = StreamServer(e)
        conn = http.client.HTTPConnection(f"127.0.0.1:{srv.port}", timeout=5)
        conn.request("GET", "/s/deadbeef/0/x.mkv")
        self.assertEqual(conn.getresponse().status, 404)


if __name__ == "__main__":
    unittest.main()


class TempStreamTest(StreamTest):
    test_stream_range_while_downloading = None
    test_unknown_stream_is_404 = None

    def test_stream_without_keeping(self):
        seed = self.engine(36931, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        leech = self.engine(36932, "leech")
        ltid = leech.stage(seed.magnet(tid))
        leech._find(ltid).connect_peer(("127.0.0.1", 36931))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30))
        idx = leech.pick_stream_file(ltid)
        url = leech.start_stream(ltid, idx, keep=False)
        leech._find(ltid).connect_peer(("127.0.0.1", 36931))
        self.assertTrue(wait(lambda: leech.stream_status(ltid, idx)["head"], 40))
        st = leech.statuses()[0]
        self.assertEqual((st["state"], st["temp"]), ("Streaming", True))
        self.assertIn("stream-cache", st["save_path"])
        host, rest = url[len("http://"):].split("/", 1)
        conn = http.client.HTTPConnection(host, timeout=60)
        conn.request("GET", "/" + rest, headers={"Range": "bytes=4000000-4000999"})
        self.assertEqual(conn.getresponse().read(), self.video[4000000:4001000])
        leech.keep_stream(ltid)
        self.assertEqual(leech.statuses()[0]["state"] != "Streaming", True)
        leech.start_stream(ltid, idx, keep=False)   # make it temporary again, then drop it
        cache = leech.cache_dir
        leech.remove(ltid)
        time.sleep(1.5)
        self.assertFalse([p for p in cache.rglob("*") if p.is_file()], "temporary stream data must be deleted")
        self.assertEqual(leech.statuses(), [])

    def test_quit_deletes_temp_streams(self):
        seed = self.engine(36933, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        leech = self.engine(36934, "leech")
        ltid = leech.stage(seed.magnet(tid))
        leech._find(ltid).connect_peer(("127.0.0.1", 36933))
        self.assertTrue(wait(lambda: leech.stage_info(ltid)["has_meta"], 30))
        idx = leech.pick_stream_file(ltid)
        leech.start_stream(ltid, idx, keep=False)
        leech._find(ltid).connect_peer(("127.0.0.1", 36933))
        wait(lambda: leech.stream_status(ltid, idx)["head"], 40)
        cache, state = leech.cache_dir, leech.state_dir
        leech.shutdown(2)
        time.sleep(1)
        self.assertFalse([p for p in cache.rglob("*") if p.is_file()])
        self.assertFalse(list((state / "resume").glob("*.fastresume")), "a temporary stream must not come back")


class GuardTest(StreamTest):
    test_stream_range_while_downloading = None
    test_unknown_stream_is_404 = None

    def test_existing_download_is_never_made_temporary(self):
        seed = self.engine(36941, "seed")
        tid = seed.add(str(self.root / "show.torrent"), save_path=str(self.root))
        self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
        idx = seed.pick_stream_file(tid)
        seed.start_stream(tid, idx, keep=False)
        self.assertNotIn(tid, seed.temp_streams)


class TrackerTest(unittest.TestCase):
    def test_magnets_get_open_trackers_without_duplicates(self):
        from wirelime.engine import Engine, PUBLIC_TRACKERS
        magnet = ("magnet:?xt=urn:btih:" + "ab" * 20 + "&tr=" + PUBLIC_TRACKERS[0].replace(":", "%3A").replace("/", "%2F"))
        atp = Engine._with_trackers(lt.parse_magnet_uri(magnet))
        self.assertEqual(sorted(atp.trackers), sorted(PUBLIC_TRACKERS))


class QueueDownloadTest(unittest.TestCase):
    def test_chosen_songs_download_in_full_and_others_do_not(self):
        root = Path(tempfile.mkdtemp(prefix="wl-queue-"))
        src = root / "Album"
        src.mkdir()
        for n in (1, 2, 3):
            (src / f"0{n} Song.mp3").write_bytes(os.urandom(600_000))
        make_multi_torrent(src, root / "album.torrent")
        seed = Engine({"port": 36951, "dht": False}, root / "s", str(root / "sd"))
        leech = Engine({"port": 36952, "dht": False}, root / "l", str(root / "ld"))
        try:
            stid = seed.add(str(root / "album.torrent"), save_path=str(root))
            self.assertTrue(wait(lambda: seed.statuses()[0]["progress"] >= 1.0, 20))
            tid = leech.stage(seed.magnet(stid))
            leech._find(tid).connect_peer(("127.0.0.1", 36951))
            self.assertTrue(wait(lambda: leech.stage_info(tid)["has_meta"], 30))
            files = leech.stage_info(tid)["files"]
            a, c = files[0]["index"], files[2]["index"]
            leech.queue_download(tid, [a, c])
            leech.start_stream(tid, a, str(root / "out"), True)
            leech._find(tid).connect_peer(("127.0.0.1", 36951))
            h = leech._find(tid)
            done = lambda: (lambda p: p[a] >= 600_000 and p[c] >= 600_000)(h.file_progress())
            self.assertTrue(wait(done, 40), "both chosen songs should download without being played")
            self.assertLess(h.file_progress()[files[1]["index"]], 100_000, "an unchosen song must not download (only the piece shared with its neighbour)")
        finally:
            seed.shutdown(1)
            leech.shutdown(1)
