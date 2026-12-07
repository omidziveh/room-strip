"""Where the repo keeps its non-Python pieces.

Everything the engines need that is *not* a Python module - the mode switcher and
its launchers - lives in `scripts/` at the repo root, one level up from `engine/`.
This module is the single place that knows it, so a file move is one edit instead
of a grep.

Nothing here raises at import time: a missing script is reported when it is used,
so importing a renderer never depends on the launcher tree existing.
"""
from __future__ import annotations

import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
SCRIPTS = ROOT / 'scripts'
LOGS = ROOT / 'logs'

WLED_MODE_PS1 = SCRIPTS / 'wled_mode.ps1'

# The mode file is written by wled_mode.ps1 and read by everything that needs to
# know what is currently running. It lives beside the engine, not with the scripts,
# because the engines own it and the scripts only write it.
CURRENT_MODE = ENGINE / 'current_mode.txt'

POWERSHELL = os.environ.get('STRIP_PS', 'powershell')


def wled_mode_ps1() -> Path:
    """The mode switcher, falling back to an engine-side copy if one exists."""
    if WLED_MODE_PS1.exists():
        return WLED_MODE_PS1
    local = ENGINE / 'wled_mode.ps1'
    return local if local.exists() else WLED_MODE_PS1


def ensure_logs() -> Path:
    LOGS.mkdir(parents=True, exist_ok=True)
    return LOGS
