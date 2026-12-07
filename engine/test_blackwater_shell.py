"""Overlay-only shell checks; no actual strip traffic or score writes."""
import ctypes
import sys
from ctypes import wintypes
import tkinter as tk
import socket
import unittest


def _game_running():
    """A live Blackwater owns the chords and :8093, so exclusive checks skip."""
    with socket.socket() as probe:
        probe.settimeout(.3)
        return probe.connect_ex(('127.0.0.1', 8093)) == 0


def setUpModule():
    if _game_running():
        raise unittest.SkipTest('Blackwater is running; close it to run exclusive checks')

import blackwater as bw
from blackwater_overlay import Overlay
from blackwater_run import build_game, become_dpi_aware


def tap_chord(chord):
    """Send the game's return shortcut as real Windows key events."""
    from blackwater_hotkey import parse_chord
    mods, vk = parse_chord(chord)
    u = ctypes.windll.user32
    for bit, code in ((2, 0x11), (1, 0x12), (4, 0x10)):
        if mods & bit:
            u.keybd_event(code, 0, 0, 0)
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)
    for bit, code in ((4, 0x10), (1, 0x12), (2, 0x11)):
        if mods & bit:
            u.keybd_event(code, 0, 2, 0)


class ShellTests(unittest.TestCase):
    def test_controller_is_only_an_overlay_not_a_visible_root_window(self):
        become_dpi_aware()
        root = tk.Tk()
        hud = Overlay(root)
        controller = None
        try:
            session = bw.Session(build_game(17), bypass=True)
            controller = bw.Controller(root, session, lambda frame: None, hud=hud)
            root.update_idletasks()
            self.assertEqual(root.state(), 'withdrawn', 'the separate controller still exists')
            self.assertTrue(hud.win.overrideredirect(), 'the only visible surface must be borderless')
            self.assertTrue(controller.status['overlay_only'])
        finally:
            if controller:
                controller.close()
            else:
                hud.close()
                root.destroy()

    def test_overlay_owns_keys_only_while_focused_and_escape_returns_to_work(self):
        become_dpi_aware()
        root = tk.Tk()
        root.withdraw()
        work = tk.Toplevel(root)
        work.geometry('320x100+600+300')
        work.update()
        work.focus_force()
        root.update()
        hud = Overlay(root)
        from blackwater_hotkey import Hotkey
        hotkey = Hotkey()
        self.assertTrue(hotkey.ready.wait(2))
        self.assertTrue(hotkey.registered, hotkey.error)
        controller = bw.Controller(root, bw.Session(build_game(17), bypass=True),
                                   lambda frame: None, hud=hud, hotkey=hotkey)
        try:
            tap_chord(hotkey.primary)
            import time
            deadline = time.monotonic() + 2
            while not controller.session.focused and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            controller.check_focus()
            self.assertTrue(controller.session.focused, 'the HUD must receive local keys')
            self.assertEqual(ctypes.windll.user32.GetForegroundWindow(), hud.hwnd)
            hud.win.event_generate('<KeyPress-Return>')
            hud.win.event_generate('<KeyRelease-Return>')
            root.update()
            self.assertEqual(controller.session.game.phase, 'diving')
            # Real Windows keyboard events, not just Tk event_generate.
            u = ctypes.windll.user32
            before_x = controller.session.game.x
            u.keybd_event(0x44, 0, 0, 0)
            stop = time.monotonic() + .18
            while time.monotonic() < stop:
                root.update()
                time.sleep(.01)
            u.keybd_event(0x44, 0, 2, 0)
            root.update()
            self.assertGreater(controller.session.game.x, before_x)
            # Switching to another surface pauses and clears the HUD without a key.
            work.focus_force()
            root.update()
            controller.check_focus()
            self.assertFalse(controller.session.focused)
            self.assertFalse(hud.visible)
            frozen_air = controller.session.game.oxygen
            controller.session.tick(.1, 9.0)
            self.assertEqual(controller.session.game.oxygen, frozen_air)
            tap_chord(hotkey.primary)
            stop = time.monotonic() + .15
            while time.monotonic() < stop:
                root.update()
                time.sleep(.01)
            self.assertTrue(controller.session.focused)
            return_to = controller.previous_foreground
            u.keybd_event(0x1B, 0, 0, 0)
            u.keybd_event(0x1B, 0, 2, 0)
            stop = time.monotonic() + .12
            while time.monotonic() < stop:
                root.update()
                time.sleep(.01)
            self.assertTrue(controller.session.manual_pause)
            self.assertEqual(controller.session.keys.direction, 0)
            self.assertFalse(hud.visible, 'Escape must hide the HUD and release the desktop')
            self.assertFalse(controller.session.focused)
            before = controller.session.game.oxygen
            controller.session.tick(.1, 10.0)
            self.assertEqual(controller.session.game.oxygen, before)
        finally:
            controller.close()

    def test_real_pythonw_entrypoint_is_overlay_only_with_a_registered_return_key(self):
        import json
        import os
        from pathlib import Path
        import socket
        import subprocess
        import tempfile
        import time
        import urllib.request
        here = Path(__file__).resolve().parent
        # The interpreter is whatever is running this test: the repo does not ship
        # a venv, and the test must not assume one sits beside it.
        pythonw = Path(sys.executable).with_name('pythonw.exe')
        if not pythonw.exists():
            self.skipTest('no pythonw.exe beside the running interpreter')
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        scratch_root = os.environ.get('TMPDIR') or tempfile.gettempdir()
        with tempfile.TemporaryDirectory(dir=scratch_root) as scratch:
            with open(Path(scratch) / 'game.log', 'w') as log:
                child = subprocess.Popen([str(pythonw), str(here / 'blackwater_run.py'),
                                          '--sink', '--seed', '17', '--save',
                                          str(Path(scratch) / 'score.json')],
                                         env=dict(os.environ, BLACKWATER_HTTP_PORT=str(port)),
                                         stdout=log, stderr=log,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
                state = None
                try:
                    end = time.monotonic() + 12
                    while time.monotonic() < end:
                        try:
                            state = json.load(opener.open(f'http://127.0.0.1:{port}/state', timeout=.5))
                            if state.get('game') and state.get('frames_sent', 0):
                                break
                        except Exception:
                            pass
                        time.sleep(.05)
                    self.assertIsNotNone(state, 'pythonw never became ready')
                    self.assertTrue(state['overlay_only'])
                    self.assertTrue(state['hotkey_registered'], 'the entrypoint has no way to return to play')
                    self.assertNotRegex(state['hotkey'].lower(), r'f\d',
                                        'the return shortcut still needs an F key')
                    rect = wintypes.RECT()
                    ctypes.windll.user32.GetWindowRect(state['hud_hwnd'], ctypes.byref(rect))
                    self.assertLessEqual(rect.right, 1920, f'HUD reaches {rect.right}px, past the desk monitor')
                    for box in state['hud_boxes'].values():
                        self.assertLessEqual(box['x'] + box['w'], 1920, 'a box spills onto the laptop')
                    windows = []
                    u = ctypes.windll.user32
                    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                    def collect(hwnd, _):
                        pid = wintypes.DWORD()
                        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        if pid.value == state['pid'] and u.IsWindowVisible(hwnd):
                            windows.append(hwnd)
                        return True
                    u.EnumWindows(collect, 0)
                    self.assertEqual(windows, [state['hud_hwnd']], 'a normal controller/console is still visible')
                finally:
                    if state and state.get('hud_hwnd'):
                        ctypes.windll.user32.PostMessageW(state['hud_hwnd'], 0x0010, 0, 0)
                    try:
                        child.wait(8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(3)


if __name__ == '__main__':
    unittest.main()
