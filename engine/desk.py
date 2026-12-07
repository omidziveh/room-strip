#!/usr/bin/env python3
"""desk.py - the leave-on protocol: the strip reads what you are doing.

The other modes answer a signal: music answers the song, screen mirrors pixels,
game is a game. This one is for the hours in between - a chat window, an article -
where mirroring pixels gives you the colour of a window frame and nothing else.

Three states, chosen by the foreground app, all dim enough to leave on:

  chat      a cyan breath that quickens and brightens with your typing rate;
            Enter fires one comet (a message left).
  browser   a tide that travels with your scroll wheel and settles where you
            stopped; faster wheel, faster wave.
  terminal  phosphor green: faint matrix rain that runs faster the faster you
            type, and a blinking block cursor that steps along the strip as you
            type; Enter fires one comet (a command ran).
  other     a flat warm wash, barely there.

Above all of them: **idle sleep**. No input for three minutes and the strip drops
to a 2 % ember and stops moving; the first key or mouse move wakes it with a
short warm bloom. That is what makes leaving any of this on all evening tolerable.

    python desk.py                 # stream to the director (mode: desk)
    python desk.py --dry           # print the state instead of sending
    python desk.py --stats         # one line every 5 s in the log
    python desk.py --idle 120      # sleep after 2 minutes instead of 3
"""
import argparse
import ctypes
import math
import os
import random
import time
import urllib.request
from ctypes import wintypes

import precise

N = 42
FPS = 40
BASE = os.environ.get('STRIP_DIRECTOR', 'http://127.0.0.1:8095')
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

CHAT = {'telegram.exe', 'discord.exe', 'whatsapp.exe', 'slack.exe',
        'signal.exe', 'teams.exe', 'messenger.exe'}
BROWSER = {'chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe',
           'opera.exe', 'vivaldi.exe', 'librewolf.exe'}
# A shell. Windows Terminal is windowsterminal.exe; conhost/openconsole are the
# classic console host, and the rest are third-party or WSL front ends he may open.
TERMINAL = {'windowsterminal.exe', 'wt.exe', 'conhost.exe', 'openconsole.exe',
            'cmd.exe', 'powershell.exe', 'pwsh.exe', 'bash.exe', 'sh.exe',
            'alacritty.exe', 'wezterm-gui.exe', 'mintty.exe', 'kitty.exe',
            'tabby.exe', 'hyper.exe', 'wsl.exe', 'ubuntu.exe'}

CHAT_RGB = (70, 170, 210)      # cyan: a chat window
WEB_RGB = (205, 190, 165)      # soft warm white: reading
TERM_RGB = (60, 235, 95)       # phosphor green: a shell
QUIET_RGB = (205, 175, 140)    # warm wash: anything else
SLEEP_RGB = (255, 170, 120)    # the idle ember

# terminal look - a near-black field with green rain and one blinking cursor.
# Budgeted like every ambient look (the bar faces his eyes): the brightest cell
# sits under TERM_CAP, and the rain is a *depth* cue, never a floodlight.
TERM_FLOOR = 0.022             # the strip must never read as switched off
RAIN_DROPS = 7
RAIN_TAIL = 12                 # cells of trail behind a drop head
RAIN_DECAY = 3.4               # trail falloff, in cells
TERM_AMP = 0.26                # trail brightness at rest
TERM_CAP = 0.40                # the glare ceiling for any rain cell
CURSOR_LEVEL = 0.48            # the block cursor, brighter than the rain
CURSOR_BLINK_S = 1.10          # idle blink period; typing holds it solid

FADE_S = 0.30                  # cross-fade between states, in seconds
IDLE_S = 180.0                 # no input this long -> sleep
WAKE_S = 0.60                  # bloom after waking
RATE_S = 3.0                   # typing-rate window
SLEEP_LEVEL = 0.02

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_MOUSEWHEEL = 0x020A
VK_RETURN = 0x0D

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32


# ------------------------------------------------------------------ windows glue
class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]


u32.GetForegroundWindow.restype = wintypes.HWND
k32.OpenProcess.restype = wintypes.HANDLE
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                           wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int,
                               wintypes.WPARAM, wintypes.LPARAM]
u32.CallNextHookEx.restype = ctypes.c_ssize_t
u32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p,
                                  wintypes.HINSTANCE, wintypes.DWORD]
u32.SetWindowsHookExW.restype = wintypes.HHOOK
u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                            wintypes.UINT, wintypes.UINT]
u32.GetMessageW.restype = ctypes.c_int
u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
u32.DispatchMessageW.restype = ctypes.c_ssize_t


def foreground_app():
    """Basename of the foreground process, e.g. 'Telegram.exe'. '' when unknown."""
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return ''
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)      # QUERY_LIMITED_INFORMATION
    if not h:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ''
    finally:
        k32.CloseHandle(h)


def system_idle():
    """Seconds since the last mouse/keyboard event anywhere, 0.0 on failure."""
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    if u32.GetLastInputInfo(ctypes.byref(li)):
        return max(0.0, (k32.GetTickCount() - li.dwTime) / 1000.0)
    return 0.0


def classify(exe):
    if exe in CHAT:
        return 'chat'
    if exe in BROWSER:
        return 'browser'
    if exe in TERMINAL:
        return 'terminal'
    return 'other'


# ------------------------------------------------------------------------ desk
class Desk:
    """The whole decision layer, free of hooks and sockets so it can be benched."""

    def __init__(self, n=N, idle_s=IDLE_S):
        self.n = n
        self.idle_s = idle_s
        self.app = ''
        self.cls = 'other'
        self.keys = []            # key-down timestamps inside RATE_S
        self.rate = 0.0           # smoothed keys/second
        self.phase = 0.0          # tide position, advanced by the wheel
        self.velocity = 0.0       # smoothed |wheel| per second
        self.enter = 0            # Enter presses waiting to be reported
        self.cursor = 0.0         # terminal cursor position along the strip
        self.woke_at = None       # when the sleep ended
        self.was_sleeping = False
        self.last_f = None       # float frame, so the fade accumulates
        # Rain drops are fixed at construction (of the run, not per frame): a fresh
        # random set every frame would be noise, not rain. Spacing and speeds are
        # irregular on purpose - an even comb reads as a pattern, not as falling rain.
        rnd = random.Random()
        self.drops = [(rnd.uniform(0, n), rnd.uniform(0.45, 1.35), rnd.uniform(0.55, 1.0))
                      for _ in range(RAIN_DROPS)]

    # -- inputs ---------------------------------------------------------------
    def set_app(self, exe):
        exe = (exe or '').lower()
        if exe != self.app:
            self.app = exe
            self.cls = classify(exe)

    def key(self, now, vk=None):
        self.keys.append(now)
        self.keys = [t for t in self.keys if now - t <= RATE_S]
        if self.cls == 'terminal' and vk != VK_RETURN:
            # the cursor steps along the strip as he types, like a prompt filling
            self.cursor += 0.62
            if self.cursor >= self.n - 1:
                self.cursor -= (self.n - 1)
        if vk == VK_RETURN:
            self.enter += 1

    def wheel(self, delta, now):
        self.phase += delta * 0.012            # one notch (120) = ~2 LEDs of travel
        self.velocity = min(3.0, self.velocity + abs(delta) / 120.0)

    def take_enter(self):
        """True once per Enter press, and only where it means something was sent."""
        if not self.enter:
            return False
        pressed, self.enter = self.enter, 0
        return bool(pressed) and self.cls in ('chat', 'terminal')

    def tick(self, now, dt):
        # Prune here, not only in key(): otherwise the window freezes at the last
        # burst and the strip claims he is still typing minutes after he stopped.
        self.keys = [t for t in self.keys if now - t <= RATE_S]
        self.rate = len(self.keys) / RATE_S
        self.velocity *= math.exp(-dt * 2.2)   # the tide settles in ~1 s

    # -- render ---------------------------------------------------------------
    def _breath(self, t, n):
        """Cyan breath: tempo follows typing, a highlight drifts along it."""
        tempo = min(1.0, self.rate / 6.0)
        period = 4.0 - 2.9 * tempo
        wash = 0.10 + 0.22 * tempo
        hi = 0.22 + 0.34 * tempo
        env = 0.55 + 0.45 * math.sin(2 * math.pi * t / period)
        centre = (n - 1) / 2 + 0.34 * (n / 2) * math.sin(2 * math.pi * t / (period * 3.1))
        sigma = n / 6.0
        out = []
        for i in range(n):
            g = math.exp(-((i - centre) ** 2) / (2 * sigma * sigma))
            out.append(min(1.0, wash + hi * g * env))
        return out

    def _tide(self, t, n):
        """Travels with the scroll, stops where he stopped."""
        amp = 0.08 + min(0.42, self.velocity * 0.22)
        base = 0.07
        out = []
        for i in range(n):
            out.append(base + amp * (0.5 + 0.5 * math.sin(2 * math.pi * i / 9.0 - self.phase)))
        return out

    def _flat(self, level, n):
        return [level] * n

    def _terminal(self, t, n):
        """Phosphor green: faint rain running along the strip, one block cursor.

        The rain is a *depth* cue, not a floodlight - the whole field sits under
        TERM_CAP because the bar faces his eyes. Speed follows the typing rate, so
        the strip reads "he is working in here" rather than just "a shell is open".
        Positions are continuous and the trail is an exponential falloff, so a drop
        glides instead of jumping whole cells.
        """
        tempo = min(1.0, self.rate / 7.0)
        speed = 1.7 + 7.5 * tempo                    # cells/s
        span = n + RAIN_TAIL
        levels = [TERM_FLOOR] * n
        for pos0, factor, gain in self.drops:
            pos = (pos0 + t * speed * factor) % span
            for i in range(n):
                d = pos - i                          # >0 = the cell is behind the head
                if d < -1.0 or d > RAIN_TAIL:
                    continue
                v = gain * (TERM_AMP + 0.55 * tempo) * math.exp(-max(0.0, d) / RAIN_DECAY)
                if -1.0 <= d <= 0.6:                 # the head is the bright end
                    v *= 1.9
                    v = min(v, TERM_CAP)
                levels[i] = max(levels[i], min(TERM_CAP, v))
        # The cursor: solid while he types, a slow ~1.1 s blink when he stops.
        level = CURSOR_LEVEL
        if self.rate < 0.5:
            level *= 0.5 + 0.5 * math.cos(2 * math.pi * t / CURSOR_BLINK_S)
        head = self.cursor
        for i in range(n):
            near = max(0.0, 1.0 - abs(i - head))
            if near:
                levels[i] = max(levels[i], level * near)
        return levels

    def render(self, now, idle):
        """One frame of RGB ints (3n), logical left to right."""
        t = now
        n = self.n
        sleeping = idle >= self.idle_s
        if sleeping:
            self.was_sleeping = True
            self.woke_at = None
            level, rgb = SLEEP_LEVEL, SLEEP_RGB
            levels = self._flat(level, n)
        else:
            if self.was_sleeping:
                self.was_sleeping = False
                self.woke_at = now
            bloom = 1.0
            if self.woke_at is not None:
                k = min(1.0, (now - self.woke_at) / WAKE_S)
                bloom = 0.25 + 0.75 * k * k * (3 - 2 * k)   # smoothstep
                if k >= 1.0:
                    self.woke_at = None
            if self.cls == 'chat':
                levels, rgb = self._breath(t, n), CHAT_RGB
            elif self.cls == 'browser':
                levels, rgb = self._tide(t, n), WEB_RGB
            elif self.cls == 'terminal':
                levels, rgb = self._terminal(t, n), TERM_RGB
            else:
                levels, rgb = self._flat(0.07, n), QUIET_RGB
            levels = [v * bloom for v in levels]
        frame = []
        for v in levels:
            frame.extend((rgb[0] * v, rgb[1] * v, rgb[2] * v))
        # cross-fade, so a window switch is a shift and not a cut. It has to run in
        # float space: truncating to int every frame stalls low-level transitions
        # outright (a 3 -> 4 target rounds back to 3, forever).
        a = min(1.0, 1.0 / FPS / FADE_S)
        if self.last_f is not None:
            frame = [a * new + (1 - a) * old for new, old in zip(frame, self.last_f)]
        self.last_f = frame
        return [int(round(v)) for v in frame]


# ----------------------------------------------------------------------- hooks
class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD), ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', wintypes.POINT), ('mouseData', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class Hooks:
    """Low-level keyboard/mouse hooks. Counts only - no key codes are stored."""

    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                                  wintypes.WPARAM, wintypes.LPARAM)

    def __init__(self, desk):
        self.desk = desk
        self.handles = []
        self._kb = self.HOOKPROC(self._on_key)
        self._ms = self.HOOKPROC(self._on_mouse)

    def _on_key(self, code, wparam, lparam):
        if code >= 0 and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            self.desk.key(time.time(), kb.vkCode)
        return u32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code >= 0 and wparam == WM_MOUSEWHEEL:
            ms = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            # the wheel delta rides in the high word of mouseData, signed
            delta = ctypes.c_short((ms.mouseData >> 16) & 0xFFFF).value
            self.desk.wheel(delta, time.time())
        return u32.CallNextHookEx(None, code, wparam, lparam)

    def install(self, u32=u32):
        self.handles = [
            u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb, None, 0),
            u32.SetWindowsHookExW(WH_MOUSE_LL, self._ms, None, 0),
        ]
        return all(self.handles)

    def pump(self):
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))


# ------------------------------------------------------------------------ main
def post_pulse(app, dur=1.0):
    try:
        with _OPENER.open(f'{BASE}/pulse?app={app or "hermes"}&dur={dur}', timeout=1.0) as r:
            r.read()
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=21325)
    ap.add_argument('--idle', type=float, default=IDLE_S)
    ap.add_argument('--fps', type=int, default=FPS)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--seconds', type=float, default=0, help='stop after n s (0 = forever)')
    args = ap.parse_args()

    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    desk = Desk(idle_s=args.idle)
    hooks = Hooks(desk)

    # Install *inside* the pumping thread. A low-level hook is delivered to the
    # thread that installed it, so installing on the main thread - which then goes
    # into the render loop and never pumps messages - means every event times out
    # and Windows silently drops the hook: SetWindowsHookExW still returns a
    # handle, and the counters just stay at zero.
    import threading
    state = {'ok': None}

    def hook_thread():
        state['ok'] = hooks.install()
        hooks.pump()

    threading.Thread(target=hook_thread, daemon=True).start()
    for _ in range(40):
        if state['ok'] is not None:
            break
        time.sleep(0.02)
    print(f'[desk] hooks keyboard+mouse: {"both" if state["ok"] else "FAILED"} '
          f'| idle sleep {args.idle:.0f}s | {"DRY" if args.dry else f"-> {args.ip}:{args.port}"}',
          flush=True)

    precise.begin()
    clock = precise.Clock(args.fps)
    app_t = 0.0
    stat_t = 0.0
    t0 = time.time()
    while True:
        now = time.time()
        if now - app_t > 0.25:
            desk.set_app(foreground_app())
            app_t = now
        idle = system_idle()
        desk.tick(now, 1.0 / args.fps)
        frame = desk.render(now, idle)

        if desk.take_enter():
            post_pulse(desk.app.replace('.exe', ''))

        if args.dry:
            if args.stats:
                print(f'[desk] {desk.cls:7s} {desk.app:16s} rate {desk.rate:4.1f}/s '
                      f'vel {desk.velocity:4.2f} idle {idle:5.1f}s '
                      f'mean {sum(frame) / len(frame):5.1f}', flush=True)
        else:
            sock.sendto(bytes([2, 2]) + bytes(frame), (args.ip, args.port))
            if args.stats and now - stat_t > 5.0:
                stat_t = now
                print(f'[desk] {desk.cls:7s} {desk.app:16s} rate {desk.rate:4.1f}/s '
                      f'vel {desk.velocity:4.2f} idle {idle:5.1f}s '
                      f'mean {sum(frame) / len(frame):5.1f}', flush=True)
        if args.seconds and now - t0 > args.seconds:
            return 0
        clock.wait()


if __name__ == '__main__':
    raise SystemExit(main() or 0)
