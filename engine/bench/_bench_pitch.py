#!/usr/bin/env python3
"""Measure what the output stage actually changed — spatial and temporal step size.

No strip needed. Replays the renderer's own maths (draw -> blur -> emit -> dither)
at 50 fps and reports, per state:
  peak      brightest wire code
  mean      mean wire code (a proxy for how much light the bar puts out)
  max_dx    largest jump between neighbouring LEDs within one frame <- the pitch fix
  max_dt    largest step of any single LED between frames           <- the smoothness
  on        how many of the 42 LEDs are non-zero (visible run length)

Usage:  python _bench_pitch.py [--seconds 12] [--sigma 0,1.0,1.6,2.4]
"""
import argparse

import hermes_body as hb

FPS = hb.FPS


def measure(state, seconds, sigma, gain, gamma):
    kernel = hb.make_kernel(sigma)
    res = [0.0] * (3 * hb.N)
    prev = None
    peak = mean = max_dx = max_dt = 0.0
    distinct = 0
    frames = 0
    for f in range(int(seconds * FPS)):
        t = f / float(FPS)
        frame = hb.quantise(hb.emit(hb.blur(hb.draw(state, t), kernel), gain, gamma), res)
        leds = [max(frame[3 * i], frame[3 * i + 1], frame[3 * i + 2]) for i in range(hb.N)]
        peak = max(peak, max(leds))
        mean += sum(frame) / float(len(frame))
        frames += 1
        distinct = max(distinct, sum(1 for v in leds if v > 0))
        for i in range(hb.N - 1):
            max_dx = max(max_dx, abs(leds[i + 1] - leds[i]))
        if prev is not None:
            for i in range(hb.N):
                max_dt = max(max_dt, abs(leds[i] - prev[i]))
        prev = leds
    return dict(peak=peak, mean=mean / frames, max_dx=max_dx, max_dt=max_dt,
                distinct=distinct)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=float, default=12.0)
    ap.add_argument('--sigma', default='0,1.0,1.6,2.4')
    ap.add_argument('--gain', type=float, default=hb.DEF_GAIN)
    ap.add_argument('--gamma', type=float, default=hb.DEF_GAMMA)
    args = ap.parse_args()

    sigmas = [float(x) for x in args.sigma.split(',') if x.strip()]
    for state in ('working', 'waiting', 'idle'):
        print(f'\n== {state}  (gain={args.gain:.3f} gamma={args.gamma:.2f})')
        print(f'{"sigma":>6} {"peak":>5} {"mean":>6} {"max_dx":>7} {"max_dt":>7} {"on":>4}')
        for s in sigmas:
            m = measure(state, args.seconds, s, args.gain, args.gamma)
            print(f'{s:>6.2f} {m["peak"]:>5.0f} {m["mean"]:>6.1f} '
                  f'{m["max_dx"]:>7.0f} {m["max_dt"]:>7.0f} {m["distinct"]:>4}')


if __name__ == '__main__':
    main()
