"""Director gameplay ownership is a temporary layer, never the ambient mode."""
import importlib
import unittest
import director


class GameplayChannel(unittest.TestCase):
    def setUp(self):
        self.d = importlib.reload(director)
        self.d._mode_frame = [9, 18, 27] * 42
        self.d._mode_t = 10.0
        self.d._body_frame = [21, 32, 43] * 42
        self.d._body_t = 10.0

    def test_active_game_temporarily_overrides_body_and_mode(self):
        d = self.d
        self.assertTrue(hasattr(d, 'accept_game_packet'), 'no temporary gameplay channel exists')
        frame = bytes([110, 12, 3] * 42)
        self.assertTrue(d.accept_game_packet(bytes([2, 2]) + frame, now=10.0))
        result, source, _ = d.compose(10.05)
        self.assertEqual(source, 'game')
        self.assertEqual(bytes(result), frame)

    def test_explicit_release_immediately_restores_the_underlying_source(self):
        d = self.d
        d.accept_game_packet(bytes([2, 2]) + bytes([50, 2, 4] * 42), now=10.0)
        self.assertTrue(hasattr(d, 'GAME_RELEASE'), 'the runtime has no release packet')
        self.assertTrue(d.accept_game_packet(d.GAME_RELEASE, now=10.01))
        self.assertEqual(d.compose(10.02)[:2], (d._body_frame, 'body'))
        self.assertTrue(d.accept_game_packet(d.GAME_RELEASE, now=10.03))

    def test_crash_expires_lease_but_a_black_game_frame_is_not_release(self):
        d = self.d
        self.assertTrue(d.accept_game_packet(bytes([2, 2]) + bytes(126), now=10.0))
        self.assertEqual(d.compose(10.01)[:2], ([0] * 126, 'game'))
        self.assertEqual(d.compose(10.251)[:2], (d._body_frame, 'body'))


    def test_progress_index_must_not_draw_fake_objects_inside_the_game(self):
        d = self.d
        frame = bytes([110, 12, 3] * 42)
        d.accept_game_packet(bytes([2, 2]) + frame, now=10.0)
        d.set_index(.5, now=10.0)
        self.assertEqual(bytes(d.compose(10.05)[0]), frame)

    def test_bad_packets_never_acquire_renew_or_release_the_game(self):
        d = self.d
        frame = bytes([110, 12, 3] * 42)
        d.accept_game_packet(bytes([2, 2]) + frame, now=10.0)
        for packet in (b'', b'\x02\x02', b'\x01\x02' + frame,
                       b'\x02\x02' + frame + b'\x00', b'\x02\x02' + bytes([255] * 126),
                       d.GAME_RELEASE + b'junk'):
            self.assertFalse(d.accept_game_packet(packet, now=10.2))
            self.assertEqual(d._game_t, 10.0)
        self.assertEqual(d.compose(10.251)[1], 'body')

    def test_deliberate_play_outranks_a_held_colour_but_not_a_notification(self):
        d = self.d
        d.accept_game_packet(bytes([2, 2]) + bytes([50, 2, 4] * 42), now=10.0)
        d._solid = {'frame': [1, 3, 5] * 42, 't0': 10.0, 'dur': 3600}
        self.assertEqual(d.compose(10.05)[1], 'game',
                         'a night-light held on must not hide an engaged game')
        d.new_event('bench', dur=1, now=10.0)
        self.assertEqual(d.compose(10.05)[1], 'event')
        d._events.clear()
        d.set_bar(.5, now=10.0, dur=2)
        self.assertEqual(d.compose(10.05)[1], 'bar', 'the short volume bar still reads')
        d.clear_bar()
        d.accept_game_packet(d.GAME_RELEASE, now=10.06)
        self.assertEqual(d.compose(10.07)[1], 'solid', 'releasing returns the held colour')

if __name__ == '__main__':
    unittest.main()
