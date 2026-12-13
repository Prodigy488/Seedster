"""Windows glass: blur what is behind the window, like Aero did, in its modern (Windows 11 acrylic) form."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


def _build() -> int:
    try:
        return sys.getwindowsversion().build  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return 0


class _Margins(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("color", ctypes.c_uint), ("anim", ctypes.c_int)]


class _CompAttr(ctypes.Structure):
    _fields_ = [("attr", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


def apply(hwnd: int, on: bool = True) -> str:
    """Turn the blurred-glass backdrop on or off for a window.  Returns what was used (or '' if nothing)."""
    if sys.platform != "win32" or not hwnd:
        return ""
    try:
        dwm = ctypes.windll.dwmapi
        h = wintypes.HWND(hwnd)
        dark = ctypes.c_int(1 if on else 0)
        dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(dark), 4)            # dark title bar
        build = _build()
        if build >= 22621:                                                  # Windows 11 22H2+: real acrylic
            kind = ctypes.c_int(3 if on else 1)                             # 3 = acrylic, 1 = none
            dwm.DwmSetWindowAttribute(h, 38, ctypes.byref(kind), 4)
            corner = ctypes.c_int(2)                                        # rounded
            dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(corner), 4)
            m = _Margins(-1, -1, -1, -1) if on else _Margins(0, 0, 0, 0)
            dwm.DwmExtendFrameIntoClientArea(h, ctypes.byref(m))
            return "acrylic" if on else ""
        # Windows 10 / early 11: the older acrylic-blur call
        policy = _AccentPolicy(4 if on else 0, 0, 0xB0000000, 0)
        data = _CompAttr(19, ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p), ctypes.sizeof(policy))
        ctypes.windll.user32.SetWindowCompositionAttribute(h, ctypes.byref(data))
        return "blur" if on else ""
    except Exception:  # noqa: BLE001 - a missing effect must never stop the app from starting
        return ""
