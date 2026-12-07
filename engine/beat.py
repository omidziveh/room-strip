#!/usr/bin/env python3
"""beat.py — "Beat The Light": rhythm on one axis (mode: beat).

The genre this strip was missing. A 42-cell line cannot show a maze, but a rhythm
game needs no map at all: notes arrive along the axis, the only thing asked of you
is *when*, and accuracy shows as brightness. Priority in games like this is timing,
so the axis is the note's position and the deadline is the pad on the left.

    J / A  = red       K / S  = green       L / D  = blue

  * a note travels right -> left; hit it while it crosses the pad (cells 0-2)
  * |x - pad| <= 1.3 = hit, <= 0.5 = perfect (brighter flash, longer hold)
  * from level 2 some notes come in **pairs** — two lanes at once, so both keys
    within 90 ms for the combo, which is the "press combos to match purple/white"
    idea from 1DPlay's Beat The Light
  * three lives, shown as pips at the right end; a miss costs one, and losing all
    three ends the round with the crt_off gesture before the next one
  * the pad's baseline brightness rises with level, so difficulty is legible
    without text: 42 cells can carry *state*, never glyphs

Before the first key the strip shows a slow chase — "press J, K or L" — because a
dark strip is indistinguishable from a broken one.

    python beat.py                 # play (streams to the director)
    python beat.py --dry --bot --seconds 60   # fairness bench, no strip
"""
import argparse
import ctypes
import math
import random
import socket
import threading
import time
from collections import deque
from ctypes import wintypes

import precise

N = 42
FPS = 40
SPAWN_X = float(N - 1)          # notes appear at the right end
PAD_C = 1.0                     # hit line, in cells
WINDOW = 1.3                    # |x - PAD_C| that still counts as a hit
PERFECT = 0.5
PASS = 1.6                      # past this the note is gone and costs a life
LANES = 3
LANE_RGB = [(220, 60, 50), (60, 200, 110), (70, 140, 235)]
KEYS = {0x4A: 0, 0x41: 0,        # J, A -> red
        0x4B: 1, 0x53: 1,        # K, S -> green
        0x4C: 2, 0x44: 2}        # L, D -> blue
KEYHINT = 'J A / K S / L D'
LIVES = 3
HIT_LEVEL = 0.62
BASE_LEVEL = 0.05
PAIR_WINDOW = 0.09              # both keys inside this = combo
OVER_S = 3.0
BEST_FILE = 'beat_best.txt'

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD), ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class Beat:
    """The game, free of hooks and sockets so a bench can drive it exactly."""

    def __init__(self, n=N, seed=7, lives=LIVES, start_level=0):
        self.n = n
        self.rng = random.Random(seed)
        self.lives0 = lives
        self.start_level = max(0, min(6, int(start_level)))
        self.state = 'ready'          # ready | play | over
        self.notes = []               # {'born','v','lane','group'}
        self.flashes = []             # {'lane','t0','strength'}
        self.hits = 0
        self.perfects = 0
        self.misses = 0
        self.strays = 0
        self.combos = 0
        self.best_combo = 0
        self.combo = 0
        self.lives = lives
        self.level = 0
        self.next_spawn = 0.0
        self.miss_t = None
        self.over_t = None
        self.started_t = None
        self.group_hit = {}           # group id -> (lane, time) of its first hit

    # -- difficulty ---------------------------------------------------------
    def speed(self):
        return 9.0 + 1.0 * self.level

    def gap(self):
        return max(0.42, 0.78 - 0.055 * self.level)

    def _level_up(self):
        lv = max(self.start_level, min(6, self.hits // 12))
        if lv != self.level:
            self.level = lv
            return True
        return False

    # -- lifecycle ----------------------------------------------------------
    def start(self, now):
        self.state = 'play'
        self.started_t = now
        self.lives = self.lives0
        self.hits = self.perfects = self.misses = self.strays = 0
        self.combo = self.best_combo = self.combos = 0
        self.level = self.start_level
        self.notes, self.flashes, self.group_hit = [], [], {}
        self.next_spawn = now + 0.9        # one beat of grace before the first note
        self.miss_t = self.over_t = None

    def _reset_ready(self, now):
        self.state = 'ready'
        self.notes, self.flashes, self.group_hit = [], [], {}
        self.started_t = None

    # -- geometry -----------------------------------------------------------
    def x_of(self, note, now):
        return SPAWN_X - note['v'] * (now - note['born'])

    # -- inputs -------------------------------------------------------------
    def press(self, lane, now):
        if self.state == 'ready':
            self.start(now)
            return 'start'
        if self.state != 'play':
            return 'none'
        best, bestd = None, None
        for note in self.notes:
            if note['lane'] != lane or note.get('hit'):
                continue
            d = abs(self.x_of(note, now) - PAD_C)
            if d <= WINDOW and (bestd is None or d < bestd):
                best, bestd = note, d
        if best is None:
            self.strays += 1
            return 'stray'
        best['hit'] = True
        best['hit_at'] = now
        self.notes.remove(best)
        self.hits += 1
        self.combo += 1
        self.best_combo = max(self.best_combo, self.combo)
        perfect = bestd <= PERFECT
        if perfect:
            self.perfects += 1
        self.flashes.append({'lane': lane, 't0': now,
                             'strength': 1.0 if perfect else 0.7,
                             'tint': 'white' if perfect else 'lane'})
        group = best.get('group')
        if group is not None:
            prev = self.group_hit.pop(group, None)
            if prev and prev[0] != lane and now - prev[1] <= PAIR_WINDOW:
                self.combos += 1
                self.flashes.append({'lane': 0, 't0': now, 'strength': 1.0,
                                     'tint': 'white', 'all': True})
            else:
                self.group_hit[group] = (lane, now)
        self._level_up()
        return 'perfect' if perfect else 'hit'

    # -- clock --------------------------------------------------------------
    def tick(self, now):
        events = []
        if self.state == 'over':
            if now - self.over_t >= OVER_S:
                self._reset_ready(now)
                events.append('reset')
            return events
        if self.state != 'play':
            return events

        while now >= self.next_spawn:
            v = self.speed()
            lane = self.rng.randrange(LANES)
            if self.level >= 2 and self.rng.random() < 0.20:
                other = self.rng.choice([l for l in range(LANES) if l != lane])
                g = self.rng.randrange(1 << 30)
                self.notes.append({'born': self.next_spawn, 'v': v, 'lane': lane, 'group': g})
                self.notes.append({'born': self.next_spawn, 'v': v, 'lane': other, 'group': g})
            else:
                self.notes.append({'born': self.next_spawn, 'v': v, 'lane': lane})
            self.next_spawn += self.gap()

        gone = [nt for nt in self.notes if self.x_of(nt, now) < PAD_C - PASS]
        for nt in gone:
            self.notes.remove(nt)
            self.misses += 1
            self.combo = 0
            self.lives -= 1
            self.miss_t = now
            events.append('miss')
        if self.lives <= 0:
            self.state = 'over'
            self.over_t = now
            self.notes = []
            events.append('over')
        return events

    # -- render -------------------------------------------------------------
    def frame(self, now):
        """Float frame, 3n values in 0..1, logical left-to-right."""
        n = self.n
        f = [0.0] * (3 * n)

        def put(i, rgb, w):
            if not (0 <= i < n) or w <= 0:
                return
            j = i * 3
            for k in range(3):
                v = f[j + k] + rgb[k] / 255.0 * w
                f[j + k] = 1.0 if v > 1.0 else v

        # the pad: a place on the axis, brighter as the level climbs
        pad = BASE_LEVEL + 0.022 * self.level
        for i in range(3):
            put(i, (90, 120, 160), pad)

        if self.state == 'ready':
            # slow chase: "press a key" without a word of text
            x = (1.0 - (now % 3.0) / 3.0) * (n - 1)
            for i in range(n):
                d = abs(i - x)
                put(i, (70, 110, 150), 0.16 * max(0.0, 1.0 - d / 4.0))
            return f

        # lives as pips at the far end: three cells, dark once spent
        for k in range(self.lives0):
            if k < self.lives:
                put(n - 1 - k, (190, 60, 50), 0.13)

        if self.state == 'play':
            for nt in self.notes:
                x = self.x_of(nt, now)
                if x < 0 or x > n + 2:
                    continue
                rgb = LANE_RGB[nt['lane']]
                for i in range(n):
                    d = i - x
                    head = max(0.0, 1.0 - abs(d))               # 2-cell blended blob
                    tail = math.exp(-max(0.0, d) * 0.9) if d > 0 else 0.0
                    w = min(1.0, head + 0.45 * tail)
                    if w > 0.02:
                        put(i, rgb, HIT_LEVEL * w)
                # proximity cue: the pad answers the note as it closes in
                near = max(0.0, 1.0 - abs(x - PAD_C) / 3.0)
                if near > 0:
                    for i in range(3):
                        put(i, rgb, 0.30 * near)

        for fl in self.flashes:
            age = now - fl['t0']
            if age > 0.45:
                continue
            env = math.exp(-age * 9.0) * fl['strength']
            if fl.get('all'):
                for i in range(n):
                    put(i, (235, 235, 245), 0.55 * env)
            else:
                rgb = (235, 235, 245) if fl.get('tint') == 'white' else LANE_RGB[fl['lane']]
                for i in range(3):
                    put(i, rgb, env)

        if self.miss_t is not None:
            age = now - self.miss_t
            if age <= 0.35:
                env = (1.0 - age / 0.35) ** 2
                for i in range(3):
                    put(i, (220, 40, 30), 0.8 * env)

        if self.state == 'over':
            env = 0.5 + 0.5 * math.sin((now - self.over_t) * 2 * math.pi / 1.1)
            for i in range(n):
                put(i, (150, 30, 25), 0.10 + 0.10 * env)
        return f


# ------------------------------------------------------------------- hooks
class Hooks:
    """Global key hook: counts presses only, and timestamps them at the event."""

    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                                  wintypes.WPARAM, wintypes.LPARAM)

    def __init__(self, queue):
        self.queue = queue
        self.handle = None
        self._cb = self.HOOKPROC(self._on_key)
        self.ok = False

    def _on_key(self, code, wparam, lparam):
        if code >= 0 and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            lane = KEYS.get(int(kb.vkCode))
            if lane is not None:
                self.queue.append((lane, time.time()))
        return ctypes.windll.user32.CallNextHookEx(None, code, wparam, lparam)

    def install(self):
        u32 = ctypes.windll.user32
        u32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p,
                                          wintypes.HINSTANCE, wintypes.DWORD]
        u32.SetWindowsHookExW.restype = wintypes.HHOOK
        u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int,
                                       wintypes.WPARAM, wintypes.LPARAM]
        u32.CallNextHookEx.restype = ctypes.c_ssize_t
        u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                    wintypes.UINT, wintypes.UINT]
        u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        self.handle = u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._cb, None, 0)
        self.ok = bool(self.handle)
        return self.ok

    def pump(self):
        u32 = ctypes.windll.user32
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))


def read_best():
    try:
        with open(BEST_FILE) as fh:
            return int(fh.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def write_best(score):
    try:
        with open(BEST_FILE, 'w') as fh:
            fh.write(str(int(score)))
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=21325)
    ap.add_argument('--fps', type=int, default=FPS)
    ap.add_argument('--bot', action='store_true', help='autoplay (fairness bench)')
    ap.add_argument('--level', type=int, default=0, help='start each round at this level 0-6')
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--seconds', type=float, default=0.0)
    args = ap.parse_args()

    beat = Beat(start_level=args.level)
    presses = deque()
    hooks = Hooks(presses)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    state = {'ok': None}

    def hook_thread():
        state['ok'] = hooks.install()
        hooks.pump()

    if not args.bot:
        threading.Thread(target=hook_thread, daemon=True).start()
        for _ in range(40):
            if state['ok'] is not None:
                break
            time.sleep(0.02)

    print(f'[beat] keys {KEYHINT} | lives {LIVES} | pairs from level 2 | '
          f'{"BOT" if args.bot else ("DRY" if args.dry else f"-> {args.ip}:{args.port}")} '
          f'| hooks {"bot" if args.bot else ("ok" if state["ok"] else "FAILED")} '
          f'| best {read_best()}', flush=True)

    precise.begin()
    clock = precise.Clock(args.fps)
    t_start = time.time()
    stat_t = 0.0
    best_score = read_best()
    score = 0

    while True:
        now = time.time()

        if args.bot:
            # press each note at its ideal crossing, for the fairness bench
            for nt in list(beat.notes):
                if nt.get('hit'):
                    continue
                t_cross = nt['born'] + (SPAWN_X - PAD_C) / nt['v']
                if 0.0 <= now - t_cross <= 1.0 / args.fps:
                    presses.append((nt['lane'], now))
            if beat.state == 'ready':
                presses.append((0, now))

        while presses:
            lane, t = presses.popleft()
            res = beat.press(lane, t)
            if res in ('hit', 'perfect', 'start'):
                score += 1 if res != 'perfect' else 2
            if args.stats and res not in ('none', 'stray'):
                print(f'[beat] {res:7s} lane {lane} combo {beat.combo}', flush=True)

        for ev in beat.tick(now):
            if ev == 'over':
                if score > best_score:
                    best_score = score
                    write_best(score)
                print(f'[beat] round over: hits {beat.hits} perfect {beat.perfects} '
                      f'misses {beat.misses} combos {beat.combos} '
                      f'best_combo {beat.best_combo} score {score} '
                      f'(best {best_score})', flush=True)
                score = 0
            elif ev == 'reset':
                print('[beat] new round', flush=True)

        frame = beat.frame(now)
        if not args.dry:
            out = [min(255, max(0, int(round(v * 255)))) for v in frame]
            sock.sendto(bytes([2, 2]) + bytes(out), (args.ip, args.port))

        if args.stats and now - stat_t > 5.0:
            stat_t = now
            mean = sum(frame) / len(frame) * 255
            print(f'[beat] {beat.state:5s} lv {beat.level} lives {beat.lives} '
                  f'notes {len(beat.notes)} hits {beat.hits} miss {beat.misses} '
                  f'combo {beat.combo} mean {mean:5.1f}', flush=True)

        if args.seconds and now - t_start > args.seconds:
            if args.stats:
                print(f'[beat] end: state {beat.state} hits {beat.hits} '
                      f'misses {beat.misses} perfects {beat.perfects} '
                      f'combos {beat.combos} lv {beat.level}', flush=True)
            return 0
        clock.wait()


if __name__ == '__main__':
    raise SystemExit(main() or 0)
