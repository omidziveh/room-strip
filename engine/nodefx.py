#!/usr/bin/env python3
"""nodefx.py — the ESP32's own effect catalogue, addressed by name.

The strip used to be driven one way only: the PC renders 126 bytes and UDPs them
40 times a second. That works until the machine is busy — and this i7-8550U loses
the scheduler for 30-130 ms under load, which no renderer can hide. A *time-driven*
look has no business being re-derived on the PC every 25 ms: the ESP32 has its own
clock, and WLED 16.0.1 ships 220 effects that run at the node's own target rate
(measured 42-43 fps with nothing streaming, 2026-10-29).

So a look can now be an ADDRESS instead of a stream: one state object, posted once,
and the node plays it. What the PC still owns is everything *content-driven* — the
screen mirror, the music palette, games, the comet, the progress bar — because none
of that can exist on the node.

    import nodefx
    nodefx.body('working')          # a WLED state object for the Hermes body channel
    nodefx.look('pacific')          # one of the attract looks
    nodefx.notice((0,140,210), 'left')   # a notification comet
    nodefx.HAND_BACK                # what to post before streaming frames again

Every effect id here is read from this node's `GET /json/eff` and never guessed.
`_bench_native.py` checks the ids, the level budget and the dimmer hand-back
offline.

Rules this module encodes, learned the hard way:

* **The master `bri` of a native state IS the realtime master dimmer.** A look that
  is dim on the node dims every later streamed frame too (the night light shipped at
  bri 20 and halved the whole strip after a reboot). So dim looks put their dimming
  in the COLOUR, and anything that hands the strip back to a streaming source must
  post `HAND_BACK` first. That is not optional and it is not a nicety.
* **Levels stay inside the glare budget.** The bar is mounted under the monitor and
  faces the viewer's eyes 50-60 cm away. `LEVEL` here is the same budget `looks.py` uses;
  only the rainbow (his own request) is allowed to leave it.
* **`transition` is the cross-fade you give up by leaving the PC renderer.** WLED
  takes it in 100 ms units; 4 = 0.4 s, which is exactly hermes_body's FADE_S.
"""
import math

N = 42

# ---- effect ids on this node: firmware 16.0.1, 220 effects (verified /json/eff)
FX = {
    'solid': 0,
    'breathe': 2,
    'rainbow': 9,
    'strobe': 23,
    'chase': 28,
    'glitter': 87,
    'sinelon': 92,
    'pacifica': 101,
    'candle': 102,
    'sunrise': 104,
    'fire': 66,
}

# The glare budget for anything that sits there for minutes: the same 0.30 the
# laptop looks use. Named so a later edit can be argued with, not just changed.
LEVEL = 0.30

# Hand the strip back to the realtime stream at full pass-through. See the module
# docstring: a stale master bri is silent, global, and looks exactly like a bug in
# the renderer. `transition: 0` is deliberate - a hand-back is not a look, and a
# ramped one makes the next read-back ambiguous for half a second.
HAND_BACK = {'bri': 255, 'transition': 0}

TRANSITION_BODY = 4      # 0.4 s, matching hermes_body.FADE_S
TRANSITION_LOOK = 20     # 2.0 s, matching attract.FADE_S


def state(fx, col, bri, sx=128, ix=128, pal=0, rev=False,
          transition=0, start=0, stop=N, on=True):
    """A complete WLED state object that makes the NODE render the look.

    `fx` is a name in FX (or a raw int). `bri` is the node master dimmer for this
    state, and because it will still be in force when a realtime stream resumes,
    it is the one field that must be deliberate.
    """
    fx_id = FX[fx] if isinstance(fx, str) else int(fx)
    r, g, b = (max(0, min(255, int(c))) for c in col)
    return {
        'on': bool(on),
        'live': False,            # drop the realtime flag: an effect is not a frame
        'bri': max(0, min(255, int(bri))),
        'transition': max(0, min(65535, int(transition))),
        'mainseg': 0,
        'seg': [{
            'id': 0, 'start': int(start), 'stop': int(stop), 'on': True, 'bri': 255,
            'col': [[r, g, b], [0, 0, 0], [0, 0, 0]],
            'fx': fx_id, 'sx': max(0, min(255, int(sx))), 'ix': max(0, min(255, int(ix))),
            'pal': int(pal), 'rev': bool(rev),
        }],
    }


# ---------------------------------------------------------------- the body channel
# Four states, the same four hermes_body draws: working / waiting / error / idle.
# The numbers mirror `hermes_body.draw()` so the strip does not change character
# when it moves to the node:
#   working  DOT_PEAK 0.58 white-blue travelling dot  -> Sinelon at 150
#   waiting  amber 0.30-0.36 breath                   -> Breathe at 86
#   error    red double flash                         -> Chase (a moving red reads
#                                                        as "attention" without a
#                                                        strobe at 50 cm from the eye)
#   idle     teal 0.02-0.14 breath                    -> Breathe at 38 (the dim one)
BODY = {
    'working': dict(fx='sinelon', col=(170, 215, 255), bri=150, sx=20,
                    transition=TRANSITION_BODY),
    'waiting': dict(fx='breathe', col=(255, 150, 40), bri=86, sx=40,
                    transition=TRANSITION_BODY),
    'error': dict(fx='chase', col=(255, 40, 40), bri=220, sx=200,
                  transition=0),
    'idle': dict(fx='breathe', col=(0, 120, 140), bri=38, sx=40,
                 transition=10),
}
# 'off' is the only body state that is not a look: it is the strip handing itself
# back, with a fade so the return to the mode is not a cut.
BODY_OFF = dict(fx='solid', col=(0, 0, 0), bri=0, transition=TRANSITION_BODY)


def body(name):
    """State name -> a node spec. Unknown names are 'idle', never a crash."""
    if name == 'off':
        return state(**BODY_OFF)
    return state(**BODY.get(name or 'idle', BODY['idle']))


# ------------------------------------------------------------- the attract looks
# Six looks live in looks.py; five have an honest native twin. `dissolve` does not
# (nothing in WLED lights cells in one random order and then clears them in
# another), so it stays in the PC renderer instead of being faked here.
LOOKS = {
    'pacific': dict(fx='pacifica', col=(60, 130, 170), bri=62, sx=110, ix=140,
                    transition=TRANSITION_LOOK),
    'sinelon': dict(fx='sinelon', col=(150, 120, 70), bri=66, sx=20,
                    transition=TRANSITION_LOOK),
    'candle': dict(fx='candle', col=(255, 160, 70), bri=48, sx=70,
                   transition=TRANSITION_LOOK),
    'sparkle': dict(fx='glitter', col=(120, 92, 64), bri=55, sx=90,
                    transition=TRANSITION_LOOK),
    'sunrise': dict(fx='sunrise', col=(255, 150, 60), bri=72, sx=60, pal=13,
                    transition=TRANSITION_LOOK),
}
NATIVE_CYCLE = ['pacific', 'sinelon', 'candle', 'sparkle', 'sunrise']


def look(name):
    return state(**LOOKS[name])


# ------------------------------------------------------------------- gestures
NOTICE_LEVEL = 0.62      # = director.MAXLVL: a notification is a gesture, not a lamp
NOTICE_BRI = int(NOTICE_LEVEL * 255)


def notice(col, side='left'):
    """A notification, played by the node.

    A comet is one bright thing travelling along the axis with a decaying tail —
    which is precisely Sinelon. `rev` sends it in from the other end, so the entry
    side still carries meaning. No fade in or out: an alert must not creep.
    """
    return state('sinelon', col, NOTICE_BRI, sx=30, rev=(side == 'right'),
                 transition=0)


def solid(col, level=1.0):
    """A held colour. The node dims it with `bri`, so the colour stays true."""
    lv = max(0.0, min(1.0, float(level)))
    return state('solid', col, int(round(lv * 255)), transition=0)


def rainbow(speed=0.15, level=1.0):
    """The full-scale scrolling spectrum — the one look outside the glare budget,
    because he asked for exactly that. `speed` is turns/second on our side; WLED's
    Rainbow takes sx, so the mapping is a tuned constant, not physics."""
    sx = int(max(1, min(255, 40 + 400 * float(speed))))
    return state('rainbow', (255, 255, 255), int(round(255 * max(0.02, level))),
                 sx=sx, transition=0)


def is_dark(spec):
    """True when this spec would leave the strip black (used by benches)."""
    return spec is not None and (not spec.get('on') or spec.get('bri', 0) == 0)


def brief(spec, limit=96):
    """One-line description of a spec, for the log and /state."""
    if not isinstance(spec, dict):
        return str(spec)
    if 'seg' not in spec:
        return ','.join(f'{k}={v}' for k, v in sorted(spec.items()))[:limit]
    s = spec['seg'][0]
    name = next((k for k, v in FX.items() if v == s.get('fx')), str(s.get('fx')))
    return (f"{name} bri={spec.get('bri')} col={s['col'][0]} sx={s.get('sx')} "
            f"rev={s.get('rev')} tr={spec.get('transition')}")[:limit]


if __name__ == '__main__':                     # a tiny reporter, not a CLI
    print('body states:')
    for k in list(BODY) + ['off']:
        print(f'  {k:8s} {brief(body(k))}')
    print('attract looks:')
    for k in NATIVE_CYCLE:
        print(f'  {k:8s} {brief(look(k))}')
    print('gestures:')
    print('  notice   ', brief(notice((0, 140, 210), 'left')))
    print('  notice-> ', brief(notice((255, 60, 60), 'right')))
    print('  solid    ', brief(solid((40, 27, 19))))
    print('  rainbow  ', brief(rainbow()))
    print('  handback ', HAND_BACK)
