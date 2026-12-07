"""Blackwater native controller and director client (stdlib only)."""
from pathlib import Path
import json
import os
import time
import math


class Controller:
    """Only the HUD is visible; gameplay keys belong to that focused surface."""
    def __init__(self, root, session, send, status=None, hud=None, hotkey=None):
        root.withdraw()  # before any update: never map a separate Tk root window
        self.root, self.session, self.send = root, session, send
        if hud is None:
            from blackwater_overlay import Overlay
            hud = Overlay(root)
        self.hud = hud
        self.hud_enabled = True
        self.status = status if status is not None else {}
        self.closed = False
        self.last = time.perf_counter()
        self.hud_at = 0.0
        self.frames = 0
        self.previous_foreground = None
        self.hotkey = hotkey
        self.presenting = True
        self.engaged = False      # the strip is ours only while this is true
        self.chord = getattr(hotkey, 'primary', '') or 'Ctrl+Alt+Space'
        self.hotkey_error = getattr(hotkey, 'error', '') if hotkey is not None else ''
        if hotkey is not None and not getattr(hotkey, 'registered', False):
            # Never lock him out: without a way back, the HUD stays and Esc only pauses.
            self.presenting = True
        hud.win.title('BLACKWATER HUD')
        hud.win.bind('<KeyPress>', self.on_key)
        hud.win.bind('<KeyRelease>', self.on_release)
        hud.win.bind('<FocusOut>', lambda event: root.after_idle(self.check_focus))
        hud.win.protocol('WM_DELETE_WINDOW', self.close)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.tick()

    def check_focus(self):
        if self.closed:
            return False
        import ctypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = ctypes.c_void_p
        focused = u.GetForegroundWindow() == self.hud.hwnd
        if self.session.focused and not focused:
            self.presenting = False
            self.disengage()
            self.hud.show(False)
        self.session.set_focus(focused)
        return focused

    def grab_focus(self):
        """Only called on an explicit shortcut/launch, never during repaint."""
        if self.closed:
            return False
        import ctypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = ctypes.c_void_p
        current = u.GetForegroundWindow()
        if current and current != self.hud.hwnd:
            self.previous_foreground = current
        self.hud_enabled = self.presenting = True
        self.hud.show(True)
        self.hud.win.update_idletasks()
        u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        u.SetForegroundWindow(self.hud.hwnd)
        self.hud.win.focus_force()
        return self.check_focus()  # fail closed if Windows denies activation

    def engage(self):
        """Deliberate play: from here on the strip is the game's, until release."""
        self.engaged = True
        return self.engaged

    def disengage(self):
        """Hand the strip straight back to whatever was lighting it."""
        if not self.engaged:
            return False
        self.engaged = False
        release = getattr(self.send, 'release', None)
        if release is not None:
            try:
                release()
            except OSError:
                pass
        return True

    def park(self):
        import ctypes
        u = ctypes.windll.user32
        if self.hotkey is None or not getattr(self.hotkey, 'registered', False):
            self.session.hold('Paused — ENTER to resume')
            return False
        owned = self.check_focus()
        self.session.set_focus(False)
        self.disengage()
        self.presenting = False
        self.hud.show(False)
        if owned and self.previous_foreground and u.IsWindow(self.previous_foreground):
            u.SetForegroundWindow(self.previous_foreground)

    def toggle_play(self):
        if self.check_focus() and not self.session.manual_pause:
            self.park()
        elif self.grab_focus():
            self.engage()
            self.session.begin()

    def begin(self):
        self.check_focus()
        if self.session.focused:
            self.session.begin()

    def on_key(self, event):
        key = event.keysym.lower()
        if not self.check_focus():
            return 'break'
        if (key == 'q' and getattr(event, 'state', 0) & 4) or (key == 'f4' and getattr(event, 'state', 0) & 8):
            self.close()
        elif key == 'escape':
            self.park()
        elif key in ('return', 'kp_enter'):
            if key not in self.session.keys.keys:
                self.session.begin()
                self.session.keys.keys.add(key)
        elif key == 'p':
            self.session.hold()
        elif key == 'f2':
            self.toggle_hud()
        elif key in ('s', 'down', 'c'):
            if key not in self.session.keys.keys:
                if key == 'c':
                    self.session.cash_out()
                else:
                    self.session.drop_loot()
                self.session.keys.press(key)
        elif key == 'r' and self.session.game.phase in ('banked', 'lost', 'ready'):
            self.session.begin()
        elif key in ('a', 'd', 'left', 'right', 'space'):
            self.session.keys.press(key)
        return 'break'

    def on_release(self, event):
        self.session.keys.release(event.keysym)
        return 'break'

    def toggle_hud(self, force=None):
        value = not self.hud_enabled if force is None else bool(force)
        if value:
            self.hud_enabled = True
            self.grab_focus()
        else:
            # An explicit "hide the HUD" always hides, even when no shortcut exists;
            # only the Escape path refuses to leave him with no way back.
            self.presenting = False
            self.hud_enabled = False
            self.hud.show(False)
        return self.hud_enabled

    def tick(self):
        if self.closed:
            return
        self.check_focus()
        while self.hotkey is not None and self.hotkey.take():
            self.toggle_play()
        now = time.perf_counter()
        dt, self.last = max(0.0, now - self.last), now
        self.session.tick(dt, now)
        frame = self.session.game.frame()
        if self.session.manual_pause:
            frame = paused_frame(frame, now)
        if self.engaged:
            try:
                self.send(frame)
                self.frames += 1
            except OSError as exc:
                self.session.hold('LED connection error: ' + str(exc))
        snap = self.session.game.snapshot()
        live = self.session.focused or self.presenting
        chord = self.chord.upper()
        snap['hotkey_label'] = self.chord
        snap['hud_message'] = (self.session.save_error or self.hotkey_error or
                               self.session.auto_block or
                               (f'{chord} BACK TO WORK   ·   CTRL+Q QUIT'
                                if self.session.focused else
                                f'{chord} TO PLAY   /   {chord} AGAIN TO RETURN TO WORK'))
        self.hud.show(live and self.hud_enabled)
        if live and self.hud_enabled and now >= self.hud_at:
            self.hud_at = now + .1
            self.hud.update(snap)
        self.status.clear()
        self.status.update(snap)
        self.status.update({'overlay_only': True,
                            'hud_hwnd': self.hud.hwnd,
                            'hotkey_registered': bool(self.hotkey and self.hotkey.registered),
                            'hotkey': self.chord,
                            'hotkey_chords': list(getattr(self.hotkey, 'chords', []) or []),
                            'hud_visible': self.hud.visible,
                            'hud_screen': self.hud.screen,
                            'hud_boxes': self.hud.boxes,
                            'game': 'blackwater', 'pid': os.getpid(),
                            'frames_sent': self.frames,
                            'focused': self.session.focused,
                            'pause_reason': self.session.reason,
                            'save_error': self.session.save_error,
                            'source': (self.session.guard.sample or {}).get('source'),
                            'frame': list(frame)})
        self.root.after(20, self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.disengage()
        self.session.cash_out()
        self.session.hold('Closed')
        if self.hotkey is not None:
            self.hotkey.close()
        self.hud.close()
        self.root.destroy()


class InputLatch:
    def __init__(self):
        self.keys = set()
        self._ping = False

    def press(self, key):
        key = key.lower()
        if key == 'space' and key not in self.keys:
            self._ping = True
        self.keys.add(key)

    def release(self, key):
        self.keys.discard(key.lower())

    @property
    def direction(self):
        return int(bool(self.keys & {'d', 'right'})) - int(bool(self.keys & {'a', 'left'}))

    def take_ping(self):
        result, self._ping = self._ping, False
        return result

    def clear(self):
        self.keys.clear()
        self._ping = False


class DirectorGuard:
    def __init__(self):
        self.sample = None
        self.sample_time = float('-inf')
        self.error = ''
        self.seen_mode = False      # our frames have owned the strip at least once

    def observe(self, data, now):
        self.sample, self.sample_time = data, now
        self.error = ''
        if data.get('source') == 'game':
            self.seen_mode = True

    def reason(self, now, elapsed=99.0):
        """Is the strip showing *this game right now*?

        Gameplay owns a temporary channel of its own (`source == 'game'`), so an
        ambient mode lighting the strip is not proof of anything - it is exactly
        what belongs there when he is not playing.
        """
        if self.error:
            return self.error
        if self.sample is None or now - self.sample_time > 0.6:
            return ('Waiting for the LED director'
                    if elapsed >= 3.0 or self.seen_mode else '')
        if 'source' not in self.sample:
            return 'Director source status unavailable (restart updated director)'
        source = self.sample['source']
        if source != 'game':
            if not self.seen_mode and elapsed < 3.0:
                return ''
            return 'Strip interrupted by ' + str(source)
        age = self.sample.get('game_packet_age_ms')
        if age is None or age > 500:
            return 'Game frame is not reaching the director'
        return ''


def restore_command(previous, current):
    """Only restore if Blackwater is still the selected mode and it was a mode."""
    valid = {'music', 'screen', 'desk', 'attract', 'beat', 'game', 'play', 'dino', 'off'}
    return [previous] if current == 'blackwater' and previous in valid else None


def paused_frame(frame, phase):
    """A paused strip must read as paused, not as a frozen or dead game."""
    out = bytearray(frame)
    breath = 0.18 + 0.10 * (0.5 + 0.5 * math.sin(phase * 2 * math.pi / 2.6))
    for i in range(0, len(out), 3):
        out[i] = max(out[i], int(96 * breath))
        out[i + 1] = max(out[i + 1], int(62 * breath))
        out[i + 2] = max(out[i + 2], int(24 * breath))
    return bytes(out)


class Session:
    """Focus and display ownership are gates, not clocks inside the simulation."""
    def __init__(self, game, store=None, guard=None, bypass=False):
        self.game, self.store = game, store
        self.guard = guard or DirectorGuard()
        self.bypass = bypass
        self.keys = InputLatch()
        self.focused = False
        self.manual_pause = True        # needs a deliberate Enter: focus loss, stall, P
        self.auto_block = ''            # the strip is briefly someone else's; clears itself
        self.elapsed = 0.0
        self.reason = 'Ready — Enter to dive'
        self.saved = (game.bank, game.best)
        self.save_error = ''
        game.pause(True)

    def set_focus(self, focused):
        self.focused = bool(focused)
        if not focused:
            self.hold('Paused — controller lost focus')

    def hold(self, reason='Paused — Enter to resume'):
        self.manual_pause = True
        self.reason = reason
        self.keys.clear()
        self.game.pause(True)

    def drop_loot(self):
        if not self.focused or self.manual_pause or self.auto_block:
            return False
        action = getattr(self.game, 'drop_loot', None)
        return bool(action and action())

    def cash_out(self):
        action = getattr(self.game, 'cash_out', None)
        if not action or not action():
            return False
        if self.store:
            if self.store.save(self.game.bank, self.game.best):
                self.saved = (self.game.bank, self.game.best)
            self.save_error = self.store.error
        self.hold('Cashed out — Enter for a new expedition')
        return True

    def begin(self):
        self.keys.clear()
        if self.game.phase != 'diving':
            self.game.start()
        self.manual_pause = False
        self.reason = '' if not self.auto_block else self.auto_block + ' — the dive is holding'

    def tick(self, dt, now):
        self.elapsed += dt
        stalled = dt > 0.5
        if stalled:
            self.hold('Paused — computer was busy; Enter to resume')
            dt = 0.0
        else:
            dt = min(dt, 0.1)
        if not self.focused:
            self.hold('Paused — controller lost focus')
        elif self.reason.startswith('Paused — controller lost focus'):
            self.reason = 'Paused — Enter to dive'
        block = '' if self.bypass else self.guard.reason(now, self.elapsed)
        if block:
            # A short interruption (a notification comet, the body channel) covers the
            # strip for a moment; the dive waits and continues by itself afterwards.
            self.auto_block = block
            if not self.manual_pause:
                self.reason = block + ' — the dive is holding'
        elif self.auto_block:
            self.auto_block = ''
            if not self.manual_pause:
                self.reason = ''
        running = self.focused and not self.manual_pause and not self.auto_block and not stalled
        self.game.pause(not running)
        if running:
            self.game.step(dt, direction=self.keys.direction, ping=self.keys.take_ping())
        values = (self.game.bank, self.game.best)
        if self.store and values != self.saved:
            if self.store.save(*values):
                self.saved = values
            self.save_error = self.store.error


class ScoreStore:
    def __init__(self, path):
        self.path = Path(path)
        self.error = ''

    def load(self):
        self.error = ''
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            values = {k: data[k] for k in ('bank', 'best')}
            if any(type(v) is not int or v < 0 for v in values.values()):
                raise ValueError('score values must be non-negative integers')
            return values
        except FileNotFoundError:
            return {'bank': 0, 'best': 0}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.error = 'Score not loaded: ' + str(exc)
            return {'bank': 0, 'best': 0}

    def save(self, bank, best):
        try:
            if any(type(v) is not int or v < 0 for v in (bank, best)):
                raise ValueError('score values must be non-negative integers')
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            with tmp.open('w', encoding='utf-8') as out:
                json.dump({'version': 1, 'bank': bank, 'best': best}, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, self.path)
            self.error = ''
            return True
        except (OSError, ValueError) as exc:
            self.error = 'Score not saved: ' + str(exc)
            return False
