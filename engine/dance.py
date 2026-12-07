#!/usr/bin/env python3
"""Audio-reactive WLED driver.

Captures system output (WASAPI loopback via soundcard), renders a log-spaced
42-band spectrum with a bass pulse, and streams it to WLED using the realtime
DRGB UDP protocol (default port 21324). WLED overrides its normal state while
packets keep arriving and falls back to its own state ~2 s after they stop.

Usage: python dance.py --ip 192.168.43.69 --count 42
"""
import argparse
import colorsys
import json
import os
import socket
import time

import numpy as np
import soundcard as sc

from strip_order import order


PAL_A = [(235, 235, 235)]
PAL_B = [(235, 235, 235)]
MIX = 1.0
_pal_mtime = 0.0


def _pal_at(x, pal):
    k = len(pal)
    pos = x * (k - 1)
    i0 = int(pos)
    i1 = min(k - 1, i0 + 1)
    f = pos - i0
    return [pal[i0][j] * (1.0 - f) + pal[i1][j] * f for j in range(3)]


def load_palette():
    """Pick up palette.json written by palette.py (album-art colours).

    New palettes don't snap in: they start a slow crossfade from the old one,
    so track changes don't jump when the metadata arrives mid-song.
    """
    global PAL_A, PAL_B, MIX, _pal_mtime
    try:
        st = os.stat(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'palette.json'))
        if st.st_mtime != _pal_mtime:
            d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'palette.json')))
            cols = [tuple(int(x) for x in c) for c in d.get('colors', [])]
            if cols and cols != PAL_B:
                PAL_A = PAL_B
                PAL_B = cols
                MIX = 0.0
            _pal_mtime = st.st_mtime
    except Exception:
        pass


def advance_mix(dt, duration=5.0):
    """Advance the palette crossfade over `duration` seconds."""
    global MIX
    if MIX < 1.0:
        MIX = min(1.0, MIX + dt / duration)


def color_for(i, n, scheme, v):
    """Base color for bar i (0..n-1) under a named scheme."""
    x = i / max(1, n - 1)
    if scheme == 'palette':
        ca = _pal_at(x, PAL_A)
        cb = _pal_at(x, PAL_B)
        t = MIX * MIX * (3.0 - 2.0 * MIX)          # smoothstep crossfade
        c = [ca[j] * (1.0 - t) + cb[j] * t for j in range(3)]
        return int(c[0] * v), int(c[1] * v), int(c[2] * v)
    if scheme == 'gradient':
        h, s = 0.62 * x, 1.0
    elif scheme == 'fire':
        h, s = 0.10 * (1.0 - x), 1.0
    elif scheme == 'ocean':
        h, s = 0.50 + 0.14 * x, 1.0
    elif scheme == 'sunset':
        h, s = (0.72 + 0.33 * x) % 1.0, 1.0
    elif scheme == 'rainbow':
        h, s = 0.85 * x, 1.0
    elif scheme == 'mono':
        h, s = 0.0, 0.0
    else:  # candy
        h, s = (0.85 + 0.35 * x) % 1.0, 1.0
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default=os.environ.get('STRIP_NODE_IP', '192.168.43.69'))
    ap.add_argument('--port', type=int, default=21324)
    ap.add_argument('--count', type=int, default=42)
    ap.add_argument('--fps', type=float, default=30)
    ap.add_argument('--scheme', default='gradient',
                    choices=['gradient', 'fire', 'ocean', 'sunset', 'rainbow', 'mono', 'candy', 'palette'])
    ap.add_argument('--wb', default='1.0,1.0,0.78',
                    help='white-balance trim R,G,B (strip white runs cool -> cut blue)')
    ap.add_argument('--test', action='store_true', help='send one rainbow frame and exit')
    args = ap.parse_args()
    wb = [float(x) for x in args.wb.split(',')]

    n = args.count
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(px):
        sock.sendto(bytes([2, 2]) + bytes(px), (args.ip, args.port))

    if args.test:
        px = bytearray()
        for i in range(n):
            r, g, b = colorsys.hsv_to_rgb(i / n, 1.0, 0.6)
            px += bytes((int(r * 255), int(g * 255), int(b * 255)))
        send(px)
        print('sent test rainbow frame')
        return

    spk = sc.default_speaker()
    mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
    print(f'speaker={spk.name!r}', flush=True)
    print(f'capture={mic.name!r}', flush=True)

    # Windows master volume, read from a helper thread (own COM apartment, so
    # it doesn't fight soundcard's COM setup on the main thread)
    sys_vol = 1.0

    def _vol_reader():
        nonlocal sys_vol
        try:
            import comtypes
            comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities
            iface = AudioUtilities.GetSpeakers().EndpointVolume
            print(f'volume thread ready ({iface.GetMasterVolumeLevelScalar():.2f})', flush=True)
            while True:
                try:
                    sys_vol = float(AudioUtilities.GetSpeakers().EndpointVolume
                                    .GetMasterVolumeLevelScalar())
                except Exception:
                    pass
                time.sleep(0.5)
        except Exception as e:
            print(f'volume thread failed ({e}) — running without it', flush=True)

    import threading
    threading.Thread(target=_vol_reader, daemon=True).start()

    sr = 48000
    block = 2048
    nfft = 4096
    buf = np.zeros(nfft, dtype=np.float32)
    win = np.hanning(nfft).astype(np.float32)

    def build_bands(rate):
        fr = np.fft.rfftfreq(nfft, 1.0 / rate)
        top = min(15000.0, rate / 2 - 100.0)
        edges = np.geomspace(40, top, n + 1)
        idxs = []
        for i in range(n):
            idx = np.where((fr >= edges[i]) & (fr < edges[i + 1]))[0]
            if not len(idx):
                idx = np.array([min(len(fr) - 1, int((edges[i] + edges[i + 1]) / 2 / (rate / nfft)))])
            idxs.append(idx)
        return idxs

    def open_recorder(label):
        mic_local = sc.get_microphone(id=label, include_loopback=True)
        last = None
        for rate in (48000, 44100):
            try:
                r = mic_local.recorder(samplerate=rate, channels=2)
                r.__enter__()
                return r, rate
            except Exception as e:
                last = e
        raise RuntimeError(f'no samplerate accepted ({last})')

    shape = np.zeros(n, dtype=np.float32)   # fast per-band shape
    level = np.zeros(n, dtype=np.float32)   # smoothed output level
    floor = np.full(n, -80.0, dtype=np.float32)
    loud_s = 0.0
    db_prev = np.full(n, -80.0, dtype=np.float32)
    flux_s = np.zeros(n, dtype=np.float32)
    bass_slow = 0.25
    beat_pulse = 0.0
    frame_dt = 1.0 / args.fps
    status_at = time.time()
    frames = 0

    spk = sc.default_speaker()
    try:
        rec, sr = open_recorder(str(spk.name))
    except Exception as e:
        print(f'recorder failed: {e}', flush=True)
        return
    band_idx = build_bands(sr)
    rec_name = spk.name
    print(f'capture device: {rec_name!r} @ {sr} Hz', flush=True)

    try:
        tick = 0
        while True:
            t0 = time.time()
            tick += 1
            # follow the default output device (Bluetooth switches included)
            if tick % 20 == 0:
                try:
                    cur = sc.default_speaker()
                except Exception:
                    cur = None
                if cur is not None and cur.name != rec_name:
                    print(f'output device changed -> {cur.name!r}', flush=True)
                    try:
                        rec.__exit__(None, None, None)
                    except Exception:
                        pass
                    try:
                        rec, sr = open_recorder(str(cur.name))
                        band_idx = build_bands(sr)
                        rec_name = cur.name
                        buf[:] = 0.0
                        floor[:] = -80.0
                        print(f'capture now: {rec_name!r} @ {sr} Hz', flush=True)
                    except Exception as e:
                        print(f'reopen failed ({e})', flush=True)
            try:
                data = rec.record(numframes=block)
            except Exception as e:
                print(f'record error ({e}); reopening default device', flush=True)
                time.sleep(0.5)
                try:
                    cur = sc.default_speaker()
                    rec, sr = open_recorder(str(cur.name))
                    band_idx = build_bands(sr)
                    rec_name = cur.name
                    buf[:] = 0.0
                    floor[:] = -80.0
                    print(f'capture now: {rec_name!r} @ {sr} Hz', flush=True)
                except Exception as e2:
                    print(f'reopen failed ({e2})', flush=True)
                    time.sleep(1.0)
                continue
            mono = data.mean(axis=1)
            buf[:-block] = buf[block:]
            buf[-block:] = mono
            spec = np.abs(np.fft.rfft(buf * win)) / 1024.0
            mag = np.array([spec[ix].mean() for ix in band_idx], dtype=np.float32)
            db = 20.0 * np.log10(np.maximum(mag, 1e-7))

            # spectral flux: reacts to CHANGE, which survives compression
            flux = np.maximum(0.0, db - db_prev)
            db_prev[:] = db
            flux_s = 0.4 * flux_s + 0.6 * flux

            # per-band shape: adaptive floor, soft curve
            floor += 0.015 * (db - floor)
            # sensitive: small sounds register; contrast: punchy curve
            norm = np.clip((db - floor + 6.0) / 16.0, 0.0, 1.0) ** 1.6
            # fast attack, slow release, then extra low-pass = no shaking
            shape = np.where(norm > shape, shape * 0.25 + norm * 0.75, shape * 0.90)
            level = 0.55 * level + 0.45 * shape
            # transients push the bars up even when the average tone is flat
            flux_n = np.clip(flux_s * 2.2, 0.0, 1.0) ** 0.8
            level = np.maximum(level, flux_n * 0.9)
            # (bass weighting removed — pre-sensitivity-tweak behaviour)

            # global loudness -> overall gain: exponential response.
            # Typical listening sits well below max; only real peaks climb
            # toward the top of the scale, so the topmost value stays rare.
            rms = float(np.sqrt(np.mean(mono ** 2)))
            rms_db = 20.0 * np.log10(max(rms, 1e-6))
            e = float(np.clip((rms_db + 55.0) / 45.0, 0.0, 1.0))  # 0 @ -55 dB, 1 @ -10 dB
            gain_raw = float(np.exp(3.2 * (e - 1.0)))              # steeper: top only on real peaks
            loud_s = 0.05 * gain_raw + 0.95 * loud_s      # slow: no jump at track start
            vol_factor = float(np.sqrt(max(0.0, min(1.0, sys_vol))))  # slider has a say too
            gain = (0.05 + 0.95 * loud_s) * vol_factor

            bass = float(level[:4].mean())
            bass_slow = 0.97 * bass_slow + 0.03 * bass
            if bass > 1.10 * bass_slow + 0.01:
                beat_pulse = 1.0
            else:
                beat_pulse *= 0.80
            flash = max(0.0, bass - 0.55) * 1.2 * loud_s

            # travelling wave + beat bump: keeps flat/compressed tracks alive
            tsec = time.time()
            ii = np.arange(n, dtype=np.float32)
            xx = ii / max(1, n - 1)
            wave = 0.5 + 0.5 * np.sin(2 * np.pi * 1.5 * xx - tsec * 1.6)
            extra = (0.28 * wave * (0.35 + 0.65 * bass)
                     + 0.22 * beat_pulse * (1.0 - xx))
            exg = 0.35 + 0.65 * gain

            load_palette()
            advance_mix(frame_dt)
            px = bytearray()
            for i in range(n):
                lv = float(level[i]) ** 1.35          # contrast: dark stays dark
                v = min(1.0, lv * gain + float(extra[i]) * exg + flash * (1.0 - xx[i]))
                r, g, b = color_for(i, n, args.scheme, v)
                px += bytes((min(255, int(r * wb[0])),
                             min(255, int(g * wb[1])),
                             min(255, int(b * wb[2]))))
            send(px)
            frames += 1

            now = time.time()
            if now - status_at >= 2.0:
                print(f'fps~{frames / (now - status_at):.0f} rms_db={rms_db:6.1f} '
                      f'loud={loud_s:.2f} vol={sys_vol:.2f} gain={gain:.2f} '
                      f'peak={float(level.max()):.2f}',
                      flush=True)
                frames = 0
                status_at = now

            dt = frame_dt - (time.time() - t0)
            if dt > 0:
                time.sleep(dt)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            rec.__exit__(None, None, None)
        except Exception:
            pass
        print('stopped', flush=True)


if __name__ == '__main__':
    main()
