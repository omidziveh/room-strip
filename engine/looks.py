"""One-dimensional looks — pure render functions for the attract loop.

Same contract as `fx.py`: `render(name, age, n)` -> 3n RGB ints, a pure function
of the look's own age. No sockets, no clock, no state, so every look is testable
offline and the attract loop only owns the schedule.

These are *ambient* levels, not screen levels. The strip faces the viewer's eyes 50-60
cm away, so a look here tops out around 30 % of a pixel (LEVEL) and the whole
point is that it can sit there for an hour. Nothing in here encodes information -
that is what desk / bar / ask are for.

Mined from WLED's effect catalogue (174 effects) but written as one-axis functions
with our own numbers, because WLED's 2D effects do not map onto 42 cells.
"""
import math

N = 42
LEVEL = 0.30              # ceiling for any look, before the attract loop's gain
FPS_HINT = 40


def _noise(i, t):
    """Cheap deterministic hash noise in 0..1 — same value on every machine."""
    x = math.sin(i * 12.9898 + t * 78.233) * 43758.5453
    return x - math.floor(x)


def _put(frame, i, rgb, w, n):
    """Additive write of one pixel with weight w (clipped at 255)."""
    if not (0 <= i < n) or w <= 0.0:
        return
    j = i * 3
    for k in range(3):
        v = frame[j + k] + rgb[k] * w
        frame[j + k] = 255 if v > 255 else int(v)


def pacifica(age, n=N):
    """Gentle ocean: two slow waves and a slow hue drift. The calm default."""
    frame = [0] * (3 * n)
    drift = 0.35 * math.sin(age * 0.21)
    for i in range(n):
        p = i / max(1, n - 1)
        w = (0.5 + 0.5 * math.sin(2 * math.pi * (p * 1.5 - age * 0.055)))
        w *= 0.55 + 0.45 * math.sin(2 * math.pi * (p * 3.0 + age * 0.031 + drift))
        v = LEVEL * (0.10 + 0.90 * max(0.0, w) ** 1.6)
        _put(frame, i, (26, 86, 120), v, n)
    return frame


def candle(age, n=N):
    """Per-pixel flicker, warm. Reads as a real flame because no two cells agree."""
    frame = [0] * (3 * n)
    for i in range(n):
        base = 0.55 + 0.45 * math.sin(2 * math.pi * (i / n * 1.2 + age * 0.10))
        f = 0.55 + 0.45 * _noise(i, math.floor(age * 11.0))
        v = LEVEL * base * f
        _put(frame, i, (150, 74, 30), v, n)
    return frame


def sinelon(age, n=N):
    """One dot bouncing end to end with a decaying trail — the eye follows it.

    The head is a *float* position and each neighbouring cell gets fractional
    coverage, because a whole-cell `int(x)` moves the dot in 45-code jumps (the
    same judder the body channel was fixed for); the trail is exponential and only
    ever behind the direction of travel, so the dot reads as moving one way.
    """
    frame = [0] * (3 * n)
    span = 7.0
    phase = 2 * math.pi * age / span
    x = (n - 1) * (0.5 - 0.5 * math.cos(phase))
    direction = 1.0 if math.sin(phase) >= 0 else -1.0
    for i in range(n):
        d = i - x
        front = max(0.0, 1.0 - abs(d))                  # the dot: 2 cells, blended
        behind = math.exp(-max(0.0, -d * direction) * 0.55) if (-d * direction) > 0 else 0.0
        w = min(1.0, front + 0.85 * behind)
        _put(frame, i, (150, 120, 70), LEVEL * w, n)
    return frame


def dissolve(age, n=N):
    """Cells light in a random order, then go out in another. Reads as 'working'."""
    frame = [0] * (3 * n)
    period = 9.0
    p = (age % period) / period
    order = sorted(range(n), key=lambda i: _noise(i, 3.0))
    if p < 0.5:
        lit = int((p / 0.5) * n)
        for rank, i in enumerate(order[:lit]):
            _put(frame, i, (40, 120, 130), LEVEL * (0.35 + 0.65 * rank / max(1, lit)), n)
    else:
        lit = int(((1.0 - p) / 0.5) * n)
        for rank, i in enumerate(order[:lit]):
            _put(frame, i, (40, 120, 130), LEVEL * (0.35 + 0.65 * (1 - rank / max(1, lit))), n)
    return frame


def sunrise(age, n=N):
    """A slow ramp from one end to the other — the only look here about time."""
    frame = [0] * (3 * n)
    period = 24.0
    p = (age % period) / period
    edge = p * (n + 6)
    for i in range(n):
        d = edge - i
        if d <= 0:
            continue
        v = LEVEL * min(1.0, d / 6.0)
        warm = min(1.0, d / (n * 0.7))
        _put(frame, i, (150 + 40 * warm, 82 + 30 * warm, 34), v, n)
    return frame


def sparkle(age, n=N):
    """Sparse twinkles over near-black: alive without drawing the eye."""
    frame = [0] * (3 * n)
    tick = math.floor(age * 6.0)
    for i in range(n):
        f = _noise(i, tick)
        if f > 0.88:
            v = LEVEL * (f - 0.88) / 0.12
            _put(frame, i, (120, 140, 170), v, n)
    return frame


# name -> render fn. Holds are the attract loop's business, not a look's (a look
# must be valid at any age, which is what lets the fade blend into it from zero).
LOOKS = {
    'pacific': pacifica,
    'candle': candle,
    'sinelon': sinelon,
    'dissolve': dissolve,
    'sunrise': sunrise,
    'sparkle': sparkle,
}
DEFAULT_CYCLE = ['pacific', 'sinelon', 'candle', 'sparkle', 'dissolve', 'sunrise']


def render(name, age, n=N):
    fn = LOOKS.get(name)
    return fn(max(0.0, age), n) if fn else [0] * (3 * n)
