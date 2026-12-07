"""Millisecond-accurate frame clock for the room-node engines.

`time.sleep()` on Windows rounds up to the current timer resolution, which is
15.625 ms by default. At 25 fps (40 ms/frame) that turns a steady stream into
31/47 ms pairs; at 40-50 fps it is worse than the frame time itself. Anything
animated looks "steppy" because of this, not because of the maths.

`begin()` asks for a 1 ms timer, `Clock` schedules deadlines on perf_counter so
late frames do not accumulate drift, and a late frame drops its debt instead of
firing a catch-up burst (which reads as a stutter, not as smoothness).
"""
import ctypes
import time

_held = False


def begin():
    """Raise the system timer to 1 ms. Safe to call more than once."""
    global _held
    if _held:
        return True
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
        _held = True
    except Exception:
        _held = False
    return _held


def end():
    global _held
    if not _held:
        return
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass
    _held = False


class Clock:
    """Fixed-rate frame clock. `now()` is seconds since the clock started.

    `spin` keeps an optional busy-wait at the tail of the frame. Measured here it
    is not worth it: with a 1 ms timer, `time.sleep` lands within ~0.4 ms
    (p50 20.40 / p95 20.78 for a 20 ms frame), while the busy-wait burns ~6 % of
    a core that this 15 W i7-8550U does not have to spare at 90 % load. Left in
    as an opt-in for a quieter machine.
    """

    def __init__(self, fps, spin=False):
        self.period = 1.0 / float(fps)
        self.t0 = time.perf_counter()
        self.nxt = self.t0
        self.frames = 0
        self.late = 0
        self.spin = spin

    def now(self):
        return time.perf_counter() - self.t0

    def wait(self):
        """Sleep until the next frame is due. Never replays a missed frame."""
        self.frames += 1
        self.nxt += self.period
        now = time.perf_counter()
        slp = self.nxt - now
        if slp < -0.5 * self.period:
            # Missed frame(s) — this box stalls for 30-130 ms under load, and a
            # catch-up burst fires several near-identical packets back to back,
            # i.e. a stutter exactly where the animation should glide. Skip the
            # lost slots and carry on from now.
            self.late += 1
            self.nxt = now + self.period
            return
        if slp > 0:
            if self.spin:
                self._spin(slp)
            else:
                time.sleep(slp)

    def _spin(self, slp):
        if slp > 0.0013:
            time.sleep(slp - 0.0013)
        while time.perf_counter() < self.nxt:
            pass
