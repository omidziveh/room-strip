"""The return shortcut: no F-keys, chords a compact Bluetooth keyboard can send."""
import ctypes
import importlib.util
import time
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


def tap(mods, vk):
    """Send one chord as real Windows key events."""
    u = ctypes.windll.user32
    for bit, code in ((1, 0x12), (2, 0x11), (4, 0x10), (8, 0x5B)):
        if mods & bit:
            u.keybd_event(code, 0, 0, 0)
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)
    for bit, code in ((8, 0x5B), (4, 0x10), (2, 0x11), (1, 0x12)):
        if mods & bit:
            u.keybd_event(code, 0, 2, 0)


class ChordTests(unittest.TestCase):
    def test_chords_parse_into_windows_modifiers_and_a_key(self):
        from blackwater_hotkey import parse_chord, MOD_CONTROL, MOD_ALT, MOD_SHIFT
        self.assertEqual(parse_chord('ctrl+alt+space'), (MOD_CONTROL | MOD_ALT, 0x20))
        self.assertEqual(parse_chord('Ctrl+Shift+B'), (MOD_CONTROL | MOD_SHIFT, 0x42))
        self.assertEqual(parse_chord('ctrl+alt+enter'), (MOD_CONTROL | MOD_ALT, 0x0D))
        for bad in ('', 'ctrl', 'ctrl+alt', 'ctrl+alt+nonsense', 'space+enter'):
            with self.assertRaises(ValueError, msg=bad):
                parse_chord(bad)

    def test_labels_are_readable_and_ordered(self):
        from blackwater_hotkey import parse_chord, chord_label
        self.assertEqual(chord_label(*parse_chord('ctrl+alt+space')), 'Ctrl+Alt+Space')
        self.assertEqual(chord_label(*parse_chord('shift+ctrl+b')), 'Ctrl+Shift+B')

    def test_no_default_shortcut_needs_an_f_key(self):
        from blackwater_hotkey import DEFAULT_CHORDS, parse_chord
        self.assertTrue(DEFAULT_CHORDS)
        for chord in DEFAULT_CHORDS:
            self.assertNotRegex(chord, r'(^|\+)f\d+', '%s needs an F key' % chord)
            parse_chord(chord)                      # every default is legal
        self.assertIn('ctrl+alt+space', DEFAULT_CHORDS,
                      'the primary default should be reachable on a compact keyboard')


class RegistrationTests(unittest.TestCase):
    def test_shortcut_is_registered_delivered_and_released(self):
        self.assertIsNotNone(importlib.util.find_spec('blackwater_hotkey'))
        from blackwater_hotkey import Hotkey, parse_chord
        hotkey = Hotkey()
        try:
            self.assertTrue(hotkey.ready.wait(3), 'hotkey thread never became ready')
            self.assertTrue(hotkey.registered, hotkey.error)
            self.assertTrue(hotkey.chords, 'no chord was registered')
            self.assertNotRegex(hotkey.primary.lower(), r'f\d',
                                'the active shortcut is an F key')
            tap(*parse_chord(hotkey.primary))
            limit = time.monotonic() + 2
            fired = None
            while time.monotonic() < limit:
                fired = hotkey.take()
                if fired:
                    break
                time.sleep(.02)
            self.assertIsNotNone(fired, 'the shortcut did not reach the message queue')
            self.assertEqual(fired, hotkey.primary)
        finally:
            hotkey.close()

    def test_closing_releases_the_shortcut(self):
        from blackwater_hotkey import Hotkey
        first = Hotkey()
        self.assertTrue(first.ready.wait(3))
        primary = first.primary
        first.close()
        second = Hotkey()
        try:
            self.assertTrue(second.ready.wait(3))
            self.assertTrue(second.registered, 'a released shortcut could not be re-registered')
            self.assertIn(primary, second.chords)
        finally:
            second.close()


if __name__ == '__main__':
    unittest.main()
