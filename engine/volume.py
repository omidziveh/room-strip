#!/usr/bin/env python3
"""The volume shower: while the master volume moves, the strip is a volume bar.

Polls the default render endpoint's master volume (and mute) through Core Audio
every ~25 ms and drives the director's /bar channel with a short duration. The
director holds the bar above whatever is running and drops it when the duration
expires, so the mode - or the Hermes body, or nothing - comes back by itself.
Nothing here has to remember or restore a mode; that is the whole point.

Three looks, one primitive:
  * under 80 %  - cool blue fill, the plain measure.
  * from 80 %   - orange, and the bar swells brighter as it climbs (`gain`), so
                  "this is loud" reads without measuring the length.
  * reaching 0  - mute, or the last step down: `/fx?name=crt_off` instead of a bar,
                  the old TV's collapse to the middle and the dark it leaves.

It never changes the volume itself, and it never sends when nothing moved: a
strip updating 40x a second for a volume that has not changed is just noise.

    python volume.py               # run as the logon daemon
    python volume.py --dry         # print what it would send, send nothing
    python volume.py --once        # one frame for the current level, then exit
    python volume.py --hold 2.0    # how long the bar stays after the last key
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

BASE = os.environ.get('STRIP_DIRECTOR', 'http://127.0.0.1:8095')
# HTTPS_PROXY is exported on this box; an opener without a proxy handler is the
# only reliable way to reach 127.0.0.1 from here.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

COLOR = (120, 190, 255)        # cool blue-white, the /bar default: reads instantly
WARN_COLOR = (255, 150, 40)    # orange from WARN up
MUTED = (255, 96, 84)          # muted keeps the level as a red bar: "muted at 40 %"
WARN = 0.80                    # where the orange starts
MAX_GAIN = 1.9                 # how much brighter the bar is at 100 %
HOLD = 1.6                     # seconds the bar survives the last change
POLL = 0.025                   # 25 ms: a key repeat step lands inside one frame
STEP = 0.004                   # ignore anything below one Windows volume step / 5
BURST_GAP = 0.45               # a silence this long ends one burst of changes
ZERO = 0.001                   # "the audio is at nothing"

FX = 'crt_off'
FX_DUR = 0.42                  # the collapse itself
FX_HOLD = 1.2                  # black after the collapse, then the mode returns


def look(level, mute):
    """(colour, gain) for this level - orange and brighter above WARN."""
    if mute:
        return MUTED, 1.0
    if level <= WARN:
        return COLOR, 1.0
    k = min(1.0, (level - WARN) / (1.0 - WARN))
    col = tuple(int(round(COLOR[i] + (WARN_COLOR[i] - COLOR[i]) * k))
                for i in range(3))
    return col, 1.0 + (MAX_GAIN - 1.0) * k


def _get(path, params, dry):
    url = f'{BASE}{path}?{urllib.parse.urlencode(params)}'
    if dry:
        return {'dry': True, 'url': url}
    with _OPENER.open(url, timeout=1.0) as r:
        return json.loads(r.read().decode())


def post_bar(value, mute, dur=HOLD, dry=False):
    value = max(0.0, min(1.0, value))
    color, gain = look(value, mute)
    return _get('/bar', {'value': f'{value:.4f}',
                         'color': ','.join(str(c) for c in color),
                         'gain': f'{gain:.2f}',
                         'dur': f'{dur:.2f}'}, dry)


def post_crt(dur=FX_DUR, hold=FX_HOLD, dry=False):
    return _get('/fx', {'name': FX, 'dur': f'{dur:.2f}', 'hold': f'{hold:.2f}'}, dry)


class Shower:
    """Decide *whether* a reading deserves a bar. Kept free of Core Audio so the

    bench can feed it synthetic readings and assert the post count."""

    def __init__(self, hold=HOLD, step=STEP):
        self.hold = hold
        self.step = step
        self.level = None          # last level seen
        self.mute = None           # last mute seen
        self.last_change = 0.0     # time of the last reading that moved
        self.sent = 0
        self.burst = 0             # readings sent in the current burst
        self.burst_start = 0.0

    def feed(self, level, mute, now):
        """Return the (value, mute) to show, or None when nothing moved."""
        if self.level is None:                 # the first reading only seeds: a bar
            self.level, self.mute = level, mute   # at logon would be a random flash
            return None
        moved = self.mute != mute or abs(level - self.level) >= self.step
        self.level, self.mute = level, mute
        if not moved:
            return None
        if now - self.last_change > BURST_GAP:
            self.burst = 0
            self.burst_start = now
        self.last_change = now
        self.burst += 1
        self.sent += 1
        return level, mute

    def fell_to_nothing(self, level, mute):
        """True when this reading *is* the drop to zero: mute on, or level -> 0."""
        if self.level is None or self.mute is None:
            return False
        was_loud = self.level > ZERO
        newly_muted = bool(mute) and not self.mute
        return newly_muted or (was_loud and level <= ZERO)


def endpoint():
    """The default render endpoint's volume interface, or None if it moved."""
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--hold', type=float, default=HOLD)
    ap.add_argument('--poll', type=float, default=POLL)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--no-fx', action='store_true', help='no CRT collapse at zero')
    args = ap.parse_args()

    import comtypes                        # noqa: F401 - initialises COM in-thread
    from comtypes import CoInitialize
    CoInitialize()

    shower = Shower(hold=args.hold)
    vol = None
    tries = 0
    print(f'[volume] watching master volume -> {BASE}/bar '
          f'(hold {args.hold:.1f}s, poll {args.poll * 1000:.0f}ms, '
          f'warn {WARN:.0%}{", DRY" if args.dry else ""})', flush=True)

    while True:
        try:
            if vol is None:
                vol = endpoint()
                lvl = float(vol.GetMasterVolumeLevelScalar())
                mute = bool(vol.GetMute())
                print(f'[volume] endpoint up: level {lvl:.2f} '
                      f'{"muted" if mute else "open"}', flush=True)
                if args.once:
                    post_bar(lvl, mute, args.hold, args.dry)
                    return 0
                shower.feed(lvl, mute, time.time())     # seed, sends nothing new
            else:
                lvl = float(vol.GetMasterVolumeLevelScalar())
                mute = bool(vol.GetMute())
        except Exception as e:                          # device swap, sleep/resume
            tries += 1
            if tries == 1 or tries % 40 == 1:
                print(f'[volume] endpoint lost ({type(e).__name__}: {e}) - '
                      f're-acquiring', flush=True)
            vol = None
            time.sleep(0.5)
            continue
        tries = 0

        now = time.time()
        fell = shower.fell_to_nothing(lvl, mute)
        moved = shower.feed(lvl, mute, now)
        try:
            if fell and not args.no_fx:
                print(f'[volume] zero ({lvl:.2f}{", muted" if mute else ""}) '
                      f'-> {FX}', flush=True)
                post_crt(dry=args.dry)
            elif moved is not None:
                value, muted = moved
                color, gain = look(value, muted)
                if args.verbose or shower.burst == 1:
                    print(f'[volume] bar {value:.2f} '
                          f'{"muted" if muted else "open"} '
                          f'rgb{color} gain {gain:.2f}', flush=True)
                post_bar(value, muted, args.hold, args.dry)
        except Exception as e:
            print(f'[volume] post failed: {type(e).__name__}: {e}', flush=True)
        time.sleep(max(0.005, args.poll))


if __name__ == '__main__':
    sys.exit(main() or 0)
