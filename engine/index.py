#!/usr/bin/env python3
"""Drive the strip's indexical channel — the director's /index, position = a number.

    python index.py 0.62                     # marker at 62 % along the strip
    python index.py 62                       # percent works too
    python index.py --day --once             # how much of today is gone
    python index.py --day                    # daemon: update every 20 s
    python index.py --day --span 8-24        # only the awake part of the day
    python index.py --watch state.json       # {"value": 0..1} from any writer
    python index.py --off
    python index.py --status

Why a marker and not a bar: /bar is a progress readout with a deadline, /index is a
permanent ambient position. Position is the strongest channel a 42-cell strip has
(1.59 deg per emitter at 60 cm), and it is the one mapping this strip did not use -
almost everything else it does is colour, which needs a key. One number, no legend.

The overlay only ever brightens cells that are darker than itself, so it cannot
disturb a mode: on the desk wash you see a dim tick, inside a comet you see nothing.
"""
import argparse
import json
import os
import time
import urllib.parse
import urllib.request

BASE = os.environ.get('STRIP_DIRECTOR', 'http://127.0.0.1:8095')
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, **params):
    url = BASE + path + ('?' + urllib.parse.urlencode(params) if params else '')
    with _OPENER.open(url, timeout=5) as r:
        return json.loads(r.read().decode())


def day_fraction(span=None, now=None):
    """Fraction of the day (or of a `start-end` hour span) that has passed."""
    lt = time.localtime(now if now is not None else time.time())
    hours = lt.tm_hour + lt.tm_min / 60.0 + lt.tm_sec / 3600.0
    if span:
        start, end = span
        if end <= start:                       # a window across midnight
            end += 24
            if hours < start:
                hours += 24
        return max(0.0, min(1.0, (hours - start) / (end - start)))
    return max(0.0, min(1.0, hours / 24.0))


def parse_span(text):
    a, b = text.split('-')
    return float(a), float(b)


def main():
    ap = argparse.ArgumentParser(description='positional index channel on the room strip')
    ap.add_argument('value', nargs='?', type=float, help='0..1, or 0..100 for percent')
    ap.add_argument('--day', action='store_true', help='value = elapsed fraction of the day')
    ap.add_argument('--span', default=None, help='e.g. 8-24 for the awake day')
    ap.add_argument('--once', action='store_true', help='with --day: post once and exit')
    ap.add_argument('--interval', type=float, default=20.0)
    ap.add_argument('--watch', default=None, help='JSON file containing {"value": ..}')
    ap.add_argument('--color', default=None, help='R,G,B')
    ap.add_argument('--off', action='store_true')
    ap.add_argument('--status', action='store_true')
    a = ap.parse_args()

    span = parse_span(a.span) if a.span else None
    try:
        if a.status:
            print(json.dumps(get('/state').get('index')))
            return
        if a.off:
            print(json.dumps(get('/index', off=1)))
            return
        if a.watch:
            last = None
            while True:
                try:
                    with open(a.watch) as fh:
                        v = float(json.load(fh).get('value', 0.0))
                except (OSError, ValueError):
                    time.sleep(a.interval)
                    continue
                if last is None or abs(v - last) > 1e-4:
                    last = v
                    get('/index', value=v, **({'color': a.color} if a.color else {}))
                    print(f'index {v:.3f}', flush=True)
                time.sleep(a.interval)
            return
        if a.day or span is not None:
            def post():
                v = day_fraction(span)
                params = {'value': v}
                if a.color:
                    params['color'] = a.color
                get('/index', **params)
                return v
            if a.once:
                print(f'{post():.3f}')
                return
            while True:
                v = post()
                print(f'day {v:.3f}', flush=True)
                time.sleep(a.interval)
        if a.value is None:
            ap.print_help()
            return
        params = {'value': a.value}
        if a.color:
            params['color'] = a.color
        print(json.dumps(get('/index', **params)))
    except OSError as e:
        raise SystemExit(f'director not reachable at {BASE}: {e}')


if __name__ == '__main__':
    main()
