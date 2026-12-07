"""One-shot effects for the director's `/fx` channel.

An effect is a pure function of its age: `render(name, age, n)` -> 3n RGB ints.
The director holds the state (start time, duration, black hold) and asks here for
pixels, so an effect can never drift from the clock and every effect is testable
without a strip or a socket.

`crt_off` - the old-TV turn-off, on one axis. The raster is full width at first,
then collapses to the middle; the band brightens as it narrows and its two edges
carry the glow, the way a dying CRT's line does, and the last ember fades out.
After `dur` the director holds black for `hold` seconds, which is what makes the
gesture read as "off" instead of "back to the mode immediately".
"""
import math

N = 42
PHOSPHOR = (205, 228, 255)     # a cool white-blue: what a CRT's line actually looks like
DURATION = 0.42                # collapse speed; he asked for "fast"
HOLD = 1.2                     # black after the collapse, before the mode returns


def crt_off(age, n=N, dur=DURATION):
    p = 0.0 if dur <= 0 else max(0.0, min(1.0, age / dur))
    frame = [0] * (3 * n)
    if p >= 1.0:
        return frame
    half = (n / 2 - 0.5) * (1.0 - p) ** 1.5      # half-width in LEDs, accelerating
    centre = (n - 1) / 2.0
    swell = 0.35 + 0.55 * min(1.0, p / 0.55)     # brighter as it narrows
    if p > 0.82:                                 # the ember dies
        swell *= max(0.0, 1.0 - (p - 0.82) / 0.18)
    for i in range(n):
        d = abs(i - centre)
        if d > half + 0.5:
            continue
        cov = max(0.0, min(1.0, half + 0.5 - d))     # sub-pixel edge coverage
        edge = 0.0
        if half < n / 2 - 0.6:                       # the collapsing edges glow
            edge = math.exp(-((d - half) ** 2) / 1.6)
        v = min(1.0, swell * cov * (0.85 + 0.9 * edge))
        frame[i * 3] = int(PHOSPHOR[0] * v)
        frame[i * 3 + 1] = int(PHOSPHOR[1] * v)
        frame[i * 3 + 2] = int(PHOSPHOR[2] * v)
    return frame


EFFECTS = {'crt_off': crt_off}


def render(name, age, n=N):
    fn = EFFECTS.get(name)
    return fn(age, n) if fn else [0] * (3 * n)
