"""Bench the body channel's smoothness — offline, no strip needed.

Run after touching hermes_body.py. It renders exactly as the live loop does (same
draw + quantise + dither path) and measures what actually reads as "not smooth":

  hold_ms   how long one channel sits on the same value before it steps. A step
            of 1 code on a dim LED is a visible click, so 400 ms holds look
            stair-stepped however smooth the underlying wave is.
  eye step  biggest change in a 60 ms moving average of the strip's mean
            brightness — 60 ms is roughly what the eye integrates, so this is
            the number that decides whether a breath looks continuous.
  judder    spread of the comet's per-frame centroid step; a whole-pixel head
            moves 0 px then 2 px, which is the stutter you feel in the dot.
  pop       biggest per-channel jump across a state change, with and without the
            cross-fade.

Everything is also computed for the pre-2026-10-22 renderer for comparison.
"""
import math
import time

import hermes_body as hb

N = hb.N
FPS = hb.FPS
SECS = 6.0
FRAMES = int(SECS * FPS)
EYE_FRAMES = max(1, int(0.060 * FPS))       # 60 ms integration window


# ---------------------------------------------------------------- old renderer
def old_band(color, lvl):
    return [int(c * lvl) for c in color] * N


def old_frame(state, t):
    if state == 'waiting':
        return old_band(hb.COL_WAIT,
                        0.30 + 0.06 * math.sin(t * 2 * math.pi / 2.6))
    if state == 'idle':
        return old_band(hb.COL_IDLE,
                        max(0.02, 0.09 + 0.05 * math.sin(t * 2 * math.pi / 5.0)))
    f = [0] * (3 * N)

    def put(i, col, lvl):
        if 0 <= i < N:
            for j in range(3):
                f[i * 3 + j] = int(col[j] * lvl)

    base = 0.05 + 0.02 * math.sin(t * 0.7)
    for i in range(N):
        put(i, hb.COL_WORK, base)
    head = (t * hb.DOT_SPEED) % (N + 10) - 5
    for k in range(0, 9):
        put(int(head) - k, hb.COL_WORK, 0.58 * math.exp(-k * 0.55))
    put(int(head) + 1, hb.COL_WORK, 0.30)
    return f


def new_frames(state, seconds=SECS):
    res = [0.0] * (3 * N)
    out = []
    for k in range(int(seconds * FPS)):
        out.append(list(hb.quantise(hb.draw(state, k / FPS), res)))
    return out


def old_frames(state, seconds=SECS, fps=FPS):
    return [old_frame(state, k / fps) for k in range(int(seconds * fps))]


# ------------------------------------------------------------------- measures
def hold_ms(frames, fps=FPS):
    """Longest and median run a single channel keeps one value, in ms."""
    n = len(frames)
    ch = max(range(3 * N), key=lambda i: max(f[i] for f in frames) -
             min(f[i] for f in frames))
    runs, run = [], 1
    for k in range(1, n):
        if frames[k][ch] == frames[k - 1][ch]:
            run += 1
        else:
            runs.append(run)
            run = 1
    runs.append(run)
    runs.sort()
    return ch, 1000.0 * runs[len(runs) // 2] / fps, 1000.0 * runs[-1] / fps


def eye_step(frames, w=EYE_FRAMES):
    """Max change in a `w`-frame moving average of mean strip brightness."""
    means = [sum(f) / (3 * N) for f in frames]
    avg = [sum(means[k:k + w]) / w for k in range(len(means) - w + 1)]
    steps = [abs(b - a) for a, b in zip(avg, avg[1:])]
    return max(steps) if steps else 0.0


def centroid(fr):
    tot = wsum = 0.0
    for i in range(N):
        v = sum(fr[i * 3:i * 3 + 3])
        tot += v
        wsum += v * i
    return (wsum / tot) if tot else None


def judder(frames):
    cs = [c for c in (centroid(f) for f in frames) if c is not None]
    steps = [abs(b - a) for a, b in zip(cs, cs[1:])]
    if not steps:
        return 0.0, 0.0, 0.0
    m = sum(steps) / len(steps)
    sd = math.sqrt(sum((s - m) ** 2 for s in steps) / len(steps))
    return m, sd, max(steps)


print(f'body smoothness bench — {FPS} fps, {SECS:.0f} s per state')
print('=' * 70)
for state in ('idle', 'waiting', 'working'):
    new = new_frames(state)
    old = old_frames(state)
    if state in ('idle', 'waiting'):
        old25 = old_frames(state, fps=25)      # what the strip used to see
        ch, med, mx = hold_ms(new)
        _, med25, mx25 = hold_ms(old25, fps=25)
        print(f'\n{state}: channel {ch} (the one that varies most)')
        print(f'  hold before a step   old@25 {med25:5.0f} ms (max {mx25:.0f})  ->  '
              f'new {med:.0f} ms (max {mx:.0f})')
        ideal = [hb.draw(state, k / FPS) for k in range(FRAMES)]
        print(f'  eye step (60 ms avg) old {eye_step(old25):5.3f}  ->  '
              f'new {eye_step(new):5.3f} code')
        err = max(max(abs(q[i] - f[i]) for i in range(3 * N))
                  for q, f in zip(new, ideal))
        print(f'  dither tracks target within {err:.2f} code steps')
    else:
        for label, frames in (('old', old), ('new', new)):
            m, sd, mx = judder(frames)
            print(f'\nworking centroid: {label}  mean {m:.3f} px  sd {sd:.3f} px  '
                  f'max step {mx:.3f} px')
        print(f'          eye step  old {eye_step(old):5.3f}  ->  '
              f'new {eye_step(new):5.3f} code')

# ---------------------------------------------------------------- state change
res = [0.0] * (3 * N)
t0 = 3.0
prev = list(hb.quantise(hb.draw('working', t0), res))
worst = 0
for k in range(int(0.6 * FPS)):
    a = min(1.0, (k / FPS) / hb.FADE_S)
    a = a * a * (3.0 - 2.0 * a)
    tgt = [s + (d - s) * a for s, d in zip(hb.draw('working', t0),
                                           hb.draw('waiting', t0 + k / FPS))]
    cur = list(hb.quantise(tgt, res))
    worst = max(worst, max(abs(y - x) for x, y in zip(prev, cur)))
    prev = cur
a0 = list(hb.quantise(hb.draw('working', t0), [0.0] * (3 * N)))
b0 = list(hb.quantise(hb.draw('waiting', t0), [0.0] * (3 * N)))
print(f'\nstate change working -> waiting: pop with cross-fade {worst}, '
      f'without {max(abs(y - x) for x, y in zip(a0, b0))}  (code steps)')

# ---------------------------------------------------------------- clock jitter
hb.precise.begin()
for spin in (False, True):
    c = hb.precise.Clock(FPS, spin=spin)
    c.now()
    last, gaps, cpu0, n = time.perf_counter(), [], time.process_time(), 0
    start = time.perf_counter()
    while time.perf_counter() - start < 3.0:
        c.wait()
        n += 1
        now = time.perf_counter()
        gaps.append((now - last) * 1000.0)
        last = now
    wall = time.perf_counter() - start
    cpu = (time.process_time() - cpu0) * 100.0 / wall
    body = sorted(g for g in gaps[3:] if g < 2 * 1000 / FPS)
    p = lambda q: body[min(len(body) - 1, int(q * len(body)))]
    # the rate is the honest number: a stall shows as ONE skipped slot (which the
    # clock does not replay), so p95 of the gaps only measures the machine's load
    print(f'frame clock @{FPS} fps spin={spin}: {n / wall:.2f}/s achieved, '
          f'slots skipped {c.late} | in-order gaps p50 {p(0.5):.2f} '
          f'p95 {p(0.95):.2f} ms | {cpu:.1f}% cpu')
