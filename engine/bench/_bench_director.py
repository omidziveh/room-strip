"""Offline bench for director.py: fake mode stream in, capture what it emits."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
SINK = ('127.0.0.1', 21999)
INP = 21399
HTTP = 8097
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


t = threading.Thread(target=sink, daemon=True)
t.start()

proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'),
     '--no-notify', '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(INP), '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)

# 1. fake mode: solid (10,20,30) at 20 Hz for 1.2 s
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
mode_frame = bytes([2, 2] + [10, 20, 30] * 42)
t0 = time.time()
while time.time() - t0 < 1.2:
    tx.sendto(mode_frame, ('127.0.0.1', INP))
    time.sleep(0.05)

before = len(frames)

# 2. a notification
print('pulse ->', urllib.request.urlopen(
    f'http://127.0.0.1:{HTTP}/pulse?app=telegram&dur=1.6', timeout=5).read().decode())
pulse_t = time.time()
time.sleep(2.4)

# 3. stop the mode, confirm the director goes dark rather than freezing
time.sleep(1.6)

stop = True
time.sleep(0.4)
print('state ->', urllib.request.urlopen(f'http://127.0.0.1:{HTTP}/state', timeout=5).read().decode())
proc.terminate()
out = proc.stdout.read() if proc.stdout else ''
print('--- director log ---')
print(out.strip())

# ------------------------------------------------------------------ analysis
def head(fr):
    best, idx = -1, -1
    for i in range(42):
        r, g, b = fr[i*3:i*3+3]
        v = r + g + b
        if v > best:
            best, idx = v, i
    return idx, best

mode_like = [f for t_, f in frames][:before]
ev = [(t_, f) for t_, f in frames if t_ >= pulse_t]
print(f'\nframes captured: {len(frames)} (before pulse: {before}, after: {len(ev)})')
print(f'mode frames matched exactly: {sum(1 for f in mode_like if f == [10,20,30]*42)}/{len(mode_like)}')

lit = [(round(t_-pulse_t, 2), head(f)) for t_, f in ev if head(f)[1] > 30]
print('comet head over time (s, index, level):')
for row in lit[:24]:
    print('   ', row[0], '->', row[1])

positions = [h[1] for _, h in lit]
print('\nhead travels:', positions[:1], '->', positions[-3:], f'| span {max(positions)-min(positions) if positions else 0} px')

tail = [f for t_, f in frames][-15:]
print('last frames all black:', all(sum(f) == 0 for f in tail))
peak = max(ev, key=lambda e: max(e[1])) if ev else None
print('colour sample at peak:', [max(peak[1][i:i+3]) for i in range(0, 12, 3)][:4] if peak else None)
