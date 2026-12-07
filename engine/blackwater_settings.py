"""Small, optional user settings file for Blackwater's HUD.

Both files are optional and a damaged file must never stop the game: bad input
falls back to the built-in defaults instead of raising.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATH = HERE / 'blackwater_hud.json'
MONITOR_CHOICES = ('external', 'internal', 'primary')
DEFAULTS = {'monitor': 'external', 'hotkeys': None}   # None = the module's own defaults


def load(path=None):
    """Return {'monitor': str, 'hotkeys': tuple[str] | None}; never raises."""
    result = dict(DEFAULTS)
    try:
        data = json.loads(Path(path or PATH).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return result
    if not isinstance(data, dict):
        return result
    monitor = data.get('monitor')
    if isinstance(monitor, str) and monitor.strip().lower() in MONITOR_CHOICES:
        result['monitor'] = monitor.strip().lower()
    hotkeys = data.get('hotkeys')
    if isinstance(hotkeys, str):
        hotkeys = [hotkeys]
    if isinstance(hotkeys, list):
        clean = tuple(h.strip() for h in hotkeys if isinstance(h, str) and h.strip())
        if clean:
            result['hotkeys'] = clean
    return result
