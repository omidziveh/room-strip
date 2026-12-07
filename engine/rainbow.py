#!/usr/bin/env python3
"""rainbow.py — the whole strip as one full-brightness scrolling spectrum.

Every other mode in this engine is brightness-budgeted for a bar that faces
the viewer's eyes 50-60 cm away (looks.LEVEL 0.30, BAR_MAXLVL 0.55). This one is the
opposite request, made on purpose: a **saturated rainbow at full scale**, the
strip reading as a colour wheel rather than as an ambient wash.

It is an ordinary mode: it streams DRGB frames to the director on 127.0.0.1:21325
like screen / desk / attract, so events, fx, bar, ask, body and games still
interrupt it and hand back the frame after.

    python rainbow.py                        # stream to the director
    python rainbow.py --dry --stats          # print what it would show
    python rainbow.py --level 0.6 --speed 0.08
    python rainbow.py --seconds 30 --dry     # bounded run (benches use this)

Rules that matter:
  * level 1.0 means the brightest channel of a pure hue is 255 — full scale, and
    the node's own master `bri` is the only thing above it
  * the frame is a pure function of age (`render`), so it is testable offline and
    `_bench_rainbow.py` measures smoothness instead of asserting it
  * logical left-to-right frames only — the director calls strip_order.order()
    once on the way out, so mirroring here would cancel it
  * hue travels *along* the strip and *in time*; both have independent knobs, so
    a static full spectrum or a single pulsing colour are the same code path
"""
import argparse
import json
import socket
import time
import urllib.request

import nodefx
import precise

N = 42
FPS = 40
SPEED = 0.15          # hue turns per second (a full cycle every ~6.7 s)
SPREAD = 1.0          # hue turns across the strip (1 = one full spectrum)
LEVEL = 1.0           # full scale; the glare budget of other modes does not apply

# ---- bands: a restricted slice of the spectrum, not the whole wheel ----------
# `full` is the classic six-ramp wheel. A band is a list of (phase, RGB) anchors
# that stays inside one family of colours and still loops seamlessly: the anchors
# below run blue -> violet -> red and come back through violet to blue, so there is
# no seam where the wheel wraps (a straight blue..red slice would cut red into blue
# at one point on the strip).
#
# Why RGB anchors and not a hue window: squeezing a 0.4-turn hue slice into one
# phase turn doubles the per-LED hue step (~72 codes measured), which reads as a
# banding edge at the red peak. Interpolating the *colours* linearly instead puts
# the step at ~12 codes — the same spatial grain the full wheel has.
#   phase  colour
#   0.00   blue
#   0.33   violet
#   0.50   red   (crossed briefly, then back)
#   0.67   violet
#   1.00   blue
BANDS = {
    'full': None,
    'cool': [(0.00, (0, 80, 255)),
             (0.33, (120, 0, 255)),
             (0.50, (255, 0, 55)),
             (0.67, (120, 0, 255)),
             (1.00, (0, 80, 255))],
}


def rgb_of(t, band='full'):
    """Phase turn 0..1 -> (r, g, b) through a band's RGB anchors, or None for `full`.

    Piecewise-linear: neighbouring LEDs step by a constant colour increment, so the
    gradient has the same grain everywhere including across the loop point.
    """
    stops = BANDS.get(band)
    t = t % 1.0
    if not stops:
        return None
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t0 <= t <= t1:
            f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            return tuple(a + f * (b - a) for a, b in zip(c0, c1))
    return stops[-1][1]


def hue_of(t, band='full'):
    """Phase turn 0..1 -> hue turn 0..1 for hue-path bands (`full` only today).

    Kept because the full wheel is defined in hue, and the bench checks decoded hue
    against it. RGB bands answer through `rgb_of` instead.
    """
    return t % 1.0


# ---- --native: the node plays the wheel, this process only holds the claim ----
DIRECTOR = 'http://127.0.0.1:8095'
HB_S = 0.5
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(director, payload, path='/native'):
    req = urllib.request.Request(director + path, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with _OPENER.open(req, timeout=2.0) as r:
        return json.loads(r.read().decode() or '{}')


def run_native(args, level):
    """Post WLED's Rainbow once and keep the claim alive with a heartbeat.

    Native is a close match for this look and not an exact one: `--speed` maps to the
    effect's sx through a tuned constant, while `--spread` and `--sat` only exist in
    the PC renderer (they are properties of this file's six-ramp wheel, not of WLED's).
    Say so instead of pretending the flags still work.
    """
    spec = nodefx.rainbow(speed=args.speed, level=level)
    print(f'[rainbow] NATIVE {nodefx.brief(spec)} '
          f'(spread/sat are PC-only) -> {args.director}/native', flush=True)
    if args.dry:
        print('[rainbow] dry: nothing posted', flush=True)
        return 0
    t_start = time.time()
    try:
        while True:
            try:
                _post(args.director, {'id': 'mode', 'spec': spec})
            except OSError as e:
                print(f'[rainbow] post failed: {e}', flush=True)
            if args.seconds and time.time() - t_start > args.seconds:
                return 0
            time.sleep(HB_S)
    finally:
        try:
            _post(args.director, {'id': 'mode'}, '/native/clear')
        except OSError:
            pass


def _hsv6(h, s=1.0, v=1.0):
    """h in turns (0..1) -> 0..255 RGB at full saturation/value by default.

    Six linear ramps, no lookup table, no float rounding surprises: the gain
    between neighbouring hues is exactly 255 per 1/6 turn, which is what makes
    the strip's adjacent-LED step predictable (see _bench_rainbow.py).
    """
    h = h % 1.0
    x = h * 6.0
    i = int(x)
    f = x - i
    q = 1.0 - f
    t = f
    r, g, b = ((1, t, 0), (q, 1, 0), (0, 1, t), (0, q, 1), (t, 0, 1), (1, 0, q))[i % 6]
    return (int(255 * v * (1 - s + s * r)),
            int(255 * v * (1 - s + s * g)),
            int(255 * v * (1 - s + s * b)))


def render(age, n=N, speed=SPEED, spread=SPREAD, level=LEVEL, sat=1.0, band='full'):
    """The frame: 3n ints, pure function of the look's own age."""
    frame = [0] * (3 * n)
    base = age * speed
    for i in range(n):
        pos = (i / max(1, n - 1)) if n > 1 else 0.0
        rgb = rgb_of(base + pos * spread, band)
        if rgb is None:
            r, g, b = _hsv6(hue_of(base + pos * spread, band), sat, level)
        else:
            r, g, b = (int(round((c * sat + 255 * (1 - sat)) * level)) for c in rgb)
        j = i * 3
        frame[j] = max(0, min(255, r))
        frame[j + 1] = max(0, min(255, g))
        frame[j + 2] = max(0, min(255, b))
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=21325)
    ap.add_argument('--fps', type=int, default=FPS)
    ap.add_argument('--speed', type=float, default=SPEED)
    ap.add_argument('--spread', type=float, default=SPREAD)
    ap.add_argument('--level', type=float, default=LEVEL)
    ap.add_argument('--sat', type=float, default=1.0)
    ap.add_argument('--band', default='full', choices=sorted(BANDS),
                    help="which part of the spectrum: full wheel, or 'cool' "
                         "(blue -> violet -> a little red, back through violet)")
    ap.add_argument('--n', type=int, default=N)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--native', action='store_true',
                    help='post the wheel to the director; the ESP32 draws it')
    ap.add_argument('--director', default=DIRECTOR)
    ap.add_argument('--seconds', type=float, default=0.0, help='stop after n s (0 = forever)')
    args = ap.parse_args()

    level = max(0.02, min(1.0, args.level))
    sat = max(0.0, min(1.0, args.sat))
    if args.native:
        if args.band != 'full':
            print(f'[rainbow] band={args.band} has no native twin: WLED\'s Rainbow '
                  f'is a fixed full wheel and its palette does not reach this effect '
                  f'— run streamed (drop --native)', flush=True)
            return 2
        return run_native(args, level) or 0
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    print(f'[rainbow] band={args.band} level={level:.2f} speed={args.speed:.2f} turn/s '
          f'spread={args.spread:.2f} sat={sat:.2f} | '
          f'{"DRY" if args.dry else f"-> {args.ip}:{args.port}"} | {args.fps} fps', flush=True)

    precise.begin()
    clock = precise.Clock(args.fps)
    t_start = time.time()
    stat_t = 0.0
    peak_max = peak_min = None

    while True:
        now = time.time()
        frame = render(now - t_start, args.n, args.speed, args.spread, level, sat, args.band)
        out = bytes(frame)
        if not args.dry:
            sock.sendto(bytes([2, 2]) + out, (args.ip, args.port))
        if args.stats and now - stat_t > 5.0:
            stat_t = now
            mx, mn = max(out), min(out)
            peak_max = mx if peak_max is None else max(peak_max, mx)
            peak_min = mn if peak_min is None else min(peak_min, mn)
            mean = sum(out) / len(out)
            print(f'[rainbow] age {now - t_start:6.1f}s mean {mean:5.1f} '
                  f'max {mx:3d} min {mn:3d}', flush=True)
        if args.seconds and now - t_start > args.seconds:
            if args.stats:
                print(f'[rainbow] done: peak max {peak_max} peak min {peak_min}', flush=True)
            return 0
        clock.wait()


if __name__ == '__main__':
    raise SystemExit(main() or 0)
