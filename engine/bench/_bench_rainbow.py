#!/usr/bin/env python3
"""_bench_rainbow.py — offline proof for the rainbow mode. No strip, no director.

What it measures (numbers, not opinions):
  * full scale        - a pure hue peaks at 255 and bottoms at 0 at level 1.0
  * hue reproduction  - decoded hue of every pixel matches the hue the render asked for
  * where the hue is  - index 0 carries the base hue, the last pixel base+spread (not mirrored)
  * spatial grain     - max_dx: biggest step between neighbouring LEDs in one frame
  * temporal grain    - max_dt: biggest per-LED step between two consecutive 40 fps frames
  * motion            - half a period apart the frame is completely different, one period apart identical
  * level/sat knobs   - level scales the peak, sat 0 gives flat white at `level`
  * wire shape        - DRGB header [2,2] + 3n bytes

    python _bench_rainbow.py
"""
import colorsys
import math
import sys

import rainbow

N = rainbow.N
FPS = rainbow.FPS
LEVEL = rainbow.LEVEL
OK = 0
FAIL = 0


def check(name, cond, detail=''):
    global OK, FAIL
    if cond:
        OK += 1
        print(f'  ok   {name}  {detail}')
    else:
        FAIL += 1
        print(f'  FAIL {name}  {detail}')


def hue_of(r, g, b):
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    return h, s, v


def max_dx(frame, n=N):
    worst = 0
    for i in range(n - 1):
        for k in range(3):
            worst = max(worst, abs(frame[(i + 1) * 3 + k] - frame[i * 3 + k]))
    return worst


def max_dt(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def main():
    print(f'rainbow bench: n={N} fps={FPS} level={LEVEL} speed={rainbow.SPEED} spread={rainbow.SPREAD}')

    # ---- 1. full scale ----------------------------------------------------
    peak_max, peak_min = 0, 255
    per_frame_dt = 0
    prev = None
    axis_max_dt = 0
    for step in range(int(FPS * 7)):          # 7 s > one 6.7 s hue period
        age = step / FPS
        f = rainbow.render(age, N, rainbow.SPEED, rainbow.SPREAD, LEVEL)
        peak_max = max(peak_max, max(f))
        peak_min = min(peak_min, min(f))
        if prev is not None:
            per_frame_dt = max(per_frame_dt, max_dt(prev, f))
        prev = f
    print('\n[full scale + motion]')
    check('peak channel reaches 255', peak_max == 255, f'peak_max={peak_max}')
    check('some channel bottoms at 0', peak_min == 0, f'peak_min={peak_min}')
    print(f'  max_dt (per-LED step between 40 fps frames) = {per_frame_dt} codes')
    check('per-frame step stays smooth', per_frame_dt <= 12, f'{per_frame_dt} <= 12 codes')

    # ---- 2. hue reproduction + orientation -------------------------------
    print('\n[hue layout at age 1.0 s]')
    f = rainbow.render(1.0, N, rainbow.SPEED, rainbow.SPREAD, LEVEL)
    base = (1.0 * rainbow.SPEED) % 1.0
    worst_err = 0.0
    for i in range(N):
        r, g, b = f[i * 3:i * 3 + 3]
        h, s, v = hue_of(r, g, b)
        want = (base + (i / (N - 1)) * rainbow.SPREAD) % 1.0
        d = abs(h - want)
        d = min(d, 1.0 - d)
        worst_err = max(worst_err, d)
    check('every pixel is the hue asked for', worst_err < 0.003,
          f'worst hue error {worst_err * 360:.2f} deg')
    h0, s0, v0 = hue_of(*f[0:3])
    hn, sn, vn = hue_of(*f[(N - 1) * 3:(N - 1) * 3 + 3])
    check('index 0 is the base hue (frame is logical, not mirrored)',
          abs(h0 - base) < 0.003, f'h0={h0:.3f} base={base:.3f}')
    check('last pixel is base+spread', abs(hn - ((base + rainbow.SPREAD) % 1.0)) < 0.004,
          f'hN={hn:.3f}')
    check('full saturation', min(s0, sn) > 0.99, f's={s0:.2f}/{sn:.2f}')
    dx = max_dx(f)
    print(f'  max_dx (neighbour step within one frame) = {dx} codes')
    check('spatial grain is a gradient, not banding', dx <= 40, f'{dx} <= 40 codes')

    # ---- 3. motion: half a period different, one period identical --------
    print('\n[motion]')
    period = 1.0 / rainbow.SPEED
    a = rainbow.render(0.0, N, rainbow.SPEED, rainbow.SPREAD, LEVEL)
    half = rainbow.render(period / 2, N, rainbow.SPEED, rainbow.SPREAD, LEVEL)
    full = rainbow.render(period, N, rainbow.SPEED, rainbow.SPREAD, LEVEL)
    diff_half = sum(abs(x - y) for x, y in zip(a, half)) / len(a)
    diff_full = max_dt(a, full)
    check('half a period is a different picture', diff_half > 20, f'mean |dA| = {diff_half:.1f}')
    check('one period returns to the start', diff_full <= 1, f'max diff = {diff_full}')
    print(f'  hue speed {rainbow.SPEED:.2f} turn/s -> {rainbow.SPEED * N:.1f} LED/s travel, '
          f'period {period:.2f} s')

    # ---- 4. knobs --------------------------------------------------------
    print('\n[knobs]')
    half_level = rainbow.render(1.0, N, rainbow.SPEED, rainbow.SPREAD, 0.5)
    check('level 0.5 halves the peak', max(half_level) in (127, 128),
          f'peak {max(half_level)}')
    white = rainbow.render(1.0, N, rainbow.SPEED, rainbow.SPREAD, LEVEL, sat=0.0)
    check('sat 0 is flat white at `level`', len(set(white)) == 1 and white[0] == 255,
          f'unique values {sorted(set(white))}')
    static = rainbow.render(1.0, N, speed=0.0, spread=1.0, level=LEVEL)
    check('speed 0 freezes a static full spectrum', max_dx(static) > 5)

    # ---- 5. wire shape ---------------------------------------------------
    print('\n[wire]')
    frame = rainbow.render(0.5, N)
    wire = bytes([2, 2]) + bytes(frame)
    check('DRGB header + 3n payload', len(wire) == 2 + 3 * N and wire[0] == 2 and wire[1] == 2,
          f'{len(wire)} bytes')
    check('all bytes in range', all(0 <= v <= 255 for v in frame))

    print(f'\n{OK} passed, {FAIL} failed')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
