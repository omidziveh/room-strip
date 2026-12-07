#!/usr/bin/env python3
"""_bench_native.py — the native regime, proved offline. No node, no strip.

Run after touching nodefx.py or the native half of director.py:

    python _bench_native.py

It checks the five things that can silently break, in the order they would bite:

  1. NodeOut posts ONCE per state change — 40 loop frames must not become 40 POSTs;
  2. the hand-back to streaming posts `bri:255` exactly once, on the transition, and
     never again (a per-frame hand-back would be the very cost this change removes);
  3. the ladder: native loses to body/gestures and beats sacn/mode; a stale poster
     hands the strip back by itself;
  4. the hysteresis on gestures: a comet is a node effect in the native regime and a
     streamed comet in the stream regime;
  5. the glare budget: no persistent look is allowed to jump to full brightness.

It also serves the real `director.Handler` on an ephemeral port and POSTs a spec, so
the endpoint that every native mode calls is exercised end to end.
"""
import json
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import director
import nodefx

PASS = FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'  ok    {name}')
    else:
        FAIL += 1
        print(f'  FAIL  {name}  {detail}')


def reset():
    """A clean director: no channels, no events, no regime memory."""
    with director._lock:
        director._native.clear()
        director._events.clear()
        director._last_by_app.clear()
        director._node_q.queue.clear()
    director._solid = None
    director._fx = None
    director._bar = None
    director._ask = None
    director._index = None
    director._body_frame = director._body_t = 0
    director._body_frame = None
    director._mode_frame = None
    director._mode_t = 0.0
    director._game_frame = None
    director._game_t = 0.0
    director._sacn_frame = None
    director._sacn_t = 0.0
    director._regime = None
    for k in list(director._stats):
        director._stats[k] = 0


# ---------------------------------------------------------------- 1 + 2: NodeOut
def bench_nodeout():
    print('\n== NodeOut: dedupe, hand-back, throttle ==')
    reset()
    posts = []
    out = director.NodeOut(posts.append, min_gap=0.0)

    now = 1000.0
    for i in range(40):                      # one second of the 40 fps loop
        out.emit(nodefx.body('working'), now + i / 40.0)
    check('40 frames of the same state -> exactly 1 POST', len(posts) == 1, f'{len(posts)}')

    out.emit(nodefx.body('waiting'), now + 1.0)
    check('a state change -> a second POST', len(posts) == 2, f'{len(posts)}')
    check('the POSTed spec is the new look',
          posts[-1]['seg'][0]['fx'] == nodefx.FX['breathe'])

    for i in range(10):
        out.emit(None, now + 2.0 + i / 40.0)
    check('leaving native posts HAND_BACK once', posts.count(nodefx.HAND_BACK) == 1,
          f'{posts.count(nodefx.HAND_BACK)}')
    check('HAND_BACK is the last post', posts[-1] == nodefx.HAND_BACK)
    check('streaming frames post nothing else', len(posts) == 3, f'{len(posts)}')

    posts.clear()
    out2 = director.NodeOut(posts.append, min_gap=0.5)
    out2.emit(nodefx.body('idle'), 1000.0)
    r = out2.emit(nodefx.body('working'), 1000.1)
    check('inside min_gap the change is deferred, not dropped', r == 'throttled' and len(posts) == 1)
    out2.emit(nodefx.body('working'), 1000.6)
    check('the deferred change lands on the next allowed frame', len(posts) == 2,
          f'{len(posts)}')
    check('the deferred POST carries the newest spec, not the stale one',
          posts[-1]['seg'][0]['fx'] == nodefx.FX['sinelon'])

    posts.clear()
    out3 = director.NodeOut(posts.append, min_gap=0.0, reassert=20.0)
    out3.emit(nodefx.body('idle'), 1000.0)
    for i in range(1, 40):
        out3.emit(nodefx.body('idle'), 1000.0 + i * 0.5)
    check('an unchanged look is never re-posted per frame', len(posts) == 1, len(posts))
    out3.emit(nodefx.body('idle'), 1020.5)
    check('the spec is re-asserted after NATIVE_REASSERT_S', len(posts) == 2, len(posts))
    check('the re-asserted spec is identical (a repair, not a change)',
          posts[0] == posts[1])


# ------------------------------------------------------------- 3: the ladder
def bench_ladder():
    print('\n== compose(): the native rung and freshness ==')
    reset()
    now = time.time()
    director.set_native('mode', nodefx.look('pacific'), now=now)
    frame, src, spec = director.compose(now)
    check('a native mode wins when nothing else is live', src == 'native', src)
    check('a native win carries no frame', frame is None)
    check('the spec is the posted look', spec['seg'][0]['fx'] == nodefx.FX['pacifica'])

    director.set_native('body', nodefx.body('working'), now=now)
    frame, src, spec = director.compose(now)
    check('body outranks a native mode', spec['seg'][0]['fx'] == nodefx.FX['sinelon'],
          nodefx.brief(spec))

    director.set_bar(0.42, now=now)
    frame, src, spec = director.compose(now)
    check('a progress bar takes the strip back to streaming', src == 'bar' and frame is not None,
          src)

    reset()
    now = time.time()
    director.set_native('mode', nodefx.look('candle'), now=now)
    frame, src, spec = director.compose(now + director.NATIVE_STALE_S + 0.5)
    check('a stale native poster hands the strip back', src != 'native', src)

    reset()
    now = time.time()
    director.set_native('mode', nodefx.look('candle'), dur=0.5, now=now)
    frame, src, spec = director.compose(now + 0.6)
    check("a native poster's own dur ends it", src != 'native', src)

    reset()
    now = time.time()
    director.set_native('mode', nodefx.look('candle'), now=now)
    frame, src, spec = director.compose(now + 1.0)
    check('a heartbeat inside NATIVE_STALE_S keeps it alive', src == 'native', src)
    director.set_native('mode', nodefx.look('candle'), now=now + 1.0)
    frame, src, spec = director.compose(now + 2.0)
    check('the heartbeat renews the deadline', src == 'native', src)


# --------------------------------------------------------- 4: gesture hysteresis
def bench_gestures():
    print('\n== gestures: node-played in the native regime, streamed otherwise ==')
    reset()
    now = time.time()
    director.set_native('body', nodefx.body('working'), now=now)
    director._regime = 'native'
    director.new_event('telegram', now=now)
    frame, src, spec = director.compose(now + 0.2)
    check('a notification in the native regime is a node effect',
          src == 'event' and frame is None and spec is not None, src)
    check('the comet keeps the app colour',
          spec['seg'][0]['col'][0] == list(director.style_for('telegram')[0]),
          spec['seg'][0]['col'][0])
    check('the comet is capped at the gesture budget',
          spec['bri'] <= nodefx.NOTICE_BRI)

    reset()
    now = time.time()
    director._regime = 'stream'
    director.new_event('telegram', now=now)
    frame, src, spec = director.compose(now + 0.2)
    check('a notification during a streamed mode stays a streamed comet',
          src == 'event' and frame is not None and spec is None)

    reset()
    now = time.time()
    director._regime = 'native'
    director._solid = {'frame': [40, 27, 19] * director.N, 't0': now, 'dur': None}
    frame, src, spec = director.compose(now)
    check('a held colour in the native regime is a node solid',
          src == 'solid' and frame is None and spec['seg'][0]['fx'] == nodefx.FX['solid'],
          src)
    check('the held colour survives into the spec, undimmed twice',
          spec['seg'][0]['col'][0] == [40, 27, 19], spec['seg'][0]['col'][0])
    check('the held colour does not get the index overlay',
          director.compose(now)[0] is None)


# ------------------------------------------------------------- 5: the budgets
def bench_levels():
    print('\n== budgets and ids ==')
    for name, spec in [(k, nodefx.body(k)) for k in list(nodefx.BODY) + ['off']]:
        check(f'body:{name} bri {spec["bri"]} within the glare budget',
              spec['bri'] <= 160 or name == 'error', spec['bri'])
    for name in nodefx.NATIVE_CYCLE:
        spec = nodefx.look(name)
        check(f'look:{name} bri {spec["bri"]} within the glare budget',
              spec['bri'] <= 120, spec['bri'])
        check(f'look:{name} cross-fades (transition > 0)', spec['transition'] > 0)
    for spec in (nodefx.body('working'), nodefx.look('pacific'), nodefx.notice((1, 2, 3))):
        check('every spec drops the realtime flag', spec['live'] is False)
        check('every spec covers the whole strip',
              spec['seg'][0]['start'] == 0 and spec['seg'][0]['stop'] == director.N)
        check('every spec is JSON-serialisable', bool(json.dumps(spec)))
    check('the rainbow is the one look outside the budget',
          nodefx.rainbow()['bri'] == 255)
    check('notice level matches the director gesture ceiling',
          nodefx.NOTICE_BRI == int(director.MAXLVL * 255), nodefx.NOTICE_BRI)
    # ids recorded from this node's GET /json/eff, firmware 16.0.1
    recorded = {0: 'Solid', 2: 'Breathe', 9: 'Rainbow', 23: 'Strobe', 28: 'Chase',
                66: 'Fire 2012', 87: 'Glitter', 92: 'Sinelon', 101: 'Pacifica',
                102: 'Candle Multi', 104: 'Sunrise'}
    for name, fid in nodefx.FX.items():
        if fid in recorded:
            check(f'fx {fid} is {recorded[fid]}', True)
        else:
            check(f'fx {fid} ({name}) is a recorded id', False, fid)


# --------------------------------------------------------- the real endpoint
def bench_endpoint():
    print('\n== POST /native on the real handler ==')
    reset()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), director.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def post(path, obj):
        req = urllib.request.Request(f'http://127.0.0.1:{port}{path}',
                                     data=json.dumps(obj).encode(),
                                     headers={'Content-Type': 'application/json'})
        return json.loads(op.open(req, timeout=4).read().decode())

    r = post('/native', {'id': 'body', 'state': 'working'})
    check('a body NAME resolves to a spec', r.get('ok') is True and 'sinelon' in r.get('spec', ''), r)
    check('the channel is registered', 'body' in director._native)
    check('the registered spec is the working look',
          director._native['body']['spec']['seg'][0]['fx'] == nodefx.FX['sinelon'])

    r = post('/native', {'id': 'mode', 'spec': nodefx.look('sunrise')})
    check('a raw spec is accepted', r.get('ok') is True and 'sunrise' in r.get('spec', ''), r)

    r = post('/native', {'id': 'mode'})
    check('a spec-less post is refused', 'err' in r, r)

    r = post('/native/clear', {'id': 'mode'})
    check('clear removes one channel', r.get('ok') and 'mode' not in director._native, r)
    check('clear leaves the others alone', 'body' in director._native)

    r = post('/native/clear', {})
    check('clear with no id removes all', not director._native, director._native)

    # /state must report the regime and what is playing, or no client can tell
    st = json.loads(op.open(f'http://127.0.0.1:{port}/state', timeout=4).read().decode())
    for k in ('out', 'node', 'native'):
        check(f'/state carries {k!r}', k in st, sorted(st))

    srv.shutdown()


# --------------------------------------------------------- the repair loop
class FakeNode:
    """A node that lies the way the real one did on 2026-10-29.

    `drop_bri_first` reproduces the measured quirk: a state that lands right after a
    `bri` write reports success and keeps the OLD master dimmer until the dimmer is
    written on its own.
    """

    def __init__(self, drop_bri_first=False):
        self.bri, self.fx = 255, 0
        self.posts = []
        self.drop_bri_first = drop_bri_first
        self.seen_bri_write = False
        self._drop = False

    def post(self, obj):
        self.posts.append(json.loads(json.dumps(obj)))
        if 'seg' not in obj:                     # a bare {"bri": N} hand-back
            self.bri = obj.get('bri', self.bri)
            self.seen_bri_write = True
            self._drop = self.drop_bri_first
            return
        seg = obj['seg'][0]
        self.fx = seg.get('fx', self.fx)
        if self._drop:
            self._drop = False                   # the first spec keeps the old bri
        elif 'bri' in obj:
            self.bri = obj['bri']

    def state(self):
        return {'bri': self.bri, 'seg': [{'fx': self.fx}]}


def bench_repair():
    print('\n== node_apply(): proof, not a success code ==')

    class H(BaseHTTPRequestHandler):
        node = None

        def log_message(self, *a):
            pass

        def _json(self, obj):
            b = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._json(self.node.state())

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            self.node.post(json.loads(self.rfile.read(n).decode() or '{}'))
            self._json({'success': True})

    node = FakeNode(drop_bri_first=True)
    H.node = node
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{srv.server_address[1]}'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # a hand-back first, which is what arms the quirk
    node.post({'bri': 255})
    node.posts.clear()
    status = director.node_apply(opener, url, nodefx.body('working'))
    check('a dropped master bri is repaired, not reported as success',
          'ok' in status and node.bri == 150, status)
    check('the repair re-posted the same spec', len(node.posts) == 2, len(node.posts))
    check('the effect landed too', node.fx == nodefx.FX['sinelon'], node.fx)

    # a second, clean apply (a healthy node from here on) takes exactly one POST
    node.posts.clear()
    node.drop_bri_first = False
    node._drop = False
    status = director.node_apply(opener, url, nodefx.body('idle'))
    check('a good state costs one POST and one read-back',
          len(node.posts) == 1 and 'ok' in status, f'{len(node.posts)} {status}')
    check('the idle look really is the one on the node', node.fx == nodefx.FX['breathe'])

    # an unreachable node must not raise into the worker
    try:
        director.node_apply(opener, 'http://127.0.0.1:1', nodefx.body('idle'))
        check('an unreachable node raises (the worker catches it)', False)
    except OSError:
        check('an unreachable node raises (the worker catches it)', True)
    srv.shutdown()


if __name__ == '__main__':
    bench_nodeout()
    bench_ladder()
    bench_gestures()
    bench_levels()
    bench_endpoint()
    bench_repair()
    print(f'\n{PASS} passed, {FAIL} failed')
    sys.exit(1 if FAIL else 0)
