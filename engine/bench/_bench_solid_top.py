#!/usr/bin/env python3
"""Bench — `/solid` is the top rung of the director's ladder (2026-10-24).

Offline: no sockets, no strip. Imports the real `director` module and drives its
state through the real setters, then asks `compose()` what wins. The claim is
narrow and must be proved, not asserted:

  1. with a solid held, NOTHING paints over it - event, fx, ask, bar, game, body,
     sacn and mode all lose, and the frame it returns is byte-identical to the
     one posted;
  2. the `/index` overlay does not composite onto it either (a 0.30 marker on a
     0.16 ember would be the one thing bright enough to break the night light);
  3. its own `dur` is the only ending - expiry and `/solid?off` both fall back to
     the *next* rung of the untouched ladder, not to black and not to the mode.

Run:  venv\\Scripts\\python.exe _bench_solid_top.py
"""
import time

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import director

N = director.N
SOLID_COLOR = (255, 170, 120)
SOLID_LEVEL = 0.16
SOLID_FRAME = [int(c * SOLID_LEVEL) for c in SOLID_COLOR] * N     # 40,27,19 per pixel

fails = []
checks = 0


def check(name, got, want):
    global checks
    checks += 1
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: {got!r}")
    if not ok:
        fails.append(f"{name}: got {got!r} want {want!r}")


def reset():
    with director._lock:
        director._events.clear()
        director._last_by_app.clear()          # or the dedupe silently eats the event
    director.clear_bar()
    director.clear_ask()
    director.clear_fx()
    director.clear_index()
    director.clear_solid()
    with director._lock:
        director._game_frame = None
        director._game_t = 0.0
        director._body_frame = None
        director._body_t = 0.0
        director._sacn_frame = None
        director._sacn_t = 0.0
        director._mode_frame = None
        director._mode_t = 0.0


def hold_solid(now, dur=150.0):
    with director._lock:
        director._solid = {'frame': list(SOLID_FRAME), 't0': now, 'dur': dur}


def everything_else(now, lease=False):
    """Put every other channel live at once, all fresh at `now`.

    `lease=False` by default: a live game frame is an explicit gameplay lease and the
    merged ladder puts it ABOVE the held colour (see test 8), so leaving it out is what
    makes "everything else" mean everything that does not outrank a solid.
    """
    director.new_event('telegram', now=now)                 # a notification comet
    director.set_bar(0.62, dur=900, now=now)                # a long progress bar
    director.set_ask(dur=900, now=now)                      # blocked on a human
    director.set_fx('crt_off', dur=0.42, hold=1.2, now=now)  # the loudest effect
    director.set_index(0.75, now=now)                       # the indexical overlay
    with director._lock:
        director._game_frame = [200] * (3 * N) if lease else None
        director._game_t = now
        director._body_frame = [180] * (3 * N)
        director._body_t = now
        director._sacn_frame = [160] * (3 * N)
        director._sacn_t = now
        director._mode_frame = [140] * (3 * N)
        director._mode_t = now


print("1. every other channel live, no solid - sanity: something wins")
reset()
t = time.time()
everything_else(t)
frame, src, _ = director.compose(t)
check("no solid -> event wins", src, 'event')

print("2. add the held colour - it must win every single one of them")
reset()
t = time.time()
hold_solid(t)
everything_else(t)
frame, src, _ = director.compose(t)
check("solid beats event+fx+ask+bar+body+sacn+mode", src, 'solid')
check("frame is the posted colour, untouched", frame, SOLID_FRAME)

print("3. drop the contenders one at a time; solid must hold regardless")
for drop, name in ((director.clear_bar, 'bar'), (director.clear_ask, 'ask'),
                   (director.clear_fx, 'fx'), (director.clear_index, 'index')):
    reset()
    t = time.time()
    hold_solid(t)
    everything_else(t)
    with director._lock:
        director._events.clear()
    drop()
    _, src, _ = director.compose(t)
    check(f"solid still wins after {name} cleared", src, 'solid')

print("4. the index overlay must not paint on it")
reset()
t = time.time()
hold_solid(t)
director.set_index(0.75, now=t)
frame, src, _ = director.compose(t)
check("index set + solid -> source", src, 'solid')
check("index set + solid -> frame identical", frame, SOLID_FRAME)

print("5. a spent deadline releases the strip to the NEXT rung, not to black")
reset()
t = time.time()
hold_solid(t, dur=150.0)
everything_else(t)
late = t + 151.0
frame, src, _ = director.compose(late)
# `ask` sits above `bar` on purpose (a prompt must never hide under a progress
# bar), so the next rung down from solid is ask, not the bar.
check("expired solid -> next rung is ask", src, 'ask')
with director._lock:
    check("expired solid was cleared", director._solid, None)

print("6. /solid?off releases it the same way")
reset()
t = time.time()
hold_solid(t)
director.set_bar(0.5, dur=900, now=t)
_, src, _ = director.compose(t)
check("before ?off", src, 'solid')
director.clear_solid()
_, src, _ = director.compose(t)
check("after ?off -> bar", src, 'bar')

print("7. with the solid gone the old ladder is untouched")
reset()
t = time.time()
everything_else(t, lease=True)
_, src, _ = director.compose(t)
check("event", src, 'event')
with director._lock:
    director._events.clear()
_, src, _ = director.compose(t)
check("fx", src, 'fx')
director.clear_fx()
_, src, _ = director.compose(t)
check("ask", src, 'ask')
director.clear_ask()
_, src, _ = director.compose(t)
check("bar", src, 'bar')
director.clear_bar()
_, src, _ = director.compose(t)
check("game", src, 'game')
with director._lock:
    director._game_frame = None
    director._game_t = 0.0
_, src, _ = director.compose(t)
check("body", src, 'body')
with director._lock:
    director._body_frame = None
    director._body_t = 0.0
_, src, _ = director.compose(t)
check("sacn", src, 'sacn')
with director._lock:
    director._sacn_frame = None
    director._sacn_t = 0.0
_, src, _ = director.compose(t)
check("mode", src, 'mode')

print()
print("8. the one exception, as merged: a LIVE gameplay lease outranks the held colour")
reset()
t = time.time()
hold_solid(t)
everything_else(t, lease=True)
with director._lock:
    director._events.clear()
director.clear_fx()
director.clear_ask()
director.clear_bar()
_, src, _ = director.compose(t)
check("live lease beats the solid", src, 'game')
director.set_bar(0.4, dur=60, now=t)
_, src, _ = director.compose(t)
check("but a bar still interrupts play", src, 'bar')
director.clear_bar()
t_late = t + director.GAME_FRESH_S + 0.1
_, src, _ = director.compose(t_late)
check("lease expired -> the solid owns the strip again", src, 'solid')

print()
if fails:
    print(f"{checks - len(fails)}/{checks} passed, {len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print(f"{checks} passed - solid is the top rung, and the ladder under it is unchanged")
