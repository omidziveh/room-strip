#!/usr/bin/env python3
"""Album-art palette watcher.

Reads the current Windows media session (Spotify etc.), extracts dominant
colours from the artwork whenever the track changes, and writes palette.json
for dance.py's 'palette' scheme. Runs forever; no Spotify API needed.
"""
import asyncio
import colorsys
import io
import json
import os
import time

from PIL import Image
from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager)
from winsdk.windows.storage.streams import DataReader

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'palette.json')


def extract(data, n=4):
    im = Image.open(io.BytesIO(data)).convert('RGB').resize((160, 160))
    q = im.quantize(colors=10)
    pal = q.getpalette()
    counts = sorted(q.getcolors(), key=lambda t: -t[0])
    cols = []
    for cnt, idx in counts:
        r, g, b = pal[idx * 3: idx * 3 + 3]
        mx, mn = max(r, g, b), min(r, g, b)
        if mx < 25:
            continue                      # near-black
        if mn > 235 and mx - mn < 12:
            continue                      # near-white
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        s = min(1.0, s * 1.35 + 0.15)
        v = min(1.0, max(0.45, v))
        r2, g2, b2 = colorsys.hsv_to_rgb(h, s, v)
        c = (int(r2 * 255), int(g2 * 255), int(b2 * 255))
        if all(sum(abs(a - z) for a, z in zip(c, o)) > 60 for o in cols):
            cols.append(c)
        if len(cols) >= n:
            break
    return cols or [(235, 235, 235)]


async def main():
    last = None
    while True:
        try:
            mgr = await SessionManager.request_async()
            sess = mgr.get_current_session()
            if sess:
                props = await sess.try_get_media_properties_async()
                key = (props.title, props.artist, props.album_title)
                if key != last:
                    print('track:', key, flush=True)
                    colors = None
                    th = props.thumbnail
                    if th is not None:
                        stream = await th.open_read_async()
                        size = int(stream.size)
                        reader = DataReader(stream)
                        await reader.load_async(size)
                        buf = bytearray(size)
                        reader.read_bytes(buf)
                        colors = extract(bytes(buf))
                    if colors:
                        json.dump({'title': key[0], 'artist': key[1],
                                   'colors': colors, 'ts': time.time()},
                                  open(OUT, 'w'))
                        print('palette:', colors, flush=True)
                        last = key
        except Exception as e:
            print('palette error:', e, flush=True)
        await asyncio.sleep(2.5)


if __name__ == '__main__':
    asyncio.run(main())
