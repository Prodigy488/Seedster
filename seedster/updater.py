"""Update checks against this project's GitHub releases.

Only the public releases API of the project's own repository is contacted, and nothing about the user or
their machine is sent. Installing is always the user's click: the installer is downloaded to a temp folder,
checked against the SHA-256 GitHub publishes for the file (when present), and only then started.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.request
from urllib.parse import urlparse

REPO = "Prodigy488/Seedster"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
UA = "Seedster-update-check"


def parse_version(text: str) -> tuple:
    nums = re.findall(r"\d+", (text or "").split("-")[0])
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def pick_asset(assets: list[dict], platform: str | None = None) -> dict | None:
    """The installer for this platform: Seedster-Setup.exe on Windows, the tar.gz on Linux."""
    platform = platform or sys.platform
    for a in assets or []:
        name = (a.get("name") or "").lower()
        if platform.startswith("win") and name.endswith("-setup.exe"):
            return a
        if platform.startswith("linux") and name.endswith(".tar.gz") and "linux" in name:
            return a
    return None


def _trusted(url: str) -> bool:
    p = urlparse(url)
    return p.scheme == "https" and p.hostname in ("github.com", "objects.githubusercontent.com",
                                                    "release-assets.githubusercontent.com")


def parse_release(data: dict, current: str, platform: str | None = None) -> dict | None:
    """Reduce the API answer to what the window needs, or None when there is nothing newer."""
    tag = data.get("tag_name") or ""
    if not tag or data.get("draft") or data.get("prerelease") or not is_newer(tag, current):
        return None
    asset = pick_asset(data.get("assets") or [], platform)
    url = asset.get("browser_download_url", "") if asset else ""
    digest = (asset or {}).get("digest") or ""
    return {"version": tag.lstrip("vV"), "notes": (data.get("body") or "").strip(),
            "page": data.get("html_url") or PAGE,
            "url": url if _trusted(url) else "", "name": (asset or {}).get("name", ""),
            "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else ""}


def check(current: str, timeout: float = 10.0) -> dict | None:
    req = urllib.request.Request(API, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_release(json.load(r), current)


def download(info: dict, progress=None) -> str:
    """Fetch the installer to a temp folder and verify it. Returns the file path."""
    if not info.get("url"):
        raise RuntimeError("This release has no installer for your system.")
    folder = tempfile.mkdtemp(prefix="seedster-update-")
    path = os.path.join(folder, os.path.basename(info["name"]) or "update.bin")
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress and total:
                progress(got, total)
    if info.get("sha256") and h.hexdigest() != info["sha256"]:
        os.remove(path)
        raise RuntimeError("The downloaded file did not match GitHub's checksum, so it was discarded.")
    return path
