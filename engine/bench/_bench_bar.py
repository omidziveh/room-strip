"""Bench the /bar channel offline: does value -> pixels, and does priority hold?

Starts its own director on test ports with a local UDP sink, drives /bar over HTTP
and measures the emitted frames. Nothing touches the strip.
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
sys.path.insert(0, ENG)
import strip_order

SINK = ('127.0.0.1', 22097)
MODE, BODY, HTTP = 21411, 21412, 8094
N = 42
frames = []
stop = False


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
        from urllib.parse import urlencode
        url += '?' + urlencode(p)
    with _OP.open(url, timeout=5) as r:
        return json.loads(r.read().decode())


def logical(frame):
    """Undo the director's mirror so indices mean what the renderer meant."""
    return strip_order.order(frame)


def filled_pixels(frame):
    """Pixels at bar-fill brightness (the track sits ~10x below it)."""
    sums = [sum(frame[i * 3:i * 3 + 3]) for i in range(N)]
    if not sums or max(sums) == 0:
        return 0, sums
    thr = 0.45 * max(sums)
    return sum(1 for s in sums if s > thr), sums


def sample(seconds=0.6):
    """Newest frames over a window, in logical order."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(0.05)
    return [logical(f) for t, f in frames if t >= t0 - seconds]


failures = []


def check(label, got, want_lo, want_hi):
    ok = want_lo <= got <= want_hi
    print(f'  {"PASS" if ok else "FAIL"}  {label}: {got} (want {want_lo}-{want_hi})')
    if not ok:
        failures.append(label)


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE), '--body-port', str(BODY),
     '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
MODE_FRAME = bytes([2, 2] + [10, 20, 30] * N)


def stream_mode(seconds=0.4):
    t0 = time.time()
    while time.time() - t0 < seconds:
        tx.sendto(MODE_FRAME, ('127.0.0.1', MODE))
        time.sleep(0.05)


print('value -> filled pixels (42 px logical, left)')
for v in (0.0, 0.25, 0.5, 0.75, 1.0):
    stream_mode(0.25)
    print(' set', get('/bar', value=v, dur=30)['value'])
    fr = sample(0.5)[-1]
    n, _ = filled_pixels(fr)
    exp = round(v * N)
    check(f'value {v}', n, max(0, exp - 2), min(N, exp + 2))

print('side=right mirrors the fill')
get('/bar', value=0.25, side='right', dur=30)
fr = sample(0.5)[-1]
sums = [sum(fr[i * 3:i * 3 + 3]) for i in range(N)]
thr = 0.45 * max(sums)
right_lit = sum(1 for s in sums[N - round(0.25 * N):] if s > thr)
check('right fill at the right end', right_lit, 8, 12)

print('style=dot puts one bright cluster at the value')
get('/bar', value=0.5, style='dot', dur=30)
fr = sample(0.5)[-1]
sums = [sum(fr[i * 3:i * 3 + 3]) for i in range(N)]
thr = 0.45 * max(sums)
hot = [i for i, s in enumerate(sums) if s > thr]
check('dot width (px above threshold)', len(hot), 1, 4)
check('dot position', hot[len(hot) // 2] if hot else -1, 19, 23)

print('priority: an event interrupts the bar, the bar comes back')
get('/bar', value=0.6, dur=30)          # a real fill, not the dot from above
sample(0.4)
before = filled_pixels(sample(0.4)[-1])[0]
print('  baseline fill:', before, 'px')
get('/pulse', app='telegram', dur=1.0)
ev = []
t0 = time.time()
while time.time() - t0 < 0.7:
    ev = [logical(f) for t, f in frames if t >= t0]
    time.sleep(0.05)
counts = [filled_pixels(f)[0] for f in ev]
heads = [max(range(N), key=lambda i: sum(f[i * 3:i * 3 + 3]))
         for f in ev if sum(f) > 0]
check('bar hidden while the comet runs', max(counts) if counts else 0, 0, 4)
check('comet actually travels', len(set(heads)), 3, 42)
time.sleep(1.2)
check('bar returns after the event', filled_pixels(sample(0.5)[-1])[0],
      max(0, before - 2), before + 2)

print('expiry and /bar?off')
get('/bar', value=0.6, dur=1.0)
time.sleep(1.6)
n, sums = filled_pixels(sample(0.4)[-1])
check('expired bar leaves nothing but the mode', n, 0, 0)
get('/bar', value=0.6, dur=30)
sample(0.3)
get('/bar', off=1)
n, _ = filled_pixels(sample(0.4)[-1])
check('/bar?off clears', n, 0, 0)

print('state shape')
print('  /state bar:', get('/state')['bar'])
proc.terminate()
time.sleep(0.2)
print('director log:', (proc.stdout.read() if proc.stdout else '').splitlines()[0][:120])
stop = True
print('\nRESULT:', 'all checks passed' if not failures else f'FAILED {failures}')
sys.exit(1 if failures else 0)
