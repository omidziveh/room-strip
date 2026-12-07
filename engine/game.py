#!/usr/bin/env python3
"""LED-dot — a passive one-dimensional survival game for the WLED strip.

A white dot lives on a straight strip. The room's two end walls creep inward.
Amber walls flicker into existence, then solidify; anything caught inside one
is dead. The dot has exactly one instinct: hold speed, and commit to the last
pixel it believes it can still stop in. It is slightly wrong about its own
brakes, and the faster it goes the more wrong it is.

Deaths: "caught"   a wall solidified around the dot
        "struck"   the dot was still inside it a frame later
        "crushed"  the two end walls met the dot

Output is WLED realtime UDP (DRGB) — same pipe screen.py and dance.py use.

    python game.py --dry --bench 300        # headless: print run lengths
    python game.py                          # live on the strip
"""
import argparse
import math
import os
import random
import socket
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import numpy as np

from strip_order import order_frame

IP = '192.168.43.69'
PORT = 21324
BEST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dot_best.txt')

# reference tuning, defined for a 120-pixel strip and scaled by u = count/120
REF = 120.0
A_REF = 140.0        # dot acceleration / braking, px/s^2
V0_REF = 34.0        # dot top speed at t=0, px/s
MARG_REF = 1.5       # px the dot leaves between itself and a wall
WARN = 0.75          # s a wall flickers before it solidifies
CLOSE_REF = 1.15     # px/s each end wall creeps inward
BLOCK_MIN, BLOCK_MAX = 3, 12


class Game:
    def __init__(self, count=42, close=CLOSE_REF, spawn=2.6, ramp=1.03,
                 dot=1.0, seed=None, persist=True, play=False):
        self.n = count
        self.u = count / REF
        self.A = A_REF * self.u
        self.V0 = V0_REF * self.u
        self.MARG = max(0.4, MARG_REF * self.u)
        self.close = close * self.u
        self.spawn_every = spawn
        self.ramp = ramp
        self.dot = dot
        self.persist = persist
        self.play = play
        self.want = 1 if play else 0      # player's chosen heading, 0 = autopilot
        self.rng = random.Random(seed)
        self.best = self.load_best() if persist else None
        self.runs = 0
        self.deaths = {}
        self.new_run()

    # ---------------------------------------------------------------- state
    def new_run(self):
        self.t = 0.0
        self.x = self.n * 0.5
        self.v = 0.0
        self.dir = 1
        self.L = 0.0
        self.R = float(self.n - 1)
        self.blocks = []          # {a, b, warn}
        self.heat = np.zeros(self.n, np.float32)
        self.ghost = np.zeros(self.n, np.float32)
        self.e = 0.03 + self.rng.random() * 0.05      # optimism about its brakes
        self.e_now = self.e * (0.5 + self.rng.random())
        self.cool = 0.0
        self.spawn_t = 0.0
        self.phase = 'live'
        self.dt0 = 0.0
        self.how = ''

    @staticmethod
    def load_best():
        try:
            return float(open(BEST_FILE).read().strip())
        except Exception:
            return None

    def save_best(self):
        if not self.persist:
            return
        try:
            with open(BEST_FILE, 'w') as f:
                f.write('%.1f' % self.best)
        except OSError:
            pass

    def die(self, how):
        self.phase = 'dying'
        self.dt0 = 0.0
        self.how = how
        self.runs += 1
        self.deaths[how] = self.deaths.get(how, 0) + 1
        if self.best is None or self.t > self.best:
            self.best = self.t
            self.save_best()

    def free(self, a, b):
        for o in self.blocks:
            if not (b + 2 * self.u < o['a'] or a > o['b'] + 2 * self.u):
                return False
        return b < self.R - self.u and a > self.L + self.u

    def try_spawn(self):
        vmax = self.V0 * (self.ramp ** self.t)
        span = self.R - self.L - 2 * self.u
        if span <= 2.0:
            return
        for _ in range(8):
            w = max(2.0, self.rng.uniform(BLOCK_MIN, BLOCK_MAX) * self.u)
            a = self.L + self.u + self.rng.random() * (span - w)
            b = a + w
            if b > self.R - self.u or not self.free(a, b):
                continue
            if a < self.x < b:      # on top of the dot: only if it can sprint clear
                if min(self.x - a, b - self.x) > vmax * WARN * 0.7:
                    continue
            self.blocks.append({'a': a, 'b': b, 'warn': WARN})
            return

    def _autopilot(self, dt):
        """The ghost's instincts: hold speed, brake at the last pixel it believes in."""
        d = self.v * self.v / (2 * self.A)
        inside = next((o for o in self.blocks if o['a'] < self.x < o['b']), None)
        if inside:
            self.dir = -1 if (self.x - inside['a']) < (inside['b'] - self.x) else 1
            return d
        gap = self.R - self.x if self.dir > 0 else self.x - self.L
        for o in self.blocks:
            if self.dir > 0:
                if o['a'] >= self.x:
                    gap = min(gap, o['a'] - self.x)
            elif o['b'] <= self.x:
                gap = min(gap, self.x - o['b'])
        self.cool = max(0.0, self.cool - dt)
        if self.cool <= 0 and gap <= d / (1 + self.e_now) + self.MARG:
            self.dir = -self.dir
            self.e_now = self.e * (0.5 + self.rng.random())
            self.cool = 0.08
            gi = int(round(self.x))
            if 0 <= gi < self.n:
                self.ghost[gi] = 0.85
        return d

    # ---------------------------------------------------------------- physics
    def step(self, dt):
        if self.phase == 'dying':
            self.dt0 += dt
            if self.dt0 > 1.8:
                self.new_run()
            return

        self.t += dt
        vmax = self.V0 * (self.ramp ** self.t)

        self.L = min(self.L + self.close * dt, self.R)
        self.R = max(self.R - self.close * dt, self.L)
        if self.R - self.L < 4 * self.u:
            self.die('crushed')
            return

        for o in self.blocks:
            if o['warn'] > 0:
                o['warn'] -= dt
                if o['warn'] <= 0:
                    o['warn'] = 0.0
                    if o['a'] < self.x < o['b']:
                        self.die('caught')
                        return

        if self.play:
            if self.want:
                self.dir = self.want
        else:
            self._autopilot(dt)

        tgt = self.dir * vmax
        self.v += max(-self.A * dt, min(self.A * dt, tgt - self.v))
        self.x += self.v * dt
        if self.x <= self.L or self.x >= self.R:
            # the room's own walls are cushioned: a human only has left/right, so bouncing
            # off the strip ends is free. What kills you is an amber wall, or the squeeze.
            if self.play and (self.R - self.L) > 4 * self.u:
                self.x = min(max(self.x, self.L + 0.01), self.R - 0.01)
                self.dir = -self.dir
                self.want = self.dir
                self.v = -self.v
                gi = int(round(self.x))
                if 0 <= gi < self.n:
                    self.ghost[gi] = 0.5
            else:
                self.die('crushed')
                return
        for o in self.blocks:
            if o['warn'] <= 0 and o['a'] < self.x < o['b']:
                self.die('struck')
                return

        self.spawn_t += dt
        if self.spawn_t > self.spawn_every:
            self.spawn_t = 0.0
            self.try_spawn()

        hi = int(round(self.x))
        if 0 <= hi < self.n:
            self.heat[hi] = min(1.2, self.heat[hi] + 0.55)
        self.heat *= math.exp(-dt / 0.20)
        self.ghost *= math.exp(-dt / 3.5)

    # ---------------------------------------------------------------- render
    def frame(self, clock):
        n = self.n
        px = np.zeros((n, 3), np.float32)
        px[:, 0], px[:, 1], px[:, 2] = 16, 18, 22

        idx = np.arange(n) + 0.5
        out = (idx < self.L + 0.5) | (idx > self.R + 0.5)
        if out.any():
            edge = (np.abs(idx - self.L) < 1.1) | (np.abs(idx - self.R) < 1.1)
            k = np.where(edge, 1.5, 0.55)[out]
            px[out, 0] = 190 * k
            px[out, 1] = 26 * k
            px[out, 2] = 22 * k

        flick = 0.55 + 0.45 * math.sin(clock / 0.045)
        for o in self.blocks:
            sel = (idx >= o['a']) & (idx < o['b'])
            if not sel.any():
                continue
            if o['warn'] > 0:
                k = np.full(sel.sum(), flick * 0.55)
            else:
                e = (np.abs(idx[sel] - o['a']) < 1.1) | (np.abs(idx[sel] - o['b']) < 1.1)
                k = np.where(e, 1.35, 0.5)
            px[sel, 0] = 255 * k
            px[sel, 1] = 138 * k
            px[sel, 2] = 44 * k

        g = self.ghost
        m = g > 0.02
        px[m, 0] += 40 * g[m]
        px[m, 1] += 92 * g[m]
        px[m, 2] += 230 * g[m]

        h = self.heat * 0.5
        m = h > 0.02
        px[m, 0] += 8 * h[m]
        px[m, 1] += 140 * h[m]
        px[m, 2] += 220 * h[m]

        fade = 1.0
        if self.phase == 'dying':
            fade = max(0.0, 1 - self.dt0 / 0.85)
        w = 1 - np.abs(idx - self.x) / max(1.25, 1.75 * self.u)
        w = np.clip(w, 0, 1) * fade * self.dot
        if w.any():
            px[:, 0] = px[:, 0] * (1 - w) + 236 * w
            px[:, 1] = px[:, 1] * (1 - w) + 248 * w
            px[:, 2] = px[:, 2] * (1 - w) + 255 * w

        return np.clip(px, 0, 255).astype(np.uint8)



PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="theme-color" content="#0b0b0c">
<title>Dot game</title>
<style>
 *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
 html,body{margin:0;height:100%;overflow:hidden}
 body{background:#0b0b0c;color:#eee;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
      display:flex;flex-direction:column;user-select:none;touch-action:manipulation}
 .top{padding:18px 20px 6px;text-align:center}
 .t{font-size:64px;font-weight:200;letter-spacing:-2px;line-height:1;font-variant-numeric:tabular-nums}
 .t small{font-size:18px;font-weight:400;opacity:.5;letter-spacing:0}
 .sub{margin-top:10px;font-size:14px;color:#8a8a90;font-variant-numeric:tabular-nums}
 .bar{height:4px;background:#1b1b1e;border-radius:2px;margin:14px 20px 0;overflow:hidden}
 .bar i{display:block;height:100%;width:100%;background:#c8402a;transition:width .12s linear}
 .msg{text-align:center;font-size:13px;color:#c8402a;height:18px;margin-top:8px;letter-spacing:.08em;text-transform:uppercase}
 .pads{flex:1;display:flex;gap:12px;padding:14px 16px 20px;align-items:stretch}
 .pad{flex:1;border:1px solid #2a2a2e;background:#151517;border-radius:22px;display:flex;
      align-items:center;justify-content:center;font-size:46px;color:#e8e8ea;transition:background .06s}
 .pad.on{background:#2b2b30;border-color:#8f8f98}
 .pad:active{background:#33333a}
</style></head><body>
<div class="top">
  <div class="t"><span id="t">0.0</span><small>s</small></div>
  <div class="sub">best <span id="b">—</span> · room <span id="r">__N__</span></div>
</div>
<div class="bar"><i id="bar"></i></div>
<div class="msg" id="msg"></div>
<div class="pads">
  <div class="pad" data-d="-1">&#9664;</div>
  <div class="pad" data-d="1">&#9654;</div>
</div>
<script>
const NM=__N__;
let dir=1, lastPhase='';
function press(d){ if(dir===d) return; dir=d; buzz();
  document.querySelectorAll('.pad').forEach(p=>p.classList.toggle('on', +p.dataset.d===d));
  fetch('/press?d='+d,{keepalive:true}).catch(()=>{}); }
function buzz(){ if(navigator.vibrate) navigator.vibrate(8); }
document.querySelectorAll('.pad').forEach(p=>{
  p.addEventListener('pointerdown',e=>{e.preventDefault();press(+p.dataset.d);});
});
addEventListener('keydown',e=>{
  if(e.key==='ArrowLeft'||e.key==='a')press(-1);
  if(e.key==='ArrowRight'||e.key==='d')press(1);
});
async function poll(){
  try{
    const s=await (await fetch('/state',{cache:'no-store'})).json();
    document.getElementById('t').textContent=s.t.toFixed(1);
    document.getElementById('b').textContent=s.best===null?'—':s.best.toFixed(1);
    document.getElementById('r').textContent=s.room.toFixed(0);
    document.getElementById('bar').style.width=Math.max(0,Math.min(100,s.room/NM*100))+'%';
    document.getElementById('msg').textContent=s.phase==='dying'?s.how:'';
    if(s.phase==='dying'&&lastPhase!=='dying'&&navigator.vibrate) navigator.vibrate([30,60,30]);
    lastPhase=s.phase;
  }catch(e){}
  setTimeout(poll,250);
}
press(1); poll();
</script></body></html>"""

# -------------------------------------------------------------------- output
def make_sender(ip, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(frame):
        try:
            sock.sendto(bytes((2, 2)) + frame.tobytes(), (ip, port))
        except OSError:
            pass
    return send



def bench(count, seconds, close, spawn, ramp, seed):
    g = Game(count, close, spawn, ramp, seed=seed, persist=False)
    dt, t = 1 / 120, 0.0
    while t < seconds:
        g.step(dt)
        t += dt
    print(f'count={count} sim={seconds:.0f}s runs={g.runs} best={g.best and round(g.best,1)} '
          f'deaths={g.deaths} mean_run={g.best and round(seconds / max(1,g.runs),1)}')


def serve_control(g, port=8091):
    """Phone page + two-button steering for --play."""
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, body, ctype):
            b = body.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path == '/':
                return self._reply(PAGE.replace('__N__', str(g.n)), 'text/html; charset=utf-8')
            if u.path == '/press':
                d = urllib.parse.parse_qs(u.query).get('d', ['0'])[0]
                if g.phase != 'dying' and d in ('-1', '1'):
                    g.want = int(d)
                return self._reply('{"ok":true,"dir":%d}' % g.want, 'application/json')
            if u.path == '/state':
                best = 'null' if g.best is None else '%.1f' % g.best
                return self._reply(
                    '{"t":%.1f,"best":%s,"room":%.1f,"phase":"%s","how":"%s","dir":%d}'
                    % (g.t, best, g.R - g.L, g.phase, g.how, g.dir), 'application/json')
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default=IP)
    ap.add_argument('--port', type=int, default=PORT)
    ap.add_argument('--count', type=int, default=42)
    ap.add_argument('--fps', type=float, default=40)
    ap.add_argument('--close', type=float, default=CLOSE_REF)
    ap.add_argument('--spawn', type=float, default=2.6)
    ap.add_argument('--ramp', type=float, default=1.03)
    ap.add_argument('--dot', type=float, default=1.0)
    ap.add_argument('--seconds', type=float, default=0)
    ap.add_argument('--seed', type=int, default=None)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--bench', type=float, default=0)
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--play', action='store_true', help='you steer, via the phone page')
    ap.add_argument('--http-port', type=int, default=8091)
    args = ap.parse_args()

    if args.bench:
        bench(args.count, args.bench, args.close, args.spawn, args.ramp, args.seed)
        return

    g = Game(args.count, args.close, args.spawn, args.ramp, args.dot, args.seed,
             play=args.play)
    send = (lambda f: None) if args.dry else make_sender(args.ip, args.port)
    print(f'game: count={args.count} fps={args.fps} close={args.close} '
          f'spawn={args.spawn} play={args.play} -> {args.ip}:{args.port}', flush=True)
    if args.play:
        serve_control(g, args.http_port)
        print(f'control: http://0.0.0.0:{args.http_port}', flush=True)

    dt = 1 / 120
    acc = 0.0
    last = time.time()
    start = last
    frames = 0
    stat_at = last
    clock = 0.0

    while True:
        now = time.time()
        acc += now - last
        last = now
        clock += 1 / args.fps
        guard = 0
        while acc >= dt and guard < 60:
            g.step(dt)
            acc -= dt
            guard += 1
        send(g.frame(clock))
        frames += 1

        if args.stats and now - stat_at >= 2.0:
            print(f'fps~{frames / (now - stat_at):.0f} run={g.t:.1f}s '
                  f'best={g.best and round(g.best, 1)} room={g.R - g.L:.0f}px '
                  f'walls={len(g.blocks)} phase={g.phase}', flush=True)
            frames = 0
            stat_at = now
        if args.seconds and now - start >= args.seconds:
            print(f'done: runs={g.runs} best={g.best and round(g.best,1)} deaths={g.deaths}', flush=True)
            return

        sleep = 1 / args.fps - (time.time() - now)
        if sleep > 0:
            time.sleep(sleep)


if __name__ == '__main__':
    main()
