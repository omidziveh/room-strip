"""Bench the sACN (E1.31) input: does a real DMX-over-IP packet reach the pixels?

The encoder here is written from ANSI E1.31 independently of director.parse_sacn,
so a shared misunderstanding cannot make both sides agree on wrong offsets.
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

N = 42
SINK = ('127.0.0.1', 22095)
MODE, BODY, HTTP, SACN = 21415, 21416, 8092, 21568
CID = bytes(range(16))
frames = []
stop = False
failures = []


def check(label, ok, detail=''):
    print(f'  {"PASS" if ok else "FAIL"}  {label} {detail}')
    if not ok:
        failures.append(label)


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


def sacn_packet(universe, slots, priority=100, seq=0, start_code=0,
                root_vec=4, framing_vec=2):
    """Build an E1.31 data packet (ANSI E1.31-2018 layout, 126-byte header)."""
    values = bytes([start_code]) + bytes(slots)
    dmp_len = 10 + len(values)                     # flags/length .. property values
    framing_len = 77 + dmp_len                     # vector .. end
    root_len = 22 + framing_len                    # vector .. end
    p = bytearray()
    p += b'\x00\x10' + b'\x00\x00'                 # preamble, postamble
    p += b'ASC-E1.17\x00\x00\x00'                  # ACN packet identifier
    p += bytes([0x70 | (root_len >> 8), root_len & 0xFF])
    p += root_vec.to_bytes(4, 'big')
    p += CID
    p += bytes([0x70 | (framing_len >> 8), framing_len & 0xFF])
    p += framing_vec.to_bytes(4, 'big')
    p += b'HERMES-BENCH'.ljust(64, b'\x00')        # source name
    p += bytes([priority, 0, 0, seq & 0xFF, 0])    # priority, reserved, seq, options
    p += universe.to_bytes(2, 'big')
    p += bytes([0x70 | (dmp_len >> 8), dmp_len & 0xFF])
    p += bytes([0x02, 0xA1])                       # set-property, addr type & data type
    p += (0).to_bytes(2, 'big') + (1).to_bytes(2, 'big')
    p += len(values).to_bytes(2, 'big')
    p += values
    return bytes(p)


OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, **p):
    url = f'http://127.0.0.1:{HTTP}' + path
    if p:
        from urllib.parse import urlencode
        url += '?' + urlencode(p)
    with OP.open(url, timeout=5) as r:
        return json.loads(r.read().decode())


def logical(frame):
    return strip_order.order(frame)


def newest(seconds=0.4):
    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(0.05)
    return logical([f for t, f in frames if t >= t0 - seconds][-1])


threading.Thread(target=sink, daemon=True).start()
proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'director.py'), '--no-notify',
     '--out-ip', SINK[0], '--out-port', str(SINK[1]),
     '--in-port', str(MODE), '--body-port', str(BODY),
     '--http-port', str(HTTP), '--sacn-port', str(SACN),
     '--sacn-universes', '1'],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)
sx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
mode_tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
MODE_FRAME = bytes([2, 2] + [10, 20, 30] * N)
seq = 0


def stream(slots, seconds=0.5, universe=1, **kw):
    global seq
    t0 = time.time()
    while time.time() - t0 < seconds:
        seq = (seq + 1) % 256
        sx.sendto(sacn_packet(universe, slots, seq=seq, **kw), ('127.0.0.1', SACN))
        time.sleep(0.03)


print('pixel mapping: pixel 0 red, pixel 41 blue, everything else green')
slots = [0, 200, 0] * N
slots[0:3] = [255, 0, 0]
slots[41 * 3:41 * 3 + 3] = [0, 0, 255]
stream(slots, 0.6)
fr = newest()
check('pixel 0', fr[0:3] == [255, 0, 0], f'{fr[0:3]}')
check('pixel 41', fr[41 * 3:41 * 3 + 3] == [0, 0, 255], f'{fr[41*3:41*3+3]}')
check('pixel 20 is the middle slot value', fr[20 * 3:20 * 3 + 3] == [0, 200, 0],
      f'{fr[20*3:20*3+3]}')
check('/state counts sACN', get('/state')['sacn']['packets'] > 5,
      f"({get('/state')['sacn']['packets']} packets)")

class Streamer(threading.Thread):
    """Keep sending one payload until stopped, so a check can hold a frame still."""

    def __init__(self, slots, universe=1, **kw):
        super().__init__(daemon=True)
        self.slots, self.universe, self.kw = slots, universe, kw
        self.on = True

    def run(self):
        while self.on:
            seq_local = int(time.time() * 1000) % 256
            sx.sendto(sacn_packet(self.universe, self.slots, seq=seq_local, **self.kw),
                      ('127.0.0.1', SACN))
            time.sleep(0.03)


def assert_ignored(label, **kw):
    """Hold a valid frame; flood with the bad one; the valid frame must survive."""
    good, bad = Streamer(slots), Streamer([9, 9, 9] * N, **kw)
    good.start()
    bad.start()
    time.sleep(0.5)
    shot = [logical(f) for t, f in frames if t >= time.time() - 0.35]
    good.on = bad.on = False
    time.sleep(0.1)
    ok = bool(shot) and all(f[0:3] == [255, 0, 0] for f in shot)
    check(label, ok, f'({len(shot)} frames, first {shot[0][0:3] if shot else None})')


print('streams that must be ignored while a valid one is live')
assert_ignored('universe 2 does not paint the strip', universe=2)
assert_ignored('0xDD start code is ignored', start_code=0xDD)
assert_ignored('bad framing vector is ignored', framing_vec=0)

print('freshness: the mode takes the strip back when sACN stops')
t0 = time.time()
while time.time() - t0 < 1.6:                 # keep the mode alive past the expiry
    mode_tx.sendto(MODE_FRAME, ('127.0.0.1', MODE))
    time.sleep(0.05)
fr = newest(0.3)
check('mode resumed', fr[0:3] == [10, 20, 30], f'{fr[0:3]}')
check('sacn age reported', get('/state')['sacn']['age_ms'] > 1000,
      f"({get('/state')['sacn']['age_ms']} ms)")

proc.terminate()
stop = True
out = (proc.stdout.read() or '').splitlines()
print('log:', [l for l in out if 'sacn' in l][:2])
print('\nRESULT:', 'all checks passed' if not failures else f'FAILED {failures}')
sys.exit(1 if failures else 0)
