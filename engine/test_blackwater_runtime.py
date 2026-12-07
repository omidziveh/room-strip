"""Runtime tests: run with python -m unittest test_blackwater_runtime -v."""
import json
from pathlib import Path
import tempfile
import unittest

import paths


class SaveTests(unittest.TestCase):
    def test_atomic_bank_save_and_corrupt_fallback(self):
        from blackwater import ScoreStore
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td:
            path = Path(td) / 'score.json'
            store = ScoreStore(path)
            self.assertEqual(store.load(), {'bank': 0, 'best': 0})
            store.save(17, 8)
            self.assertEqual(ScoreStore(path).load(), {'bank': 17, 'best': 8})
            self.assertFalse(path.with_suffix('.tmp').exists())
            path.write_text('{bad', encoding='utf-8')
            self.assertEqual(store.load(), {'bank': 0, 'best': 0})
            self.assertTrue(store.error)


class InputTests(unittest.TestCase):
    def test_held_keys_ping_edge_and_focus_clear(self):
        import blackwater
        self.assertTrue(hasattr(blackwater, 'InputLatch'), 'focused input latch is not implemented')
        keys = blackwater.InputLatch()
        keys.press('a')
        self.assertEqual(keys.direction, -1)
        keys.press('Right')
        self.assertEqual(keys.direction, 0)
        keys.release('a')
        self.assertEqual(keys.direction, 1)
        keys.press('space')
        self.assertTrue(keys.take_ping())
        keys.press('space')
        self.assertFalse(keys.take_ping(), 'auto-repeat must not spam sonar')
        keys.release('space')
        keys.press('space')
        self.assertTrue(keys.take_ping())
        keys.clear()
        self.assertEqual(keys.direction, 0)
        self.assertFalse(keys.take_ping())


class DirectorTests(unittest.TestCase):
    def test_selected_source_and_stale_observation_fail_closed(self):
        import blackwater
        self.assertTrue(hasattr(blackwater, 'DirectorGuard'), 'source-aware pause guard not implemented')
        guard = blackwater.DirectorGuard()
        self.assertTrue(guard.reason(1.0))
        guard.observe({'source': 'game', 'game_packet_age_ms': 10}, 1.0)
        self.assertEqual(guard.reason(1.1), '')
        self.assertTrue(guard.reason(2.0))
        for source in ('body', 'event', 'fx', 'ask', 'bar', 'solid', 'sacn', 'attract', 'idle'):
            guard.observe({'source': source, 'mode_packet_age_ms': 10}, 3.0)
            self.assertTrue(guard.reason(3.1), source)
        guard.observe({'game_packet_age_ms': 1}, 4.0)
        self.assertIn('source', guard.reason(4.1).lower())
        guard.observe({'source': 'game', 'game_packet_age_ms': 1500}, 5.0)
        self.assertTrue(guard.reason(5.1))


class SessionTests(unittest.TestCase):
    def test_focus_interrupt_stall_require_explicit_resume(self):
        import blackwater
        self.assertTrue(hasattr(blackwater, 'Session'), 'pause-safe runtime session not implemented')
        class CounterGame:
            def __init__(self):
                self.phase, self.paused = 'ready', False
                self.time, self.x, self.bank, self.best = 0.0, 3.0, 0, 0
            def start(self):
                self.phase = 'diving'
            def pause(self, value=True):
                self.paused = value
            def step(self, dt, direction=0, ping=False):
                if not self.paused:
                    self.time += dt
                    self.x += direction * dt
        g = CounterGame()
        guard = blackwater.DirectorGuard()
        guard.observe({'source': 'game', 'game_packet_age_ms': 0}, 1)
        s = blackwater.Session(g, guard=guard)
        s.set_focus(True)
        s.begin()
        s.keys.press('d')
        s.tick(.05, 1.1)
        self.assertAlmostEqual(g.time, .05)
        s.set_focus(False)
        s.tick(.05, 1.2)
        self.assertEqual(s.keys.direction, 0)
        self.assertAlmostEqual(g.time, .05)
        s.set_focus(True)
        s.tick(.05, 1.3)
        self.assertAlmostEqual(g.time, .05, msg='focus return must not resume a dive')
        s.begin()
        s.tick(.05, 1.4)
        self.assertAlmostEqual(g.time, .1)
        guard.observe({'source': 'event', 'game_packet_age_ms': 0}, 1.4)
        s.tick(.05, 1.45)
        self.assertAlmostEqual(g.time, .1)
        guard.observe({'source': 'game', 'game_packet_age_ms': 0}, 1.5)
        s.tick(.05, 1.55)
        self.assertAlmostEqual(g.time, .15,
                               msg='a transient strip interruption resumes by itself')
        before = g.time
        s.begin()
        s.tick(1.0, 1.6)
        self.assertAlmostEqual(g.time, before, msg='scheduler stalls must not catch up with hidden deaths')

    def test_startup_does_not_pause_before_own_frames_win(self):
        import blackwater
        guard = blackwater.DirectorGuard()
        guard.observe({'source': 'idle', 'game_packet_age_ms': None}, 1.0)
        self.assertEqual(guard.reason(1.05, elapsed=0.5), '',
                         'the strip reporting idle during startup is not an interruption')
        self.assertTrue(guard.reason(1.05, elapsed=9.0),
                        'a strip that never becomes ours must still fail closed')
        guard.observe({'source': 'game', 'game_packet_age_ms': 5}, 2.0)
        self.assertEqual(guard.reason(2.05, elapsed=1.5), '')
        guard.observe({'source': 'event', 'game_packet_age_ms': 5}, 2.2)
        self.assertTrue(guard.reason(2.25, elapsed=1.7), 'real interruptions still pause')


# Overlay-only input/window behavior is covered in test_blackwater_shell.


class ModeSwitchTests(unittest.TestCase):
    def test_switcher_owns_blackwater_and_exit_restore_is_conditional(self):
        import blackwater
        self.assertTrue(hasattr(blackwater, 'restore_command'), 'restore policy not implemented')
        script = paths.wled_mode_ps1().read_text(encoding='utf-8')
        self.assertIn("'blackwater'", script)
        self.assertRegex(script, r'blackwater\\\.py|blackwater\.py')
        self.assertIn('blackwater_run', script)
        self.assertEqual(blackwater.restore_command('desk', 'blackwater'),
                         ['desk'])
        self.assertIsNone(blackwater.restore_command('blackwater', 'desk'),
                          'a mode switch during play must win over exit restore')
        self.assertIsNone(blackwater.restore_command('desk', 'off'),
                          'a deliberate mode switch to off must stay off')
        self.assertEqual(blackwater.restore_command('off', 'blackwater'), ['off'])
        self.assertIsNone(blackwater.restore_command('blackwater', 'blackwater'))

    def test_paused_frame_is_visibly_paused_but_keeps_the_ocean(self):
        import blackwater
        frame = blackwater.paused_frame(bytes(126), 1.0)
        self.assertEqual(len(frame), 126)
        self.assertNotEqual(frame, bytes(126))
        self.assertTrue(any(0 < c <= 110 for c in frame))


class HudWiringTests(unittest.TestCase):
    def test_overlay_initial_hints_and_explicit_hide(self):
        import tkinter as tk
        import blackwater
        from blackwater_run import build_game
        from blackwater_overlay import Overlay
        root = tk.Tk()
        root.withdraw()
        hud = Overlay(root)
        controller = blackwater.Controller(root, blackwater.Session(build_game(4), bypass=True),
                                           lambda frame: None, hud=hud)
        try:
            self.assertTrue(controller.status['overlay_only'])
            self.assertIn('Ctrl+Alt+Space'.upper(), controller.status['hud_message'])
            self.assertEqual(root.state(), 'withdrawn')
            self.assertFalse(controller.toggle_hud(False))
            self.assertFalse(hud.visible)
            controller.tick()
            self.assertFalse(hud.visible, 'parked HUD must not reappear during redraw')
        finally:
            controller.close()


class GameplayLeaseTests(unittest.TestCase):
    """The strip belongs to the game only while he is deliberately playing it."""

    def test_guard_accepts_the_game_channel_not_the_ambient_mode(self):
        import blackwater
        guard = blackwater.DirectorGuard()
        guard.observe({'source': 'mode', 'mode_packet_age_ms': 5}, 1.0)
        self.assertTrue(guard.reason(1.1),
                        'an ambient mode is someone else lighting the strip')
        guard.observe({'source': 'game', 'game_packet_age_ms': 8}, 2.0)
        self.assertEqual(guard.reason(2.1), '')
        guard.observe({'source': 'game', 'game_packet_age_ms': 900}, 3.0)
        self.assertTrue(guard.reason(3.1), 'a stale game frame is not ownership')

    def test_leaving_play_releases_the_strip_and_never_sends_paused_frames(self):
        import blackwater
        from blackwater_run import build_game
        import tkinter as tk
        held = []

        class Sender:
            def __call__(self, frame):
                held.append(('frame', len(frame)))
            def release(self):
                held.append(('release', 0))

        class Hotkey:
            registered = True
            primary = 'Ctrl+Alt+Space'
            chords = ['Ctrl+Alt+Space']
            error = ''
            def take(self):
                return None
            def close(self):
                pass

        root = tk.Tk()
        root.withdraw()
        try:
            sender = Sender()
            session = blackwater.Session(build_game(17), bypass=True)
            ui = blackwater.Controller(root, session, sender, hotkey=Hotkey())
            ui.check_focus = lambda: True
            ui.engaged = True
            session.set_focus(True)
            session.begin()
            ui.tick()
            self.assertIn(('frame', 126), held)
            ui.park()
            self.assertFalse(ui.engaged)
            self.assertIn(('release', 0), held)
            before = len(held)
            ui.tick()
            self.assertEqual(len(held), before,
                             'a parked game must not keep streaming to the strip')
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
