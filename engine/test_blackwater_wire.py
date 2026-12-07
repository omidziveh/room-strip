"""Real loopback HTTP/UDP contract checks; no LED traffic."""
import json
from pathlib import Path
import socket
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

import blackwater_run as run


class WireTests(unittest.TestCase):
    def test_real_udp_packet_order_length_and_comfort_cap(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
            sink.bind(('127.0.0.1', 0))
            sink.settimeout(1)
            with patch.object(run, 'SEND_PORT', sink.getsockname()[1]):
                send = run.make_sender()
                frame = bytes([110, 5, 2] + [0] * 123)
                send(frame)
                packet, addr = sink.recvfrom(1024)
                self.assertEqual(packet, bytes([2, 2]) + frame)
                self.assertEqual(len(packet), 128)
                with self.assertRaises(ValueError):
                    send(bytes(125))
                with self.assertRaises(ValueError):
                    send(bytes([255] * 126))
                self.assertTrue(hasattr(send, 'close'))
                send.close()

    def test_loopback_status_read_only_and_unknown_paths(self):
        server = run.status_server({'game': 'blackwater', 'bank': 7}, port=0)
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = 'http://127.0.0.1:' + str(server.server_address[1])
        try:
            self.assertEqual(server.server_address[0], '127.0.0.1')
            with op.open(base + '/state', timeout=2) as response:
                data = json.load(response)
                self.assertEqual(data['bank'], 7)
            for path, method, code in (('/input', 'GET', 404), ('/state', 'POST', 405)):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    op.open(urllib.request.Request(base + path, method=method), timeout=2)
                self.assertEqual(caught.exception.code, code)
                caught.exception.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_exit_never_touches_ambient_lighting_and_legacy_state_is_migrated(self):
        root = Path(__file__).parent
        source = (root / 'blackwater_run.py').read_text(encoding='utf-8')
        self.assertIn('def migrate_legacy_reservation', source)
        self.assertIn('-OnlyIfCurrent', source, 'the one-time migration stays conditional')
        self.assertIn('-PreserveStartup', source, 'the migration must not rewrite logon')
        tail = source[source.index('    finally:'):]
        self.assertNotIn('restore(', tail, 'a normal exit must not restart ambient lighting')
        self.assertIn('migrate_legacy_reservation()', source.split('    finally:')[0],
                      'old reservations are migrated at startup, not at exit')


if __name__ == '__main__':
    unittest.main()
