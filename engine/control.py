#!/usr/bin/env python3
"""Tiny control page for the room lights.

Serves one mobile page on the LAN: Music / Screen / Off. Each button calls
wled_mode.ps1, which swaps the ambient engine and remembers the choice.
Open http://<this-pc-ip>:8080 from any device on the hotspot.
"""
import http.server
import os
import socket
import socketserver
import subprocess
import time

import paths

PS = str(paths.wled_mode_ps1())
STATE = str(paths.CURRENT_MODE)

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Room lights</title>
<style>
 body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#0d0d0d;color:#eee;margin:0;padding:20px}
 h1{font-size:20px;font-weight:600;margin:6px 0 18px}
 a{display:block;text-decoration:none}
 .b{padding:22px;margin:12px 0;border-radius:16px;text-align:center;font-size:22px;background:#1d1d1f;color:#fff;border:1px solid #2c2c2e}
 .b:active{background:#2c2c2e}
 .s{color:#7d7d82;font-size:14px;margin-top:20px;text-align:center}
</style></head><body>
<h1>Room lights</h1>
<a class="b" href="/mode/music">&#127925; Music</a>
<a class="b" href="/mode/screen">&#128421; Screen</a>
<a class="b" href="/mode/desk">&#128172; Desk</a>
<a class="b" href="/mode/attract">&#10024; Attract loop</a>
<a class="b" href="/mode/rainbow">&#127752; Rainbow</a>
<a class="b" href="/mode/beat">&#127928; Beat the light</a>
<a class="b" href="/mode/game">&#128376; Dot game (auto)</a>
<a class="b" href="/mode/play">&#127918; Play it yourself</a>
<a class="b" href="/mode/dino">&#129430; Dino (jump)</a>
<a class="b" href="/mode/off">&#9211; Off</a>
<div class="s">mode: %s</div>
</body></html>"""


def read_state():
    try:
        return open(STATE).read().strip() or 'unknown'
    except Exception:
        return 'unknown'


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/mode/'):
            mode = self.path.rsplit('/', 1)[-1]
            if mode in ('music', 'screen', 'desk', 'attract', 'rainbow', 'beat', 'game', 'play', 'dino', 'off'):
                subprocess.Popen(
                    [paths.POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                     '-File', PS, '-Mode', mode],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                open(STATE, 'w').write(mode)
            # two modes own a controller page on their own port: hand the phone to it
            # once it is actually listening (engine start takes a second or two)
            page_port = {'play': 8091, 'dino': 8092}.get(mode)
            loc = '/'
            if page_port:
                for _ in range(50):
                    try:
                        socket.create_connection(('127.0.0.1', page_port), 0.2).close()
                        break
                    except OSError:
                        time.sleep(0.15)
                host = (self.headers.get('Host') or '127.0.0.1:8090').split(':')[0]
                loc = 'http://%s:%d/' % (host, page_port)
            self.send_response(303)
            self.send_header('Location', loc)
            self.end_headers()
            return

        data = (PAGE % read_state()).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(('0.0.0.0', 8090), Handler) as srv:
        print('control page: http://0.0.0.0:8090', flush=True)
        srv.serve_forever()
