"""Seedster's built-in torrent engine, a thin wrapper around libtorrent.

Handles magnet links, .torrent files, .torrent URLs and web pages that contain a
magnet link, plus DHT, web seeds, pause/resume, rate limits and resume data so
downloads survive restarts.

Adding is two-step, like qBittorrent: ``stage()`` puts the torrent in a hold state
that fetches its file list but downloads nothing; ``commit()`` then applies the
user's choice of folder and files and starts it, or ``discard()`` throws it away.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import threading
import time
from html import unescape
from pathlib import Path

import libtorrent as lt

from . import __version__
from .sources import FetchError, http_get
from .stream import AUDIO_EXT, VIDEO_EXT, StreamServer

STATE_NAMES = {
    "checking_files": "Checking files",
    "downloading_metadata": "Getting metadata",
    "downloading": "Downloading",
    "finished": "Finished",
    "seeding": "Seeding",
    "allocating": "Allocating",
    "checking_resume_data": "Checking",
}

def _natural_key(path: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.lower())]


def playable_pool(files: list[dict]) -> list[dict]:
    """The files worth offering to play: real videos (no samples) if there are any, else audio. In track order."""
    media = [f for f in files if not f.get("pad")]
    video = [f for f in media if f["path"].lower().endswith(VIDEO_EXT)
             and not re.search(r"(^|[\W_])(sample|trailer)([\W_]|$)", os.path.basename(f["path"]).lower())]
    if video:
        big = max(f["size"] for f in video)
        pool = [f for f in video if f["size"] >= big * 0.1]
    else:
        pool = [f for f in media if f["path"].lower().endswith(AUDIO_EXT)]
    return sorted(pool, key=lambda f: _natural_key(f["path"]))


# Open trackers added to magnet links so peers are found in seconds instead of waiting for DHT alone
PUBLIC_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://tracker.moeking.me:6969/announce",
)

_MAGNET_RE = re.compile(r"magnet:\?xt=urn:bt(?:ih|mh):[^\"'<>\s]+", re.I)


def _name(alert) -> str:
    n = alert.torrent_name            # a property in some libtorrent builds, a method in others
    return str(n() if callable(n) else n)


class EngineError(Exception):
    pass


class Engine:
    def __init__(self, engine_cfg: dict, state_dir: Path, default_save: str):
        self.state_dir = Path(state_dir)
        self.resume_dir = self.state_dir / "resume"
        self.resume_dir.mkdir(parents=True, exist_ok=True)
        self.save_path = engine_cfg.get("save_path") or default_save
        Path(self.save_path).mkdir(parents=True, exist_ok=True)
        self.staged: set[str] = set()
        self.stream_only: set[str] = set()              # torrents added just to stream one file (the rest stays off)
        self._stream: StreamServer | None = None
        self._events: queue.Queue = queue.Queue()      # alerts for the GUI, filled by the pump thread
        self._reads: dict[tuple[str, int], list] = {}  # piece reads in flight: (tid, piece) -> [event, data]
        self._reads_lock = threading.Lock()
        self._stop_pump = False
        self.alt_speed = False                          # "turtle" mode: the slower alternative limits
        self.cfg: dict = {}
        self.dht_sink = None                            # the chat room, fed the DHT alerts it asks for
        self.queue_files: dict[str, set[int]] = {}      # tid -> songs chosen to play (all of them download)
        self.prefetching: dict[str, int] = {}           # tid -> next file whose start is being fetched early
        self.current_file: dict[str, int] = {}          # tid -> file being streamed
        self.temp_streams: dict[str, int] = {}          # streams that are not kept: tid -> file index
        self.cache_dir = self.state_dir / "stream-cache"
        shutil.rmtree(self.cache_dir, ignore_errors=True)  # leftovers from a previous run
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        mask = (lt.alert.category_t.error_notification
                | lt.alert.category_t.status_notification
                | lt.alert.category_t.storage_notification
                | lt.alert.category_t.dht_notification
                | lt.alert.category_t.stats_notification)
        self.session = lt.session({
            "user_agent": f"Seedster/{__version__}",
            "alert_mask": int(mask),
            "active_downloads": -1,
            "active_seeds": -1,
            "active_limit": 1000,
            "dht_bootstrap_nodes": ("router.bittorrent.com:6881,router.utorrent.com:6881,"
                                    "dht.transmissionbt.com:6881,dht.libtorrent.org:25401"),
        })
        self.apply_settings(engine_cfg)
        self._restore()
        self._pump_thread = threading.Thread(target=self._pump, daemon=True, name="wl-alerts")
        self._pump_thread.start()

    def _pump(self) -> None:
        """The one place alerts are popped: piece reads go to waiting streams, the rest to the GUI queue."""
        while not self._stop_pump:
            if not self.session.wait_for_alert(300):
                continue
            for a in self.session.pop_alerts():
                if isinstance(a, lt.read_piece_alert):
                    key = (str(a.handle.info_hashes().get_best()), int(a.piece))
                    with self._reads_lock:
                        slot = self._reads.get(key)
                    if slot:
                        slot[1] = bytes(a.buffer) if not a.error.value() else None
                        slot[0].set()
                elif type(a).__name__.startswith("dht_"):
                    sink = self.dht_sink
                    if sink:
                        sink(a)
                elif isinstance(a, lt.save_resume_data_alert):
                    # alerts are only valid until the next pop_alerts, so copy what we need out now
                    try:
                        self._events.put(("resume", str(a.handle.info_hashes().get_best()),
                                          bytes(lt.write_resume_data_buf(a.params))))
                    except Exception:
                        pass
                elif isinstance(a, lt.torrent_finished_alert):
                    self._events.put(("finished", str(a.handle.info_hashes().get_best()), _name(a)))
                elif isinstance(a, lt.torrent_error_alert):
                    self._events.put(("error", _name(a), a.message() if callable(a.message) else a.message))

    # ------------------------------------------------------------ DHT items (used by the chat room)
    def dht_get(self, pub: bytes, salt: bytes) -> None:
        self.session.dht_get_mutable_item(pub, salt)

    def dht_put(self, priv: bytes, pub: bytes, data: bytes, salt: bytes) -> None:
        self.session.dht_put_mutable_item(priv, pub, data, salt)

    def dht_post_stats(self) -> None:
        self.session.post_dht_stats()

    def read_piece(self, tid: str, piece: int, timeout: float = 30.0) -> bytes | None:
        """The verified bytes of a piece we already have, straight from libtorrent."""
        h = self._find(tid)
        if not h:
            return None
        slot = [threading.Event(), None]
        key = (tid, piece)
        with self._reads_lock:
            self._reads[key] = slot
        try:
            h.read_piece(piece)
            slot[0].wait(timeout)
            return slot[1]
        finally:
            with self._reads_lock:
                self._reads.pop(key, None)

    def request_piece(self, tid: str, piece: int, deadline_ms: int) -> list | None:
        """Ask for a piece to be delivered the moment it is available (or at once if we already have it).

        Returns a slot ``[event, data]`` for :meth:`take_piece`; the alert pump fills it. This replaces polling
        ``have_piece`` and then asking for a second read, which cost a round trip per piece.
        """
        h = self._find(tid)
        if not h:
            return None
        slot = [threading.Event(), None]
        with self._reads_lock:
            self._reads[(tid, piece)] = slot
        try:
            if h.have_piece(piece):
                h.read_piece(piece)
            else:
                h.set_piece_deadline(piece, int(deadline_ms), lt.torrent_handle.alert_when_available)
        except Exception:  # noqa: BLE001
            self.drop_piece(tid, piece)
            return None
        return slot

    def take_piece(self, tid: str, piece: int, slot: list, timeout: float) -> bytes | None:
        """Wait for a requested piece. If the alert went missing but we have the piece, read it directly."""
        h = self._find(tid)
        end = time.monotonic() + timeout
        asked = False
        try:
            while not slot[0].wait(0.03):
                if time.monotonic() > end or not h or not h.is_valid():
                    return None
                if not asked and h.have_piece(piece):
                    asked = True
                    h.read_piece(piece)
            return slot[1]
        finally:
            self.drop_piece(tid, piece)

    def drop_piece(self, tid: str, piece: int) -> None:
        with self._reads_lock:
            self._reads.pop((tid, piece), None)

    # ------------------------------------------------------------ settings
    def apply_settings(self, cfg: dict) -> None:
        port = int(cfg.get("port") or 6881)
        self.save_path = cfg.get("save_path") or self.save_path
        Path(self.save_path).mkdir(parents=True, exist_ok=True)
        self.session.apply_settings({
            "listen_interfaces": f"0.0.0.0:{port},[::]:{port}",
            "enable_dht": bool(cfg.get("dht", True)),
            "enable_lsd": True,
            "enable_upnp": True,
            "enable_natpmp": True,
            "announce_to_all_trackers": True,
            "announce_to_all_tiers": True,
            # -- speed: more peers at once, quicker to drop the dead ones, and a disk path that keeps up with a fast line
            "connections_limit": 800,
            "connection_speed": 200,
            "torrent_connect_boost": 50,
            "max_peerlist_size": 4000,
            "allow_multiple_connections_per_ip": True,
            "min_reconnect_time": 20,
            "peer_connect_timeout": 10,
            "request_timeout": 20,
            "max_out_request_queue": 1000,
            "mixed_mode_algorithm": 0,              # prefer TCP over uTP so one slow uTP peer never throttles the rest
            "unchoke_slots_limit": 30,              # share generously: peers who get data from us send more back
            "max_queued_disk_bytes": 8 * 1024 * 1024,
            "hashing_threads": 4,
            "aio_threads": 16,
            "listen_queue_size": 50,
            "alert_queue_size": 4000,               # never drop a "finished" alert on a busy session
            "recv_socket_buffer_size": 1024 * 1024,
            "send_socket_buffer_size": 1024 * 1024,
            "download_rate_limit": int(cfg.get("down_kib") or 0) * 1024,
            "upload_rate_limit": int(cfg.get("up_kib") or 0) * 1024,
            "active_downloads": int(cfg.get("max_downloads", 5)) or -1,     # the queue: 0 means no limit
            "dont_count_slow_torrents": False,
            "share_ratio_limit": int(float(cfg.get("seed_ratio") or 0) * 100) or 100_000_000,
            "seed_time_ratio_limit": 100_000_000,
            "seed_time_limit": int(cfg.get("seed_minutes") or 0) * 60 or 315_360_000,
            **self._network_settings(cfg),
        })
        self.cfg = cfg
        self.set_alt_speed(self.alt_speed)

    @staticmethod
    def _network_settings(cfg: dict) -> dict:
        """Proxy and encryption. A proxy is only used when a host is given."""
        kind = {"socks5": 2, "http": 4}.get(str(cfg.get("proxy_type") or ""), 0)
        host = str(cfg.get("proxy_host") or "").strip()
        if not host:
            kind = 0
        forced = bool(cfg.get("encrypt"))
        return {
            "proxy_type": kind,
            "proxy_hostname": host if kind else "",
            "proxy_port": int(cfg.get("proxy_port") or 1080),
            "proxy_peer_connections": True,
            "proxy_hostnames": True,
            "proxy_tracker_connections": True,
            "out_enc_policy": 0 if forced else 1,     # 0 = required, 1 = preferred
            "in_enc_policy": 0 if forced else 1,
            "allowed_enc_level": 3,
        }

    # ------------------------------------------------------------ adding
    def _params_for(self, link: str) -> "lt.add_torrent_params":
        """Turn a magnet link, .torrent path/URL or magnet-bearing page into add params."""
        link = link.strip()
        try:
            if link.lower().startswith("magnet:"):
                return self._with_trackers(lt.parse_magnet_uri(link))
            if os.path.isfile(link):
                atp = lt.add_torrent_params()
                atp.ti = lt.torrent_info(link)
                return atp
            if link.lower().startswith(("http://", "https://")):
                data = http_get(link)
                meta = None
                try:
                    meta = lt.bdecode(data)
                except Exception:
                    pass
                if isinstance(meta, dict):
                    atp = lt.add_torrent_params()
                    atp.ti = lt.torrent_info(meta)
                    return atp
                # Not a torrent file: maybe a page that carries a magnet link.
                m = _MAGNET_RE.search(unescape(data.decode("utf-8", "replace")))
                if m:
                    return self._with_trackers(lt.parse_magnet_uri(m.group(0)))
                raise EngineError("That page has no magnet link or .torrent file on it. "
                                  "The site may need a real browser to show it.")
        except EngineError:
            raise
        except FetchError as e:
            raise EngineError(str(e)) from e
        except Exception as e:  # libtorrent errors
            raise EngineError(f"Not a valid torrent: {e}") from e
        raise EngineError("Not a magnet link, .torrent file or .torrent URL")

    @staticmethod
    def _with_trackers(atp):
        have = set(atp.trackers)
        atp.trackers = list(atp.trackers) + [t for t in PUBLIC_TRACKERS if t not in have]
        return atp

    def _add(self, atp) -> "lt.torrent_handle":
        atp.flags |= lt.torrent_flags.duplicate_is_error
        try:
            return self.session.add_torrent(atp)
        except RuntimeError as e:
            raise EngineError("That torrent is already in your list") from e

    def add(self, link: str, save_path: str | None = None) -> str:
        """Add and start straight away (no staging).  Returns the torrent id."""
        atp = self._params_for(link)
        atp.save_path = save_path or self.save_path
        return str(self._add(atp).info_hashes().get_best())

    def stage(self, link: str) -> str:
        """Add in a hold state: fetches the file list, downloads nothing."""
        atp = self._params_for(link)
        atp.save_path = self.save_path
        atp.flags |= lt.torrent_flags.upload_mode
        tid = str(self._add(atp).info_hashes().get_best())
        self.staged.add(tid)
        return tid

    def stage_info(self, tid: str) -> dict | None:
        h = self._find(tid)
        if not h:
            return None
        st = h.status()
        info = {"has_meta": st.has_metadata, "peers": st.num_peers, "name": st.name, "files": [], "total": 0}
        if st.has_metadata:
            ti = h.torrent_file()
            fs = ti.files()
            info["name"] = ti.name()
            info["total"] = ti.total_size()
            for i in range(fs.num_files()):
                pad = bool(fs.file_flags(i) & lt.file_storage.flag_pad_file)
                info["files"].append({"index": i, "path": fs.file_path(i), "size": fs.file_size(i), "pad": pad})
        return info

    def commit(self, tid: str, save_path: str, wanted: list[bool] | None = None, start: bool = True) -> None:
        h = self._find(tid)
        if not h:
            raise EngineError("That torrent is no longer available")
        st = h.status()
        if wanted is not None and st.has_metadata:
            h.prioritize_files([4 if w else 0 for w in wanted])
        if save_path:
            Path(save_path).mkdir(parents=True, exist_ok=True)
            same = os.path.normcase(os.path.normpath(save_path)) == os.path.normcase(os.path.normpath(st.save_path))
            if not same:
                h.move_storage(save_path)
        h.unset_flags(lt.torrent_flags.upload_mode)
        self.staged.discard(tid)
        if start:
            h.set_flags(lt.torrent_flags.auto_managed)
            h.resume()
        else:
            h.unset_flags(lt.torrent_flags.auto_managed)
            h.pause()
        h.save_resume_data(lt.torrent_handle.save_info_dict)

    def discard(self, tid: str) -> None:
        h = self._find(tid)
        self.staged.discard(tid)
        if h:
            self.session.remove_torrent(h)

    # ------------------------------------------------------------ queries
    def _handles(self):
        return [h for h in self.session.get_torrents() if h.is_valid()]

    def _find(self, tid: str):
        for h in self._handles():
            if str(h.info_hashes().get_best()) == tid:
                return h
        return None

    def statuses(self) -> list[dict]:
        out = []
        for h in self._handles():
            st = h.status()
            tid = str(st.info_hashes.get_best())
            if tid in self.staged:
                continue
            paused = bool(st.flags & lt.torrent_flags.paused)
            managed = bool(st.flags & lt.torrent_flags.auto_managed)
            err = st.errc.message() if st.errc.value() else ""
            state = STATE_NAMES.get(st.state.name, st.state.name)
            if err:
                state = "Error"
            elif paused and managed:
                state = "Finished" if st.is_finished else "Queued"      # the queue (or a seeding limit) holds it
            elif paused:
                state = "Paused"
            elif tid in self.temp_streams:
                state = "Streaming"
            total, done = st.total_wanted, st.total_wanted_done
            eta = (total - done) / st.download_rate if st.download_rate > 0 and total > done else -1
            out.append({
                "id": tid, "name": st.name or tid, "size": total, "done": done,
                "progress": st.progress, "down": st.download_rate, "up": st.upload_rate,
                "seeds": st.num_seeds, "peers": st.num_peers, "state": state,
                "paused": paused, "error": err, "eta": eta,
                "has_meta": st.has_metadata, "save_path": st.save_path, "temp": tid in self.temp_streams,
                "queue": st.queue_position if st.queue_position >= 0 else -1,
                "ratio": (st.all_time_upload / st.all_time_download) if st.all_time_download > 0 else 0.0,
                "sequential": bool(st.flags & lt.torrent_flags.sequential_download),
                "forced": (not managed) and (not paused),
                "limit_down": h.download_limit(), "limit_up": h.upload_limit(),
            })
        return out

    def magnet(self, tid: str) -> str:
        h = self._find(tid)
        return lt.make_magnet_uri(h) if h else ""

    # ------------------------------------------------------------ control
    def pause(self, tid: str) -> None:
        h = self._find(tid)
        if h:
            h.unset_flags(lt.torrent_flags.auto_managed)
            h.pause()

    def resume(self, tid: str) -> None:
        h = self._find(tid)
        if h:
            h.set_flags(lt.torrent_flags.auto_managed)
            h.resume()

    def force_start(self, tid: str) -> None:
        """Start now, whatever the queue says."""
        h = self._find(tid)
        if h:
            h.unset_flags(lt.torrent_flags.auto_managed)
            h.resume()

    def move_in_queue(self, tid: str, where: str) -> None:
        h = self._find(tid)
        if not h:
            return
        {"up": h.queue_position_up, "down": h.queue_position_down,
         "top": h.queue_position_top, "bottom": h.queue_position_bottom}[where]()

    def set_alt_speed(self, on: bool) -> None:
        self.alt_speed = bool(on)
        c = self.cfg or {}
        if self.alt_speed:
            down, up = int(c.get("alt_down_kib") or 50), int(c.get("alt_up_kib") or 10)
        else:
            down, up = int(c.get("down_kib") or 0), int(c.get("up_kib") or 0)
        self.session.apply_settings({"download_rate_limit": down * 1024, "upload_rate_limit": up * 1024})

    def set_limits(self, tid: str, down_kib: int, up_kib: int) -> None:
        h = self._find(tid)
        if h:
            h.set_download_limit(max(0, int(down_kib)) * 1024)
            h.set_upload_limit(max(0, int(up_kib)) * 1024)

    def recheck(self, tid: str) -> None:
        h = self._find(tid)
        if h:
            h.force_recheck()

    def reannounce(self, tid: str) -> None:
        h = self._find(tid)
        if h:
            h.force_reannounce()
            h.force_dht_announce()

    def set_sequential(self, tid: str, on: bool) -> None:
        h = self._find(tid)
        if h:
            (h.set_flags if on else h.unset_flags)(lt.torrent_flags.sequential_download)

    def set_location(self, tid: str, path: str) -> None:
        h = self._find(tid)
        if h:
            Path(path).mkdir(parents=True, exist_ok=True)
            h.move_storage(path)

    # ---- details panel
    def files_info(self, tid: str) -> list[dict]:
        h = self._find(tid)
        if not h or not h.status().has_metadata:
            return []
        fs = h.torrent_file().files()
        prog, prio = h.file_progress(), h.get_file_priorities()
        out = []
        for i in range(fs.num_files()):
            if fs.file_flags(i) & lt.file_storage.flag_pad_file:
                continue
            out.append({"index": i, "path": fs.file_path(i), "size": fs.file_size(i), "done": prog[i], "priority": prio[i]})
        return out

    def set_file_priority(self, tid: str, indices: list[int], priority: int) -> None:
        h = self._find(tid)
        if h:
            prios = list(h.get_file_priorities())
            for i in indices:
                prios[i] = priority
            h.prioritize_files(prios)

    def peers_info(self, tid: str) -> list[dict]:
        h = self._find(tid)
        out = []
        for p in (h.get_peer_info() if h else []):
            client = p.client.decode("utf-8", "replace") if isinstance(p.client, bytes) else str(p.client)
            out.append({"ip": f"{p.ip[0]}:{p.ip[1]}", "client": client, "progress": p.progress,
                        "down": p.down_speed, "up": p.up_speed, "seed": bool(p.flags & lt.peer_info.seed)})
        return out

    def trackers_info(self, tid: str) -> list[dict]:
        h = self._find(tid)
        out = []
        for t in (h.trackers() if h else []):
            msg, fails, seeds = "", 0, -1
            try:
                for ep in t.get("endpoints", []):
                    for ih in ep.get("info_hashes", [ep]):
                        msg = msg or ih.get("message", "")
                        fails = max(fails, int(ih.get("fails", 0)))
                        seeds = max(seeds, int(ih.get("scrape_complete", -1)))
            except Exception:
                pass
            out.append({"url": t["url"], "tier": t.get("tier", 0), "message": msg, "fails": fails, "seeds": seeds})
        return out

    def add_tracker(self, tid: str, url: str) -> None:
        h = self._find(tid)
        if h and url.strip():
            h.add_tracker({"url": url.strip(), "tier": 0})

    def remove(self, tid: str, delete_files: bool = False) -> None:
        h = self._find(tid)
        if not h:
            return
        if tid in self.temp_streams:
            self.temp_streams.pop(tid, None)
            delete_files = True
        if delete_files:
            self.session.remove_torrent(h, lt.session.delete_files)
        else:
            self.session.remove_torrent(h)
        (self.resume_dir / f"{tid}.fastresume").unlink(missing_ok=True)


    # ------------------------------------------------------------ streaming
    def pick_stream_file(self, tid: str) -> int | None:
        """The biggest video file (else the biggest audio file, else the biggest file) in a torrent."""
        h = self._find(tid)
        if not h or not h.status().has_metadata:
            return None
        fs = h.torrent_file().files()
        files = [(fs.file_size(i), i, fs.file_path(i).lower()) for i in range(fs.num_files())
                 if not fs.file_flags(i) & lt.file_storage.flag_pad_file]
        if not files:
            return None
        for exts in (VIDEO_EXT, AUDIO_EXT, None):
            pool = [f for f in files if exts is None or f[2].endswith(exts)]
            if pool:
                return max(pool)[1]
        return None

    def start_stream(self, tid: str, index: int, save_path: str | None = None, keep: bool = True) -> str:
        """Download just this file, in order, and return the URL a media player can open.

        With ``keep=False`` the stream is temporary: it only fetches a window ahead of where the player is,
        lives in a cache folder, and is deleted when you stop it, remove it, or quit Seedster.
        """
        h = self._find(tid)
        if not h or not h.status().has_metadata:
            raise EngineError("That torrent isn't ready yet")
        ti = h.torrent_file()
        n = ti.files().num_files()
        want = self.queue_files.get(tid, set())
        keep_rest = self._keeps_rest(tid)
        if keep_rest:
            self._boost(h, tid, index, want)        # a download in progress carries on; the streamed file just jumps the queue
        else:
            h.prioritize_files([4 if (i == index or i in want) else 0 for i in range(n)])
        self.current_file[tid] = index
        self.prefetching.pop(tid, None)
        if not keep and tid not in self.staged and tid not in self.temp_streams:
            keep = True   # never turn a download you already have into a throwaway stream
        if tid in self.staged or tid in self.temp_streams or not keep:
            self.stream_only.add(tid)
        if not keep:
            self.temp_streams[tid] = index
            save_path = str(self.cache_dir)
        if tid in self.staged:
            self.commit(tid, save_path or self.save_path, None, True)
        self.force_start(tid)            # a stream must never wait in the download queue
        if not keep_rest:
            h.set_flags(lt.torrent_flags.sequential_download)   # a whole download keeps its own order; deadlines rush the stream
        try:
            h.force_reannounce()
            h.force_dht_announce()
        except Exception:  # noqa: BLE001
            pass
        if not keep:
            self.stream_window(tid, index, 0)
        # the start of the file and its last bit (some formats keep their index there) come first
        for k, piece in enumerate(self._head_pieces(ti, index)):
            h.piece_priority(piece, 7)
            h.set_piece_deadline(piece, 120 * (k + 1))
        for k, piece in enumerate(self._tail_pieces(ti, index)):
            h.set_piece_deadline(piece, 3000 + 200 * k)
        if self._stream is None:
            self._stream = StreamServer(self)
        return self._stream.url(tid, index, ti.files().file_path(index))

    def _keeps_rest(self, tid: str) -> bool:
        """True for a normal download: streaming one of its files must not stop the others."""
        return tid not in self.staged and tid not in self.temp_streams and tid not in self.stream_only

    def _boost(self, h, tid: str, index: int, want: set[int]) -> None:
        """Top priority for the file being streamed, everything else exactly as it was."""
        prios = list(h.get_file_priorities())
        prev = self.current_file.get(tid)
        if prev is not None and prev != index and prev < len(prios) and prios[prev] == 7:
            prios[prev] = 4                          # the file we left falls back to normal
        for i in want:
            if i < len(prios):
                prios[i] = max(prios[i], 4)
        prios[index] = 7
        h.prioritize_files(prios)

    def queue_download(self, tid: str, indices: list[int]) -> None:
        """Songs chosen for streaming are downloaded in full, not just buffered as they play."""
        self.queue_files[tid] = set(indices)
        h = self._find(tid)
        if h and h.status().has_metadata:
            if self._keeps_rest(tid):
                prios = list(h.get_file_priorities())
                for i in indices:
                    if i < len(prios):
                        prios[i] = max(prios[i], 4)
                h.prioritize_files(prios)
                return
            n = h.torrent_file().files().num_files()
            h.prioritize_files([4 if i in self.queue_files[tid] else 0 for i in range(n)])

    def stream_stats(self, tid: str) -> tuple[int, int]:
        h = self._find(tid)
        if not h:
            return 0, 0
        st = h.status()
        return st.num_peers, st.download_rate

    def prefetch(self, tid: str, index: int) -> None:
        """Start fetching the beginning of the next track so the next song starts without a gap."""
        h = self._find(tid)
        if not h or not h.status().has_metadata or self.prefetching.get(tid) == index:
            return
        ti = h.torrent_file()
        cur = self.current_file.get(tid)
        self.prefetching[tid] = index
        want = self.queue_files.get(tid, set())
        if self._keeps_rest(tid):
            prios = list(h.get_file_priorities())
            if index < len(prios):
                prios[index] = max(prios[index], 5)  # the next track: above the rest, below the one playing
            h.prioritize_files(prios)
        else:
            h.prioritize_files([4 if (i in (cur, index) or i in want) else 0 for i in range(ti.files().num_files())])
        for k, piece in enumerate(self._head_pieces(ti, index)):
            h.piece_priority(piece, 4)
            h.set_piece_deadline(piece, 8000 + 150 * k)
        if tid in self.temp_streams:
            self.stream_window(tid, cur if cur is not None else index, 0, keep_pos=True)

    WINDOW_BYTES = 96 * 1024 * 1024  # how far ahead of the player a temporary stream downloads

    def stream_window(self, tid: str, index: int, pos: int, keep_pos: bool = False) -> None:
        """For a temporary stream: only fetch from the player's position to a bit ahead (plus the file's tail)."""
        if tid not in self.temp_streams:
            return
        h = self._find(tid)
        if not h or not h.status().has_metadata:
            return
        ti = h.torrent_file()
        first = ti.map_file(index, 0, 1).piece
        size = ti.files().file_size(index)
        last = ti.map_file(index, max(0, size - 1), 1).piece
        here = ti.map_file(index, min(pos, max(0, size - 1)), 1).piece
        ahead = max(8, self.WINDOW_BYTES // max(ti.piece_length(), 1))
        tail = set(self._tail_pieces(ti, index))
        nxt = self.prefetching.get(tid)
        early = set(self._head_pieces(ti, nxt)) if nxt is not None else set()
        prios = []
        for p in range(ti.num_pieces()):
            if p in early:
                prios.append(4)
            elif p < first or p > last:
                prios.append(0)
            elif p in tail or p <= here + ahead:
                prios.append(4)
            else:
                prios.append(0)
        h.prioritize_pieces(prios)

    def keep_stream(self, tid: str) -> None:
        """Turn a temporary stream into a normal download saved in the download folder."""
        index = self.temp_streams.pop(tid, None)
        h = self._find(tid)
        if index is None or not h:
            return
        h.prioritize_pieces([4] * h.torrent_file().num_pieces())
        h.prioritize_files([4 if i == index else 0 for i in range(h.torrent_file().files().num_files())])
        h.move_storage(self.save_path)

    def drop_temp_streams(self) -> None:
        for tid in list(self.temp_streams):
            self.remove(tid, True)

    @staticmethod
    def _is_audio(ti, index: int) -> bool:
        return ti.files().file_path(index).lower().endswith(AUDIO_EXT)

    @staticmethod
    def _needs_tail(ti, index: int) -> bool:
        """Only MP4-family files keep their index at the end; everything else can start without it."""
        return ti.files().file_path(index).lower().endswith((".mp4", ".m4v", ".mov", ".m4a"))

    @classmethod
    def _head_pieces(cls, ti, index: int, nbytes: int | None = None) -> list[int]:
        if nbytes is None:
            nbytes = 1536 * 1024 if cls._is_audio(ti, index) else 4 * 1024 * 1024
        size = ti.files().file_size(index)
        a, b = ti.map_file(index, 0, 1).piece, ti.map_file(index, max(0, min(size, nbytes) - 1), 1).piece
        return list(range(a, b + 1))

    @classmethod
    def _tail_pieces(cls, ti, index: int, nbytes: int = 768 * 1024) -> list[int]:
        if not cls._needs_tail(ti, index):
            return []
        size = ti.files().file_size(index)
        a, b = ti.map_file(index, max(0, size - nbytes), 1).piece, ti.map_file(index, max(0, size - 1), 1).piece
        return list(range(a, b + 1))

    def stream_status(self, tid: str, index: int) -> dict:
        """How much of the start of the file is ready, as 0..1, and whether a player can be opened."""
        h = self._find(tid)
        if not h or not h.status().has_metadata:
            return {"pct": 0.0, "head": False, "tail": False}
        ti = h.torrent_file()
        head, tail = self._head_pieces(ti, index), self._tail_pieces(ti, index)
        got = sum(1 for p in head if h.have_piece(p))
        return {"pct": got / max(len(head), 1), "head": got == len(head),
                "tail": all(h.have_piece(p) for p in tail)}  # no tail pieces needed -> True

    def stream_close(self) -> None:
        if self._stream:
            self._stream.close()
            self._stream = None

    # ------------------------------------------------------------ alerts
    def poll_alerts(self) -> list[tuple[str, str]]:
        """Handle libtorrent alerts; return (kind, text) events for the UI."""
        events = []
        alerts = []
        while True:
            try:
                alerts.append(self._events.get_nowait())
            except queue.Empty:
                break
        for kind, *rest in alerts:
            if kind == "resume":
                self._write_resume(rest[0], rest[1])
            elif kind == "finished":
                if rest[0] not in self.staged:
                    events.append(("finished", rest[1]))
            elif kind == "error":
                events.append(("error", f"{rest[0]}: {rest[1]}"))
        return events

    def _write_resume(self, tid: str, data: bytes) -> None:
        if tid in self.staged or tid in self.temp_streams:
            return
        tmp = self.resume_dir / f"{tid}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, self.resume_dir / f"{tid}.fastresume")

    def request_resume_data(self) -> None:
        for h in self._handles():
            tid = str(h.info_hashes().get_best())
            if tid not in self.staged and tid not in self.temp_streams and h.need_save_resume_data():
                h.save_resume_data(lt.torrent_handle.save_info_dict)

    def _restore(self) -> None:
        for f in self.resume_dir.glob("*.fastresume"):
            try:
                self.session.add_torrent(lt.read_resume_data(f.read_bytes()))
            except Exception:
                f.rename(f.with_suffix(".bad"))

    def shutdown(self, timeout: float = 8.0) -> None:
        self.stream_close()
        self._stop_pump = True
        self._pump_thread.join(2)
        for tid in list(self.staged):
            self.discard(tid)
        self.drop_temp_streams()
        self.session.pause()
        pending = 0
        for h in self._handles():
            h.save_resume_data(lt.torrent_handle.save_info_dict)
            pending += 1
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            if not self.session.wait_for_alert(250):
                continue
            for a in self.session.pop_alerts():
                if isinstance(a, lt.save_resume_data_alert):
                    self._write_resume(str(a.handle.info_hashes().get_best()), bytes(lt.write_resume_data_buf(a.params)))
                    pending -= 1
                elif isinstance(a, lt.save_resume_data_failed_alert):
                    pending -= 1
