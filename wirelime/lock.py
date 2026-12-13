"""The adult-content lock: a PIN the user chooses. It keeps adult results out of search until it is unlocked.

Only a salted hash of the PIN is stored, never the PIN. This is a household lock, like a TV's parental PIN: it
stops casual use, but it cannot stop someone who can edit this computer's files.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

ITERATIONS = 200_000
MAX_TRIES = 5
LOCKOUT_SECONDS = 60


def valid_pin(pin: str) -> bool:
    return pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12


def _hash(pin: str, salt: bytes, iters: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, iters)


def make_record(pin: str) -> dict:
    salt = os.urandom(16)
    return {"salt": salt.hex(), "hash": _hash(pin, salt, ITERATIONS).hex(), "iters": ITERATIONS}


def check_record(rec: dict, pin: str) -> bool:
    try:
        return hmac.compare_digest(bytes.fromhex(rec["hash"]),
                                   _hash(pin, bytes.fromhex(rec["salt"]), int(rec["iters"])))
    except (KeyError, ValueError, TypeError):
        return False


class AdultLock:
    """The lock's state. `cfg` is the app's config dict; the PIN record lives in cfg['adult_lock']."""

    def __init__(self, cfg: dict, clock=time.monotonic):
        self.cfg = cfg
        self.clock = clock
        self.unlocked = False            # for this run only: the lock closes again when WireLime restarts
        self.fails = 0
        self.blocked_until = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("adult_lock", {}).get("hash"))

    @property
    def locked(self) -> bool:
        """True while adult results must stay hidden."""
        return self.enabled and not self.unlocked

    def wait_seconds(self) -> int:
        return max(0, int(self.blocked_until - self.clock() + 0.999))

    def verify(self, pin: str) -> tuple[bool, int]:
        """(correct, seconds to wait). Too many wrong tries in a row pauses further tries for a minute."""
        wait = self.wait_seconds()
        if wait:
            return False, wait
        if not self.enabled or check_record(self.cfg["adult_lock"], pin):
            self.fails = 0
            return True, 0
        self.fails += 1
        if self.fails >= MAX_TRIES:
            self.fails = 0
            self.blocked_until = self.clock() + LOCKOUT_SECONDS
            return False, LOCKOUT_SECONDS
        return False, 0

    def unlock(self, pin: str) -> tuple[bool, int]:
        ok, wait = self.verify(pin)
        if ok:
            self.unlocked = True
        return ok, wait

    def relock(self) -> None:
        self.unlocked = False

    def set_pin(self, pin: str) -> None:
        if not valid_pin(pin):
            raise ValueError("A PIN is 4 to 12 digits")
        self.cfg["adult_lock"] = make_record(pin)
        self.unlocked = False

    def turn_off(self, pin: str) -> tuple[bool, int]:
        ok, wait = self.verify(pin)
        if ok:
            self.cfg.pop("adult_lock", None)
            self.unlocked = False
        return ok, wait
