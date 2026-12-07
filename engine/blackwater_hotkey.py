"""One explicit Windows shortcut, never a global gameplay-key hook.

The default is a three-key chord because compact Bluetooth keyboards frequently
have no F row. Several chords are registered at once and the first one Windows
accepts becomes the primary, so one taken shortcut cannot lock him out.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import queue
import threading

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

# No F-keys: his Bluetooth keyboard has no function row.
DEFAULT_CHORDS = ('ctrl+alt+space', 'ctrl+alt+b',
                  'ctrl+shift+space', 'ctrl+alt+enter')

_MODS = {'control': MOD_CONTROL, 'ctrl': MOD_CONTROL, 'alt': MOD_ALT,
         'shift': MOD_SHIFT, 'win': MOD_WIN, 'windows': MOD_WIN}
_ORDER = (('ctrl', MOD_CONTROL), ('alt', MOD_ALT), ('shift', MOD_SHIFT), ('win', MOD_WIN))
_KEYS = {'space': 0x20, 'enter': 0x0D, 'return': 0x0D, 'tab': 0x09,
         'esc': 0x1B, 'escape': 0x1B, 'backspace': 0x08, 'delete': 0x2E,
         'home': 0x24, 'end': 0x23, 'insert': 0x2D,
         'left': 0x25, 'up': 0x26, 'right': 0x27, 'down': 0x28}
_KEYS.update({c: ord(c.upper()) for c in 'abcdefghijklmnopqrstuvwxyz'})
_KEYS.update({str(d): ord(str(d)) for d in range(10)})
_NAMES = {0x20: 'Space', 0x0D: 'Enter', 0x09: 'Tab', 0x1B: 'Esc',
          0x08: 'Backspace', 0x2E: 'Delete', 0x24: 'Home', 0x23: 'End',
          0x2D: 'Insert', 0x25: 'Left', 0x26: 'Up', 0x27: 'Right',
          0x28: 'Down'}


def parse_chord(chord):
    """'ctrl+alt+space' -> (modifiers, virtual key). Raises ValueError."""
    if not isinstance(chord, str) or not chord.strip():
        raise ValueError('empty shortcut')
    mods, vk = 0, None
    for raw in chord.split('+'):
        part = raw.strip().lower()
        if not part:
            raise ValueError(f'empty part in {chord!r}')
        if part in _MODS:
            mods |= _MODS[part]
            continue
        if part not in _KEYS:
            raise ValueError(f'unknown key {part!r} in {chord!r}')
        if vk is not None:
            raise ValueError(f'{chord!r} names more than one key')
        vk = _KEYS[part]
    if vk is None:
        raise ValueError(f'{chord!r} has no key, only modifiers')
    return mods, vk


def chord_label(mods, vk):
    """The readable form shown in the HUD, modifiers in a stable order."""
    parts = [name.capitalize() for name, bit in _ORDER if mods & bit]
    key = _NAMES.get(vk, chr(vk).upper() if 0x30 <= vk <= 0x5A else str(vk))
    parts.append(key)
    return '+'.join(parts)


class Hotkey:
    """Register/unregister on the message-pump thread; deliver events to Tk safely."""

    def __init__(self, chords=None):
        from blackwater_settings import load
        wanted = chords or load()['hotkeys'] or DEFAULT_CHORDS
        self.requested = []
        for chord in wanted:
            try:
                parse_chord(chord)
            except ValueError:
                continue
            self.requested.append(chord)
        self.requested = self.requested or list(DEFAULT_CHORDS)
        self.ready = threading.Event()
        self.events = queue.SimpleQueue()
        self.registered = False
        self.chords = []
        self.primary = ''
        self.error = ''
        self.thread_id = 0
        self.thread = threading.Thread(target=self._run, name='Blackwater-Hotkey', daemon=True)
        self.thread.start()

    def _run(self):
        u = ctypes.WinDLL('user32', use_last_error=True)
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL
        u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                  wintypes.UINT, wintypes.UINT]
        u.GetMessageW.restype = wintypes.BOOL
        k.GetCurrentThreadId.restype = wintypes.DWORD
        self.thread_id = k.GetCurrentThreadId()
        self._ids = {}
        taken = []
        try:
            for index, chord in enumerate(self.requested, start=1):
                mods, vk = parse_chord(chord)
                if u.RegisterHotKey(None, index, mods | MOD_NOREPEAT, vk):
                    label = chord_label(mods, vk)
                    self.chords.append(label)
                    self._ids[index] = label
                    taken.append(index)
            if not self.chords:
                self.error = ('No shortcut could be registered (tried '
                              + ', '.join(self.requested) + '); another app owns them')
                return
            self.primary = self.chords[0]
            self.registered = True
            self.ready.set()
            msg = wintypes.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    label = self._ids.get(int(msg.wParam))
                    if label:
                        self.events.put(label)
        except Exception as exc:
            self.error = 'Shortcut unavailable: ' + str(exc)
        finally:
            for index in taken:
                u.UnregisterHotKey(None, index)
            self.registered = False
            self.ready.set()

    def take(self):
        """The label of the shortcut that fired, or None."""
        try:
            return self.events.get_nowait()
        except queue.Empty:
            return None

    def close(self):
        self.ready.wait(2)
        if self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(2)
