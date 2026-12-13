"""Persistent settings stored in %APPDATA%\\Seedster\\config.json."""
from __future__ import annotations

import copy
import json
import os
import shutil
import uuid
from pathlib import Path

from . import APP_NAME


LEGACY_NAME = "WireLime"       # this app's name before 1.0.0 was renamed; its settings are carried over once


def app_dir() -> Path:
    base = os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".config"
    d = root / APP_NAME
    old = root / LEGACY_NAME
    if not d.exists() and old.is_dir():          # first run after the rename: keep the user's settings and state
        try:
            shutil.copytree(old, d)
        except OSError:
            pass
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_save_path() -> str:
    return str(Path.home() / "Downloads" / APP_NAME)


IA_SOURCE = {
    "id": "internet-archive",
    "name": "Internet Archive",
    "type": "internet_archive",
    "enabled": True,
    "builtin": True,
    "url": "",
    "options": {},
}

DEFAULTS = {
    "theme": "Black Glass",
    "engine": {
        "save_path": "",  # empty -> default_save_path()
        "port": 6881,
        "dht": True,
        "down_kib": 0,
        "up_kib": 0,
    },
    "sources": [IA_SOURCE],
    "window": {"w": 1180, "h": 760},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    path = app_dir() / "config.json"
    cfg = copy.deepcopy(DEFAULTS)
    try:
        cfg = _merge(cfg, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    # The built-in source must always exist.
    if not any(s.get("id") == IA_SOURCE["id"] for s in cfg["sources"]):
        cfg["sources"].insert(0, copy.deepcopy(IA_SOURCE))
    return cfg


def save(cfg: dict) -> None:
    path = app_dir() / "config.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def new_source_id() -> str:
    return "src-" + uuid.uuid4().hex[:8]
