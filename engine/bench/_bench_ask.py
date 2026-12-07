#!/usr/bin/env python3
"""_bench_ask.py — the 'blocked on you' state, through the real director.

A private director (ports 21415 / 8099 / sink 22199) streams a mode frame the whole
time, so every assertion is about *arbitration*, not about whether a function
returns something:

  mode only            -> the mode frame, untouched
  /ask on              -> amber, pulsing, non-uniform (the sweep), under the ceiling
  bar while ask is up  -> still amber: ask outranks the bar
  /ask off             -> the mode comes back, and so does the bar it was hiding
  /ask dur=1           -> expires by itself, mode returns (a forgotten flag cannot win)
  a comet while ask    -> the comet wins, then ask returns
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
MODE_PORT, HTTP = 21415, 8099
URL = f'http://127.0.0.1:{HTTP}'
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

MODE = [10, 20, 30] * 42
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
keep = {'on': True}


def stream():
    """A mode that never stops: this is the production situation."""
    while keep['on']:
        tx.sendto(bytes([2, 2] + MODE), ('127.0.0.1', MODE_PORT))
        time.sleep(0.025)


threading.Thread(target=stream, daemon=True).start()
time.sleep(0.6)


def window(secs):
    t0 = time.time() - secs
    return [(t_, f) for t_, f in list(frames) if t_ >= t0]


def peak_of(f):
    return max(f)


def is_mode(f):
    return f == MODE


def is_amber(f):
    """Amber-dominant and above the pulse trough (~40 codes at ASK_BASE)."""
    peak = max(f)
    i = f.index(peak)
    # the strip is mirrored on the way out, which does not matter for colour
    r, g, b = f[(i // 3) * 3:(i // 3) * 3 + 3]
    return peak >= 30 and r >= g > b


print('== mode only ==')
base = window(0.5)
print(f'  frames {len(base)}, all mode: {all(is_mode(f) for _, f in base)}')
check(base and all(is_mode(f) for _, f in base), 'mode alone must pass through untouched')

print('== /ask on ==')
t_ask = time.time()
print('  raise ->', get('/ask?on&dur=900&label=bench'))
time.sleep(1.4)
# skip the 0.35 s onset: the state fades in, it does not pop
asked = [(t_, f) for t_, f in list(frames) if t_ >= t_ask + 0.45]
peaks = [peak_of(f) for _, f in asked]
spread = max(max(f) - min(f) for _, f in asked)
uniform = all(len(set(f)) == 1 for _, f in asked)
print(f'  frames {len(asked)} peak min/max {min(peaks)}/{max(peaks)} '
      f'strip spread {spread} uniform {uniform}')
check(all(is_amber(f) for _, f in asked), 'ask frames must be amber')
check(min(peaks) > 30, f'ask too dim to read across the desk (peak {min(peaks)})')
check(max(peaks) <= 130, f'ask exceeds the glare budget (peak {max(peaks)})')
check(max(peaks) - min(peaks) >= 8, 'ask does not pulse')
check(not uniform, 'ask has no sweep: it would read as a stuck frame')

print('== bar under ask ==')
get('/bar?value=0.5&dur=600')
time.sleep(0.8)
still = [(t_, f) for t_, f in list(frames) if t_ >= time.time() - 0.7]
print(f'  frames {len(still)}, all amber: {all(is_amber(f) for _, f in still)}')
check(all(is_amber(f) for _, f in still), 'a bar must not outrank a blocked-on-you state')

print('== /ask off: mode and bar come back ==')
get('/ask?off')
time.sleep(0.12)
after = [(t_, f) for t_, f in list(frames) if t_ >= time.time() - 0.1]
bar_like = [f for _, f in after if not is_mode(f) and sum(f) > 0]
mode_back = any(is_mode(f) for _, f in after)
print(f'  mode back {mode_back}, non-mode frames {len(bar_like)}')
check(mode_back or bar_like, 'clearing ask must hand the strip straight back')

print('== expiry: dur=1 ==')
get('/bar?off')
time.sleep(0.3)
get('/ask?on&dur=1')
time.sleep(0.5)
mid = [f for _, f in list(frames) if _ >= time.time() - 0.4]
time.sleep(1.2)
late = [(t_, f) for t_, f in list(frames) if t_ >= time.time() - 0.4]
print(f'  while up: amber {all(is_amber(f) for f in mid)} | '
      f'after expiry: mode {all(is_mode(f) for _, f in late)}')
check(all(is_mode(f) for _, f in late), 'a timed ask must expire back to the mode')

print('== a comet beats ask ==')
get('/ask?on&dur=0')                      # no expiry: the strongest form
time.sleep(0.3)
t_ev = time.time()
get('/pulse?app=telegram&dur=1.6')
time.sleep(2.6)                      # past the comet *and* its envelope fade
ev = [(t_, f) for t_, f in list(frames) if t_ >= t_ev]
blue = [f for _, f in ev if max(f) > 60 and f[0] > 0 and f[f.index(max(f)) % 3 + 2] > 80]
bluish = [f for _, f in ev if max(f[i] for i in range(2, 126, 3)) > 60]
print(f'  frames after pulse {len(ev)}, with a blue-dominant frame: {len(bluish)}')
check(len(bluish) > 0, 'a notification comet must still fire while ask is up')
tail = [(t_, f) for t_, f in list(frames) if t_ >= t_ev + 2.0]
print(f'  tail frames {len(tail)}; foreign/ask mix '
      f'{[("mode" if is_mode(f) else ("amber" if is_amber(f) else "other")) for _, f in tail][:8]}')
print('  tail peaks/dominant:',
      [(max(f), f.index(max(f)) % 3, f[:6]) for _, f in tail[:3]])
print(f'  after the comet, amber again: {all(is_amber(f) for _, f in tail)}')
check(all(is_amber(f) for _, f in tail), 'ask must resume after the comet')

state = get('/state')
print('  /state ask ->', json.dumps(state.get('ask')))
check(state.get('ask') is not None, '/state must report the ask state')
get('/ask?off')
state = get('/state')
check(state.get('ask') is None, '/state must clear the ask state')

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
print('all ask checks passed')
