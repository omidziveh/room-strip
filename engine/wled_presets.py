"""Write a small, curated preset set into the WLED node itself.

Why: the strip's brain is the laptop (director + engines). WLED's own effects and
presets are the only thing that can run with the laptop OFF, and they are also what
any phone can select over plain HTTP from the built-in web UI.

Presets are chosen to mirror the laptop-side looks at the same glare budget
(the bar faces his eyes at 50-60 cm: master bri here is the dimmer, ~0.08-0.28
effective, matching director LEVEL 0.30 / BAR_MAXLVL 0.55).

    python wled_presets.py --install     # write slots 1-8 + boot default
    python wled_presets.py --list        # what is on the node now
    python wled_presets.py --apply 3     # same as tapping it in the web UI
    python wled_presets.py --probe       # does master bri affect realtime?
    python wled_presets.py --off         # strip dark (preset-free)

All HTTP is done through a proxy-less opener: HTTPS_PROXY is exported in this
shell and would otherwise swallow a LAN call.
"""
import argparse
import json
import sys
import time
import urllib.request as U

NODE = 'http://' + os.environ.get('STRIP_NODE_IP', '192.168.43.69')
N_LED = 42

# slot -> (name, bri, fx, sx, ix, palette, colors)
#   fx0 = Solid. Effect ids verified against this node's /json/eff (220 effects).
PRESETS = {
    1: dict(n='Pacifica',   bri=62, fx=101, sx=110, ix=140, pal=0,
            col=[[60, 130, 170], [0, 0, 0], [0, 0, 0]]),
    2: dict(n='Candle',     bri=48, fx=102, sx=70,  ix=128, pal=0,
            col=[[255, 160, 70], [0, 0, 0], [0, 0, 0]]),
    3: dict(n='Sunrise',    bri=72, fx=104, sx=60,  ix=128, pal=13,
            col=[[255, 150, 60], [0, 0, 0], [0, 0, 0]]),
    4: dict(n='Glitter',    bri=55, fx=87,  sx=90,  ix=128, pal=0,
            col=[[120, 92, 64], [255, 255, 255], [0, 0, 0]]),
    5: dict(n='Sinelon',    bri=66, fx=92,  sx=20,  ix=128, pal=0,
            col=[[80, 170, 220], [0, 0, 0], [0, 0, 0]]),
    6: dict(n='Breathe',    bri=52, fx=2,   sx=40,  ix=128, pal=0,
            col=[[70, 170, 210], [0, 0, 0], [0, 0, 0]]),
    # Preset 7 is the BOOT preset, and its `bri` becomes the master dimmer once the
    # laptop streams again — so it must stay at 255 and look dim through its COLOUR.
    # It shipped at bri=20/colour 255,170,120 (same look, same 20-code ember), which
    # cut every realtime frame to 8 % and read as "the bar is dimmed" (2026-10-23).
    7: dict(n='Ember',      bri=255, fx=0,  sx=128, ix=128, pal=0,
            col=[[48, 32, 22], [0, 0, 0], [0, 0, 0]]),
    8: dict(n='Fireplace',  bri=42, fx=66,  sx=90,  ix=128, pal=35,
            col=[[255, 160, 60], [0, 0, 0], [0, 0, 0]]),
}
BOOT_SLOT = 7          # power cycle -> Ember, not WLED's orange default

# What the node shows when no realtime sender is alive (laptop off / director down).
# bri stays 255 so the stored state never dims the live stream: measured on
# 2026-10-23 against a running body stream, the master dimmer costs about 2x across
# its range (pwr 177 at bri 20, 265 at 128, 367 at 255) — not free, and not enough to
# rely on either. All of the dimming is in the COLOUR, which realtime overrides per
# pixel and therefore cannot affect the live look.
FALLBACK = dict(bri=255, fx=0, col=[[48, 32, 22], [0, 0, 0], [0, 0, 0]])


def _opener():
    return U.build_opener(U.ProxyHandler({}))


def get(path):
    return json.load(_opener().open(NODE + path, timeout=8))


def post(obj, path='/json/state'):
    body = json.dumps(obj).encode()
    req = U.Request(NODE + path, data=body,
                    headers={'Content-Type': 'application/json'})
    return _opener().open(req, timeout=8).read().decode() or 'ok'


def state_obj(psl, bri=None, save=None, name=None):
    o = {'on': True,
         'bri': psl['bri'] if bri is None else bri,
         'transition': 7,
         'mainseg': 0,
         'seg': [{'id': 0, 'start': 0, 'stop': N_LED, 'on': True, 'bri': 255,
                  'col': psl['col'], 'fx': psl['fx'], 'sx': psl['sx'],
                  'ix': psl['ix'], 'pal': psl['pal']}]}
    if save is not None:
        o['psave'] = save
        # WLED normally DEFERS a psave to handlePresets() in its main loop, and
        # that whole block is skipped while realtime UDP is flowing (which the
        # director guarantees at 40 fps). Any non-null "o" makes savePreset()
        # take the immediate-write branch instead, so the preset lands even
        # mid-stream. Nothing else in the API reads "o".
        o['o'] = 1
        if name:
            o['n'] = name
    return o


def snapshot():
    s = get('/json/state')
    keep = {k: s[k] for k in ('on', 'bri', 'transition', 'mainseg') if k in s}
    seg = s['seg'][0]
    keep['seg'] = [{k: seg[k] for k in
                    ('id', 'start', 'stop', 'on', 'bri', 'col', 'fx', 'sx', 'ix', 'pal')
                    if k in seg}]
    return keep


def cmd_install():
    before = snapshot()
    print('before:', json.dumps(before))
    for slot in sorted(PRESETS):
        p = PRESETS[slot]
        post(state_obj(p, save=slot, name=p['n']))
        time.sleep(0.15)
        print(f'  saved {slot}: {p["n"]} fx={p["fx"]} bri={p["bri"]}')
    # boot default: never come up on WLED's orange
    post({'def': {'ps': BOOT_SLOT}}, '/json/cfg')
    print(f'boot preset -> {BOOT_SLOT}')
    post(state_obj(dict(FALLBACK, sx=128, ix=128, pal=0), bri=FALLBACK['bri']))
    print('fallback (laptop off) ->', json.dumps(FALLBACK))
    cmd_list()


def cmd_list():
    p = get('/presets.json')
    have = [(int(k), v) for k, v in p.items() if k.isdigit() and v]
    print(f'{len(have)} preset(s) on the node')
    for slot, v in sorted(have):
        q = v
        fx = (q.get('seg') or [{}])[0].get('fx')
        print(f'  {slot:>3}  {q.get("n", "(unnamed)"):<12} fx={fx} bri={q.get("bri")}')


def cmd_apply(slot):
    st = get('/json/state')
    # prior: "ps" is applied through handlePresets() too, so while a mode is
    # streaming the request is accepted and never acted on. Laptop off -> works.
    print(f'applying preset {slot} (brightness on node: {st.get("bri")})')
    post({'ps': slot})


def cmd_off():
    post({'on': False})
    print('strip off')


def cmd_probe():
    """Does WLED's master bri scale realtime (DRGB) output?

    Watched through /json/info leds.pwr (mA). If pwr follows bri while a mode is
    streaming into the node, then a preset's bri is not free to change while the
    laptop drives the strip.
    """
    def pwr():
        return get('/json/info')['leds'].get('pwr')
    a = pwr(); time.sleep(0.4)
    post({'bri': 40}); time.sleep(0.5)
    b = pwr(); time.sleep(0.3)
    post({'bri': 128}); time.sleep(0.4)
    c = pwr()
    print(f'pwr at bri128={a}  bri40={b}  back to 128={c}  ->',
          'bri DOES affect realtime' if b != a and abs(b - a) > 5 else 'bri does NOT affect realtime')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--install', action='store_true')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--apply', type=int)
    ap.add_argument('--off', action='store_true')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--bri', type=int, help='set the node master dimmer (255 = no dimming)')
    a = ap.parse_args()
    if a.install: cmd_install()
    elif a.apply: cmd_apply(a.apply)
    elif a.off: cmd_off()
    elif a.probe: cmd_probe()
    elif a.bri is not None:
        post({'on': True, 'bri': max(0, min(255, a.bri))})
        print('master bri ->', get('/json/state').get('bri'))
    else: cmd_list()
