#!/usr/bin/env python3
"""Movie mode: KMPlayer (or any configured player) owns the strip while it runs.

While a watched player process is up, the strip runs `mode` - the screen mirror,
which is what "movie mode" means here. When the last watched player goes away the
strip goes back to whatever mode it was in before play started; if it was already
in the movie mode when play started, it goes to `fallback` (desk) instead, so
finishing a film does not leave the strip mirroring a stopped player forever.

This is a director CLIENT, like volume.py and the notification watcher: it streams
no pixels and never talks to the director. It only calls wled_mode.ps1, always
with -PreserveStartup (a film must never become the logon mode) and, on release,
with -OnlyIfCurrent <mode> (if he switched modes by hand during the film, his
choice wins and this does nothing).

Single instance is enforced by binding one fixed loopback port (HTTP /status).

    python movie_watch.py            # run the watcher
    python movie_watch.py --dry      # log decisions, switch nothing
    python movie_watch.py --status   # one-shot report, no loop
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import paths

HERE = Path(__file__).resolve().parent
CONFIG = HERE / 'movie_watch.json'
LOG = HERE / 'movie_watch.log'

DEFAULTS = {
    'apps': ['kmplayer64.exe'],
    'mode': 'screen',
    'fallback': 'desk',
    'poll_s': 1.0,
    'confirm_on_s': 2.0,
    'confirm_off_s': 4.0,
    'port': 21328,
}

PS = paths.POWERSHELL


# ---------------------------------------------------------------- logging

_lock = threading.Lock()


def log(msg):
    line = time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + msg
    with _lock:
        print(line, flush=True)
        try:
            with open(LOG, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except OSError:
            pass


# ---------------------------------------------------------------- decisions

class Decider:
    """Pure state machine: (now, player_present, current_strip_mode) -> actions.

    Actions are ('switch', mode) on engage and ('restore', mode) on release.
    Debounced both ways: a player that flashes up and down (helpers, a media file
    changing, a crash-restart) must not flap the strip between two engines.
    """

    def __init__(self, mode, fallback, confirm_on_s, confirm_off_s):
        self.mode = mode
        self.fallback = fallback
        self.confirm_on_s = confirm_on_s
        self.confirm_off_s = confirm_off_s
        self.engaged = False
        self.prev_mode = None
        self.switched = False
        self._on_since = None
        self._off_since = None

    def step(self, now, present, current_mode):
        actions = []
        if not self.engaged:
            if not present:
                self._on_since = None
                return actions
            self._off_since = None
            if self._on_since is None:
                self._on_since = now
            if now - self._on_since < self.confirm_on_s:
                return actions
            self.engaged = True
            self._on_since = None
            self.prev_mode = current_mode
            self.switched = current_mode != self.mode
            if self.switched:
                actions.append(('switch', self.mode))
            return actions

        if present:
            self._off_since = None
            return actions
        if self._off_since is None:
            self._off_since = now
        if now - self._off_since < self.confirm_off_s:
            return actions

        self.engaged = False
        self._off_since = None
        target = self.prev_mode if self.switched else self.fallback
        if not target or target == self.mode:
            target = self.fallback
        self.prev_mode = None
        self.switched = False
        if target and target != self.mode:
            actions.append(('restore', target))
        return actions

    def snapshot(self):
        return {
            'engaged': self.engaged,
            'prev_mode': self.prev_mode,
            'switched': self.switched,
        }


# ---------------------------------------------------------------- windows

TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
INVALID_HANDLE = ctypes.c_void_p(-1).value


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ('dwSize', wintypes.DWORD),
        ('cntUsage', wintypes.DWORD),
        ('th32ProcessID', wintypes.DWORD),
        ('th32DefaultHeapID', ctypes.c_void_p),
        ('th32ModuleID', wintypes.DWORD),
        ('cntThreads', wintypes.DWORD),
        ('th32ParentProcessID', wintypes.DWORD),
        ('pcPriClassBase', ctypes.c_long),
        ('dwFlags', wintypes.DWORD),
        ('szExeFile', wintypes.WCHAR * MAX_PATH),
    ]


_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32FirstW.restype = wintypes.BOOL
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32NextW.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL


def running_exes():
    """Lowercased base names of every running process, via a toolhelp snapshot."""
    names = set()
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE:
        return names
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.add(str(entry.szExeFile).lower())
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return names


def read_mode():
    try:
        value = paths.CURRENT_MODE.read_text(encoding='utf-8').strip()
    except OSError:
        return 'off'
    return value or 'off'


def call_mode(mode, only_if=None, dry=False):
    """Ask wled_mode.ps1 to switch. Never the logon mode; never over a manual switch."""
    args = [PS, '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-File', str(paths.wled_mode_ps1()), '-Mode', mode, '-PreserveStartup']
    if only_if:
        args += ['-OnlyIfCurrent', only_if]
    label = '-> ' + mode + (' (only if ' + only_if + ')' if only_if else '')
    if dry:
        log('[dry] would run wled_mode ' + label)
        return True
    t0 = time.time()
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=180)
    except Exception as ex:                                    # noqa: BLE001
        log('wled_mode ' + label + ' FAILED: ' + repr(ex))
        return False
    out = (proc.stdout or '').strip().replace('\r', ' ')
    err = (proc.stderr or '').strip().replace('\r', ' ')
    log('wled_mode ' + label + ' rc=%d out=%r err=%r (%.1fs)'
        % (proc.returncode, out[:120], err[:160], time.time() - t0))
    return proc.returncode == 0


# ---------------------------------------------------------------- config

def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        try:
            user = json.loads(CONFIG.read_text(encoding='utf-8'))
        except (OSError, ValueError) as ex:
            log('config unreadable (%r) - using defaults' % (ex,))
            user = {}
        if isinstance(user, dict):
            cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
    cfg['apps'] = [a.lower() for a in cfg['apps']]
    return cfg


# ---------------------------------------------------------------- status

class Status:
    def __init__(self):
        self.data = {}
        self._lock = threading.Lock()

    def set(self, values):
        with self._lock:
            self.data.update(values)

    def get(self):
        with self._lock:
            return dict(self.data)


def serve_status(port, status):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):                                      # noqa: N802
            body = json.dumps(status.get(), indent=2).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):                             # quiet
            pass

    httpd = HTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry', action='store_true', help='decide and log, switch nothing')
    ap.add_argument('--apps', default='', help='comma-separated exe names, overrides config')
    ap.add_argument('--mode', default='', help='mode to switch to, overrides config')
    ap.add_argument('--fallback', default='', help='mode to restore to, overrides config')
    ap.add_argument('--port', type=int, default=None, help='status port override')
    ap.add_argument('--status', action='store_true', help='report once and exit')
    args = ap.parse_args()

    cfg = load_config()
    if args.apps:
        cfg['apps'] = [a.strip().lower() for a in args.apps.split(',') if a.strip()]
    if args.mode:
        cfg['mode'] = args.mode
    if args.fallback:
        cfg['fallback'] = args.fallback
    port = args.port or int(cfg['port'])

    if args.status:
        running = running_exes()
        print(json.dumps({
            'config': cfg,
            'current_mode': read_mode(),
            'watched_running': sorted(a for a in cfg['apps'] if a in running),
            'all_watched': cfg['apps'],
        }, indent=2))
        return 0

    status = Status()
    try:
        httpd = serve_status(port, status)
    except OSError:
        log('port %d already held - another movie_watch is running, exiting' % port)
        return 0

    dec = Decider(cfg['mode'], cfg['fallback'],
                  float(cfg['confirm_on_s']), float(cfg['confirm_off_s']))
    poll = max(0.2, float(cfg['poll_s']))

    log('banner: watch %s -> mode %s | fallback %s | on %.0fs off %.0fs | poll %.1fs | dry=%s | :%d'
        % (','.join(cfg['apps']), cfg['mode'], cfg['fallback'],
           dec.confirm_on_s, dec.confirm_off_s, poll, args.dry, port))

    state = {'was_present': None}

    def step_once():
        """One decision tick: scan, decide, act, publish status."""
        names = running_exes()
        present = bool(names & set(cfg['apps']))
        if present != state['was_present']:
            log(('player present: ' if present else 'player gone: ')
                + ','.join(sorted(set(cfg['apps']))) + ' current_mode=' + read_mode())
            state['was_present'] = present

        for action, mode in dec.step(time.monotonic(), present, read_mode()):
            if action == 'switch':
                log('ENGAGE: %s (was %s)' % (mode, dec.prev_mode))
                call_mode(mode, dry=args.dry)
            elif action == 'restore':
                log('RELEASE: back to %s' % mode)
                call_mode(mode, only_if=cfg['mode'], dry=args.dry)

        status.set({
            'pid': os.getpid(),
            'config': cfg,
            'current_mode': read_mode(),
            'player_present': present,
            'watched_running': sorted(set(cfg['apps']) & names),
            'dry': args.dry,
            **dec.snapshot(),
        })
        return present

    try:
        while True:
            try:
                step_once()
            except Exception as ex:                            # noqa: BLE001
                log('loop error (continuing): ' + repr(ex))
            time.sleep(poll)
    except KeyboardInterrupt:
        log('interrupted, exiting')
    finally:
        httpd.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
