"""Bench desk.py without a strip, a window or a keyboard.

Everything that decides what the strip shows is pure - `Desk.render(now, idle)` -
so the questions worth asking are measurable offline:
  * does a chat window breathe, and does typing make it breathe faster/brighter?
  * does the browser tide follow the wheel and settle where it stopped?
  * does three minutes of no input actually go dark and flat, and does the first
    key bring it back with a bloom?
  * does Enter only pulse where a message can be left?
  * do the low-level hooks fire at all (called directly with a synthetic event)?
"""
import ctypes
import math
import os
import sys
import time
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # engine/, one level up from bench/
import desk as D

failures = []


def check(label, ok, detail=''):
    print(f'  {"PASS" if ok else "FAIL"}  {label}{" - " + detail if detail else ""}')
    if not ok:
        failures.append(label)


def mean_level(frame):
    return sum(frame) / len(frame)


def leds(frame, n=D.N):
    return [sum(frame[i * 3:i * 3 + 3]) for i in range(n)]


def run(d, seconds, idle=0.0, dt=1.0 / D.FPS, start=0.0):
    """Drive the desk for `seconds` of sim time, returning (mean, frames)."""
    out = []
    t = start
    for _ in range(int(seconds / dt)):
        t += dt
        d.tick(t, dt)
        out.append(d.render(t, idle))
    return out


print('classification')
d = D.Desk()
d.set_app('Telegram.exe')
check('Telegram is a chat', d.cls == 'chat', d.cls)
d.set_app('CHROME.EXE')
check('Chrome is a browser (case-insensitive)', d.cls == 'browser', d.cls)
d.set_app('explorer.exe')
check('anything else is "other"', d.cls == 'other', d.cls)
d.set_app('WindowsTerminal.exe')
check('Windows Terminal is a terminal', d.cls == 'terminal', d.cls)
d.set_app('conhost.exe')
check('the classic console host is a terminal too', d.cls == 'terminal', d.cls)

print('chat: a breath, quickened by typing')
d = D.Desk()
d.set_app('telegram.exe')
idle_frames = run(d, 12.0)
ready = idle_frames[20:]                      # past the cross-fade
steady_mean = sum(mean_level(f) for f in ready) / len(ready)


def peaks(frames, axis=None):
    series = [mean_level(f) for f in frames]
    n = 0
    for i in range(1, len(series) - 1):
        if series[i] > series[i - 1] and series[i] >= series[i + 1]:
            n += 1
    return n


idle_peaks = peaks(ready)
d2 = D.Desk()
d2.set_app('discord.exe')
t = 0.0
typed = []
next_key = 0.0
for _ in range(int(12.0 / (1.0 / D.FPS))):
    t += 1.0 / D.FPS
    while next_key <= t:                      # a steady 6 keys/s
        d2.key(t)
        next_key += 1.0 / 6.0
    d2.tick(t, 1.0 / D.FPS)
    typed.append(d2.render(t, 0.0))
typed = typed[20:]
typing_mean = sum(mean_level(f) for f in typed) / len(typed)
typing_peaks = peaks(typed)
check('typing is brighter than sitting still', typing_mean > steady_mean * 1.25,
      f'{typing_mean:.1f} vs {steady_mean:.1f}')
check('typing breathes faster', typing_peaks > idle_peaks,
      f'{typing_peaks} peaks vs {idle_peaks} in 12 s')
check('the chat breath uses the cyan end', D.CHAT_RGB[2] > D.CHAT_RGB[0],
      str(D.CHAT_RGB))

print('browser: the tide follows the wheel and settles')
d = D.Desk()
d.set_app('chrome.exe')
run(d, 1.0)                                   # settle into the browser look
phase0 = d.phase
d.wheel(120, 1.0)
check('a notch advances the tide', d.phase > phase0, f'{phase0:.2f} -> {d.phase:.2f}')
p_up = d.phase
d.wheel(-120, 1.1)
check('a notch back reverses it', d.phase < p_up, f'{p_up:.2f} -> {d.phase:.2f}')
t = 1.2
moving = []
for _ in range(int(1.0 / (1.0 / D.FPS))):
    t += 1.0 / D.FPS
    d.tick(t, 1.0 / D.FPS)
    moving.append(d.render(t, 0.0))
still_t = t
still = []
for _ in range(int(3.0 / (1.0 / D.FPS))):
    still_t += 1.0 / D.FPS
    d.tick(still_t, 1.0 / D.FPS)
    still.append(d.render(still_t, 0.0))
amp_moving = max(leds(moving[-1])) - min(leds(moving[-1]))
amp_still = max(leds(still[-1])) - min(leds(still[-1]))
check('the wave flattens once the wheel stops', amp_still < amp_moving or amp_still < 30,
      f'amp {amp_moving} -> {amp_still}')
check('but the strip never goes fully black while browsing',
      min(leds(still[-1])) > 0, f'min LED {min(leds(still[-1]))}')

print('terminal: rain that moves, a cursor that steps, and a green that stays under budget')
d = D.Desk()
d.set_app('windowsterminal.exe')
term_idle = run(d, 3.0)[-1]
lv = leds(term_idle)
check('the terminal look is not flat (it has rain)', max(lv) - min(lv) > 30,
      f'spread {max(lv) - min(lv)}')
check('and the field is never black', min(lv) > 0, f'min LED {min(lv)}')
chan_max = max(term_idle)
check('no channel exceeds the brightest allowed cell (the cursor)',
      chan_max <= D.CURSOR_LEVEL * 255 + 0.5,
      f'max channel {chan_max} vs {D.CURSOR_LEVEL * 255:.0f}')
rain_only = D.Desk()
rain_only.set_app('windowsterminal.exe')
rain_only.cursor = -99.0                       # park the cursor off the strip
rain = rain_only.render(2.0, 0.0)
check('and the rain alone stays under the ambient glare cap',
      max(rain) <= D.TERM_CAP * 255 + 0.5,
      f'rain max {max(rain)} vs cap {D.TERM_CAP * 255:.0f}')
check('the terminal look is green', D.TERM_RGB[1] > 2 * D.TERM_RGB[0] and D.TERM_RGB[1] > 2 * D.TERM_RGB[2],
      str(D.TERM_RGB))

# The rain must travel: the same drop is at a different cell later, and the frames
# are not the same picture. A static-looking "rain" would pass the spread check.
d2 = D.Desk()
d2.set_app('windowsterminal.exe')
frames = run(d2, 2.0)
distinct = len({tuple(f) for f in frames[len(frames) // 2:]})
check('the rain actually moves', distinct > 30, f'{distinct} distinct frames in 1 s')

# Typing speeds it up and lights it up. The drops are pinned to the same list on
# both sides so this measures TEMPO and not where the rain happened to land: the
# first version compared one randomly-placed idle frame and flipped pass/fail run
# to run (drops are placed with uniform() at construction).
PINNED_DROPS = [(2.0, 0.6, 0.7), (11.5, 1.2, 0.9), (19.0, 0.8, 0.6),
                (26.5, 1.0, 0.8), (33.0, 0.5, 0.7), (38.0, 1.3, 0.9), (15.0, 0.9, 0.6)]

d3 = D.Desk()
d3.set_app('windowsterminal.exe')
d3.drops = list(PINNED_DROPS)
t = 0.0
next_key = 0.0
typed = []
for _ in range(int(3.0 / (1.0 / D.FPS))):
    t += 1.0 / D.FPS
    while next_key <= t:
        d3.key(t)
        next_key += 1.0 / 8.0
    d3.tick(t, 1.0 / D.FPS)
    typed.append(d3.render(t, 0.0))
typed_mean = sum(mean_level(f) for f in typed[-40:]) / 40

d3b = D.Desk()
d3b.set_app('windowsterminal.exe')
d3b.drops = list(PINNED_DROPS)
t = 0.0
still = []
for _ in range(int(3.0 / (1.0 / D.FPS))):
    t += 1.0 / D.FPS
    d3b.tick(t, 1.0 / D.FPS)
    still.append(d3b.render(t, 0.0))
idle_mean = sum(mean_level(f) for f in still[-40:]) / 40
check('typing in a shell brightens the strip', typed_mean > idle_mean * 1.15,
      f'{typed_mean:.1f} vs {idle_mean:.1f}')

# The cursor steps with each keypress and wraps inside the strip.
d4 = D.Desk()
d4.set_app('windowsterminal.exe')
c0 = d4.cursor
d4.key(1.0, 0x41)
check('a keypress steps the cursor', d4.cursor > c0, f'{c0:.2f} -> {d4.cursor:.2f}')
for i in range(200):
    d4.key(1.0 + i * 0.001, 0x41)
check('and the cursor wraps instead of leaving the strip', 0.0 <= d4.cursor <= d4.n - 1,
      f'cursor {d4.cursor:.2f}')

# Enter fires a comet from a shell, and only once.
d5 = D.Desk()
d5.set_app('windowsterminal.exe')
d5.key(1.0, D.VK_RETURN)
check('a shell reports the Enter', d5.take_enter())
check('and reports it only once', not d5.take_enter())
d6 = D.Desk()
d6.set_app('chrome.exe')
d6.key(1.0, D.VK_RETURN)
check('a browser still does not', not d6.take_enter())

# The typing rate must DECAY when he stops, or the strip claims he is still working.
# (It did not: the window was only pruned on the next keypress, so one burst of
# typing pinned `rate` for as long as he sat there.)
d7 = D.Desk()
d7.set_app('windowsterminal.exe')
t = 0.0
for _ in range(int(1.0 / (1.0 / D.FPS))):
    t += 1.0 / D.FPS
    d7.key(t)
    d7.tick(t, 1.0 / D.FPS)
busy_rate = d7.rate
for _ in range(int(D.RATE_S + 1.0) * D.FPS):      # then sit still, typing nothing
    t += 1.0 / D.FPS
    d7.tick(t, 1.0 / D.FPS)
check('the typing rate decays once he stops', d7.rate < 0.01,
      f'{busy_rate:.1f}/s -> {d7.rate:.2f}/s')
check('and the cursor starts blinking again', d7.rate < 0.5, f'rate {d7.rate:.2f}')

print('idle: dark, flat, and a bloom on the way back')
d = D.Desk()
d.set_app('explorer.exe')
run(d, 1.0)
asleep = run(d, 2.0, idle=600.0, start=1.0)     # settle into the sleep frame
sleeping = asleep[-1]
lv = leds(sleeping)
check('sleeping is flat across the strip', max(lv) - min(lv) <= 3, f'spread {max(lv) - min(lv)}')
check('sleeping is dim but not black', 0 < max(lv) < 20, f'max LED {max(lv)}')
check('the ember is warm', D.SLEEP_RGB[0] > D.SLEEP_RGB[2], str(D.SLEEP_RGB))
woke = [mean_level(f) for f in run(d, 1.6, idle=0.0, start=3.0)]
check('the wake bloom starts from the ember, not at full blast',
      woke[2] < 0.6 * woke[-20], f'{woke[2]:.1f} -> {woke[-20]:.1f}')
check('and reaches full brightness inside the bloom',
      woke[-1] > 2.0 * woke[2] and woke[-1] > mean_level(sleeping) * 2.0,
      f'{woke[2]:.1f} -> {woke[-1]:.1f} (asleep {mean_level(sleeping):.1f})')

print('Enter pulses only where a message can be left')
d = D.Desk()
d.set_app('telegram.exe')
d.key(1.0, D.VK_RETURN)
check('a chat window reports the Enter', d.take_enter())
check('and reports it only once', not d.take_enter())
d2 = D.Desk()
d2.set_app('chrome.exe')
d2.key(1.0, D.VK_RETURN)
check('a browser does not', not d2.take_enter())

print('hooks: do they install and decode a real event?')
d3 = D.Desk()
h = D.Hooks(d3)
check('both low-level hooks installed', h.install(), str(h.handles))

ks = D.KBDLLHOOKSTRUCT(vkCode=D.VK_RETURN, scanCode=0x1C, flags=0, time=0, dwExtraInfo=0)
r = h._on_key(0, D.WM_KEYDOWN, ctypes.addressof(ks))
check('a synthetic key-down reaches the desk', d3.enter == 1 and r == 0,
      f'enter={d3.enter} ret={r}')

ms = D.MSLLHOOKSTRUCT(mouseData=(120 & 0xFFFF) << 16, flags=0, time=0, dwExtraInfo=0)
p0 = d3.phase
h._on_mouse(0, D.WM_MOUSEWHEEL, ctypes.addressof(ms))
check('a synthetic wheel notch reaches the tide', d3.phase > p0,
      f'{p0:.2f} -> {d3.phase:.2f}')

print('\nRESULT:', 'all checks passed' if not failures else f'FAILED {failures}')
sys.exit(1 if failures else 0)
