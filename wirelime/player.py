"""Open a stream URL in a media player."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_CANDIDATES = (
    r"%ProgramFiles%\VideoLAN\VLC\vlc.exe",
    r"%ProgramFiles(x86)%\VideoLAN\VLC\vlc.exe",
    r"%LOCALAPPDATA%\Programs\mpv\mpv.exe",
    r"%ProgramFiles%\DAUM\PotPlayer\PotPlayerMini64.exe",
    r"%ProgramFiles%\MPC-HC\mpc-hc64.exe",
    r"%ProgramFiles(x86)%\K-Lite Codec Pack\MPC-HC64\mpc-hc64.exe",
)


def find_player(custom: str = "") -> str | None:
    """Path of a media player that can open web addresses, or None."""
    if custom and os.path.isfile(custom):
        return custom
    for c in _CANDIDATES:
        p = os.path.expandvars(c)
        if os.path.isfile(p):
            return p
    return shutil.which("mpv") or shutil.which("vlc")


def play(url: str, title: str = "", custom: str = "") -> str:
    """Start playback and say how (for the status line)."""
    player = find_player(custom)
    if player:
        subprocess.Popen([player, url], close_fds=True)
        return Path(player).stem
    # No known player: hand a playlist to whatever Windows uses for .m3u
    playlist = Path(tempfile.gettempdir()) / "WireLime-stream.m3u"
    playlist.write_text(f"#EXTM3U\n#EXTINF:-1,{title or 'WireLime stream'}\n{url}\n", encoding="utf-8")
    os.startfile(str(playlist))  # type: ignore[attr-defined]  # Windows only
    return "your default media player"
