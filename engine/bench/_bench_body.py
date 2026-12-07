"""Bench the body channel: body frames must beat mode frames, and yield back."""
import os
import socket
import subprocess
import sys
import threading
import time

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
SINK = ('127.0.0.1', 22099)
MODE_PORT, BODY_PORT, HTTP = 21405, 21406, 8098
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


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE_PORT), '--body-port', str(BODY_PORT),
     '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.2)

tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
MODE = bytes([2, 2] + [10, 20, 30] * 42)
BODY = bytes([2, 2] + [200, 10, 10] * 42)


def pulse(sock_, payload, port, secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        sock_.sendto(payload, ('127.0.0.1', port))
        time.sleep(0.05)


pulse(tx, MODE, MODE_PORT, 1.0)                 # mode only
t_mode = time.time()
pulse(tx, BODY, BODY_PORT, 1.0)                 # body joins, must win
t_body = time.time()
time.sleep(1.2)                                  # body stops -> mode must return
pulse(tx, MODE, MODE_PORT, 1.2)                  # mode still running, as in production
t_back = time.time()
stop = True
proc.terminate()
try:
    out = proc.stdout.read()
except Exception:
    out = ''
print((out.strip().splitlines() or ['no log'])[0])


def classify(f):
    if f == [10, 20, 30] * 42:
        return 'mode'
    if f == [200, 10, 10] * 42:
        return 'body'
    return 'black' if sum(f) == 0 else 'other'


seq = [classify(f) for _, f in frames]
runs = []
for k in seq:
    if runs and runs[-1][0] == k:
        runs[-1][1] += 1
    else:
        runs.append([k, 1])
print('timeline:', ' -> '.join(f'{k} x{n}' for k, n in runs))
