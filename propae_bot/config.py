"""Settings and game history saved in %APPDATA%\\ZuelongBot."""
from __future__ import annotations

import json
import os
from pathlib import Path

DIR = Path(os.environ.get("APPDATA", Path.home())) / "PropaeBot"
SETTINGS = DIR / "settings.json"
HISTORY = DIR / "history.json"

DEFAULTS = {"goal": "saddle", "auto_replay": True, "humanize": True}


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_settings() -> dict:
    data = _read(SETTINGS, {})
    return {k: data.get(k, v) for k, v in DEFAULTS.items()}


def save_settings(data: dict) -> None:
    _write(SETTINGS, {k: data.get(k, v) for k, v in DEFAULTS.items()})


def load_history() -> list:
    h = _read(HISTORY, [])
    return h if isinstance(h, list) else []


def add_history(entry: dict) -> list:
    h = load_history()
    h.append(entry)
    h = h[-500:]
    _write(HISTORY, h)
    return h
