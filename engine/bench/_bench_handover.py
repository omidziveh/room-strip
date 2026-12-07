"""End-to-end: does the director actually emit the body at 40 fps, and hand back?

Spawns a forced copy of hermes_body pointed at the director's real body port
(21326), samples the director and the strip while it runs, then stops it and
confirms the strip returns to the running mode.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ENG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # engine/, one level up from bench/


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode())


def wled():
    d = get('http://192.168.43.69/json')
    return d['info']['leds']['fps'], d['state']['bri'], d['state']['on']


def state():
    d = get('http://127.0.0.1:8095/state')
    return d['stats'], d['mode_packet_age_ms']


print('before:', wled(), state()[0]['body_packets'])

proc = subprocess.Popen(
    [sys.executable, os.path.join(ENG, 'hermes_body.py'), '--force',
     '--out-ip', '127.0.0.1', '--out-port', '21326'],
    cwd=ENG, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(4.0)
b0 = state()[0]['body_packets']
fps1 = wled()
print('while body streams (t=4s):', fps1, 'body_packets', b0)
time.sleep(2.0)
b1 = state()[0]['body_packets']
print(f'while body streams (t=6s): {wled()} body_packets {b1} '
      f'(+{b1 - b0} in 2 s -> {b1 - b0:.0f}/2 packets)')
time.sleep(2.0)
b2 = state()[0]['body_packets']
print(f'while body streams (t=8s): {wled()} body_packets {b2} '
      f'(+{b2 - b1} in 2 s)')

proc.terminate()
proc.wait(timeout=5)
print('\nbody stopped; waiting for the hand-back')
for k in (0.4, 0.9, 1.6):
    time.sleep(k if k == 0.4 else 0.5)
    print(f'  +{k}s:', wled(), 'body_packets', state()[0]['body_packets'])
print('\nlog:', (proc.stdout.read() if proc.stdout else '').strip())
