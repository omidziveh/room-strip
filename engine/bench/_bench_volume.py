"""Bench the volume shower offline.

Two parts, no strip and no audio device involved:
  1. `volume.Shower` decisions - what deserves a post and what does not.
  2. the volume-specific render behaviour against a private director copy:
     a bar re-posted every key step must NOT re-run its fade-in (that is what
     would make a held volume key look dim), and the bar must fade back to the
     mode instead of cutting to it.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
sys.path.insert(0, ENG)
import strip_order
import volume

SINK = ('127.0.0.1', 22098)
MODE, BODY, HTTP = 21421, 21422, 8093
N = 42
MODE_RGB = [10, 20, 30]
frames = []
stop = False
failures = []


def check(label, ok, detail=''):
    print(f'  {"PASS" if ok else "FAIL"}  {label}{" - " + detail if detail else ""}')
    if not ok:
        failures.append(label)


# ---------------------------------------------------------------- part 1
print('Shower: which readings deserve a bar')
s = volume.Shower()
check('first reading seeds without a bar', s.feed(0.40, False, 100.0) is None)
check('steady level sends nothing', s.feed(0.40, False, 100.1) is None)
check('one key step sends', s.feed(0.42, False, 100.2) == (0.42, False))
check('sub-threshold jitter is ignored (0.002)', s.feed(0.422, False, 100.3) is None)
check('mute flip sends even at the same level', s.feed(0.422, True, 100.4) == (0.422, True))
check('mute colour is red-ish', volume.MUTED[0] > 200 and volume.MUTED[1] < 140,
      str(volume.MUTED))
s2 = volume.Shower()
s2.feed(0.1, False, 0.0)
posts = 0
for k in range(30):                       # a held key: 30 steps in 1 s
    if s2.feed(0.1 + 0.02 * (k + 1), False, 0.033 * (k + 1)):
        posts += 1
check('a held key posts once per step', posts == 30, f'{posts} posts')
check('burst counter follows the burst', s2.burst == 30, str(s2.burst))
s2.feed(0.9, False, 5.0)                  # long silence, then a new burst
check('a later change starts a new burst', s2.burst == 1, str(s2.burst))

# ---------------------------------------------------------------- part 2
def sink():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(SINK)
    s.settimeout(0.3)
    while not stop:
        try:
            d, _ = s.recvfrom(2048)
        except OSError:
            continue
        if d[:2] == b'\x02\x02':
            frames.append((time.time(), list(d[2:])))


_OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, **p):
    url = f'http://127.0.0.1:{HTTP}' + path
    if p:
        url += '?' + urllib.parse.urlencode(p)
    with _OP.open(url, timeout=5) as r:
        return json.loads(r.read().decode())


def logical(frame):
    return strip_order.order(frame)


def newest(window=0.2):
    """Newest frame captured inside the last `window` seconds, logical order."""
    now = time.time()
    got = [logical(f) for t, f in frames if t >= now - window]
    return got[-1] if got else None


def lit_brightness(frame):
    """Mean code of the filled part of a value=0.5 bar (LEDs 2..18)."""
    if frame is None:
        return 0
    vals = [sum(frame[i * 3:i * 3 + 3]) / 3 for i in range(2, 18)]
    return sum(vals) / len(vals)


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE), '--body-port', str(BODY),
     '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
MODE_FRAME = bytes([2, 2] + MODE_RGB * N)


def stream_mode(seconds=0.4):
    t0 = time.time()
    while time.time() - t0 < seconds:
        tx.sendto(MODE_FRAME, ('127.0.0.1', MODE))
        time.sleep(0.05)


def mode_forever():
    """Keep a mode alive for the whole bench: the director blacks out after 1 s
    without one, so an un-streamed mode makes 'the mode came back' untestable."""
    while not stop:
        tx.sendto(MODE_FRAME, ('127.0.0.1', MODE))
        time.sleep(0.05)


threading.Thread(target=mode_forever, daemon=True).start()


print('render: a re-posted bar keeps one envelope')
stream_mode(0.4)
HOLD = 1.6
t0 = time.time()
mid = []
while time.time() - t0 < 1.0:                     # 25 steps, like a held key
    v = 0.50
    get('/bar', value=v, dur=HOLD)
    mid.append(lit_brightness(newest(0.15)))
    time.sleep(0.04)
mid = [m for m in mid[3:] if m]                   # drop the first fade-in
check('brightness holds while the key repeats',
      mid and min(mid) > 0.85 * max(mid),
      f'min {min(mid):.1f} vs max {max(mid):.1f}' if mid else 'no frames')
steady = mid[-1] if mid else 0

print('render: expiry fades back to the mode')
last_post = time.time()
seen_mode = None
while time.time() - last_post < HOLD + 1.0:
    f = newest(0.15)
    if f and f[:3] == MODE_RGB and all(f[i * 3:i * 3 + 3] == MODE_RGB for i in range(N)):
        seen_mode = time.time() - last_post
        break
    time.sleep(0.05)
check('mode is back after hold + fade', seen_mode is not None and seen_mode < HOLD + 0.6,
      f'{seen_mode:.2f}s after the last post' if seen_mode else 'never')
tail_fr = newest(0.15)
tail = lit_brightness(tail_fr)
mode_mean = sum(MODE_RGB) / 3
check('nothing of the bar is left in the frame', abs(tail - mode_mean) < 1.5,
      f'frame mean {tail:.2f} vs mode {mode_mean:.2f} (bar was {steady:.2f})')

print('render: an event still beats the bar')
get('/bar', value=0.6, dur=30)
time.sleep(0.4)
get('/pulse', app='telegram', dur=1.0)
time.sleep(0.4)
f = newest(0.1)
bar_lit = lit_brightness(f) if f else 0
check('bar suppressed during the comet', bar_lit < 0.5 * steady,
      f'{bar_lit:.1f} vs steady {steady:.1f}')
time.sleep(1.2)
check('bar restored after the comet', lit_brightness(newest(0.2)) > 0.8 * steady,
      f'{lit_brightness(newest(0.2)):.1f}')

print('state shape')
st = get('/state')
check('/state reports the bar', st.get('bar') is not None, json.dumps(st.get('bar')))
check('/state counts bar posts', st['stats'].get('bars', 0) > 0,
      str(st['stats'].get('bars')))

print('look: orange and brighter above 80 %')
c, g = volume.look(0.50, False)
check('50 % is the plain blue', c == volume.COLOR and g == 1.0, f'{c} gain {g}')
c, g = volume.look(0.80, False)
check('80 % is still blue', c == volume.COLOR, f'{c}')
c, g = volume.look(0.90, False)
check('90 % is orange and brighter', c[0] > c[2] and g > 1.2, f'{c} gain {g:.2f}')
c, g = volume.look(1.00, False)
check('100 % is full orange at max gain',
      c == volume.WARN_COLOR and abs(g - volume.MAX_GAIN) < 0.01,
      f'{c} gain {g:.2f}')
c, g = volume.look(0.95, True)
check('muted beats the warn colour', c == volume.MUTED and g == 1.0, f'{c}')

print('Shower: the drop to nothing')
s3 = volume.Shower()
s3.feed(0.40, False, 0.0)
check('a step down to 0 counts as falling', s3.fell_to_nothing(0.0, False))
s3.feed(0.0, False, 0.1)
check('staying at 0 does not fire again', not s3.fell_to_nothing(0.0, False))
s4 = volume.Shower()
s4.feed(0.40, False, 0.0)
check('mute counts as falling', s4.fell_to_nothing(0.40, True))
s5 = volume.Shower()
s5.feed(0.40, True, 0.0)
check('a muted reading that stays muted does not fire',
      not s5.fell_to_nothing(0.40, True))

print('fx: the CRT collapse (dur 0.42, hold 1.2)')
stream_mode(0.3)
get('/bar', off=1)          # nothing but the fx in the frame
time.sleep(0.15)
get('/fx', name='crt_off', dur=0.42, hold=1.2)
t0 = time.time()
trail = []
while time.time() - t0 < 0.55:
    f = newest(0.05)
    if f:
        lit = sum(1 for i in range(N) if sum(f[i * 3:i * 3 + 3]) > 12)
        if not trail or trail[-1][1] != lit:
            trail.append((round(time.time() - t0, 3), lit, f))
    time.sleep(0.015)
lits = [l for _, l, _ in trail]
check('starts near the full width', lits and lits[0] >= 34, str(lits[:6]))
check('collapses monotonically', all(b <= a for a, b in zip(lits, lits[1:])), str(lits))
check('ends dark', lits and lits[-1] == 0, str(lits[-3:]))
mid = next((f for _, l, f in trail if 8 <= l <= 30), None)
if mid:
    c = (N - 1) // 2
    check('the middle outshines the collapsing edges',
          sum(mid[c * 3:c * 3 + 3]) > sum(mid[2 * 3:2 * 3 + 3]),
          f'centre {sum(mid[c * 3:c * 3 + 3])} vs edge {sum(mid[2 * 3:2 * 3 + 3])}')
else:
    check('a mid-collapse frame was sampled', False, 'no frame in 8..30 lit')
time.sleep(1.35)                      # rest of the black hold + a frame
f = newest(0.2)
check('the mode is back after dur + hold',
      f is not None and all(f[i * 3:i * 3 + 3] == MODE_RGB for i in range(N)))
st = get('/state')
check('/state clears the fx', st.get('fx') is None, json.dumps(st.get('fx')))

proc.terminate()
time.sleep(0.2)
stop = True
print('\nRESULT:', 'all checks passed' if not failures else f'FAILED {failures}')
sys.exit(1 if failures else 0)
