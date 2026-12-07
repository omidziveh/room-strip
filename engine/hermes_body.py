#!/usr/bin/env python3
"""Hermes body — the strip shows what I'm doing, but only while I own the screen.

Active when the Hermes window is the foreground window AND fills a whole monitor
(maximised counts: Windows 11 reports -8,-8 + 16 px, so the test is coverage, not
an exact rect). While active it streams its own frames to the director's body
port; while it is not, it sends nothing at all, and the director's freshness rule
hands the strip back to whatever mode was running. No mode restart, no state to
restore.

State comes from a file the `room_strip_body` plugin writes at turn boundaries:
  working  I am mid-turn            -> travelling dot, cool
  waiting  the turn ended, you talk -> dim amber hold, slow breath
  error    the turn failed          -> soft double flash, then a dim red hold
  idle     no recent activity       -> teal breath

Smoothness — why each piece is here (2026-10-22, "the heartbeat is not smooth
enough"). Four separate things made it step, and none of them was the shape of
the wave:
  1. `time.sleep` at the default 15.625 ms timer resolution, so frame intervals
     jumped 31/47 ms. Fixed by precise.Clock (1 ms timer, perf_counter deadlines).
  2. Rendering in integer pixels: `int(head)` moved the comet in whole-LED jumps.
     Fixed by sub-pixel rendering — the head is a float and every LED's weight is
     continuous, so brightness cross-fades as the head passes over it.
  3. 8-bit truncation at low brightness. The idle breath sweeps only ~6 code
     levels over 5 s, so it climbed in visible clicks — and green and blue
     stepped at different moments, so the hue wobbled too. Fixed by temporal
     dithering: a per-channel error-feedback (sigma-delta) residual carries the
     fraction into the next frame, giving 50 Hz sub-LSB steps.
  4. Hard cuts on state change and on window activation. Fixed by a smoothstep
     cross-fade from the last emitted frame, including a fade to black when the
     window loses focus, so the hand-over to the mode is not a pop.

FPS is deliberately above the director's (50 vs 40): two free-running equal-rate
loops drift against each other, so the director alternately dropped and repeated
body frames — a judder no prettier maths can hide.

2026-10-22, second pass — the strip is mounted now and its geometry is known, so
the output stage grew two more stages (`blur`, then `emit`):

  5. Spatial grain. The bar sits in a diffuser + profile under the bottom bezel of
     a 32" monitor, aimed at the viewer's face ~60 cm away: 42 LEDs over 70 cm is a
     16.67 mm pitch that subtends 1.59 deg, so the eye resolves every emitter. The
     head used to be a single gaussian of sigma 0.95 px — a 2-LED blob — and no
     amount of temporal smoothing hides a lump you can point at. Fixed by
     convolving the whole field with a wider gaussian (sigma 1.6 px, reflected
     edges) so neighbouring LEDs overlap the way the diffuser blurs real light.
  6. Dark-end resolution, behind switches because it is a trade, not a free win:
     `gamma` > 1 reads the drawn values as linear light and re-encodes them, which
     hands the dark end more code levels (that is where an 8-bit ramp bands) at
     the cost of a brighter low end; `gain` is the master dimmer that pays for it.
     Both default to 1.0 — the look above is untouched until a value is measured
     on the actual bar.

`calib.json` next to this file (`{"gain": .., "gamma": .., "sigma": ..}`) is read
live every 0.5 s, so the tuning can be changed against the real strip without
restarting the renderer; the CLI flags only set the startup defaults.

## `--native`: post a state, let the ESP32 draw it (2026-10-29)

All of the above assumes the laptop is the only thing that can render. For four
states that are pure functions of time, that is waste: the strip stuttered exactly
while Hermes was *working*, because Hermes working is what loads the CPU. With
`--native` this process sends no frames at all. Once per heartbeat it posts

    POST http://127.0.0.1:8095/native  {"id":"body","state":"working"}

and the director maps the state to a node effect (`nodefx.body`) that the ESP32
plays on its own clock. `leds.fps` at the node is then the node's rate (42-43), not
the laptop's, so a 130 ms scheduler stall cannot show.

What it gives up, exactly: sub-pixel motion, sigma-delta dithering, the spatial blur
and the cross-fade from the last emitted frame. WLED's own `transition` covers the
state change (0.4 s), and the hand-back to a mode is a cut rather than a fade —
except on leaving, where an `off` state with `dur` 0.45 s lets the node fade itself
out before the director resumes the mode.
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import socket
import sys
import time
import urllib.request

import precise

N = 42
FPS = 50              # body render/send rate; keep above the director's FPS
COVER = 0.95          # window must cover this share of a monitor to count
STATE_STALE_S = 300   # no plugin update for this long -> idle
WAIT_DECAY_S = 90     # amber "your turn" hold decays to the idle breath after this
CHECK_S = 0.2         # foreground/state poll interval
FADE_S = 0.40         # cross-fade on state change, and fade-out on losing focus

COL_IDLE = (0, 120, 140)
COL_WORK = (170, 215, 255)
COL_WAIT = (255, 150, 40)
COL_ERR = (255, 40, 40)

DOT_SPEED = 11.0      # px/s
DOT_TAIL = 1.8        # px, exponential decay behind the head
DOT_SPREAD = 0.95     # px, gaussian falloff ahead of the head
DOT_PEAK = 0.58

# ---- native mode (--native): one POST per heartbeat, no frames -----------------
DIRECTOR = 'http://127.0.0.1:8095'
HEARTBEAT_S = 0.5     # director expires a native channel after NATIVE_STALE_S 1.5
OFF_FADE_S = 0.45     # let the node fade itself out before the mode resumes
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# ---- output stage defaults (calib.json and the CLI both override these) ------
HERE = os.path.dirname(os.path.abspath(__file__))
CALIB_PATH = os.path.join(HERE, 'calib.json')
CALIB_S = 0.5         # calib.json poll interval
DEF_GAIN = 1.0        # master dimmer, applied before the gamma encode
DEF_GAMMA = 1.0       # 1.0 = drawn values are display codes (unchanged look)
DEF_SIGMA = 1.6       # px; spatial blur width. 0 disables the convolution
BLUR_RADIUS = 4       # px; kernel half-width, ~2.5 sigma at sigma 1.6

u32 = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
MonProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HMONITOR, wt.HDC,
                             ctypes.POINTER(wt.RECT), wt.LPARAM)


def monitors():
    out = []

    def cb(h, hdc, r, l):
        out.append((r.contents.left, r.contents.top,
                    r.contents.right, r.contents.bottom))
        return True
    u32.EnumDisplayMonitors(None, None, MonProc(cb), 0)
    return out


def window_title(hwnd):
    n = u32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ''
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def coverage(hwnd, mons):
    r = wt.RECT()
    if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return 0.0
    best = 0.0
    for (l, t, rr, b) in mons:
        ix = max(0, min(r.right, rr) - max(r.left, l))
        iy = max(0, min(r.bottom, b) - max(r.top, t))
        area = max(1, (rr - l) * (b - t))
        best = max(best, (ix * iy) / area)
    return best


class Screen:
    def __init__(self, title):
        self.title = title.lower()
        self.mons = monitors()
        self.mons_t = 0.0

    def __call__(self, now):
        if now - self.mons_t > 10:
            self.mons, self.mons_t = monitors(), now
        fg = u32.GetForegroundWindow()
        if not fg:
            return False, 'no-foreground'
        title = window_title(fg)
        if self.title not in title.lower():
            return False, f'title={title[:24]!r}'
        cov = coverage(fg, self.mons)
        return (cov >= COVER), f'cov={cov:.2f}'


def read_state(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            d = json.load(f)
        age = time.time() - float(d.get('ts', 0))
        if age > STATE_STALE_S:
            return 'idle'
        state = d.get('state', 'idle')
        if state == 'waiting' and age > WAIT_DECAY_S:
            return 'idle'          # don't hold the strip amber all afternoon
        return state
    except (OSError, ValueError, TypeError):
        return 'idle'


# ------------------------------------------------------------------ rendering
# Everything below works in floats in 0..255 code space. It becomes bytes once,
# at the very end, with error feedback.
def band(color, lvl):
    return [color[0] * lvl, color[1] * lvl, color[2] * lvl] * N


def bump(x):
    """Unit gaussian bump: smooth attack and release, no square edges."""
    return math.exp(-x * x)


def dot(t):
    """Travelling dot with a sub-pixel head, so nothing jumps a whole LED."""
    head = (t * DOT_SPEED) % (N + 10) - 5.0
    out = [0.0] * (3 * N)
    lo = max(0, int(math.floor(head)) - 10)
    hi = min(N, int(math.ceil(head)) + 7)
    r, g, b = COL_WORK
    for i in range(lo, hi):
        d = i - head
        if d <= 0.0:
            w = math.exp(d / DOT_TAIL)              # tail behind the head
        else:
            w = math.exp(-(d * d) / (2.0 * DOT_SPREAD * DOT_SPREAD))
        if w < 0.012:
            continue
        v = DOT_PEAK * w
        k = 3 * i
        out[k] = r * v
        out[k + 1] = g * v
        out[k + 2] = b * v
    return out


def draw(state, t):
    if state == 'working':
        f = band(COL_WORK, 0.05 + 0.02 * math.sin(t * 0.70))
        d = dot(t)
        for i in range(3 * N):
            f[i] += d[i]
        return f
    if state == 'waiting':
        return band(COL_WAIT, 0.30 + 0.06 * math.sin(t * 2 * math.pi / 2.6))
    if state == 'error':
        ph = t % 1.4
        lvl = 0.10 + 0.55 * (bump((ph - 0.06) / 0.055) +
                             0.8 * bump((ph - 0.26) / 0.055))
        return band(COL_ERR, min(0.65, lvl))
    if state == 'idle':
        lvl = max(0.02, 0.09 + 0.05 * math.sin(t * 2 * math.pi / 5.0))
        return band(COL_IDLE, lvl)
    return [0.0] * (3 * N)                          # off / hand the strip back


# ---------------------------------------------------------------- output stage
def make_kernel(sigma, radius=BLUR_RADIUS):
    """Normalised gaussian taps. sigma <= 0 returns the identity kernel."""
    if sigma <= 0.0:
        return [1.0]
    w = [math.exp(-(d * d) / (2.0 * sigma * sigma))
         for d in range(-radius, radius + 1)]
    s = sum(w)
    return [x / s for x in w]


def _mirror(i):
    """Fold an out-of-range LED index back into 0..N-1 — the ends are not walls,
    so a wave reaching the edge must not pile up against it."""
    while i < 0 or i >= N:
        if i < 0:
            i = -i
        if i >= N:
            i = 2 * N - 2 - i
    return i


def blur(frame, kernel):
    """Convolve the RGB field along the bar. This is the pitch fix, not a cosmetic
    one: at 16.67 mm per LED seen from 60 cm the raw field is a row of resolvable
    emitters, and the kernel is what makes neighbours overlap."""
    radius = (len(kernel) - 1) // 2
    if radius <= 0:
        return list(frame)
    out = [0.0] * (3 * N)
    for i in range(N):
        r = g = b = 0.0
        for j in range(-radius, radius + 1):
            w = kernel[j + radius]
            if w < 1e-4:
                continue
            m = 3 * _mirror(i + j)
            r += frame[m] * w
            g += frame[m + 1] * w
            b += frame[m + 2] * w
        k = 3 * i
        out[k], out[k + 1], out[k + 2] = r, g, b
    return out


def emit(frame, gain=DEF_GAIN, gamma=DEF_GAMMA):
    """Code space -> wire codes. gain is a physical dimmer (it scales light); the
    gamma encode then spreads what is left evenly over the dark end."""
    if gain == 1.0 and gamma == 1.0:
        return frame
    out = [0.0] * (3 * N)
    for i, v in enumerate(frame):
        x = v * gain
        if x <= 0.0:
            continue
        if x > 255.0:
            x = 255.0
        out[i] = x if gamma == 1.0 else 255.0 * (x / 255.0) ** (1.0 / gamma)
    return out


def quantise(frame, res):
    """Byte frame with temporal dithering: carry each channel's fraction on."""
    out = bytearray(3 * N)
    for i in range(3 * N):
        v = frame[i] + res[i]
        if v <= 0.0:
            res[i] = 0.0
            continue
        o = int(v)
        if o >= 255:
            o, res[i] = 255, 0.0
        else:
            res[i] = v - o
        out[i] = o
    return out


def read_calib(path):
    """Live tuning: {"gain": 0.55, "gamma": 1.0, "sigma": 1.6}. A missing or broken
    file keeps whatever is running, so a bad edit cannot black the strip."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    out = {}
    for k in ('gain', 'gamma', 'sigma'):
        if k in d:
            try:
                out[k] = float(d[k])
            except (TypeError, ValueError):
                pass
    return out or None


def _post(director, payload):
    req = urllib.request.Request(director + '/native',
                                 data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with _OPENER.open(req, timeout=2.0) as r:
        return json.loads(r.read().decode() or '{}')


def _off(args):
    try:
        _post(args.director, {'id': 'body', 'state': 'off', 'dur': OFF_FADE_S})
    except OSError:
        pass


def run_native(args):
    """The body channel as an address: one POST per state, then a heartbeat.

    The heartbeat is not ceremony - it *is* the freshness rule. Stop it (crash, focus
    change, power) and the director hands the strip back to the running mode after
    NATIVE_STALE_S, exactly as the frame path hands back after BODY_FRESH_S. Nothing
    has to be restored, and there is no state to remember.
    """
    scr = Screen(args.title)
    active_prev = None
    posted_state = None
    last_post = 0.0
    print(f'hermes_body: NATIVE title~{args.title!r} state={args.state_file} '
          f'-> {args.director}/native @{1.0 / HEARTBEAT_S:.1f} Hz heartbeat',
          flush=True)
    try:
        while True:
            now = time.time()
            active, why = (True, 'forced') if args.force else scr(now)
            if active != active_prev:
                print(f'[{"on " if active else "off"}] {why}', flush=True)
                active_prev = active
            if active:
                state = read_state(args.state_file)
                if state != posted_state or now - last_post >= HEARTBEAT_S:
                    if args.no_send:
                        print(f'state={state} (not sent)', flush=True)
                    else:
                        try:
                            _post(args.director, {'id': 'body', 'state': state})
                            posted_state = state
                        except OSError as e:
                            print(f'[native] post failed: {e}', flush=True)
                    last_post = now
            elif posted_state is not None:
                # let the NODE fade out with its own transition and expire by `dur`,
                # so the mode returns without a cut
                if not args.no_send:
                    _off(args)
                posted_state = None
                last_post = now
            time.sleep(0.1)
    finally:
        _off(args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--title', default='Hermes')
    ap.add_argument('--out-ip', default='127.0.0.1')
    ap.add_argument('--out-port', type=int, default=21326)
    ap.add_argument('--state-file', default=os.path.join(
        os.environ.get('LOCALAPPDATA', ''), 'hermes', 'plugin-data',
        'room_strip_body', 'state.json'))
    ap.add_argument('--force', action='store_true', help='always active (bench)')
    ap.add_argument('--no-send', action='store_true', help='print state, send nothing')
    ap.add_argument('--gain', type=float, default=DEF_GAIN,
                    help='master dimmer; startup default only (calib.json wins)')
    ap.add_argument('--gamma', type=float, default=DEF_GAMMA,
                    help='1.0 = unchanged look, 2.2 = perceptually encoded')
    ap.add_argument('--sigma', type=float, default=DEF_SIGMA,
                    help='spatial blur width in LED widths; 0 = off')
    ap.add_argument('--calib', default=CALIB_PATH,
                    help='live tuning file; pass an empty string to disable it')
    ap.add_argument('--native', action='store_true',
                    help='post a state to the director instead of streaming frames')
    ap.add_argument('--director', default=DIRECTOR,
                    help='director base URL for --native')
    args = ap.parse_args()

    if args.native:
        run_native(args)
        return

    gain, gamma, sigma = args.gain, args.gamma, args.sigma
    kernel = make_kernel(sigma)
    calib_t = -CALIB_S

    sharp = precise.begin()
    clock = precise.Clock(FPS)
    scr = Screen(args.title)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    print(f'hermes_body: title~{args.title!r} state={args.state_file} '
          f'-> {args.out_ip}:{args.out_port} @{FPS}fps '
          f'(1ms timer={"yes" if sharp else "no"}) '
          f'gain={gain:.3f} gamma={gamma:.2f} sigma={sigma:.2f} '
          f'calib={args.calib or "off"}', flush=True)

    res = [0.0] * (3 * N)     # dither residual, one per channel
    last = None               # last emitted frame (fade source)
    src = None                # cross-fade start frame
    fade_t0 = 0.0
    state_prev = None
    active = False
    active_prev = None
    state = 'off'
    last_check = -1.0

    while True:
        t = clock.now()

        if args.calib and t - calib_t >= CALIB_S:
            calib_t = t
            c = read_calib(args.calib)
            if c:
                if 'gain' in c and c['gain'] != gain:
                    gain = c['gain']
                    print(f'[calib] gain={gain:.3f}', flush=True)
                if 'gamma' in c and c['gamma'] != gamma:
                    gamma = c['gamma']
                    print(f'[calib] gamma={gamma:.2f}', flush=True)
                if 'sigma' in c and c['sigma'] != sigma:
                    sigma = c['sigma']
                    kernel = make_kernel(sigma)
                    print(f'[calib] sigma={sigma:.2f}', flush=True)

        if t - last_check >= CHECK_S or args.force:
            active, why = (True, 'forced') if args.force else scr(t)
            last_check = t
            if active != active_prev:
                print(f'[{"on " if active else "off"}] {why}', flush=True)
                active_prev = active
            state = read_state(args.state_file) if active else 'off'

        target = blur(draw(state, t), kernel)
        if state != state_prev:
            src = last if last is not None else target
            fade_t0 = t
            state_prev = state
        if src is not None:
            a = (t - fade_t0) / FADE_S
            if a >= 1.0:
                src = None
            else:
                a = max(0.0, a)
                a = a * a * (3.0 - 2.0 * a)          # smoothstep, no kink ends
                target = [s + (d - s) * a for s, d in zip(src, target)]
        last = target

        # keep streaming until the fade-out has finished, then stop dead so the
        # director's freshness rule hands the strip back to the running mode
        if active or src is not None:
            frame = quantise(emit(target, gain, gamma), res)
            if args.no_send:
                if clock.frames % FPS == 0:
                    peak = max(frame)
                    print(f'state={state} peak={peak} '
                          f'head={frame.index(peak) // 3}', flush=True)
            else:
                try:
                    # logical frames only: the director applies strip_order.order()
                    # once on the way out, so mirroring here would cancel it
                    sock.sendto(bytes([2, 2]) + bytes(frame),
                                (args.out_ip, args.out_port))
                except OSError:
                    pass

        clock.wait()


if __name__ == '__main__':
    try:
        main()
    finally:
        precise.end()
