"""End-to-end check of the live body: run a forced copy into a local sink and
measure what actually comes out — cadence, frame-to-frame step, dot continuity.

Nothing touches the strip: the copy sends to 127.0.0.1:22099 instead of the
director, and the real body keeps its own port.
"""
import os
import socket
import statistics
import subprocess
import sys
import threading
import time

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
SINK = ('127.0.0.1', 22099)
SECS = 6.0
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
            frames.append((time.perf_counter(), list(d[2:])))


threading.Thread(target=sink, daemon=True).start()

proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'hermes_body.py'), '--force',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]), '--title', 'Hermes'],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(SECS)
proc.terminate()
time.sleep(0.3)

t0 = frames[0][0] if frames else 0
ts = [t - t0 for t, _ in frames]
gaps = [(b - a) * 1000.0 for a, b in zip(ts, ts[1:])]
fr = [f for _, f in frames]

print(f'frames captured: {len(fr)} over {ts[-1]:.2f} s -> '
      f'{len(fr) / ts[-1]:.1f} fps (asked for 50)')
if gaps:
    s = sorted(gaps)
    p = lambda q: s[min(len(s) - 1, int(q * len(s)))]
    print(f'frame intervals: p05 {p(.05):.2f} p50 {p(.50):.2f} p95 {p(.95):.2f} '
          f'max {max(gaps):.2f} ms')
    print(f'frames slower than 1.5x period: {len([g for g in gaps if g > 30])}')

if len(fr) > 2:
    steps = [max(abs(b[i] - a[i]) for i in range(3 * N))
             for a, b in zip(fr, fr[1:])]
    steps.sort()
    print(f'biggest per-frame channel step: p50 {steps[len(steps)//2]} '
          f'p95 {steps[int(.95*len(steps))]} max {steps[-1]} (code)')
    distinct = len({bytes(f) for f in fr})
    print(f'distinct frames: {distinct}/{len(fr)}')

    def centroid(f):
        tot = wsum = 0.0
        for i in range(N):
            v = sum(f[i*3:i*3+3])
            tot += v
            wsum += v * i
        return wsum / tot if tot else None

    cs = [c for c in (centroid(f) for f in fr) if c is not None]
    st = [abs(b - a) for a, b in zip(cs, cs[1:])]
    if st:
        print(f'dot centroid step: mean {statistics.mean(st):.3f} px  '
              f'sd {statistics.pstdev(st):.3f}  max {max(st):.3f} px')
    mean_b = [sum(f) / (3 * N) for f in fr]
    print(f'mean brightness over run: {min(mean_b):.2f}..{max(mean_b):.2f} code')

print('--- body log ---')
print((proc.stdout.read() if proc.stdout else '').strip())
stop = True
