#!/usr/bin/env python3
"""_bench_attract.py — prove the attract loop offline, no strip and no director.

Checks, per look:
  * every channel is a valid byte (0..255), no NaN, no negative
  * peak <= looks.LEVEL * 255 + rounding (the glare budget is the whole point)
  * the frame is not dead (something must be lit) and not a flat wash (a look that
    is uniform is a bug: these are all spatial)
  * frame-to-frame motion is smooth: max per-pixel step over one 40 fps frame
Then the Reel:
  * it holds each look for its hold time, in cycle order
  * the cross-fade is continuous (no jump between the frame before the handover and
    the frame after it) and runs in float space
  * a 60 s run never produces an out-of-range value
"""
import math
import sys

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import looks
import attract

FPS = 40
FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print('  FAIL', msg)


def stats(frame):
    mean = sum(frame) / len(frame)
    peak = max(frame)
    return mean, peak


print('== per-look validation ==')
for name in looks.LOOKS:
    frames = [looks.render(name, t / FPS, looks.N) for t in range(0, FPS * 6)]
    bad = [v for f in frames for v in f if not (0 <= v <= 255) or v != v]
    mean, peak = stats(frames[len(frames) // 2])
    # spatial variance: a uniform frame means the look forgot the axis
    f = frames[len(frames) // 2]
    per_px = [sum(f[i * 3:i * 3 + 3]) / 3 for i in range(looks.N)]
    spread = max(per_px) - min(per_px)
    steps = [max(abs(a - b) for a, b in zip(frames[k], frames[k + 1]))
             for k in range(len(frames) - 1)]
    print(f'{name:9s} mean {mean:5.1f} peak {peak:3d} spatial {spread:5.1f} '
          f'max_dt {max(steps):3d}')
    check(not bad, f'{name}: out-of-range channel values ({bad[:3]})')
    check(peak <= looks.LEVEL * 255 + 2, f'{name}: peak {peak} above the glare budget')
    check(sum(f) > 0, f'{name}: frame is black')
    check(spread > 8, f'{name}: frame is spatially flat (spread {spread:.1f})')
    check(max(steps) <= 90, f'{name}: per-frame jump {max(steps)} is a visible pop')

print('== reel schedule + cross-fade ==')
reel = attract.Reel(['pacific', 'sinelon'], hold=2.0, fade=1.0)
names = []
prev = None
worst_jump = 0.0
own_motion = {}
for k in range(int(8.0 * FPS)):
    now = k / FPS
    f = reel.step(now)
    worst_jump = max(worst_jump, max(abs(a - b) for a, b in zip(f, prev)) if prev else 0.0)
    if not names or names[-1] != reel.current():
        names.append(reel.current())
    prev = f
# the looks' own motion sets the bar: sinelon's dot crosses a cell in a frame, so a
# handover must not add a jump larger than the look it is fading out of
for nm in ('pacific', 'sinelon'):
    fr = [looks.render(nm, t / FPS, looks.N) for t in range(FPS * 3)]
    own_motion[nm] = max(max(abs(a - b) for a, b in zip(fr[i], fr[i + 1]))
                         for i in range(len(fr) - 1))
print('  order seen:', names)
print(f'  worst adjacent-frame jump: {worst_jump:.1f} codes '
      f'(own motion: {own_motion})')
check(len(names) >= 4 and names[0] != names[1] and names[1] != names[2],
      f'unexpected cycle order {names}')
check(worst_jump <= max(own_motion.values()) + 2,
      f'cross-fade adds a jump ({worst_jump:.1f}) beyond the looks own motion')

print('== hold timing ==')
reel = attract.Reel(['pacific', 'candle'], hold=3.0, fade=0.0)
switches = []
last = reel.current()
for k in range(int(12.0 * FPS)):
    reel.step(k / FPS)
    if reel.current() != last:
        switches.append(round(k / FPS, 2))
        last = reel.current()
gaps = [round(b - a, 3) for a, b in zip([0.0] + switches, switches)]
print('  switches at', switches, 'intervals', gaps)
check(all(abs(g - 3.0) < 0.06 for g in gaps[:3]), f'hold drifted: {gaps[:3]}')

print('== 60 s float-space run ==')
reel = attract.Reel(hold=6.0, fade=2.0)
oob = 0
for k in range(int(60 * FPS)):
    f = reel.step(k / FPS)
    if any((v < 0 or v > 255) for v in f):
        oob += 1
print(f'  frames out of range: {oob}')
check(oob == 0, 'a 60 s run produced out-of-range values')

print()
if FAIL:
    print(f'FAILED {len(FAIL)} check(s)')
    sys.exit(1)
print('all attract checks passed')
