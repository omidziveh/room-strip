#!/usr/bin/env python3
"""_bench_dot.py — the notification BLEED, proven end to end through a private director.

The bleed is a PATCH rung under /bar: a splash of colour enters at one end of the
strip, runs inward, thins, and is gone by the middle. It blends over the frame that
won below it, so what it does to a look is measurable, not arguable. A private
director (21418 / 8102 / sink 22199) streams mode frames, so what arrives at the
sink is what the strip sees — mirrored, because strip_order reverses on the way out.

Checks, in order:
  * it starts AT the entry end (cell 0) at full strength, not fading in;
  * it travels inward (the peak cell moves right) and stops by the middle;
  * the tail trails the wavefront (energy on the low side of the peak);
  * it dies: nothing lit after DOT_DUR, and /state agrees (null);
  * it MIXES with the look underneath: a blend, not an overwrite, and cells the
    bleed never reaches are byte-identical;
  * a re-fire extends the deadline instead of restarting;
  * hidden by /bar (the rung above it), /dot?off clears it.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
SINK = ('127.0.0.1', 22199)
MODE_PORT, HTTP = 21418, 8102
URL = f'http://127.0.0.1:{HTTP}'
N = 42
MID = N // 2

frames = []
stop = False
FAIL = []

sys.path.insert(0, ENG)
import director as D          # constants only; importing does not run main()

DOT_DUR = D.DOT_DUR
DOT_HEAD = D.DOT_HEAD


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print('  FAIL', msg)


def get(path):
    with urllib.request.urlopen(URL + path, timeout=5) as r:
        return json.loads(r.read().decode())


def unmirror(f):
    return [f[(N - 1 - i) * 3 + k] for i in range(N) for k in range(3)]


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
            frames.append((time.time(), unmirror(list(d[2:]))))


def cells(f):
    return [tuple(f[i * 3:i * 3 + 3]) for i in range(N)]


def latest(secs=0.20):
    t0 = time.time() - secs
    got = [f for t, f in list(frames) if t >= t0]
    return got[-1] if got else None


def red(f):
    """Per-cell redness 0..255 in logical order - the measure of 'is it lit'."""
    return [f[i * 3] for i in range(N)]


def peak_cell(f):
    r = red(f)
    return r.index(max(r))


def last_lit(f, thr=40):
    lit = [i for i, v in enumerate(red(f)) if v > thr]
    return max(lit) if lit else -1


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify', '--no-sacn',
     '--no-native',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE_PORT), '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)

BLACK = [0, 0, 0] * N
BRIGHT = [200, 200, 200] * N
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
payload = {'frame': BLACK}
keep = {'on': True}


def stream():
    while keep['on']:
        tx.sendto(bytes([2, 2] + payload['frame']), ('127.0.0.1', MODE_PORT))
        time.sleep(0.025)


threading.Thread(target=stream, daemon=True).start()
time.sleep(0.5)


def fire(**kw):
    """Clear any previous bleed, then fire a new one and return its t0."""
    get('/dot?off')
    time.sleep(0.12)                   # a live bleed would join the next window
    frames.clear()
    q = '&'.join(f'{k}={v}' for k, v in kw.items())
    get('/dot' + ('?' + q if q else ''))
    return time.time()


def rise_cell(f):
    """The cell he SEES on the left, in logical order.

    SETTLED BY HIS EYES, not by the comet convention: a bleed drawn at logical n-1
    appeared on the RIGHT of his screen, so **his left is logical cell 0** and the
    frame is not mirrored on the way out. `comet()`'s side='left' enters at n-1, i.e.
    the comets' own "left" is his right - a pre-existing mismatch in this engine.
    """
    r = red(f)
    return r.index(max(r))


def entry(f, thr=40):
    """The lit cells, expressed as distance from his LEFT end (= logical 0)."""
    return [i for i, v in enumerate(red(f)) if v > thr]


# ---------------------------------------------------------------- 1. where it starts
print('== it starts AT the end, not fading in ==')
fire()
time.sleep(0.06)
r = red(latest())
print(f'  first frame: 0  {r[0]:3d}   20 {r[20]:3d}   '
      f'38 {r[38]:3d}  40 {r[40]:3d}  41 {r[41]:3d}   <- 0 is the corner he SEES left')
check(r[0] >= 0.85 * DOT_HEAD * 255,
      f'the splash must be at full strength on frame one at HIS left end '
      f'(logical 0, got {r[0]})')
check(r[41] < 0.2 * DOT_HEAD * 255,
      f'the splash must NOT start at logical 41 - that is his RIGHT end (got {r[41]})')
check(max(r) <= int(round(DOT_HEAD * 255)) + 2,
      f'the bleed peak {max(r)} exceeds DOT_HEAD*255')

# ---------------------------------------------------------------- 2. it travels inward
print('== it travels inward, and is gone by the middle ==')
t0 = fire()
samples = []
while time.time() - t0 < DOT_DUR * 0.92:
    f = latest(0.1)
    # a blank frame is not a measured position: peak_cell() of an all-zero frame is 0
    # and last_lit() is -1, so both produce a fake "it is at the corner" sample
    if f and max(red(f)) > 0:
        samples.append((time.time() - t0, peak_cell(f), last_lit(f)))
    time.sleep(0.04)
early = [p for t, p, _ in samples if t < DOT_DUR * 0.30]
late = [p for t, p, _ in samples if t > DOT_DUR * 0.50]
worst = max((l for _, _, l in samples if l >= 0), default=-1)
print(f'  distance from his left end: peak early <= {max(early, default=-1)} -> '
      f'late <= {max(late, default=-1)}; furthest lit cell {worst} (middle is {MID})')
check(late and max(late) > max(early, default=0) + 2,
      f'the bleed must move inward (peak early {early[:3]} late {late[:3]})')
check(worst <= MID, f'the bleed must be gone by the middle; it reached {worst}')

# ---------------------------------------------------------------- 3. the tail trails it
print('== the tail sits BEHIND the wavefront ==')
t0 = fire()
time.sleep(DOT_DUR * 0.45)
r = red(latest(0.12))
pk = r.index(max(r))
toward = sum(r[:max(0, pk - 1)])       # logical LOW  = between the front and his corner
past = sum(r[pk + 2:])                 # logical HIGH = beyond the front, deeper in
print(f'  peak {pk} cells in from his left end: energy toward the corner '
      f'{toward} vs past the front {past}')
check(toward > past, 'the stain must trail behind the wavefront (toward the corner)')

# ---------------------------------------------------------------- 4. it dies
print('== it dies at DOT_DUR ==')
time.sleep(DOT_DUR * 0.60)
f = latest(0.15)
print(f'  after the window: max red {max(red(f))}, last lit {last_lit(f)}')
check(max(red(f)) == 0, 'the bleed must leave the strip alone once it is over')
check(get('/state').get('dot') is None, '/state must not report an expired bleed')

# ---------------------------------------------------------------- 5. it mixes
print('== it MIXES with the look underneath ==')
payload['frame'] = BRIGHT
time.sleep(0.30)
fire()
time.sleep(0.06)
f = latest()
c = cells(f)
print(f'  over 200/200/200: cell0 {c[0]} cell1 {c[1]} cell30 {c[30]}')
check(max(p[0] for p in c) < 240,
      'it must be a BLEND toward red, not a flat overwrite of the look')
check(c[0][1] < 205 and c[0][2] < 205,
      f'the entry cell must carry the bleed over the look (got {c[0]})')
check(all(p == (200, 200, 200) for p in c[:MID]),
      'cells the bleed never reaches must be byte-identical to the look')
payload['frame'] = BLACK
time.sleep(0.25)

# ---------------------------------------------------------------- 6. re-fire extends
print('== a second toast extends, never restarts ==')
fire()
time.sleep(0.5)
get('/dot')
time.sleep(0.1)
st = get('/state').get('dot')
print('  /state after re-fire ->', json.dumps(st))
check(st is not None, '/state must report the bleed')
check(st['age_ms'] > 450,
      f'a re-fire must keep the original birth time (age {st["age_ms"]}ms)')

# ---------------------------------------------------------------- 7. the rung above
print('== /bar hides it (the rung above) ==')
get('/bar?value=0.5&color=120,190,255&dur=20')
get('/dot')
time.sleep(0.12)
st = get('/state')
print(f'  source {st["source"]}, bleed lit {st["dot"]["lit"] if st["dot"] else None}')
check(st['source'] == 'bar', 'the bar must still win the ladder')
get('/dot?off')
time.sleep(0.15)
get('/bar?off')
time.sleep(0.15)

# ---------------------------------------------------------------- 8. off + expiry
print('== /dot?off and the lazy expiry ==')
fire()
time.sleep(0.1)
get('/dot?off')
time.sleep(0.15)
st = get('/state')
print('  /state after off ->', json.dumps(st.get('dot')))
check(st.get('dot') is None, '/dot?off must clear the channel')
fire(dur=0.6)
time.sleep(1.0)
st = get('/state')
print('  /state after expiry ->', json.dumps(st.get('dot')))
check(st.get('dot') is None,
      '/state must not report an expired bleed as if it were live')
time.sleep(0.2)
f = latest()
check(max(f) == 0, f'after off the mode frame must be untouched (max {max(f)})')

keep['on'] = False
stop = True
proc.terminate()
out = proc.stdout.read() if proc.stdout else ''
print('--- director banner ---')
print((out.strip().splitlines() or ['no log'])[0])

print()
if FAIL:
    print(f'FAILED {len(FAIL)} check(s)')
    sys.exit(1)
print('all bleed checks passed')
