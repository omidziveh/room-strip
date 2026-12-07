#!/usr/bin/env python3
"""Screen-reactive WLED engine.

Grabs a monitor with mss, averages colour zones, streams DRGB to WLED.
Modes: bottom / top (column band, cropped grab), avg (whole-screen wash),
edge (wrap-around). Zone colours are luma-weighted, an envelope follows the
band's real brightness (dim screen -> dim LEDs), plus saturation/contrast and
a white-balance trim for the strip.
"""
import argparse
import socket
import time

import numpy as np
import mss

from strip_order import order

IP = os.environ.get('STRIP_NODE_IP', '192.168.43.69')
PORT = 21324


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default=IP)
    ap.add_argument('--port', type=int, default=PORT)
    ap.add_argument('--count', type=int, default=42)
    ap.add_argument('--mode', default='bottom', choices=['bottom', 'top', 'avg', 'edge'])
    ap.add_argument('--fps', type=float, default=20)
    ap.add_argument('--gain', type=float, default=1.0)
    ap.add_argument('--smooth', type=float, default=0.55)
    ap.add_argument('--sat', type=float, default=1.55)
    ap.add_argument('--contrast', type=float, default=1.35)
    ap.add_argument('--wb', default='1.0,1.0,0.78')
    ap.add_argument('--sample', type=float, default=0.16)
    ap.add_argument('--skip', type=float, default=0.045)
    ap.add_argument('--envk', type=float, default=0.8)
    ap.add_argument('--monitor', type=int, default=1)
    ap.add_argument('--stats', action='store_true')
    args = ap.parse_args()

    wb = np.array([float(x) for x in args.wb.split(',')], np.float32)

    n = args.count
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(px):
        try:
            sock.sendto(bytes([2, 2]) + bytes(px), (args.ip, args.port))
        except OSError:
            pass  # network blip - keep running, next frame retries

    sct = mss.MSS()
    # A quoted monitor index must not crash the engine when that display is
    # unplugged/powered off: fall back to the highest display that exists
    # (index 0 is the union of all monitors, never a display).
    avail = len(sct.monitors) - 1
    if not 1 <= args.monitor <= avail:
        print(f'monitor {args.monitor} absent ({avail} display(s) present) -> using {max(1, avail)}',
              flush=True)
        args.monitor = max(1, avail)
    mon = sct.monitors[args.monitor]
    W, H = mon['width'], mon['height']
    print(f'monitor {args.monitor}: {W}x{H} | mode={args.mode} count={n}', flush=True)

    stride = 3
    W, H = (W + stride - 1) // stride, (H + stride - 1) // stride

    band = max(2, int(H * args.sample))
    bandx = max(2, int(W * args.sample))

    crop = args.mode in ('bottom', 'top')
    if crop:
        bh = max(4, int(mon['height'] * args.sample))
        skip_px = max(0, int(mon['height'] * args.skip)) if args.mode == 'bottom' else 0
        grab_rect = {'left': mon['left'],
                     'top': mon['top'] + (mon['height'] - bh if args.mode == 'bottom' else 0),
                     'width': mon['width'], 'height': max(2, bh - skip_px)}
    else:
        grab_rect = mon

    LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)

    def zone_color(block):
        b = block.reshape(-1, 3)
        luma = b @ LUMA
        w = (luma / 255.0) ** 2
        sw = float(w.sum())
        if sw < 1e-6:
            return b.mean(axis=0)
        return (b * w[:, None]).sum(axis=0) / sw

    def zones_band(fr):
        hh, ww = fr.shape[0], fr.shape[1]
        out = np.zeros((n, 3), np.float32)
        env = np.zeros(n, np.float32)
        for i in range(n):
            x0 = int(i * ww / n)
            x1 = max(x0 + 1, int((i + 1) * ww / n))
            block = fr[:, x0:x1, :3]
            out[i] = zone_color(block)
            env[i] = float((block.reshape(-1, 3) @ LUMA).mean()) / 255.0
        return out, env

    def zones_bottom(fr):
        out = np.zeros((n, 3), np.float32)
        for i in range(n):
            x0 = int(i * W / n)
            x1 = max(x0 + 1, int((i + 1) * W / n))
            out[i] = fr[H - band:H, x0:x1, :3].mean(axis=(0, 1))
        return out

    def zones_top(fr):
        out = np.zeros((n, 3), np.float32)
        for i in range(n):
            x0 = int(i * W / n)
            x1 = max(x0 + 1, int((i + 1) * W / n))
            out[i] = fr[0:band, x0:x1, :3].mean(axis=(0, 1))
        return out

    def zones_avg(fr):
        m = fr[:, :, :3].reshape(-1, 3).mean(axis=0)
        return np.tile(m, (n, 1))

    def zones_edge(fr):
        out = np.zeros((n, 3), np.float32)
        nb = max(1, int(n * 0.4))
        nt = max(1, int(n * 0.4))
        nl = max(1, (n - nb - nt) // 2)
        nr = max(1, n - nb - nt - nl)
        for i in range(nb):
            x0 = int(i * W / nb)
            x1 = max(x0 + 1, int((i + 1) * W / nb))
            out[i] = fr[H - band:H, x0:x1, :3].mean(axis=(0, 1))
        for i in range(nt):
            j = nb + i
            x0 = int((nt - 1 - i) * W / nt)
            x1 = max(x0 + 1, int((nt - i) * W / nt))
            out[j] = fr[0:band, x0:x1, :3].mean(axis=(0, 1))
        for i in range(nl):
            j = nb + nt + i
            y0 = int(i * H / nl)
            y1 = max(y0 + 1, int((i + 1) * H / nl))
            out[j] = fr[y0:y1, 0:bandx, :3].mean(axis=(0, 1))
        for i in range(nr):
            j = nb + nt + nl + i
            y0 = int((nr - 1 - i) * H / nr)
            y1 = max(y0 + 1, int((nr - i) * H / nr))
            out[j] = fr[y0:y1, W - bandx:W, :3].mean(axis=(0, 1))
        return out

    mode_fn = zones_band if crop else {'avg': zones_avg, 'edge': zones_edge,
                                       'bottom': zones_bottom, 'top': zones_top}[args.mode]

    prev = None
    frame_dt = 1.0 / args.fps
    frames = 0
    status_at = time.time()

    while True:
        t0 = time.time()
        shot = sct.grab(grab_rect)
        fr = np.asarray(shot)[::stride, ::stride, :3][:, :, ::-1].astype(np.float32)

        res = mode_fn(fr)
        if isinstance(res, tuple):
            z, env = res
        else:
            z, env = res, np.ones(n, np.float32)
        # dim/desaturated screen -> dim LEDs
        z = z * np.power(np.clip(env, 0.0, 1.0), args.envk)[:, None]
        # colour contrast: push saturation out from gray
        mx = z.max(axis=1, keepdims=True)
        mn = z.min(axis=1, keepdims=True)
        mid = (mx + mn) * 0.5
        z = np.clip(mid + (z - mid) * args.sat, 0.0, 255.0)
        # light-level contrast + white balance trim
        z = 255.0 * np.power(z / 255.0, args.contrast) * args.gain
        z = z * wb

        if prev is None:
            prev = z
        else:
            prev = args.smooth * prev + (1.0 - args.smooth) * z

        px = bytearray()
        for c in prev:
            px += bytes((min(255, int(c[0])), min(255, int(c[1])), min(255, int(c[2]))))
        send(px)
        frames += 1

        now = time.time()
        if args.stats and now - status_at >= 2.0:
            print(f'fps~{frames / (now - status_at):.0f} '
                  f'avg_rgb=({prev[:, 0].mean():.0f},{prev[:, 1].mean():.0f},{prev[:, 2].mean():.0f}) '
                  f'max={prev.max():.0f}', flush=True)
            frames = 0
            status_at = now
        dt = frame_dt - (time.time() - t0)
        if dt > 0:
            time.sleep(dt)


if __name__ == '__main__':
    main()
