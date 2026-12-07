#!/usr/bin/env python3
"""_bench_index.py — the indexical channel through the real director.

A private director (21416 / 8100 / sink 22197) streams *black* mode frames, so any
light on the wire is the overlay itself. Remember the strip is mirrored on the way
out (strip_order), so a logical marker at cell i arrives at 41 - i.

Checks: position at 0 / 50 / 100 %, the cap, that a bright mode frame is untouched,
the trend tail's side, /index?off, and /state.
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
SINK = ('127.0.0.1', 22197)
MODE_PORT, HTTP = 21416, 8100
URL = f'http://127.0.0.1:{HTTP}'
N = 42
frames = []
stop = False
FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print('  FAIL', msg)


def get(path):
    with urllib.request.urlopen(URL + path, timeout=5) as r:
        return json.loads(r.read().decode())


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


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify', '--no-sacn',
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


def last(secs=0.25):
    t0 = time.time() - secs
    got = [(t_, f) for t_, f in list(frames) if t_ >= t0]
    return got[-1][1] if got else None


def unmirror(f):
    """Undo strip_order's mirror so the analysis is in the code's own coordinates."""
    return [f[(N - 1 - i) * 3 + k] for i in range(N) for k in range(3)]


def marker(f):
    """Brightest pixel in LOGICAL order, and the tail energy on each side.

    The peak's own two-cell blob is excluded from both sides: a sub-pixel marker
    necessarily lights the cell next to it, and counting that as "tail" made a
    rising marker look like it had a tail on the wrong side.
    """
    f = unmirror(f)
    per = [sum(f[i * 3:i * 3 + 3]) for i in range(N)]
    i = per.index(max(per))
    left = sum(per[:max(0, i - 1)])
    right = sum(per[i + 2:])
    return i, left, right


print('== positions (observed = mirrored) ==')
for v, want in ((0.0, 0.0), (0.5, N / 2 - 0.5), (1.0, float(N - 1))):
    get(f'/index?value={v}')
    time.sleep(0.15)
    f = last()
    i, left, right = marker(f)
    print(f'  value {v:4.1f} -> cell {i:2d} (want ~{want:.1f}) '
          f'peak {max(f):2d} left {left:3d} right {right:3d}')
    check(abs(i - want) <= 1.0, f'value {v} landed on {i}, wanted {want:.1f}')
    check(max(f) <= 86, f'overlay peak {max(f)} above the INDEX_CAP ceiling')
    check(max(f) >= 30, f'overlay too dim to see (peak {max(f)})')

print('== a bright mode frame is untouched ==')
get('/index?value=0.5')
payload['frame'] = BRIGHT
time.sleep(0.3)
f = last()
gp = [f[i * 3:i * 3 + 3] for i in range(N)]
print(f'  all pixels still 200: {all(px == [200, 200, 200] for px in gp)}')
check(all(px == [200, 200, 200] for px in gp),
      'the overlay must never brighten (or darken) a frame it is already under')
payload['frame'] = BLACK
time.sleep(0.2)

print('== trend tail sits behind the movement ==')
get('/index?value=0.20')
time.sleep(0.15)
get('/index?value=0.45')                    # rising: tail must be on the low side
time.sleep(0.15)
f = last()
i, left, right = marker(f)
print(f'  rising to 0.45: cell {i}, energy left {left} right {right}')
check(left > right, 'a rising value must leave its tail behind (low side)')
get('/index?value=0.70')
time.sleep(0.15)
get('/index?value=0.45')                    # falling: tail must be on the high side
time.sleep(0.15)
f = last()
i, left, right = marker(f)
print(f'  falling to 0.45: cell {i}, energy left {left} right {right}')
check(right > left, 'a falling value must leave its tail behind (high side)')

print('== off + state ==')
get('/index?off')
time.sleep(0.15)
f = last()
print(f'  after off: max {max(f)}')
check(max(f) == 0, 'index off must leave the mode frame alone')
get('/index?value=0.8')
st = get('/state').get('index')
print('  /state index ->', json.dumps(st))
check(st is not None and abs(st['value'] - 0.8) < 1e-6, '/state must report the value')

keep['on'] = False
stop = True
proc.terminate()
out = proc.stdout.read() if proc.stdout else ''
print('--- director log (first line) ---')
print((out.strip().splitlines() or ['no log'])[0])

print()
if FAIL:
    print(f'FAILED {len(FAIL)} check(s)')
    sys.exit(1)
print('all index checks passed')
