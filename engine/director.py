#!/usr/bin/env python3
"""Director — the only process that talks to the room strip.

Every mode (screen / dance / game / dino) sends its DRGB frames here, to
127.0.0.1:21325, instead of straight to the ESP32. The director re-emits them to
WLED and can interrupt with short events - notifications today, Hermes state
next. One owner of the socket means no two-sender flicker, and an event never
has to fight a mode for the wire.

Rules it enforces:
  * output never stops, so WLED's 2 s realtime timeout never fires mid-event
  * if no mode is streaming, the strip goes dark instead of freezing on a stale
    frame (that is what `mode off` needs)
  * events are capped in brightness - a white flash 40 cm under the eyes is a
    slap, not a notification

HTTP control, localhost only:
  /pulse?app=telegram[&color=R,G,B][&dur=1.6][&side=left|right]
  /bar?value=0.42[&color=R,G,B][&style=fill|dot][&side=left|right][&dur=60]
  /bar?off
  /fx?name=crt_off[&dur=0.42][&hold=1.2] | /fx?off
  /solid?color=R,G,B[&level=1][&dur=n] | /solid?off
  /ask?on[&color=R,G,B][&dur=900][&label=text] | /ask?off    # blocked on a human
  /index?value=0.42[&color=R,G,B] | /index?on | /index?off    # position = a quantity
  /state

POST /native  {"id":"mode","spec":{...}}     # a mode that posts an ADDRESS, not frames
POST /native  {"id":"body","state":"working"}
POST /native/clear {"id":"mode"}             # else it expires after NATIVE_STALE_S

## Two ways to own the strip (2026-10-29, "let the ESP32 play the effect")

Frames are only one output. The other is an **address**: a WLED state object that the
node plays on its own clock (`nodefx.py`). While a look is native the director sends
*nothing* — no 40 fps stream, so a 130 ms scheduler stall on this laptop cannot make
the strip stutter, because the strip is not waiting for the laptop at all.

It is a *regime*, not a rung, and it is chosen by what is on screen:

  native-eligible   `/solid`, a notification comet, the Hermes body, a mode that
                    posts `/native` (attract, rainbow) — all of them are pure
                    functions of time plus one remembered value
  stream-only       `/fx`, `/ask`, `/bar`, `/index`, gameplay, sACN, the screen
                    mirror, the music palette, any mode that streams frames

**Hysteresis decides the gestures**: a comet is played by the node if the strip is
already in the native regime, and by the PC if a streaming mode owns it. Switching
regimes for a 1.6 s notification would cost two hand-overs and look worse than either.

Two hard rules:
  * leaving the native regime posts `nodefx.HAND_BACK` (`{"bri":255}`) before any
    frame goes out — a native state's master `bri` is ALSO the realtime master
    dimmer, so forgetting it dims the whole strip with no code change;
  * entering it posts a state with `"live": false` in the same request, so the
    effect lands immediately instead of waiting out WLED's 2 s realtime timeout.

Priority: solid* > event > fx > ask > bar > dot(patch) > game > body > native > sacn > mode > black.
(*`/solid` is the top rung, except that a live gameplay lease outranks it.)
`native` is the rung a *mode that computes nothing locally* posts to; it sits above
`sacn` and `mode` because it is what a mode becomes.
`/solid` is the top rung on purpose: a held colour is the strip's *committed*
state (the NS-0004 night light), so nothing may paint over it - not a
notification comet, not an effect, not a progress bar. It carries its own
deadline (`dur`), so a crashed client still releases the strip by itself rather
than owning it forever. If a comet must still be seen while a colour is held,
release the solid first; that is the trade, chosen deliberately.

`/ask` is the "waiting on you" state, and it is deliberately not a notification:
a comet says *something happened*, this says *nothing moves until you answer*, so
it pulses until it is cleared instead of expiring in 1.6 s. Amber at the glare
ceiling, with one slow sweep along the axis so it never looks like a stuck frame.

`/index` is the indexical channel - the one place the strip maps a quantity to
*position* instead of to colour, which is what the ambient-device lineage
(Ambient Orb, and Pousman/Stasko's taxonomy) means by a one-dimensional mapping.
It composites as max() under the frame that won: it can never darken anything and
never steals a pixel from a brighter source, so it is visible exactly where the
strip is dim - idle, off, the quiet parts of a mode. One number, no legend.

`/bar` is the progress channel: one primitive that any caller can use for a
download, a long build, a Pomodoro, or hours-at-the-desk-so-far. The filled
prefix is deliberately dim (BAR_FILL) so a bar running for an hour does not wash
the desk, and the head carries the eye. It is a STATE, not an animation: set it
once, `dur` (default 60 s) expires it, `/bar?off` clears it.

Usage:  python director.py [--out-ip 192.168.43.69] [--out-port 21324]
                           [--in-port 21325] [--http-port 8095] [--no-notify]
"""
import argparse
import json
import math
import os
import queue
import socket
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import precise
import fx
import nodefx
import strip_order

# ------------------------------------------------------------------ defaults
N = 42
# The WLED node's address. Override with STRIP_NODE_IP (env) or --out-ip.
OUT_IP = os.environ.get('STRIP_NODE_IP', '192.168.43.69')
OUT_PORT = 21324
IN_PORT = 21325
BODY_PORT = 21326      # hermes_body.py streams here while its window is fullscreen
from game_channel import (PORT as GAME_PORT, FRESH_S as GAME_FRESH_S,
                          MAX_CHANNEL as GAME_MAX_CHANNEL, RELEASE as GAME_RELEASE)
HTTP_PORT = 8095
# 40 fps, not 25: the body renders at 50 and at equal rates the two loops drift,
# so frames get dropped and repeated in a visible pattern. 40 gives every output
# frame a fresh input frame, and 42 LEDs of DRGB is nothing for the ESP32.
FPS = 40
REV = '2026-12-05-notifdot'    # bump when the director's behaviour changes: the startup
                       # banner is how you prove *which* revision is live
MAXLVL = 0.62          # brightness ceiling for events
STALE_S = 1.0          # no mode frame for this long -> fade to black
EVENT_DEFAULT_DUR = 1.6
DEDUPE_S = 1.2         # same app twice inside this window = one event

# progress bar (/bar): a held state, not an event
BAR_MAXLVL = 0.55      # ceiling for the whole bar, so it never washes the desk
BAR_FILL = 0.50        # filled body relative to the ceiling
BAR_TRACK = 0.045      # unlit remainder: just enough to read the bar's full length
BAR_HEAD = 0.35        # extra at the moving edge, which is what the eye follows
BAR_DEFAULT_DUR = 60.0
BAR_MAX_DUR = 3600.0

# --- sACN (E1.31) input ------------------------------------------------------
# LEDfx / Hyperion / QLC+ send DMX-over-IP; the director listens and treats what
# arrives as one more frame source. It stays the single owner of the strip, so the
# two-sender flicker cannot come back and events/bar/body keep their priority.
# WLED itself is NOT the sACN sink on purpose.
SACN_PORT = 5568
SACN_BIND = '127.0.0.1'    # LEDfx runs on this box; 0.0.0.0 to accept the LAN + multicast
SACN_UNIVERSES = (1,)      # 512 slots each = 170 RGB pixels per universe
SACN_PX_PER_UNIVERSE = 512 // 3
SACN_FRESH_S = 1.0         # no sACN packet for this long -> fall back to the mode
SACN_ACN_ID = b'ASC-E1.17\x00\x00\x00'
BAR_FADE_IN = 0.10     # onset fade, timed from the bar's first frame, not the last
                       # update - a value that keeps changing must not blink
BAR_FADE_OUT = 0.30    # expiry fade, so the hand-back to the mode is not a cut

# --- native regime: post an address, not a stream ------------------------------
NODE_URL = 'http://' + os.environ.get('STRIP_NODE_IP', '192.168.43.69')
NODE_TIMEOUT_S = 3.0    # a node POST happens on a worker thread, never in the loop
NODE_MIN_GAP_S = 0.12   # <= ~8 state posts/s; the ESP32 parses every one of them
NATIVE_STALE_S = 1.5    # a native poster's heartbeat expires after this long
NATIVE_REASSERT_S = 20.0  # re-post the current spec on a slow tick: a node reboot or a
                          # preset tapped on the phone would otherwise stay on the strip
                          # while /state still claims the look is playing
NATIVE_MAX_DUR = 3600.0

# /ask - "blocked on you". The one state that must not look like idle.
ASK_RGB = (255, 150, 40)      # amber, the standard "waiting on a human" colour
ASK_MAXLVL = 0.46             # same glare budget class as the bar ceiling
ASK_BASE = 0.16               # wash floor: the trough must still read across the desk
ASK_SWING = 0.10              # pulse depth
ASK_PERIOD = 1.6              # one breath per 1.6 s - faster than the desk wash
ASK_SWEEP_LEVEL = 0.14        # the travelling edge, so it never reads as frozen
ASK_SWEEP_S = 3.2             # one sweep across the strip
ASK_SWEEP_W = 5.0             # sweep width in cells
ASK_DEFAULT_DUR = 900.0       # a forgotten flag must not pulse all night
ASK_MAX_DUR = 3600.0

# /index - position encodes a quantity (day progress, deadline, anything 0..1)
INDEX_LEVEL = 0.30            # the marker itself: one cell, must read at a glance
INDEX_CAP = 0.34              # per-channel ceiling for the whole overlay
INDEX_TAIL = 0.55             # how much of the level the trailing cells keep

# /fx - one-shot effects (fx.py owns the pixels, this owns the clock)
FX_DEFAULT_HOLD = 1.2  # black held after an effect ends, before the mode returns

# /dot - the notification bleed. A splash of colour that starts at one END of the
# strip and bleeds inward, thinning and fading as it travels, gone by the middle.
# His brief (2026-12-05): "a splash of red blends at left corner and moves and
# fades to the left, fading completely when reaching the middle - like a bleeding
# in the pool. The fading should be mixed with whatever color is playing under the
# notification at the moment."
#
# So it is still a PATCH: it hands the strip back to whatever won below it, and the
# fade is a per-cell BLEND toward that same frame - which is what "mixed with
# whatever colour is playing under it" means literally. Because it is a blend,
# it can never be washed out on a bright look, and because the tail thins cell by
# cell, the eye reads the direction without any arrows.
#
# One rule from the mount (the bar faces his eyes at 50-60 cm): the red is not
# what makes it read, the *arrival* is. That is why the head needs no permission
# to be bright while the tail is under no ceiling either - it dissolves into a
# look already on, so the light budget is the look's, not ours.
DOT_RGB = (255, 40, 30)       # a splash of red; the comet carries WHICH app arrived
DOT_DUR = 1.7                 # the whole bleed, and the same window as a comet
DOT_REACH = 0.48              # the wavefront dies by here as a fraction of the strip.
                              # 0.48 x 41 = cell 20, so with its shoulder the bleed is
                              # gone at cell 21 - the middle, as asked. Do not raise it:
                              # the *last lit cell* is what he sees, not the front.
DOT_HEAD = 0.62               # peak coverage at the entry end, per channel. Same value
                              # as MAXLVL on purpose: the bleed covers up to 17 cells at
                              # once, so it must not be brighter per-cell than a comet's
                              # head or it becomes a wash aimed at his eyes
DOT_SOFTEN = 1.6              # gaussian width of the leading edge, in cells. Never 0:
                              # a hard edge reads as an object sliding, a soft one bleeds
DOT_TAIL = 2.6                # cells of the exponential profile behind the edge
DOT_BLEED = 1.6               # how much faster the leading edge runs than the stain -
                              # this is what *is* the bleeding
DOT_LIFE = 0.7                # life curve (1-p)**DOT_LIFE. 0.7 measured: an exponent
                              # of 1.3 emptied the strip long before it reached the middle
                              # (black from p=0.5), which reads as a flicker, not a bleed
DOT_MAX_DUR = 8.0


def _dot_travel(d, now):
    """Wavefront position in cells (float) and overall 0..1 life at `now`.

    The front decelerates (1-(1-p)^2) while the stain keeps spreading, so the head
    advances fast then settles; both stay inside DOT_REACH*41 by p=1.
    """
    p = (now - d['t0']) / max(1e-6, d['dur'])
    p = max(0.0, min(1.0, p))
    ease = 1.0 - (1.0 - p) ** 2
    return d['reach'] * N * ease**DOT_BLEED, p


# app id substring -> (colour, entry side). Left end is where the eye lands
# first when he is looking at the monitor's centre-left; keep it stable so the
# position itself carries meaning.
APP_STYLE = [
    ('telegram',    (0, 140, 210),  'left'),
    ('discord',     (114, 137, 218), 'left'),
    ('whatsapp',    (37, 211, 102), 'left'),
    ('outlook',     (225, 60, 60),  'right'),
    ('mail',        (225, 60, 60),  'right'),
    ('thunderbird', (225, 60, 60),  'right'),
    ('vscode',      (60, 160, 255), 'right'),
    ('code',        (60, 160, 255), 'right'),
    ('defender',    (255, 70, 70),  'right'),
    ('spotify',     (30, 215, 96),  'left'),
    ('chrome',      (250, 190, 60), 'left'),
    ('edge',        (250, 190, 60), 'left'),
    ('windowsterminal', (60, 235, 95), 'right'),
    ('conhost',     (60, 235, 95),  'right'),
    ('pwsh',        (60, 235, 95),  'right'),
    ('powershell',  (170, 205, 255), 'right'),
    ('terminal',    (170, 205, 255), 'right'),
    ('windows',     (200, 200, 210), 'left'),
]
DEFAULT_STYLE = ((205, 205, 215), 'left')

_lock = threading.Lock()
_mode_frame = None      # list[int] of 3*N, last frame from a mode
_mode_t = 0.0
_body_frame = None      # list[int] of 3*N, last frame from the Hermes body
_body_t = 0.0
_game_frame = None
_game_t = 0.0
BODY_FRESH_S = 0.35     # body wins over the mode while it is streaming (the body
                        # fades itself out over 0.4 s first, so this only decides
                        # how long the hand-back takes after it stops)
_solid = None           # {'frame': [...], 't0': float, 'dur': float|None} - a held colour
_fx = None              # {'name','t0','dur','hold'} - the running effect
_bar = None             # {'value','color','style','side','t0','dur'} - the progress bar
_ask = None             # {'t0','color','label','dur'} - blocked on a human
_index = None           # {'value','color','on','dir','t0','dur'} - position channel
_dot = None             # {'t0','color','dur','side'} - the notification dot
_sacn_frame = None      # list[int] of 3*N assembled from the sACN universes
_sacn_t = 0.0
_native = {}            # id -> {'spec','t0','dur','t'}  a mode that posts an address
_regime = None          # 'stream' | 'native': what the last emitted output was
_node_q = queue.Queue(maxsize=64)   # node POSTs, drained by node_worker
_node_out = None        # NodeOut instance, created in main()
_sacn_slots = {}        # universe -> last slots payload
_events = []            # active comets
_last_source = None     # source that won the last emitted frame; read by /state
_last_by_app = {}
_stats = {'mode_packets': 0, 'body_packets': 0, 'frames_out': 0, 'events': 0, 'notif_seen': 0}


def leaf(app):
    """AUMIDs arrive as '{guid}\\WindowsPowerShell\\v1.0\\powershell.exe'."""
    return (app or 'unknown').replace('/', '\\').rstrip('\\').split('\\')[-1] or app


def style_for(app):
    a = (app or '').lower()
    for key, col, side in APP_STYLE:
        if key in a:
            return col, side
    return DEFAULT_STYLE


def new_event(app, color=None, dur=EVENT_DEFAULT_DUR, side=None, now=None):
    col, dside = style_for(app)
    ev = {
        'app': app,
        'color': color or col,
        'side': side or dside,
        't0': now if now is not None else time.time(),
        'dur': max(0.6, min(4.0, dur)),
    }
    with _lock:
        prev = _last_by_app.get(ev['app'])
        if prev is not None and ev['t0'] - prev < DEDUPE_S:
            return False                      # coalesce bursts
        _last_by_app[ev['app']] = ev['t0']
        _events.append(ev)
        _stats['events'] += 1
        del _events[:-4]                      # never queue more than 4
    return True


def comet(ev, now, n=N):
    """One travelling comet: bright head, decaying tail, soft in/out envelope."""
    t = now - ev['t0']
    p = t / ev['dur']
    if p < 0.0 or p >= 1.0:
        return None
    travel = min(1.0, p / 0.62)
    ease = 1.0 - (1.0 - travel) ** 2
    head = ease * (n - 1)
    d = 1
    if ev['side'] == 'right':
        head = (n - 1) - head
        d = -1
    env = min(1.0, p / 0.08) * min(1.0, max(0.0, (1.0 - p) / 0.35))
    lvl = MAXLVL * env
    r, g, b = ev['color']
    frame = [0] * (3 * n)
    for k in range(-1, 8):
        idx = int(round(head)) + k * d
        if not (0 <= idx < n):
            continue
        w = 1.0 if k == 0 else (0.45 if k == -1 else math.exp(-k * 0.62))
        v = lvl * w
        frame[idx * 3] = int(r * v)
        frame[idx * 3 + 1] = int(g * v)
        frame[idx * 3 + 2] = int(b * v)
    return frame


def clear_solid():
    global _solid
    with _lock:
        _solid = None


def bar_frame(bar, now, n=N):
    """Render the progress bar: dim filled prefix, bright head, faint track.

    Sub-pixel boundary (the last filled pixel gets fractional coverage) and a
    short ease-in, so neither a new value nor a finished one pops. The ease-in is
    timed from the bar's *first* frame (`t_first`), never from the last update:
    the volume shower re-posts on every key step, and an envelope restarted each
    time would hold the bar at near-black for as long as he holds the key. The
    head breathes slightly: a bar that has not moved in a while still looks alive
    instead of looking frozen.
    """
    v = max(0.0, min(1.0, float(bar['value'])))
    t = max(0.0, now - bar['t0'])
    shown = max(0.0, now - bar.get('t_first', bar['t0']))
    env = min(1.0, shown / BAR_FADE_IN)
    if bar['dur']:
        env *= min(1.0, max(0.0, (bar['dur'] - t) / BAR_FADE_OUT))
    lvl = BAR_MAXLVL * env * max(0.1, min(2.0, float(bar.get('gain', 1.0))))
    breath = 1.0 if bar.get('style') == 'dot' else 0.88 + 0.12 * math.sin(
        t * 2 * math.pi / 2.4)
    r, g, b = bar['color']
    frame = [0] * (3 * n)

    if bar.get('style') == 'dot':
        x = v * (n - 1)
        if bar.get('side') == 'right':
            x = (n - 1) - x
        for i in range(max(0, int(x) - 3), min(n, int(x) + 4)):
            w = math.exp(-((i - x) ** 2) / 1.6)
            if w < 0.02:
                continue
            frame[i * 3] = int(r * lvl * w)
            frame[i * 3 + 1] = int(g * lvl * w)
            frame[i * 3 + 2] = int(b * lvl * w)
        return frame

    lit = v * n
    for i in range(n):
        c = max(0.0, min(1.0, lit - i))            # coverage of pixel i
        w = BAR_TRACK + c * (BAR_FILL - BAR_TRACK)
        head = math.exp(-((i + 0.5 - lit) ** 2) / 1.1)
        w += BAR_HEAD * head * min(1.0, c * 2 + head)
        px = i if bar.get('side') != 'right' else (n - 1 - i)
        frame[px * 3] = int(r * lvl * w * breath)
        frame[px * 3 + 1] = int(g * lvl * w * breath)
        frame[px * 3 + 2] = int(b * lvl * w * breath)
    return frame


def set_bar(value, color=(120, 190, 255), style='fill', side='left',
            dur=BAR_DEFAULT_DUR, now=None, gain=1.0):
    global _bar
    v = max(0.0, min(1.0, float(value)))
    dur = None if dur is None else max(0.5, min(BAR_MAX_DUR, float(dur)))
    now = now if now is not None else time.time()
    with _lock:
        prev = _bar
        # a bar that is re-posted while still live keeps its original birth time,
        # so the ease-in runs once per appearance, not once per update
        live = (prev is not None
                and (prev['dur'] is None or now - prev['t0'] <= prev['dur']))
        _bar = {'value': v, 'color': tuple(int(c) for c in color[:3]),
                'style': style if style in ('fill', 'dot') else 'fill',
                'side': side if side in ('left', 'right') else 'left',
                't0': now, 't_first': prev['t_first'] if live else now,
                'dur': dur, 'gain': max(0.1, min(2.0, float(gain)))}
        return _bar


def clear_bar():
    global _bar
    with _lock:
        _bar = None


def set_ask(color=None, dur=ASK_DEFAULT_DUR, label='', now=None):
    """Raise or refresh the 'blocked on you' state.

    Re-posting while it is already up keeps its birth time, so a watcher that
    re-asserts the flag every second does not restart the pulse (the same lesson
    the volume bar taught: an envelope re-zeroed on every update holds near-black).
    """
    global _ask
    now = now if now is not None else time.time()
    dur = None if dur is None else max(1.0, min(ASK_MAX_DUR, float(dur)))
    with _lock:
        live = _ask is not None
        _ask = {'t0': _ask['t0'] if live else now,
                'color': tuple(int(c) for c in (color or ASK_RGB)[:3]),
                'label': (label or '')[:120],
                'dur': dur,
                'raised': now}
        _stats['asks'] = _stats.get('asks', 0) + 1
        return dict(_ask)


def clear_ask():
    global _ask
    with _lock:
        _ask = None


def ask_frame(ask, now, n=N):
    """Amber: a slow breath plus one travelling edge.

    The sweep is what separates 'someone is waiting for an answer' from 'the strip
    is stuck on amber', and it costs one sine. Kept under ASK_MAXLVL because this
    is still light aimed at his eyes - a *persistent* bright state would be worse
    than a notification, not better.
    """
    t = max(0.0, now - ask['t0'])
    pulse = 0.5 + 0.5 * math.sin(2 * math.pi * t / ASK_PERIOD)
    level = ASK_BASE + ASK_SWING * pulse
    env = 1.0
    if ask['dur']:
        left = ask['dur'] - t
        env = min(1.0, max(0.0, left / 1.2)) * min(1.0, t / 0.35)
    head = (t / ASK_SWEEP_S % 1.0) * (n - 1)
    r, g, b = ask['color']
    frame = [0] * (3 * n)
    for i in range(n):
        w = level
        d = abs(i - head)
        if d < ASK_SWEEP_W:
            w += ASK_SWEEP_LEVEL * math.exp(-(d * d) / 6.0)
        w = min(ASK_MAXLVL, w * env)
        frame[i * 3] = int(r * w)
        frame[i * 3 + 1] = int(g * w)
        frame[i * 3 + 2] = int(b * w)
    return frame


def set_index(value=None, color=None, on=None, dur=None, now=None):
    """Position = a quantity. `value` in 0..1; any value update switches it on."""
    global _index
    now = now if now is not None else time.time()
    with _lock:
        prev = _index
        if value is None and prev is not None:
            value = prev['value']
        v = max(0.0, min(1.0, float(value if value is not None else 0.0)))
        if prev is not None and abs(v - prev['value']) > 1e-6:
            direction = 1 if v > prev['value'] else -1
        elif prev is not None:
            direction = prev.get('dir', 1)
        else:
            direction = 1
        _index = {'value': v,
                  'color': tuple(int(c) for c in (color or prev['color'] if prev
                                                  else (60, 120, 160))[:3]),
                  'on': bool(on) if on is not None else True,
                  'dir': direction,
                  't0': now,
                  'dur': None if dur is None else max(1.0, float(dur)),
                  'moved': now if (prev is not None and abs(v - prev['value']) > 1e-6) else
                           (prev['moved'] if prev else now)}
        return dict(_index)


def clear_index():
    global _index
    with _lock:
        _index = None


def index_overlay(frame, idx, now, n=N):
    """Composite the marker as a max(), never a replace.

    Max per channel means the overlay can only ever *add* light where the frame is
    darker than the tick: it cannot punch a hole in a mode's frame, cannot fight a
    comet, and its visibility is exactly the strip's own darkness. The two cells
    behind the direction of travel keep a decaying fraction, so the marker carries
    *which way the number is going*, not just where it is.
    """
    if idx is None or not idx.get('on'):
        return frame
    x = idx['value'] * (n - 1)
    d = 1 if idx.get('dir', 1) >= 0 else -1
    r, g, b = idx['color']
    for i in range(n):
        behind = (i - x) * (-d)                     # >0 = behind the travel direction
        if abs(i - x) < 1.0:
            w = INDEX_LEVEL * (1.0 - abs(i - x) * 0.35)
        elif 0 < behind <= 3.0:
            w = INDEX_LEVEL * INDEX_TAIL ** behind
        else:
            continue
        j = i * 3
        for k, c in enumerate((r, g, b)):
            v = c * w
            if v > INDEX_CAP * 255:
                v = INDEX_CAP * 255
            if frame[j + k] < v:
                frame[j + k] = int(v)
    return frame


def set_dot(color=None, dur=DOT_DUR, side='left', now=None):
    """Fire the notification bleed: a splash at one end that bleeds inward.

    Re-firing while one is still bleeding only extends the deadline, never restarts
    the envelope - a burst of toasts must read as one splash that keeps bleeding,
    not as a strobe (the same lesson as the volume bar).
    """
    global _dot
    now = now if now is not None else time.time()
    dur = max(0.6, min(DOT_MAX_DUR, float(dur)))
    with _lock:
        prev = _dot
        live = prev is not None and now <= prev['until']
        _dot = {'t0': prev['t0'] if live else now,
                'color': tuple(int(c) for c in (color or DOT_RGB)[:3]),
                'side': side if side in ('left', 'right') else 'left',
                'dur': max(dur, prev['dur']) if live else dur,
                'reach': (prev['reach'] if live else DOT_REACH),
                'until': max(prev['until'] if live else 0.0, now + dur)}
        _stats['dots'] = _stats.get('dots', 0) + 1
        return dict(_dot)


def clear_dot():
    global _dot
    with _lock:
        _dot = None


def clear_dot_locked():
    """For callers that already hold `_lock` (/state's lazy expiry)."""
    global _dot
    _dot = None


def _dot_lit(d, now):
    """Overall life of a bleed, 1..0, or None once it is over. Pure, no lock.

    Kept separate from `dot_lit()` because /state calls it while ALREADY holding
    `_lock` - `threading.Lock` is not reentrant, and a second acquire there wedged
    the whole HTTP server (found by _bench_dot.py: /state timed out, not errored).
    """
    if d is None or now < d['t0'] or now > d['until']:
        return None
    _, p = _dot_travel(d, now)
    return (1.0 - p) ** DOT_LIFE


def dot_lit(now):
    with _lock:
        d = _dot
    return _dot_lit(d, now)


def dot_alpha(d, i, now, n=N):
    """Per-cell coverage 0..1 of the bleed at cell `i` (logical order).

    Three things make it read as bleeding rather than as a comet sliding:

    * **no fade-in** - a splash is simply there from frame one, at the end;
    * **the stain spreads while it dims** - the tail's exponential width grows with
      `p`, so the blob gets fuzzier exactly as it gets weaker;
    * **the front outruns the stain and decelerates** - `ease**DOT_BLEED` puts the
      wavefront ahead of the body it drags, which is what a dye does in water.
    """
    if d is None:
        return 0.0
    life = _dot_lit(d, now)
    if not life:
        return 0.0
    x, p = _dot_travel(d, now)
    # Which end is "left"? Settled by looking at the strip (2026-12-05 22:12):
    # drawing at logical n-1 put the splash on the RIGHT of the screen, so his left
    # is logical 0 and the frame is NOT mirrored the way I assumed. Trust his eyes
    # over the comet convention: `comet()` enters a side='left' gesture at n-1, which
    # means the comets' own "left" is his right - a pre-existing mismatch in this
    # engine, left alone here rather than silently re-labelling every comet.
    j = i if d['side'] == 'left' else (n - 1 - i)     # distance from the entry end
    d_in = x - j                                       # >0: this cell is behind the front
    if d_in >= 0.0:
        tail = DOT_TAIL * (1.0 + 1.8 * p)              # the stain spreads as it fades
        w = math.exp(-d_in / tail)
    else:
        w = math.exp(-(d_in * d_in) / (DOT_SOFTEN * DOT_SOFTEN))
    w = max(0.0, min(1.0, w))
    return DOT_HEAD * w * life


def dot_patch(frame, now, n=N):
    """Blend the bleed over the winning frame. A PATCH, never a frame of its own.

    The rungs below pass through untouched except where the bleed covers them, and
    the coverage is an alpha toward the bleed colour - so the bleed *mixes with
    whatever colour is playing underneath*, which is the brief. Blending (rather
    than max()) is also why it survives a full-brightness rainbow.
    """
    with _lock:
        d = dict(_dot) if _dot else None
    if d is None:
        return frame
    if _dot_lit(d, now) is None:
        return frame
    r, g, b = d['color']
    out = list(frame)
    for i in range(n):
        a = dot_alpha(d, i, now, n=n)
        if a <= 0.002:
            continue
        a = min(1.0, a)
        j = i * 3
        for c, target in ((0, r), (1, g), (2, b)):
            out[j + c] = int(round(out[j + c] * (1.0 - a) + target * a))
    return out


def set_fx(name, dur=None, hold=FX_DEFAULT_HOLD, now=None):
    """Start an effect. `dur` 0 means 'use the effect's own duration'."""
    global _fx
    now = now if now is not None else time.time()
    with _lock:
        _fx = {'name': name,
               't0': now,
               'dur': float(fx.DURATION if not dur else dur),
               'hold': max(0.0, min(5.0, float(hold)))}
        _stats['fx'] = _stats.get('fx', 0) + 1
        return dict(_fx)


def clear_fx():
    global _fx
    with _lock:
        _fx = None


# ---------------------------------------------------------------- native regime
# A native channel is a MODE that computes nothing locally: it posts a WLED state
# object and a heartbeat, and the director keeps it on the strip. Several may post
# at once (the body while a native mode runs), so each carries an id and its own
# freshness; the highest-priority live one wins.
NATIVE_PRIO = {'body': 3, 'mode': 1}
NATIVE_DEFAULT_PRIO = 2


def set_native(nid, spec, dur=None, now=None):
    """Post or refresh a native channel. Re-posting keeps its birth time."""
    now = now if now is not None else time.time()
    with _lock:
        prev = _native.get(nid)
        _native[nid] = {
            'spec': spec,
            't0': prev['t0'] if prev else now,
            't': now,
            'dur': None if dur is None else max(0.1, min(NATIVE_MAX_DUR, float(dur))),
        }
        _stats['native_posts'] = _stats.get('native_posts', 0) + 1
        return dict(_native[nid])


def clear_native(nid=None):
    with _lock:
        if nid is None:
            _native.clear()
        else:
            _native.pop(str(nid), None)


def native_pick(now):
    """The highest-priority native channel that is still alive, or None.

    Expiry is by heartbeat (NATIVE_STALE_S) and by the channel's own `dur`, so a
    crashed poster releases the strip by itself instead of leaving a look nothing
    owns - the same self-healing rule as the bar and the night light.
    """
    with _lock:
        dead, best = [], None
        for nid, e in _native.items():
            if (now - e['t']) > NATIVE_STALE_S:
                dead.append(nid)
                continue
            if e['dur'] is not None and (now - e['t0']) > e['dur']:
                dead.append(nid)
                continue
            prio = NATIVE_PRIO.get(nid, NATIVE_DEFAULT_PRIO)
            if best is None or prio > best[0] or (prio == best[0] and e['t'] > best[1]['t']):
                best = (prio, e, nid)
        for nid in dead:
            _native.pop(nid, None)
        if dead:
            _stats['native_expired'] = _stats.get('native_expired', 0) + len(dead)
    if best is None:
        return None
    return {'id': best[2], 'spec': best[1]['spec'], 't0': best[1]['t0'],
            't': best[1]['t'], 'dur': best[1]['dur']}


def native_spec_for(src, now):
    """The node spec for a *frame* source that can be played as an address.

    Only a held colour and a live comet qualify. Called by compose() only while the
    strip is already in the native regime: a notification during a streaming mode
    stays a streamed comet, because switching regimes twice for 1.6 s would cost
    more than the CPU it saves.
    """
    with _lock:
        solid = _solid
    if src == 'solid' and solid is not None:
        return nodefx.solid(tuple(solid['frame'][:3]))
    if src == 'event':
        for e in sorted(_events, key=lambda x: -x['t0']):
            if now - e['t0'] <= e['dur']:
                return nodefx.notice(e['color'], e['side'])
    return None


class NodeOut:
    """Decide, per loop frame, whether the strip needs pixels or an address.

    The dedupe is the whole point: 40 loop iterations a second must produce ONE node
    POST per state change, not forty. `HAND_BACK` goes out only on the transition
    into streaming - posting `bri:255` on every frame would be a network call per
    frame, which is exactly the cost this change removes.
    """

    def __init__(self, post, min_gap=NODE_MIN_GAP_S, now=time.time,
                 reassert=NATIVE_REASSERT_S):
        self.post = post
        self.min_gap = min_gap
        self.reassert = reassert
        self.now = now
        self.sig = None          # signature of what the node is playing right now
        self.name = None         # 'native' | 'stream'
        self.brief = None        # one-line description of the last emission
        self.posted = 0
        self._t = -1e18          # not 0.0: the first emit must never be throttled

    def emit(self, spec, now=None):
        """Feed one composed frame. Returns the action taken (see the call site)."""
        now = self.now() if now is None else now
        if spec is None:
            if self.name != 'stream':
                self.name, self.sig = 'stream', None
                self.brief = 'frames (stream)'
                self.post(nodefx.HAND_BACK)
                self.posted += 1
                _stats['node_handbacks'] = _stats.get('node_handbacks', 0) + 1
                return 'handback'
            return 'stream'
        sig = json.dumps(spec, sort_keys=True)
        if sig == self.sig:
            self.name = 'native'
            if (now - self._t) >= self.reassert:
                # The node's state is not backed up anywhere: a power blip, a reboot
                # or a preset tapped on the phone silently replaces it while
                # /state still claims the look is playing. Re-assert on a slow tick.
                self._t = now
                self.post(spec)
                self.posted += 1
                _stats['node_reasserts'] = _stats.get('node_reasserts', 0) + 1
                return 'post'
            return 'hold'
        if (now - self._t) < self.min_gap:
            return 'throttled'          # sig is not updated: retried next frame
        self.sig, self._t, self.name = sig, now, 'native'
        self.brief = nodefx.brief(spec)
        self.post(spec)
        self.posted += 1
        _stats['node_posts'] = _stats.get('node_posts', 0) + 1
        return 'post'


def _node_emit(obj):
    """Queue a state for the worker thread. The render loop never blocks on HTTP."""
    try:
        _node_q.put_nowait(obj)
    except queue.Full:
        _stats['node_dropped'] = _stats.get('node_dropped', 0) + 1


def _node_state(opener, url):
    """(master bri, seg 0 fx) as the node reports them, or (None, None)."""
    try:
        d = json.loads(opener.open(url + '/json/state', timeout=NODE_TIMEOUT_S).read())
        seg = (d.get('seg') or [{}])[0]
        return d.get('bri'), seg.get('fx')
    except Exception:                                        # noqa: BLE001
        return None, None


def _post_state(opener, url, body):
    opener.open(urllib.request.Request(
        url + '/json/state', data=body,
        headers={'Content-Type': 'application/json'}),
        timeout=NODE_TIMEOUT_S).read()


def _bri_write(opener, url, bri):
    """Set the master dimmer on its own, instantly.

    A spec's `bri` is not dependable in every ordering (measured 2026-10-29: right
    after a `bri` write the state came back with `{"success":true}` and the OLD master
    bri, three times running, while the effect itself landed). A bare `{"bri":N,
    "transition":0}` write measured reliable every time, so the repair uses that and
    leaves the look alone - changing the whole spec again would only restart the
    effect's transition for nothing.
    """
    _post_state(opener, url, json.dumps({'bri': int(bri), 'transition': 0}).encode())


def node_apply(opener, url, obj):
    """POST one state and PROVE the node took it, repairing it if it did not.

    Text-first discipline: WLED answers `{"success":true}` to states it does not
    fully apply, and both failure modes are silent and both look like a bug in the
    renderer later:

      * the effect is refused while realtime is still live -> wait out the 2 s timeout
        and post again;
      * the master `bri` is not taken from the state -> write the dimmer on its own.

    So the whole state is read back, not just the effect: a wrong master dimmer scales
    every later streamed frame, and nothing on the strip would say why.
    """
    body = json.dumps(obj).encode()
    _post_state(opener, url, body)
    want_bri = obj.get('bri')
    want_fx = obj['seg'][0].get('fx') if 'seg' in obj else None
    # read after the state's own transition has finished, or every read is an
    # intermediate value and the repair fires on a spec that was perfectly fine
    wait = min(0.5, 0.12 + 0.1 * float(obj.get('transition') or 0))
    for attempt in range(3):
        time.sleep(wait)
        got_bri, got_fx = _node_state(opener, url)
        if got_bri is None:
            return 'posted (state unreadable)'
        bad_fx = want_fx is not None and got_fx != want_fx
        bad_bri = want_bri is not None and abs(got_bri - want_bri) > 1
        if not bad_fx and not bad_bri:
            return f'ok bri={got_bri} fx={got_fx}'
        print(f'[node] repair {attempt + 1}: bri {got_bri}/{want_bri} '
              f'fx {got_fx}/{want_fx}', flush=True)
        if bad_fx:
            time.sleep(2.2)         # the realtime timeout must lapse first
            _post_state(opener, url, body)
        else:
            _bri_write(opener, url, want_bri)
    got_bri, got_fx = _node_state(opener, url)
    return f'NOT APPLIED bri={got_bri}/{want_bri} fx={got_fx}/{want_fx}'


def node_worker(url=NODE_URL):
    """Drain the queue. Latest wins: an older queued state is already obsolete.

    The work itself is in `node_apply` so a bench can drive it against a fake node.
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        obj = _node_q.get()
        if obj is None:
            return
        while True:                        # latest wins
            try:
                obj = _node_q.get_nowait()
            except queue.Empty:
                break
        try:
            status = node_apply(opener, url, obj)
        except Exception as e:                               # noqa: BLE001
            _stats['node_errors'] = _stats.get('node_errors', 0) + 1
            print(f'[node] POST failed: {type(e).__name__}: {e}', flush=True)
            continue
        print(f'[node] {nodefx.brief(obj)} | {status}', flush=True)
        if 'NOT APPLIED' in status:
            _stats['node_missed'] = _stats.get('node_missed', 0) + 1


def _compose_base(now):
    # `/solid` is the TOP rung of the ladder: a held colour is a committed state
    # (the night light), so nothing - event, fx, bar, body, anything - may paint
    # over it while it is live. Its own `dur` is the only thing that ends it.
    with _lock:
        solid = _solid
        game_now, game_t = _game_frame, _game_t
    # A gameplay lease is an explicit human action, so it outranks the held colour
    # (a night-light left on must not make the strip look dead mid-dive) while still
    # sitting below the gesture channels: a notification, effect, permission prompt
    # or volume bar still interrupts play, and the dive holds as it always has.
    lease = game_now is not None and 0 <= (now - game_t) < GAME_FRESH_S
    if solid is not None and not lease:
        if solid['dur'] and (now - solid['t0']) > solid['dur']:
            clear_solid()
        else:
            return solid['frame'], 'solid'
    for ev in sorted(_events, key=lambda e: -e['t0']):
        if now - ev['t0'] > ev['dur']:
            continue
        f = comet(ev, now)
        if f is not None:
            return f, 'event'
    with _lock:
        bframe, bt = _body_frame, _body_t
        gframe, gt = _game_frame, _game_t
        sframe, st = _sacn_frame, _sacn_t
        bar = _bar
        efx = _fx
        ask = _ask
    if efx is not None:
        aget = now - efx['t0']
        if aget >= efx['dur'] + efx['hold']:
            clear_fx()                    # effect and its black tail are over
        elif aget < efx['dur']:
            return fx.render(efx['name'], aget, N), 'fx'
        else:
            return [0] * (3 * N), 'fx'    # black hold: "and leaving dark"
    if ask is not None:
        if ask['dur'] and (now - ask['t0']) > ask['dur']:
            clear_ask()                   # a forgotten flag must not pulse forever
        else:
            return ask_frame(ask, now), 'ask'
    if bar is not None:
        if bar['dur'] and (now - bar['t0']) > bar['dur']:
            clear_bar()                     # expired: a bar is never unbounded
        else:
            return bar_frame(bar, now), 'bar'   # the dot is hidden by the bar
    if lease:
        return dot_patch(gframe, now), 'game'
    if bframe is not None and (now - bt) < BODY_FRESH_S:
        return dot_patch(bframe, now), 'body'
    if sframe is not None and (now - st) < SACN_FRESH_S:
        return dot_patch(sframe, now), 'sacn'
    with _lock:
        frame, t0 = _mode_frame, _mode_t
    if frame is not None and (now - t0) < STALE_S:
        return dot_patch(frame, now), 'mode'
    return dot_patch([0] * (3 * N), now), 'idle'


def compose(now):
    """The winning frame OR the winning node address, plus the indexical overlay.

    Returns `(frame, source, spec)`: exactly one of `frame` and `spec` is set.
    `frame` is 3*N ints to stream; `spec` is a WLED state object the node plays by
    itself; both are None never (an idle strip is a black frame, not silence).

    The `native` rung is applied here rather than in `_compose_base` because it does
    not produce a frame at all: it takes over exactly where `sacn` and `mode` would
    have won, and yields to everything above them.

    The overlay is skipped for `event`, `fx` and `solid` on purpose: the first two
    are gestures with a beginning and an end, and a permanent marker sitting inside
    a comet would read as part of the notification; `solid` is the top rung, so a
    held colour takes no overlay either - nothing paints on it. Everything else gets
    the tick, and because the overlay is a max() it only ever appears where that
    source is already dark.
    """
    frame, src = _compose_base(now)
    spec = None
    if src in ('sacn', 'mode', 'idle'):
        nat = native_pick(now)
        if nat is not None:
            frame, src, spec = None, 'native', nat['spec']
    if src in ('solid', 'event') and _regime == 'native':
        # hysteresis: already playing on the node, so keep the gesture on the node
        s = native_spec_for(src, now)
        if s is not None:
            frame, spec = None, s
    if frame is not None:
        with _lock:
            idx = dict(_index) if _index else None
        if idx is not None and src not in ('event', 'fx', 'game', 'solid'):
            frame = index_overlay(frame, idx, now)
    return frame, src, spec


# ------------------------------------------------------------------ receivers
def accept_game_packet(data, now=None):
    """Only complete, comfort-capped DRGB frames can acquire the game channel."""
    global _game_frame, _game_t
    if data == GAME_RELEASE:
        with _lock:
            _game_frame = None
            _game_t = 0.0
            _stats['game_releases'] = _stats.get('game_releases', 0) + 1
        return True
    if len(data) != 2 + 3 * N or data[:2] != bytes((2, 2)):
        return False
    if max(data[2:], default=0) > GAME_MAX_CHANNEL:
        return False
    with _lock:
        _game_frame = list(data[2:])
        _game_t = time.time() if now is None else now
        _stats['game_packets'] = _stats.get('game_packets', 0) + 1
    return True


def game_receiver(sock):
    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except socket.timeout:
            continue
        except OSError:
            return
        accept_game_packet(data)


def mode_receiver(sock):
    global _mode_frame, _mode_t
    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except OSError:
            time.sleep(0.05)
            continue
        if len(data) >= 2 and data[0] == 2 and data[1] == 2:
            px = list(data[2:])
            if len(px) >= 3 * N:
                with _lock:
                    _mode_frame = px[:3 * N]
                    _mode_t = time.time()
                    _stats['mode_packets'] += 1


ACN_VEC_ROOT_DATA = b'\x00\x00\x00\x04'
ACN_VEC_FRAMING_DATA = b'\x00\x00\x00\x02'


def parse_sacn(data):
    """Decode an E1.31 data packet -> (universe, slots bytes) or None.

    Layout is fixed by ANSI E1.31: 126 bytes of header, then a null start code and
    up to 512 slots. A packet that is not dimmer-level data (wrong root/framing
    vector, non-zero start code) is ignored rather than half-understood — that is
    how per-address-priority (0xDD) and sync packets stay out of the pixels.
    """
    if len(data) < 127 or data[0:2] != b'\x00\x10' or data[4:16] != SACN_ACN_ID:
        return None
    if data[18:22] != ACN_VEC_ROOT_DATA or data[40:44] != ACN_VEC_FRAMING_DATA:
        return None
    if data[117] != 0x02 or data[125] != 0x00:
        return None
    universe = (data[113] << 8) | data[114]
    count = (data[123] << 8) | data[124]
    if count < 2:
        return None
    return universe, bytes(data[126:126 + min(count - 1, 512)])


def sacn_receiver(sock, universes):
    global _sacn_frame, _sacn_t
    while True:
        try:
            data, _addr = sock.recvfrom(2048)
        except OSError:
            time.sleep(0.05)
            continue
        parsed = parse_sacn(data)
        if parsed is None:
            continue
        universe, slots = parsed
        if universe not in universes:
            continue
        _stats['sacn_packets'] = _stats.get('sacn_packets', 0) + 1
        _sacn_slots[universe] = slots
        frame = [0] * (3 * N)
        for idx, u in enumerate(universes):
            payload = _sacn_slots.get(u)
            if not payload:
                continue
            base = idx * SACN_PX_PER_UNIVERSE
            for i in range(min(SACN_PX_PER_UNIVERSE, N - base)):
                j = 3 * i
                if j + 2 >= len(payload):
                    break
                k = 3 * (base + i)
                frame[k] = payload[j]
                frame[k + 1] = payload[j + 1]
                frame[k + 2] = payload[j + 2]
        with _lock:
            _sacn_frame = frame
            _sacn_t = time.time()


def body_receiver(sock):
    global _body_frame, _body_t
    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except OSError:
            time.sleep(0.05)
            continue
        if len(data) >= 2 and data[0] == 2 and data[1] == 2:
            px = list(data[2:])
            if len(px) >= 3 * N:
                with _lock:
                    _body_frame = px[:3 * N]
                    _body_t = time.time()
                    _stats['body_packets'] += 1


def notif_watcher(db_path, enabled):
    """Poll the Windows notification store; fire a comet per new toast."""
    con = None
    last = None
    while enabled:
        try:
            if con is None:
                con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=1.0)
                row = con.execute(
                    'select max(ArrivalTime) from Notification').fetchone()
                if last is None:                 # don't replay history at boot
                    last = row[0] or 0
            row = con.execute(
                'select n.ArrivalTime, h.PrimaryId, n.Payload '
                'from Notification n left join NotificationHandler h '
                'on h.RecordId = n.HandlerId '
                'order by n.ArrivalTime desc limit 1').fetchone()
        except sqlite3.Error as e:
            print(f'[notif] {type(e).__name__}: {e}', flush=True)
            con = None
            time.sleep(5)
            continue
        if row and last is not None and row[0] > last:
            last = row[0]
            app = row[1] or 'unknown'
            _stats['notif_seen'] += 1
            # The BLEED *is* the notification animation now (his ask: "move the
            # notification animation to something else"). It must not also fire a
            # comet: `event` sits ABOVE `dot`, so a comet would hide the bleed for
            # its whole 1.7 s life. /pulse is still there for anyone who wants a
            # comet deliberately.
            set_dot()
            print(f'[notif] {leaf(app)!r} -> bleed', flush=True)
        time.sleep(1.2)


# ---------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- native regime: POST /native  {"id","spec"|"state","dur"} -----------
    def _read_json(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n <= 0 or n > 65536:
                return {}
            return json.loads(self.rfile.read(n).decode('utf-8') or '{}')
        except (ValueError, OSError):
            return None

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        d = self._read_json()
        if d is None or not isinstance(d, dict):
            return self._json({'err': 'bad json body'})
        if u.path == '/native/clear':
            clear_native(d.get('id'))
            return self._json({'ok': True, 'cleared': d.get('id') or 'all'})
        if u.path != '/native':
            return self._json({'err': 'unknown path'})
        nid = str(d.get('id') or 'mode')[:24]
        spec = d.get('spec')
        if spec is None and d.get('state') is not None:
            # The body channel posts a NAME, not a spec: the mapping from "what the
            # agent is doing" to "which node effect" belongs with the node owner, so
            # an older hermes_body still lands the right look.
            name = str(d['state'])
            if nid == 'body':
                spec = nodefx.body(name)
            elif name in nodefx.LOOKS:
                spec = nodefx.look(name)
        if not isinstance(spec, dict) or 'seg' not in spec:
            return self._json({'err': 'need "spec" (a WLED state object) '
                                      'or "state" (body/look name)'})
        e = set_native(nid, spec, dur=d.get('dur'))
        return self._json({'ok': True, 'id': nid, 'spec': nodefx.brief(spec),
                           'dur': e['dur'], 'out': _regime})

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        # keep_blank_values: '?off' and '?on' are flags with no argument, and the
        # default parser drops them, which silently turned /ask?off into a raise
        q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
        if u.path == '/pulse':
            app = (q.get('app') or ['hermes'])[0]
            color = None
            if q.get('color'):
                try:
                    color = tuple(int(x) for x in q['color'][0].split(','))
                except ValueError:
                    color = None
            dur = float((q.get('dur') or [EVENT_DEFAULT_DUR])[0])
            side = (q.get('side') or [None])[0]
            ok = new_event(app, color=color, dur=dur, side=side)
            return self._json({'ok': ok, 'app': app})
        if u.path == '/dot':
            if q.get('off'):
                clear_dot()
                return self._json({'ok': True, 'dot': None})
            color = None
            if q.get('color'):
                try:
                    color = tuple(int(x) for x in q['color'][0].split(','))
                except ValueError:
                    color = None
            try:
                dur = float((q.get('dur') or [DOT_DUR])[0])
            except ValueError:
                return self._json({'err': 'bad dur'})
            d = set_dot(color=color, dur=dur, side=(q.get('side') or ['left'])[0])
            return self._json({'ok': True, 'color': list(d['color']),
                               'side': d['side'], 'dur': d['dur']})
        if u.path == '/solid':
            global _solid
            if q.get('off'):
                with _lock:
                    _solid = None
                return self._json({'ok': True, 'solid': None})
            try:
                color = [int(x) for x in (q.get('color') or ['255,255,255'])[0].split(',')]
                level = float((q.get('level') or ['1'])[0])
            except ValueError:
                return self._json({'err': 'bad color/level'})
            color = [max(0, min(255, int(c * level))) for c in (color + [0, 0, 0])[:3]]
            dur = float(q['dur'][0]) if q.get('dur') else None
            with _lock:
                _solid = {'frame': color * N, 't0': time.time(), 'dur': dur}
            return self._json({'ok': True, 'color': color, 'level': level, 'dur': dur})
        if u.path == '/bar':
            if q.get('off'):
                clear_bar()
                return self._json({'ok': True, 'bar': None})
            try:
                v = float((q.get('value') or q.get('pct') or ['0'])[0])
                if v > 1.0:                     # accept 0-100 as well as 0-1
                    v /= 100.0
                color = [int(x) for x in (q.get('color') or ['120,190,255'])[0].split(',')]
                dur = float((q.get('dur') or [BAR_DEFAULT_DUR])[0])
                gain = float((q.get('gain') or [1.0])[0])
            except ValueError:
                return self._json({'err': 'bad value/color/dur'})
            bar = set_bar(v, color=color,
                          style=(q.get('style') or ['fill'])[0],
                          side=(q.get('side') or ['left'])[0], dur=dur,
                          gain=gain)
            with _lock:
                _stats['bars'] = _stats.get('bars', 0) + 1
            return self._json({'ok': True, 'value': bar['value'],
                               'style': bar['style'], 'side': bar['side'],
                               'dur': bar['dur']})
        if u.path == '/fx':
            if q.get('off'):
                clear_fx()
                return self._json({'ok': True, 'fx': None})
            name = (q.get('name') or q.get('n') or ['crt_off'])[0]
            if name not in fx.EFFECTS:
                return self._json({'err': 'unknown effect',
                                   'known': sorted(fx.EFFECTS)})
            dur = float(q['dur'][0]) if q.get('dur') else None
            hold = float((q.get('hold') or [FX_DEFAULT_HOLD])[0])
            e = set_fx(name, dur=dur, hold=hold)
            return self._json({'ok': True, 'fx': e})
        if u.path == '/ask':
            if q.get('off'):
                clear_ask()
                return self._json({'ok': True, 'ask': None})
            color = None
            if q.get('color'):
                try:
                    color = tuple(int(x) for x in q['color'][0].split(','))
                except ValueError:
                    color = None
            try:
                dur = float((q.get('dur') or [ASK_DEFAULT_DUR])[0])
            except ValueError:
                return self._json({'err': 'bad dur'})
            # dur=0 means "until I clear it" - the honest choice for a real blocker
            a = set_ask(color=color, dur=None if dur <= 0 else dur,
                        label=(q.get('label') or [''])[0])
            return self._json({'ok': True, 'ask': {'label': a['label'], 'dur': a['dur'],
                                                   'color': list(a['color']),
                                                   'age_ms': 0}})
        if u.path == '/index':
            if q.get('off'):
                clear_index()
                return self._json({'ok': True, 'index': None})
            color = None
            if q.get('color'):
                try:
                    color = tuple(int(x) for x in q['color'][0].split(','))
                except ValueError:
                    color = None
            value = None
            raw = (q.get('value') or q.get('pct') or [None])[0]
            if raw is not None:
                try:
                    value = float(raw)
                    if value > 1.0:
                        value /= 100.0
                except ValueError:
                    return self._json({'err': 'bad value'})
            on = True
            if (q.get('on') or ['1'])[0].lower() in ('0', 'false', 'no', 'off'):
                on = False
            idx = set_index(value=value, color=color, on=on)
            return self._json({'ok': True, 'index': {'value': idx['value'],
                                                     'on': idx['on'],
                                                     'dir': idx['dir'],
                                                     'color': list(idx['color'])}})
        if u.path == '/state':
            now = time.time()
            with _lock:
                age = None if _mode_t == 0 else round((now - _mode_t) * 1000)
                bar = dict(_bar) if _bar else None
                ask = dict(_ask) if _ask else None
                index = dict(_index) if _index else None
                if _dot is not None and now >= _dot['until']:
                    clear_dot_locked()          # a dot is never unbounded either
                dot = dict(_dot) if _dot else None
                payload = {
                    'fps': FPS,
                    'rev': REV,
                    'game_active': bool(_game_frame is not None and 0 <= now - _game_t < GAME_FRESH_S),
                    'game_packet_age_ms': None if not _game_t else round((now - _game_t) * 1000),
                    'source': _last_source,      # which channel won the last emitted frame
                    'mode_packet_age_ms': age,
                    'sacn': {'age_ms': None if not _sacn_t else round((now - _sacn_t) * 1000),
                             'packets': _stats.get('sacn_packets', 0)},
                    'ask': None if not ask else {
                        'label': ask['label'], 'dur': ask['dur'],
                        'color': list(ask['color']),
                        'age_ms': int((now - ask['t0']) * 1000)},
                    'index': None if not index else {
                        'value': round(index['value'], 4), 'on': index['on'],
                        'dir': index['dir'],
                        'age_ms': int((now - index['t0']) * 1000)},
                    'bar': None if not bar else {
                        'value': bar['value'], 'style': bar['style'],
                        'side': bar['side'], 'dur': bar['dur'],
                        'gain': round(bar.get('gain', 1.0), 2),
                        'age_ms': int((now - bar['t0']) * 1000)},
                    'fx': None if not _fx else {
                        'name': _fx['name'], 'dur': _fx['dur'],
                        'hold': _fx['hold'],
                        'age_ms': int((now - _fx['t0']) * 1000)},
                    'dot': None if not dot else {
                        'color': list(dot['color']), 'side': dot['side'],
                        'dur': dot['dur'],
                        'lit': round(_dot_lit(dot, now) or 0.0, 2),
                        'age_ms': int((now - dot['t0']) * 1000),
                        # a native look has no frame to patch: the node draws on its
                        # own, and WLED's segments partition rather than layer
                        'visible': _regime != 'native'},
                    'active_events': [
                        {'app': e['app'], 'age_ms': int((now - e['t0']) * 1000),
                         'dur': e['dur']} for e in _events if now - e['t0'] <= e['dur']],
                    'out': _regime,              # 'stream' | 'native' | None
                    'node': {
                        'playing': _node_out.brief if _node_out else None,
                        'posted': _node_out.posted if _node_out else 0,
                    },
                    'native': {nid: {'age_ms': int((now - e['t']) * 1000),
                                     'dur': e['dur'],
                                     'spec': nodefx.brief(e['spec'])}
                               for nid, e in _native.items()},
                    'stats': dict(_stats),
                }
            return self._json(payload)
        if u.path == '/quit':
            self._json({'ok': True})
            threading.Timer(0.2, lambda: os._exit(0)).start()
            return
        return self._json({'err': 'unknown path'})


def main():
    global _last_source, _node_out, _regime
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-ip', default=OUT_IP)
    ap.add_argument('--out-port', type=int, default=OUT_PORT)
    ap.add_argument('--in-port', type=int, default=IN_PORT)
    ap.add_argument('--body-port', type=int, default=BODY_PORT)
    ap.add_argument('--game-port', type=int, default=GAME_PORT)
    ap.add_argument('--http-port', type=int, default=HTTP_PORT)
    ap.add_argument('--no-notify', action='store_true')
    ap.add_argument('--node-url', default=NODE_URL,
                    help='WLED node that plays native states (attract/rainbow/body)')
    ap.add_argument('--no-native', action='store_true',
                    help='stream only: ignore every native poster')
    ap.add_argument('--no-sacn', action='store_true', help='do not listen for E1.31')
    ap.add_argument('--sacn-port', type=int, default=SACN_PORT)
    ap.add_argument('--sacn-bind', default=SACN_BIND)
    ap.add_argument('--sacn-universes', default=','.join(str(u) for u in SACN_UNIVERSES))
    args = ap.parse_args()

    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx.bind(('127.0.0.1', args.in_port))
    rx.settimeout(0.5)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    threading.Thread(target=mode_receiver, args=(rx,), daemon=True).start()

    bx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    bx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    bx.bind(('127.0.0.1', args.body_port))
    bx.settimeout(0.5)
    threading.Thread(target=body_receiver, args=(bx,), daemon=True).start()

    gx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    gx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    gx.bind(('127.0.0.1', args.game_port))
    gx.settimeout(0.5)
    threading.Thread(target=game_receiver, args=(gx,), daemon=True).start()

    universes = tuple(int(u) for u in args.sacn_universes.split(',') if u.strip())
    if not args.no_sacn and universes:
        try:
            sx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sx.bind((args.sacn_bind, args.sacn_port))
            sx.settimeout(0.5)
            if args.sacn_bind in ('0.0.0.0', ''):     # LAN: also take the multicast groups
                for u in universes:
                    mreq = (socket.inet_aton(f'239.255.{(u >> 8) & 0xFF}.{u & 0xFF}')
                            + socket.inet_aton('0.0.0.0'))
                    try:
                        sx.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                    except OSError as e:
                        print(f'[sacn] multicast join u{u} failed: {e}', flush=True)
            threading.Thread(target=sacn_receiver, args=(sx, universes),
                             daemon=True).start()
            print(f'[sacn] E1.31 listening on {args.sacn_bind}:{args.sacn_port} '
                  f'universe {list(universes)}', flush=True)
        except OSError as e:
            print(f'[sacn] disabled: {e}', flush=True)

    if not args.no_notify:
        db = os.path.join(os.environ.get('LOCALAPPDATA', ''),
                          'Microsoft', 'Windows', 'Notifications', 'wpndatabase.db')
        if os.path.exists(db):
            threading.Thread(target=notif_watcher, args=(db, True), daemon=True).start()
        else:
            print('[notif] no wpndatabase.db - running without it', flush=True)

    srv = ThreadingHTTPServer(('127.0.0.1', args.http_port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    if not args.no_native:
        _node_out = NodeOut(_node_emit)
        threading.Thread(target=node_worker, args=(args.node_url,), daemon=True).start()

    print(f'director: in 127.0.0.1:{args.in_port} (mode) + {args.body_port} (body) + {args.game_port} (game) '
          f'-> out {args.out_ip}:{args.out_port} | {FPS} fps | rev {REV} '
          f'| native {"OFF" if args.no_native else args.node_url} '
          f'| ask+index on '
          f'| dot on '
          f'| http://127.0.0.1:{args.http_port}', flush=True)

    precise.begin()
    clock = precise.Clock(FPS)
    while True:
        now = time.time()
        frame, _src, spec = compose(now)
        _last_source = _src
        if _node_out is None:
            if spec is not None:            # native disabled: this look cannot be shown
                frame, spec = [0] * (3 * N), None
        else:
            act = _node_out.emit(spec, now)
            if act in ('post', 'hold'):
                _regime = 'native'
            elif act in ('stream', 'handback'):
                _regime = 'stream'          # 'throttled': retried next frame, same regime
        if spec is None and frame is not None:
            try:
                tx.sendto(bytes([2, 2]) + bytes(strip_order.order(frame)),
                          (args.out_ip, args.out_port))
                _stats['frames_out'] += 1
            except OSError:
                pass
        clock.wait()


if __name__ == '__main__':
    main()
