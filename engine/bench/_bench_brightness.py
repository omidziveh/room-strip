#!/usr/bin/env python3
"""Bench the strip's comfortable brightness — hold one state, step the gain.

Streams through the same pipeline the body uses (draw -> blur -> emit -> dither)
straight to WLED, so what you see here is what the body will show; only the gain
(or gamma) changes between steps.

The director must NOT be running while this runs: it keeps streaming its own mode
at 40 fps and two free-running writers tear the frames. Stop it, bench, restart.

Usage:
  python _bench_brightness.py --state waiting --gains 0.2,0.35,0.5,0.7,1.0
  python _bench_brightness.py --state idle --gains 0.5 --hold 20 --repeat
  python _bench_brightness.py --state working --gain 0.5 --sigma 2.4

Every step prints `step k/n gain=.. gamma=.. hold=..s mean=..`, so the answer
"the 3rd one was the last comfortable" maps to a number in the log.
"""
import argparse
import math
import os
import socket
import sys

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import precise
import hermes_body as hb

BF = os.path.join(hb.HERE, 'brightness_test.log')


def log(line):
    print(line, flush=True)
    try:
        with open(BF, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def mean_code(frame):
    return sum(frame) / float(len(frame))


def stream(sock, dest, state, seconds, gain, gamma, kernel, fps=hb.FPS):
    """Send `state` for `seconds` at the given gain; returns mean wire code."""
    clock = precise.Clock(fps)
    res = [0.0] * (3 * hb.N)
    acc, n = 0.0, 0
    while clock.now() < seconds:
        t = clock.now()
        frame = hb.quantise(hb.emit(hb.blur(hb.draw(state, t), kernel), gain, gamma), res)
        acc += mean_code(frame)
        n += 1
        try:
            sock.sendto(bytes([2, 2]) + bytes(frame), dest)
        except OSError:
            pass
        clock.wait()
    return acc / max(1, n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', default='waiting',
                    choices=['idle', 'working', 'waiting', 'error', 'off'])
    ap.add_argument('--gains', default='', help='comma list, e.g. 0.2,0.35,0.5,0.7,1.0')
    ap.add_argument('--gain', type=float, default=None, help='a single gain instead')
    ap.add_argument('--gamma', type=float, default=hb.DEF_GAMMA)
    ap.add_argument('--sigma', type=float, default=hb.DEF_SIGMA)
    ap.add_argument('--hold', type=float, default=8.0, help='seconds per step')
    ap.add_argument('--gap', type=float, default=1.0,
                    help='seconds of black between steps, so the eye resets')
    ap.add_argument('--repeat', action='store_true', help='loop the list instead of exiting')
    ap.add_argument('--out-ip', default='192.168.43.69')
    ap.add_argument('--out-port', type=int, default=21324)
    args = ap.parse_args()

    gains = [float(x) for x in args.gains.split(',') if x.strip()] if args.gains else []
    if args.gain is not None:
        gains = [args.gain]
    if not gains:
        gains = [0.2, 0.35, 0.5, 0.7, 1.0]

    kernel = hb.make_kernel(args.sigma)
    dest = (args.out_ip, args.out_port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sharp = precise.begin()
    log(f'--- bench start state={args.state} gamma={args.gamma:.2f} '
        f'sigma={args.sigma:.2f} hold={args.hold:.0f}s -> {dest[0]}:{dest[1]} '
        f'(1ms timer={"yes" if sharp else "no"})')
    try:
        while True:
            for k, g in enumerate(gains, 1):
                log(f'step {k}/{len(gains)} gain={g:.3f} gamma={args.gamma:.2f} '
                    f'hold={args.hold:.0f}s')
                m = stream(sock, dest, args.state, args.hold, g, args.gamma, kernel)
                log(f'    mean_wire_code={m:.1f}')
                if args.gap > 0:
                    stream(sock, dest, 'off', args.gap, 0.0, 1.0, kernel)
            if not args.repeat:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stream(sock, dest, 'off', 0.5, 0.0, 1.0, kernel)
        log('--- bench end (strip released; WLED falls back to its preset)')
        precise.end()


if __name__ == '__main__':
    main()
