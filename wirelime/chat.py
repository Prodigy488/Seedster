"""A global chat room with no server.

The room is a set of small shared "mailboxes" stored in the BitTorrent DHT (BEP 44 mutable items) that every
WireLime can read and write. Messages are tiny JSON lists. Mailboxes are split by 10-minute time bucket and by
shard, so a busy room spreads over several of them. Nothing here is private, signed per person or moderated:
it is a public, best-effort room, and the app says so.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from functools import lru_cache

ROOM = "wirelime-global-v1"
SHARDS = 4                 # mailboxes per time bucket
BUCKET = 600               # seconds of chat per bucket
HISTORY = 3 * BUCKET       # how far back messages are shown
SLOT_MAX = 880             # a DHT item holds at most 1000 bytes
MAX_TEXT = 200
MAX_NICK = 20
MIN_GAP = 3.0              # seconds between your own messages
FAST_POLL = 15.0           # newest mailboxes
SLOW_POLL = 90.0           # older mailboxes
SETTLE = 7.0               # wait for a read to settle before writing
VERIFY_AFTER = 25.0        # then check our message really landed
_CTRL = re.compile(r"[\x00-\x1f\x7f‪-‮⁦-⁩]")

BAD_WORDS = ("fuck", "shit", "cunt", "nigger", "faggot", "retard", "bitch")


# ----------------------------------------------------------------- ed25519 (only to derive the room key)
_P = 2 ** 255 - 19
_D = -121665 * pow(121666, _P - 2, _P) % _P


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _add(a, b):
    x1, y1 = a
    x2, y2 = b
    t = _D * x1 * x2 * y1 * y2
    return (x1 * y2 + x2 * y1) * _inv(1 + t) % _P, (y1 * y2 + x1 * x2) * _inv(1 - t) % _P


def _mul(k: int, pt):
    r = (0, 1)
    while k:
        if k & 1:
            r = _add(r, pt)
        pt = _add(pt, pt)
        k >>= 1
    return r


def _base():
    y = 4 * _inv(5) % _P
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * pow(2, (_P - 1) // 4, _P) % _P
    return (x if x % 2 == 0 else _P - x), y


@lru_cache(maxsize=1)
def room_keys() -> tuple[bytes, bytes]:
    """(public key, private key) of the shared room, derived from its name so every copy of the app agrees."""
    h = hashlib.sha512(hashlib.sha256(ROOM.encode()).digest()).digest()
    a = bytearray(h[:32])
    a[0] &= 248
    a[31] &= 63
    a[31] |= 64
    x, y = _mul(int.from_bytes(a, "little"), _base())
    return (y | ((x & 1) << 255)).to_bytes(32, "little"), bytes(a) + h[32:]


# ----------------------------------------------------------------- text rules
def clean(text: str, limit: int) -> str:
    return _CTRL.sub("", str(text)).strip()[:limit]


_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def clean_color(c) -> str:
    """A '#rrggbb' colour, or '' when it isn't one (colours arrive from strangers, so check them)."""
    c = str(c).strip()
    return c.lower() if _COLOR.match(c) else ""


def _lum(h: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable(color: str, bg: str, want: float = 4.5, also: str = "") -> str:
    """Nudge a chosen colour toward white (dark background) or black (light one) until it can be read."""
    color = clean_color(color)
    if not color:
        return ""
    target = (255, 255, 255) if _lum(bg) < 0.4 else (0, 0, 0)
    base = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    for step in range(0, 21):
        k = step / 20
        c = "#" + "".join(f"{round(v + (t - v) * k):02x}" for v, t in zip(base, target))
        if contrast(c, bg) >= want and (not also or contrast(c, also) >= 3.0):
            return c
    return "#ffffff" if target[0] else "#000000"


def censor(text: str) -> str:
    def star(m):
        return m.group(0)[0] + "*" * (len(m.group(0)) - 1)
    return re.sub("|".join(BAD_WORDS), star, text, flags=re.I)


def slot_salt(ts: float, mid: str) -> bytes:
    return f"{ROOM}/{int(ts) // BUCKET}/{int(mid, 16) % SHARDS}".encode()


class ChatRoom:
    """The room's state and its DHT traffic. `backend` has dht_get(pub, salt) and dht_put(priv, pub, data, salt)."""

    def __init__(self, backend, clock=time.time):
        self.backend = backend
        self.clock = clock
        self.lock = threading.Lock()
        self.msgs: dict[str, tuple[float, str, str]] = {}   # id -> (ts, nick, text)
        self.colors: dict[str, str] = {}                    # id -> chosen colour, when the sender picked one
        self.mine: dict[str, dict] = {}                     # my own messages still being published
        self.last_read: dict[bytes, float] = {}
        self.landed: set[str] = set()                       # message ids seen in a mailbox
        self.sent_at: list[float] = []
        self.dht_nodes = 0
        self.puts_ok = 0
        self.reads = 0

    @property
    def connected(self) -> bool:
        """True once the network has proven it works for us: a few nodes known, a message stored, or one read."""
        return self.dht_nodes >= 3 or self.puts_ok > 0 or bool(self.landed)

    # -------------------------------------------------- sending
    def send(self, nick: str, text: str, color: str = "") -> tuple[str, str]:
        """Queue a message. Returns (id, "") when queued, or ("", reason) when it was refused."""
        nick, text = clean(nick, MAX_NICK), clean(text, MAX_TEXT)
        now = self.clock()
        if not nick:
            return "", "Pick a nickname first."
        if not text:
            return "", ""
        self.sent_at = [t for t in self.sent_at if now - t < 60]
        if self.sent_at and now - self.sent_at[-1] < MIN_GAP:
            return "", "Slow down a little."
        if len(self.sent_at) >= 10:
            return "", "That's 10 messages in a minute; wait a moment."
        self.sent_at.append(now)
        mid = os.urandom(3).hex()
        with self.lock:
            self.msgs[mid] = (now, nick, text)
            if clean_color(color):
                self.colors[mid] = clean_color(color)
            self.mine[mid] = {"state": "new", "t": 0.0, "tries": 0}
        return mid, ""

    # -------------------------------------------------- receiving
    def on_item(self, salt: bytes, value) -> None:
        """A mailbox came back from the DHT (any thread). Merge what is in it."""
        try:
            raw = bytes(value) if not isinstance(value, str) else value.encode()
            rows = json.loads(raw.decode("utf-8"))
        except Exception:
            return
        if not isinstance(rows, list):
            return
        now = self.clock()
        with self.lock:
            for r in rows[:40]:
                try:
                    ts, nick, text, mid = float(r[0]), clean(r[1], MAX_NICK), clean(r[2], MAX_TEXT), str(r[3])
                    int(mid, 16)
                except Exception:
                    continue
                if len(mid) > 8 or not nick or not text:
                    continue
                if ts < now - HISTORY - BUCKET or ts > now + 120:
                    continue
                self.landed.add(mid)
                self.msgs.setdefault(mid, (ts, nick, text))
                if len(r) > 4 and clean_color(r[4]):
                    self.colors.setdefault(mid, clean_color(r[4]))

    def on_alert(self, a) -> None:
        """Called from the engine's alert thread for DHT alerts."""
        name = type(a).__name__
        if name == "dht_mutable_item_alert":
            salt = a.salt if isinstance(a.salt, bytes) else str(a.salt).encode()
            self.on_item(salt, a.item)
        elif name == "dht_put_alert":
            if getattr(a, "num_success", 0):
                self.puts_ok += 1
        elif name == "dht_stats_alert":
            try:
                self.dht_nodes = sum(int(r["num_nodes"]) if isinstance(r, dict) else int(r.num_nodes)
                                     for r in a.routing_table)
            except Exception:
                pass

    # -------------------------------------------------- the schedule
    def _salts(self, now: float) -> list[tuple[bytes, bool]]:
        cur = int(now) // BUCKET
        out = []
        for b in range(cur, cur - 3, -1):
            for s in range(SHARDS):
                out.append((f"{ROOM}/{b}/{s}".encode(), b == cur))
        return out

    def _slot_content(self, salt: bytes) -> bytes:
        with self.lock:
            rows = sorted(((ts, n, t, mid) for mid, (ts, n, t) in self.msgs.items()
                           if slot_salt(ts, mid) == salt), key=lambda r: r[0])
        while rows:
            data = json.dumps([[int(r[0]), r[1], r[2], r[3]] + ([self.colors[r[3]]] if r[3] in self.colors else [])
                               for r in rows],
                              ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(data) <= SLOT_MAX:
                return data
            rows.pop(0)                      # the oldest makes room for the newest
        return b"[]"

    def tick(self) -> None:
        """Call every second or two from the GUI thread: read mailboxes that are due, publish my messages."""
        now = self.clock()
        pub, priv = room_keys()
        for salt, fresh in self._salts(now):
            if now - self.last_read.get(salt, 0) >= (FAST_POLL if fresh else SLOW_POLL):
                self.last_read[salt] = now
                self.reads += 1
                self.backend.dht_get(pub, salt)
        for mid, st in list(self.mine.items()):
            if mid in self.landed and now - st["t"] > 0 and st["state"] == "put":
                del self.mine[mid]           # confirmed by reading it back
                continue
            ts = self.msgs.get(mid, (now,))[0]
            salt = slot_salt(ts, mid)
            if st["state"] == "new":
                self.backend.dht_get(pub, salt)      # read first so we do not overwrite someone else's messages
                st.update(state="read", t=now)
            elif st["state"] == "read" and now - st["t"] >= SETTLE:
                self.backend.dht_put(priv, pub, self._slot_content(salt), salt)
                st.update(state="put", t=now)
            elif st["state"] == "put" and now - st["t"] >= VERIFY_AFTER:
                self.backend.dht_get(pub, salt)
                if now - st["t"] >= 2 * VERIFY_AFTER:
                    st["tries"] += 1
                    if st["tries"] >= 4:
                        del self.mine[mid]   # gave up; it stays on this screen only
                    else:
                        st.update(state="new", t=now)

    # -------------------------------------------------- reading
    def recent(self, limit: int = 300) -> list[tuple[str, float, str, str]]:
        now = self.clock()
        with self.lock:
            rows = [(mid, ts, n, t) for mid, (ts, n, t) in self.msgs.items() if ts >= now - HISTORY]
        rows.sort(key=lambda r: (r[1], r[0]))
        return rows[-limit:]

    def pending(self) -> int:
        return len(self.mine)
