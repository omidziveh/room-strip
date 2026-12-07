#!/usr/bin/env python3
"""Chrome's offline dino, squashed onto a one-dimensional LED strip.

There is no vertical axis on a strip, so the jump is carried by two other things:

  * **height becomes brightness.** The runner sits at the left end and glows hotter the higher
    it is; a jump reads as the dot swelling and then settling back.
  * **clearance becomes time.** The runner is only "above" a cactus if it is high enough at the
    exact moment the cactus crosses it. Nothing is drawn above anything — the physics decides.

Everything else is the real game: the world scrolls left, the cactus comes at you, one button,
and the speed keeps climbing until your timing breaks.

    python dino.py --dry --bench 120          # play with two bots, print how long each lasts
    python dino.py                            # autopilot-off demo: it just runs and dies
    python dino.py --play                     # you, on the phone page (:8092)
"""
import argparse
import math
import os
import socket
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import numpy as np

from strip_order import order_frame

IP = '192.168.43.69'
PORT = 21324
BEST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dino_best.txt')

RUN_X = 1.0          # the runner's left edge, in LED indices
RUN_W = 1.5
JUMP_V = 12.0        # take-off speed, height units / s
GRAV = 44.0          # gravity, height units / s^2   (apex 1.64, airtime 0.55 s)
APEX = JUMP_V * JUMP_V / (2 * GRAV)
SPEED0 = 26.0        # px/s at t=0 -- the world must cross the strip in ~1.6 s, or the
RAMP = 1.025         # cactus sits on top of you far longer than the jump lasts
CAP = 2.2            # top speed, as a multiple of SPEED0 (the real dino caps too)
HOPS = 1.2           # seconds between obstacles, kept fixed while the speed rises

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="theme-color" content="#0b0b0c">
<title>Dino</title>
<style>
 *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
 html,body{margin:0;height:100%;overflow:hidden}
 body{background:#0b0b0c;color:#eee;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
      display:flex;flex-direction:column;user-select:none;touch-action:manipulation}
 .top{padding:26px 20px 10px;text-align:center}
 .score{font-size:72px;font-weight:200;letter-spacing:-3px;line-height:1;font-variant-numeric:tabular-nums}
 .sub{margin-top:12px;font-size:14px;color:#8a8a90;font-variant-numeric:tabular-nums}
 .msg{text-align:center;font-size:13px;color:#c8402a;height:20px;margin-top:10px;
      letter-spacing:.1em;text-transform:uppercase}
 .jump{flex:1;margin:8px 16px 20px;border:1px solid #2a2a2e;background:#151517;border-radius:24px;
       display:flex;align-items:center;justify-content:center;font-size:26px;letter-spacing:.24em;
       color:#e8e8ea;transition:background .06s}
 .jump.on{background:#2b2b30;border-color:#8f8f98}
</style></head><body>
<div class="top">
  <div class="score" id="s">0</div>
  <div class="sub">best <span id="b">0</span> · speed <span id="v">10</span> · air <span id="a">–</span></div>
</div>
<div class="msg" id="m"></div>
<div class="jump" id="j">JUMP</div>
<script>
function jump(){ fetch('/jump',{keepalive:true}).catch(()=>{});
  const pad=document.getElementById('j');
  pad.classList.add('on'); setTimeout(()=>pad.classList.remove('on'),90);
  if(navigator.vibrate) navigator.vibrate(6); }
document.getElementById('j').addEventListener('pointerdown',e=>{e.preventDefault();jump();});
addEventListener('keydown',e=>{
  if(e.key===' '||e.key==='ArrowUp'||e.key==='w'){e.preventDefault();jump();}
});
addEventListener('pointerdown',e=>{ if(e.target.id!=='j') jump(); });
let lastRun=1;
async function poll(){
  try{
    const s=await (await fetch('/state',{cache:'no-store'})).json();
    document.getElementById('s').textContent=s.score.toFixed(0);
    document.getElementById('b').textContent=s.best.toFixed(0);
    document.getElementById('v').textContent=s.speed.toFixed(0);
    document.getElementById('a').textContent=s.air?s.y.toFixed(2):'–';
    document.getElementById('m').textContent=s.phase==='dying'?'down':'';
    if(s.phase==='dying'&&lastRun!==s.run){ if(navigator.vibrate) navigator.vibrate([30,60,30]); }
    lastRun=s.run;
  }catch(e){}
  setTimeout(poll,120);
}
poll();
</script></body></html>"""


class Dino:
    def __init__(self, count=42, speed=SPEED0, ramp=RAMP, seed=None, persist=True,
                 bot=False):
        self.n = count
        self.u = count / 42.0
        self.speed0 = speed * self.u
        self.ramp = ramp
        self.rng = np.random.default_rng(seed)
        self.persist = persist
        self.bot = bot
        self.best = self.load_best() if persist else None
        self.runs = 0
        self.run_id = 0
        self.new_run()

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
                f.write('%.0f' % self.best)
        except OSError:
            pass

    def new_run(self):
        self.t = 0.0
        self.score = 0.0
        self.obs = []            # {'x': left edge float, 'w': px, 'h': height}
        self.y = 0.0
        self.vy = 0.0
        self.air = False
        self.phase = 'live'
        self.dt0 = 0.0
        self.spawn_x = float(self.n)   # world position where the next cactus appears
        self.run_id += 1
        self.pressed = False

    # ------------------------------------------------------------------ input
    def jump(self):
        if self.phase == 'live' and not self.air:
            self.air = True
            self.vy = JUMP_V

    # ---------------------------------------------------------------- physics
    def gap_px(self):
        return max(12.0 * self.u, HOPS * self.speed)

    def spawn(self):
        gap = self.gap_px()
        if self.obs and self.obs[-1]['x'] > self.n - gap:
            return
        w = float(self.rng.integers(1, 3)) * self.u
        tall = bool(self.rng.random() < 0.35)
        self.obs.append({'x': float(self.n), 'w': max(1.0, w),
                         'h': 1.2 if tall else 0.5})
        self.spawn_x = float(self.n)

    def step(self, dt):
        if self.phase == 'dying':
            self.dt0 += dt
            if self.dt0 > 1.5:
                self.new_run()
            return

        self.t += dt
        self.speed = min(self.speed0 * (self.ramp ** self.t), self.speed0 * CAP)
        self.score += self.speed * dt

        for o in self.obs:
            o['x'] -= self.speed * dt
        self.obs = [o for o in self.obs if o['x'] + o['w'] > -1]

        if self.bot:
            self.bot_maybe_jump()

        if self.air:
            self.y += self.vy * dt
            self.vy -= GRAV * dt
            if self.y <= 0:
                self.y = 0.0
                self.vy = 0.0
                self.air = False

        for o in self.obs:
            if o['x'] < RUN_X + RUN_W and o['x'] + o['w'] > RUN_X:
                if self.y < o['h']:
                    self.die(o)
                    return

        behind = max([o['x'] for o in self.obs], default=-99)
        if self.t > 2.0 and behind < self.n - self.gap_px():
            self.spawn()

    def bot_maybe_jump(self):
        """Time the take-off so the cactus crosses at the top of the arc."""
        if self.air or not self.obs:
            return
        target = [o for o in self.obs if o['x'] + o['w'] > RUN_X]
        if not target:
            return
        o = min(target, key=lambda o: o['x'])
        t_arrive = (o['x'] + o['w'] / 2 - (RUN_X + RUN_W / 2)) / self.speed
        top = JUMP_V / GRAV          # time to apex
        if top - 0.09 <= t_arrive <= top + 0.04:
            self.jump()

    def die(self, o):
        self.phase = 'dying'
        self.dt0 = 0.0
        self.runs += 1
        if self.best is None or self.score > self.best:
            self.best = self.score
            self.save_best()

    # ----------------------------------------------------------------- render
    def frame(self, clock):
        n = self.n
        px = np.zeros((n, 3), np.float32)
        px[:, 0], px[:, 1], px[:, 2] = 9, 10, 12          # the ground line, nearly dark
        idx = np.arange(n) + 0.5

        for o in self.obs:
            sel = (idx >= o['x']) & (idx < o['x'] + o['w'])
            if not sel.any():
                continue
            k = 1.0 if o['h'] > 1 else 0.5
            px[sel, 0] = 255 * k
            px[sel, 1] = (58 if o['h'] > 1 else 96) * k
            px[sel, 2] = 20 * k

        up = min(1.0, self.y / APEX)
        dead = self.phase == 'dying'
        glow = 0.28 + 0.72 * up
        if dead:
            glow = 0.55 + 0.45 * math.sin(clock / 0.05)
        run = (idx >= RUN_X) & (idx < RUN_X + RUN_W)
        px[run, 0] = 232 * glow
        px[run, 1] = 244 * glow
        px[run, 2] = 255 * glow
        return np.clip(px, 0, 255).astype(np.uint8)


# -------------------------------------------------------------------- output
def make_sender(ip, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(frame):
        try:
            sock.sendto(bytes((2, 2)) + frame.tobytes(), (ip, port))
        except OSError:
            pass
    return send


def bench(count, seconds, bot, speed, ramp, seed):
    d = Dino(count, speed, ramp, seed=seed, persist=False, bot=bot)
    dt, t = 1 / 240, 0.0
    while t < seconds and d.phase != 'dying':
        d.step(dt)
        t += dt
    print(f'count={count} bot={bot} ran={d.t:5.1f}s score={d.score:5.0f} '
          f'speed={d.speed:5.1f} obstacles={len(d.obs)} -> {d.phase}')


def serve_control(d, port):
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
                return self._reply(PAGE, 'text/html; charset=utf-8')
            if u.path == '/jump':
                d.jump()
                return self._reply('{"ok":true}', 'application/json')
            if u.path == '/state':
                best = 'null' if d.best is None else '%.0f' % d.best
                return self._reply(
                    '{"score":%.0f,"best":%s,"speed":%.1f,"air":%s,"y":%.2f,'
                    '"phase":"%s","run":%d}'
                    % (d.score, best, d.speed, 'true' if d.air else 'false', d.y,
                       d.phase, d.run_id), 'application/json')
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
    ap.add_argument('--speed', type=float, default=SPEED0)
    ap.add_argument('--ramp', type=float, default=RAMP)
    ap.add_argument('--seed', type=int, default=None)
    ap.add_argument('--seconds', type=float, default=0)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--bench', type=float, default=0)
    ap.add_argument('--bot', action='store_true')
    ap.add_argument('--play', action='store_true', help='the phone page is the button')
    ap.add_argument('--http-port', type=int, default=8092)
    ap.add_argument('--stats', action='store_true')
    args = ap.parse_args()

    if args.bench:
        for bot in (False, True):
            bench(args.count, args.bench, bot, args.speed, args.ramp, args.seed)
        return

    d = Dino(args.count, args.speed, args.ramp, args.seed, bot=args.bot)
    send = (lambda f: None) if args.dry else make_sender(args.ip, args.port)
    print(f'dino: count={args.count} fps={args.fps} speed={args.speed} ramp={args.ramp} '
          f'play={args.play} -> {args.ip}:{args.port}', flush=True)
    if args.play:
        serve_control(d, args.http_port)
        print(f'control: http://0.0.0.0:{args.http_port}', flush=True)

    dt = 1 / 240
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
        while acc >= dt and guard < 120:
            d.step(dt)
            acc -= dt
            guard += 1
        send(d.frame(clock))
        frames += 1

        if args.stats and now - stat_at >= 2.0:
            print(f'fps~{frames / (now - stat_at):.0f} score={d.score:.0f} '
                  f'speed={d.speed:.1f} air={d.air} obs={len(d.obs)} phase={d.phase}',
                  flush=True)
            frames = 0
            stat_at = now
        if args.seconds and now - start >= args.seconds:
            print(f'done: runs={d.runs} best={d.best and round(d.best)}', flush=True)
            return

        sleep = 1 / args.fps - (time.time() - now)
        if sleep > 0:
            time.sleep(sleep)


if __name__ == '__main__':
    main()
