"""Is the body frame mirrored twice? One lit pixel in, see which index comes out."""
import os
import socket
import subprocess
import sys
import threading
import time

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/
sys.path.insert(0, ENG)
import strip_order

SINK = ('127.0.0.1', 22098)
MODE, BODY, HTTP = 21408, 21409, 8096
out = []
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
            out.append(list(d[2:]))


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE), '--body-port', str(BODY),
     '--http-port', str(HTTP)],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.3)
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def lit_index(frame):
    best, at = -1, -1
    for i in range(len(frame) // 3):
        v = sum(frame[i * 3:i * 3 + 3])
        if v > best:
            best, at = v, i
    return at


def body_frame(pixel):
    px = [0] * 126
    px[pixel * 3:pixel * 3 + 3] = [255, 0, 0]
    return px


for label, payload in (
        ('logical  pixel 0 ->', body_frame(0)),
        ('pre-reversed (what hermes_body sends today) ->',
         strip_order.order(body_frame(0)))):
    out.clear()
    t0 = time.time()
    while time.time() - t0 < 1.2:
        tx.sendto(bytes([2, 2]) + bytes(payload), ('127.0.0.1', BODY))
        time.sleep(0.05)
    time.sleep(0.4)
    idxs = {lit_index(f) for f in out if sum(f) > 0}
    print(f'{label} emitted lit index {sorted(idxs)}  '
          f'(blank frames: {len([f for f in out if sum(f) == 0])})')

proc.terminate()
stop = True
print('STRIP_REVERSED =', strip_order.STRIP_REVERSED)
