"""Private real director + real UDP sink. Never sends to WLED or takes keys."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

from game_channel import RELEASE


class DirectorWire(unittest.TestCase):
    def test_real_game_port_releases_and_expires_back_to_live_ambient(self):
        here = Path(__file__).resolve().parent
        sockets = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(4)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        out, mode, body, game = [sock.getsockname()[1] for sock in sockets]
        sink = sockets[0]
        sink.settimeout(.2)
        for sock in sockets[1:]:
            sock.close()
        with socket.socket() as http:
            http.bind(('127.0.0.1', 0))
            port = http.getsockname()[1]
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = f'http://127.0.0.1:{port}'
        ambient = bytes([9, 18, 27] * 42)
        body_frame = bytes([21, 32, 43] * 42)
        game_frame = bytes([50, 2, 4] * 42)
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as td:
            with open(Path(td) / 'director.log', 'w+') as log, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
                command = [sys.executable, str(here / 'director.py'), '--out-ip', '127.0.0.1',
                           '--out-port', str(out), '--in-port', str(mode), '--body-port', str(body),
                           '--game-port', str(game), '--http-port', str(port), '--no-sacn', '--no-notify']
                child = subprocess.Popen(command, stdout=log, stderr=log,
                                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                def state():
                    with op.open(base + '/state', timeout=.5) as response:
                        return json.load(response)
                def send(target, frame):
                    tx.sendto(bytes([2, 2]) + frame, ('127.0.0.1', target))
                def expect(source, frame, active=False, seconds=3):
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        send(mode, ambient)
                        if source != 'mode':
                            send(body, body_frame)
                        if active:
                            send(game, game_frame)
                        try:
                            packet, _ = sink.recvfrom(1024)
                            if packet == bytes([2, 2]) + frame and state()['source'] == source:
                                return
                        except (OSError, ValueError):
                            pass
                        time.sleep(.01)
                    self.fail(f'director failed to produce {source}')
                try:
                    end = time.monotonic() + 8
                    while time.monotonic() < end:
                        if child.poll() is not None:
                            log.seek(0)
                            self.fail('director startup failed: ' + log.read())
                        try:
                            state()
                            break
                        except Exception:
                            time.sleep(.05)
                    self.assertIsNone(child.poll())
                    expect('body', body_frame)
                    expect('game', game_frame, active=True)
                    self.assertLess(state()['game_packet_age_ms'], 250)
                    tx.sendto(RELEASE, ('127.0.0.1', game))
                    expect('body', body_frame)
                    expect('game', game_frame, active=True)
                    # A killed/frozen game sends no release: its lease still expires.
                    expect('body', body_frame)
                    self.assertGreater(state()['stats']['game_packets'], 0)
                    self.assertGreaterEqual(state()['stats']['game_releases'], 1)
                finally:
                    child.terminate()
                    child.wait(5)
                    sink.close()


if __name__ == '__main__':
    unittest.main()
