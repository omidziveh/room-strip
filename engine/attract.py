#!/usr/bin/env python3
"""attract.py — the attract loop: a demo reel for a strip nobody is looking at.

1D-pong ships 13 attract-mode animations to pull players in; every other mode in
this engine assumed someone was already watching. This one cycles calm looks and
cross-fades between them so the strip is worth leaving on with no mode running,
and gives new looks somewhere to live before they earn a mode of their own.

It is an ordinary mode: it streams DRGB frames to the director like screen / desk /
game, so anything above it (events, fx, bar, body) still interrupts and hands back.

    python attract.py                       # stream to the director
    python attract.py --dry --stats         # print what it would show
    python attract.py --looks candle,sparkle --hold 15
    python attract.py --seconds 30 --dry    # bounded run (benches use this)

Rules that keep it ambient rather than a screensaver on a monitor:
  * every look renders at or below looks.LEVEL, then a master gain — this strip is
    aimed at his eyes, so the loop is brightness-budgeted like the bar is
  * looks cross-fade in float space (a truncating fade freezes low-level ramps)
  * the cycle is ordered calm -> motion -> warm -> sparse, never two busy looks adjacent
"""
import argparse
import json
import socket
import sys
import time
import urllib.request

import looks
import nodefx
import precise

N = 42
FPS = 40
FADE_S = 2.0
HOLD_S = 22.0
# per-look overrides: a twinkle gets bored sooner than an ocean
LOOK_HOLD = {'sparkle': 12.0, 'dissolve': 18.0, 'sunrise': 26.0}

# ---- --native: the node plays the look, this process only owns the schedule ----
DIRECTOR = 'http://127.0.0.1:8095'
HB_S = 0.5           # director expires a native channel after NATIVE_STALE_S 1.5
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(director, payload, path='/native'):
    req = urllib.request.Request(director + path, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with _OPENER.open(req, timeout=2.0) as r:
        return json.loads(r.read().decode() or '{}')


class Reel:
    """The schedule: which look is showing, when it started, and the cross-fade."""

    def __init__(self, cycle=None, hold=HOLD_S, fade=FADE_S, n=N):
        self.cycle = list(cycle or looks.DEFAULT_CYCLE)
        self.hold = float(hold)
        # a fade longer than half the hold would mean the look never stops fading in
        self.fade = max(0.0, min(float(fade), self.hold * 0.5))
        self.n = n
        self.idx = 0
        self.t0 = None            # start of the current look
        self.last = None          # float frame, so the fade accumulates
        self.showing = None

    def hold_for(self, name):
        return LOOK_HOLD.get(name, self.hold)

    def step(self, now, dt=0.0):
        """Advance the schedule and return the frame as floats (0..255)."""
        if self.t0 is None:
            self.t0 = now
            self.showing = self.cycle[0]
        name = self.cycle[self.idx]
        age = now - self.t0
        remaining = self.hold_for(name) - age
        nxt = self.cycle[(self.idx + 1) % len(self.cycle)]

        cur = looks.render(name, age, self.n)

        if self.fade > 0.0 and remaining <= self.fade:
            # the incoming look has its own age, starting at the top of the fade
            k = max(0.0, min(1.0, 1.0 - remaining / self.fade))
            k = k * k * (3 - 2 * k)                     # smoothstep, not linear
            incoming = looks.render(nxt, max(0.0, self.fade - remaining), self.n)
            frame = [(1 - k) * a + k * b for a, b in zip(cur, incoming)]
        else:
            frame = [float(v) for v in cur]

        if remaining <= 0.0:
            self.idx = (self.idx + 1) % len(self.cycle)
            # The incoming look already rendered during the fade, so its age must
            # carry on from `fade` — restarting it at 0 replays one second of
            # animation in one frame, which shows up as a 45-code jump.
            self.t0 = now - self.fade
            self.showing = self.cycle[self.idx]

        self.last = frame
        return frame

    def current(self):
        return self.cycle[self.idx]


def run_native(args, cycle, gain):
    """Own the schedule, let the node own the pixels.

    The reel is reused unchanged: it decides WHEN the look changes, the ESP32 decides
    how the look looks. `transition` 2 s inside each spec is the cross-fade this file
    used to do in float space - WLED now does it between two effects, so the blend is
    still a blend and not a cut. Looks with no honest native twin are refused here
    rather than silently drawn by something else.
    """
    native = [x for x in cycle if x in nodefx.LOOKS]
    missing = [x for x in cycle if x not in nodefx.LOOKS]
    if not native:
        print(f'[attract] no look in {cycle} has a native twin '
              f'(known {nodefx.NATIVE_CYCLE})', flush=True)
        return 2
    if missing:
        print(f'[attract] {",".join(missing)} stays on the PC renderer; '
              f'native cycle = {",".join(native)}', flush=True)

    reel = Reel(native, hold=args.hold, fade=args.fade)
    posted, last = None, 0.0
    print(f'[attract] NATIVE looks={",".join(native)} hold={args.hold:.0f}s '
          f'fade={reel.fade:.1f}s gain={gain:.2f} -> {args.director}/native',
          flush=True)
    t_start = time.time()
    try:
        while True:
            now = time.time()
            reel.step(now)                      # advances the schedule; frame unused
            name = reel.current()
            if name != posted or now - last >= HB_S:
                spec = nodefx.look(name)
                if gain != 1.0:
                    spec['bri'] = max(0, min(255, int(round(spec['bri'] * gain))))
                if args.dry:
                    print(f'[attract] {name} DRY {nodefx.brief(spec)}', flush=True)
                else:
                    try:
                        _post(args.director, {'id': 'mode', 'spec': spec})
                    except OSError as e:
                        print(f'[attract] post failed: {e}', flush=True)
                if name != posted:
                    print(f'[attract] look -> {name} (native)', flush=True)
                posted, last = name, now
            if args.seconds and now - t_start > args.seconds:
                return 0
            time.sleep(0.1)
    finally:
        try:
            _post(args.director, {'id': 'mode'}, '/native/clear')
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=21325)
    ap.add_argument('--fps', type=int, default=FPS)
    ap.add_argument('--hold', type=float, default=HOLD_S)
    ap.add_argument('--fade', type=float, default=FADE_S)
    ap.add_argument('--gain', type=float, default=1.0)
    ap.add_argument('--looks', default=','.join(looks.DEFAULT_CYCLE))
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--native', action='store_true',
                    help='post the look to the director; the ESP32 draws it')
    ap.add_argument('--director', default=DIRECTOR)
    ap.add_argument('--seconds', type=float, default=0.0, help='stop after n s (0 = forever)')
    args = ap.parse_args()

    cycle = [x.strip() for x in args.looks.split(',') if x.strip() in looks.LOOKS]
    if not cycle:
        print(f'[attract] no valid looks in {args.looks!r}; known {sorted(looks.LOOKS)}',
              flush=True)
        return 2

    gain = max(0.05, min(2.0, args.gain))
    if args.native:
        return run_native(args, cycle, gain) or 0
    reel = Reel(cycle, hold=args.hold, fade=args.fade)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    print(f'[attract] looks={",".join(cycle)} hold={args.hold:.0f}s fade={args.fade:.1f}s '
          f'gain={gain:.2f} | {"DRY" if args.dry else f"-> {args.ip}:{args.port}"} '
          f'| {args.fps} fps', flush=True)

    precise.begin()
    clock = precise.Clock(args.fps)
    t_start = time.time()
    shown = None
    stat_t = 0.0

    while True:
        now = time.time()
        frame = reel.step(now)
        if reel.current() != shown:
            shown = reel.current()
            print(f'[attract] look -> {shown}', flush=True)
        out = [min(255, max(0, int(round(v * gain)))) for v in frame]
        if not args.dry:
            sock.sendto(bytes([2, 2]) + bytes(out), (args.ip, args.port))
        if args.stats and now - stat_t > 5.0:
            stat_t = now
            mean = sum(out) / len(out)
            print(f'[attract] {shown:9s} age {now - reel.t0:5.1f}s mean {mean:5.1f} '
                  f'max {max(out):3d}', flush=True)
        if args.seconds and now - t_start > args.seconds:
            return 0
        clock.wait()


if __name__ == '__main__':
    raise SystemExit(main() or 0)
