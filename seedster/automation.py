"""Small helpers for the 'set it and forget it' features: speed schedule, when-done actions, start with Windows."""
from __future__ import annotations

import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Seedster"


def parse_hhmm(text: str, default: int = 0) -> int:
    """'22:30' -> minutes since midnight; anything unreadable gives ``default``."""
    try:
        h, m = str(text).split(":")[:2]
        h, m = int(h), int(m)
        if 0 <= h < 24 and 0 <= m < 60:
            return h * 60 + m
    except ValueError:
        pass
    return default


def in_window(now: int, start: int, end: int) -> bool:
    """Is ``now`` (minutes since midnight) inside start..end? Windows that cross midnight (22:00-07:00) work."""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


WHEN_DONE = {
    "close": "Close Seedster",
    "sleep": "Put the PC to sleep",
    "hibernate": "Hibernate the PC",
    "shutdown": "Shut down the PC",
}


def power_command(kind: str) -> list[str] | None:
    """The Windows command for a when-done action, or None for ones Seedster handles itself."""
    if kind == "shutdown":
        return ["shutdown", "/s", "/t", "10", "/c", "Seedster: all downloads are finished"]
    if kind == "hibernate":
        return ["shutdown", "/h"]
    if kind == "sleep":
        return ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
    return None


# -- start with Windows (current user only; undone by unticking the box)
def autostart_command() -> str | None:
    """The command that starts this installed app, or None when running from source."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return None


def autostart_enabled() -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def migrate_autostart() -> None:
    """The renamed app takes over a start-up entry the old name had, so the user's choice carries over."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
            try:
                winreg.QueryValueEx(k, "WireLime")
            except FileNotFoundError:
                return
            winreg.DeleteValue(k, "WireLime")
    except OSError:
        return
    set_autostart(True)


def set_autostart(on: bool) -> bool:
    """Add or remove Seedster from the current user's start-up list. False if it could not be done."""
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                cmd = autostart_command()
                if not cmd:
                    return False
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
