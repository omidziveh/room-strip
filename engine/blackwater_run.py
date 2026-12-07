"""Blackwater — a one-dimensional stealth dive on the 42-pixel monitor strip.

    pythonw blackwater_run.py            # play (overlay + strip)
    python blackwater_run.py --demo 40       # headless fairness check, no strip traffic

The game renders 42 RGB cells and sends them to the director at 127.0.0.1:21325,
which is the only process allowed to talk to the ESP32. Nothing here binds to the
LAN and nothing writes to the director's HTTP API: the read-only question
"is the strip still mine?" is the only thing asked.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import blackwater as ui
import paths
from game_channel import PORT as GAME_PORT, RELEASE, FRESH_S, MAX_CHANNEL

HERE = Path(__file__).resolve().parent
DIRECTOR = os.environ.get('BLACKWATER_DIRECTOR', 'http://127.0.0.1:8095')
SEND_IP = os.environ.get('BLACKWATER_SEND_IP', '127.0.0.1')
SEND_PORT = int(os.environ.get('BLACKWATER_SEND_PORT', str(GAME_PORT)))
HTTP_PORT = int(os.environ.get('BLACKWATER_HTTP_PORT', '8093'))
FPS = 30
BRIGHT = 110


class DirectorPoller(threading.Thread):
    """One read-only HTTP question every 0.1 s, off the UI thread."""

    def __init__(self, guard, url=DIRECTOR):
        super().__init__(daemon=True)
        self.guard, self.url = guard, url.rstrip('/')
        self.stop = threading.Event()
        # never let HTTPS_PROXY swallow a loopback request
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def run(self):
        while not self.stop.is_set():
            try:
                with self.opener.open(self.url + '/state', timeout=1.0) as r:
                    data = json.loads(r.read().decode('utf-8'))
                self.guard.observe(data, time.perf_counter())
            except Exception as exc:              # deliberate: any failure = no proof of ownership
                self.guard.error = 'LED director unreachable (%s)' % type(exc).__name__
            self.stop.wait(0.1)

    def close(self):
        self.stop.set()


def make_sender():
    """Stream to the gameplay port and, crucially, be able to let go of it."""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(frame):
        if len(frame) != 126:
            raise ValueError('frame must be 42 RGB cells')
        if any(c > min(BRIGHT, MAX_CHANNEL) for c in frame):
            raise ValueError('frame exceeds direct-view comfort ceiling')
        sock.sendto(bytes((2, 2)) + bytes(frame), (SEND_IP, SEND_PORT))

    def release():
        # An explicit command, never a black frame: black is a legitimate game state.
        sock.sendto(RELEASE, (SEND_IP, SEND_PORT))

    send.release = release
    send.close = sock.close
    return send


def status_server(state, port=HTTP_PORT):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.split('?')[0] != '/state':
                self.send_error(404)
                return
            body = json.dumps(dict(state)).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.send_error(405)

    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def mode_file():
    return paths.CURRENT_MODE


def previous_mode(read=True):
    path = HERE / 'blackwater_restore.txt'
    if read:
        try:
            value = path.read_text(encoding='utf-8').strip()
        except OSError:
            return 'desk'
        return value or 'desk'
    return 'desk'


def restore(previous):
    """Legacy path only: revives the ambient engine an old build had stopped.

    The current game never stops the ambient mode - it borrows the strip through
    the director's gameplay channel and releases it - so there is nothing to
    restore on a normal exit.
    """
    try:
        current = mode_file().read_text(encoding='utf-8').strip()
    except OSError:
        current = 'blackwater'
    target = ui.restore_command(previous, current)
    if target:
        subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                          '-File', str(paths.wled_mode_ps1()), '-Mode', target[0],
                          '-OnlyIfCurrent', 'blackwater', '-PreserveStartup'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def migrate_legacy_reservation():
    """An older build left the strip reserved and every ambient engine killed."""
    try:
        if mode_file().read_text(encoding='utf-8').strip() != 'blackwater':
            return None
    except OSError:
        return None
    previous = previous_mode()
    restore(previous)
    return previous


def build_game(seed, bank=0, best=0):
    from blackwater_expedition import ExpeditionGame
    return ExpeditionGame(seed=seed, bank=bank, best=best)


def demo(seconds, seed, quiet=False):
    """Headless: a fair-weather bot must be able to dive, collect and bank.

    It is not an AI: it swims at the nearest uncollected treasure, turns home with
    cargo aboard, and freezes whenever the creature is inside the alert radius.
    If this cannot bank, the rules are unfair, not the bot.
    """
    g = build_game(seed=seed)
    g.start()
    dt, t = 1 / 60, 0.0
    wait_until = 0.0
    while t < seconds and g.phase == 'diving':
        direction = 0
        if g.hidden and g.x > 3.2 and g.cargo > 0:
            direction = -1
        elif g.cargo > 0:
            direction = -1
        else:
            targets = [tr['x'] for tr in g.treasures if not tr['taken']]
            if targets:
                direction = 1 if min(targets) > g.x + 0.1 else 0
        if abs(g.creature_x - g.x) < 5.0:
            direction = 0                  # stop moving: hidden beats fleeing
            wait_until = t + 1.5
        elif t < wait_until:
            direction = 0
        ping = g.cooldown <= 0 and abs(g.creature_x - g.x) > 12
        g.step(dt, direction=direction, ping=ping)
        t += dt
    if not quiet:
        print(json.dumps(g.snapshot(), sort_keys=True))
    return g.snapshot()


def become_dpi_aware():
    """Physical pixels everywhere, or the HUD's layout and Windows' rect disagree.

    Without this the process is DPI-virtualised: GetSystemMetrics reports 3456 px
    for a 3840 px desktop, the overlay is laid out in the smaller space and the
    right-hand boxes drift on a scaled monitor. Must run before Tk creates a window.
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # per-monitor v2
        return 'per-monitor'
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
            return 'system'
        except Exception:
            return 'none'


def main(argv=None):
    awareness = become_dpi_aware()
    ap = argparse.ArgumentParser(description='Blackwater — the strip is a dark ocean.')
    ap.add_argument('--demo', type=float, default=0, help='headless seconds, no window, no strip')
    ap.add_argument('--seed', type=int, default=None, help='explicit replayable seed; otherwise fresh each launch')
    ap.add_argument('--save', default=str(HERE / 'blackwater_score.json'))
    ap.add_argument('--sink', action='store_true', help='keep frames on a private UDP sink')
    ap.add_argument('--yes', action='store_true', help='skip the ownership prompt in demo mode')
    args = ap.parse_args(argv)

    if args.demo:
        demo(args.demo, 1 if args.seed is None else args.seed)
        return 0

    import secrets
    seed = secrets.randbits(63) if args.seed is None else args.seed

    try:                                    # one owner: the port is the lock
        holder = {'state': {}}
        srv = status_server(holder['state'])
    except OSError:
        print('Blackwater is already running.', flush=True)
        return 0

    if not args.sink:
        migrate_legacy_reservation()

    poller = sender = root = controller = hotkey = session = None
    try:
        store = ui.ScoreStore(args.save)
        saved = store.load()
        game = build_game(seed=seed, bank=saved['bank'], best=saved['best'])
        guard = ui.DirectorGuard()
        session = ui.Session(game, store=store, guard=guard, bypass=args.sink)
        if not args.sink:
            poller = DirectorPoller(guard)
            poller.start()
        sender = (lambda frame: None) if args.sink else make_sender()

        from blackwater_hotkey import Hotkey
        hotkey = Hotkey()
        hotkey.ready.wait(3)
        if not hotkey.registered:
            # Another app owns every candidate chord. Playable, but say so instead of
            # refusing to start; the HUD keeps the warning and Esc will not hide it.
            print('[hotkey] ' + (hotkey.error or 'no shortcut registered'), flush=True)
        import tkinter as tk
        import blackwater_overlay
        root = tk.Tk()
        root.withdraw()  # must precede Overlay's update_idletasks
        hud = blackwater_overlay.Overlay(root)
        controller = ui.Controller(root, session, sender, status=holder['state'],
                                   hud=hud, hotkey=hotkey)
        print(f'[hud] overlay-only dpi={awareness} monitor={hud.screen} '
              f'hwnd={hex(hud.hwnd)} hotkey={hotkey.primary}', flush=True)
        if store.error:
            session.reason = store.error
        root.mainloop()
    finally:
        if controller and not controller.closed:
            controller.close()
        elif root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        if session:
            session.hold('Closing')
        if hotkey:
            hotkey.close()
        if poller:
            poller.close()
        if sender and hasattr(sender, 'close'):
            sender.close()
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == '__main__':
    if sys.stdout is None or sys.stderr is None:
        log = open(HERE / 'blackwater.log', 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = log
    sys.exit(main())
