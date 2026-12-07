"""Strip-first feedback: death cause and remaining air, without reading the window."""
import unittest

import blackwater_core as bw


def pixel(game, x):
    frame = game.frame()
    return tuple(frame[3 * x:3 * x + 3])


class TestAirFeedback(unittest.TestCase):
    def game(self, fraction=1.0, hidden=False):
        g = bw.Game(seed=4)
        g.start()
        g.x = 20.0
        g.creature_x = 40.0
        g.hidden = hidden
        g.oxygen = bw.AIR_S * fraction
        return g

    def test_diver_color_encodes_remaining_air(self):
        full = pixel(self.game(1.0), 20)
        half = pixel(self.game(0.4), 20)
        low = pixel(self.game(0.1), 20)
        self.assertLessEqual(max(full) - min(full), 4, 'full tank is white')
        self.assertGreater(half[0], half[1])
        self.assertGreater(half[1], half[2] + 20, 'reserve tank is amber')
        self.assertGreater(low[0], low[1] + 20)
        self.assertGreater(low[2], low[1] + 20, 'critical air is pink, not creature-red')

    def test_hidden_keeps_air_hue_but_dims_the_diver(self):
        for fraction in (1.0, 0.4, 0.1):
            moving = pixel(self.game(fraction), 20)
            hidden = pixel(self.game(fraction, hidden=True), 20)
            self.assertLess(sum(hidden), sum(moving))
            self.assertGreater(max(hidden), 25)
            if fraction <= .25:
                self.assertGreater(hidden[2], hidden[1] + 10)

    def test_only_critical_air_pulses_and_pause_freezes_the_pulse(self):
        for fraction in (1.0, 0.4, 0.1):
            g = self.game(fraction)
            colors = []
            for i in range(30):
                g.time = i / 20
                colors.append(pixel(g, 20))
            if fraction > .25:
                self.assertEqual(len(set(colors)), 1)
            else:
                self.assertGreater(len(set(colors)), 8, 'smooth breath pulse, not a binary blink')
                self.assertGreater(min(max(c) for c in colors), 55, 'never disappears')
                self.assertLessEqual(max(max(c) for c in colors), bw.MAX_CHANNEL)
        g.pause(True)
        before = g.frame()
        g.step(10)
        self.assertEqual(g.frame(), before)

    def test_monitoring_snapshot_has_percent_and_named_air_state(self):
        for fraction, name in ((1.0, 'normal'), (.4, 'reserve'), (.1, 'critical')):
            g = self.game(fraction)
            snap = g.snapshot()
            self.assertIn('air_percent', snap)
            self.assertAlmostEqual(snap['air_percent'], 100 * fraction, places=1)
            self.assertEqual(snap['air_state'], name)


class TestDeathFeedback(unittest.TestCase):
    def dead(self, cause):
        g = bw.Game(seed=2)
        g.start()
        g.x = 20.0
        if cause == 'air':
            g.creature_x = 40.0
            g.oxygen = .01
            g.step(.1)
        else:
            g.creature_x = 24.0
            g.step(1.3, direction=1)  # enter detection naturally, then ignore the full warning
        self.assertEqual(g.phase, 'lost')
        return g

    def test_real_deaths_expose_distinct_causes_and_clear_on_restart(self):
        for cause in ('air', 'creature'):
            g = self.dead(cause)
            self.assertEqual(g.snapshot().get('death_cause'), cause)
            before = g.snapshot()
            g.step(2)
            self.assertEqual(g.snapshot(), before)
            g.start()
            self.assertIsNone(g.snapshot()['death_cause'])

    def test_creature_is_red_jaws_while_air_is_blue_bubbles(self):
        bite, drowned = self.dead('creature'), self.dead('air')
        def red(p):
            return p[0] >= 50 and p[0] > p[1] + 25 and p[0] > p[2] + 25
        def blue(p):
            return p[2] >= 35 and p[2] > p[0] + 20
        for g in (bite, drowned):
            self.assertEqual(len(g.frame()), 126)
            self.assertLessEqual(max(g.frame()), bw.MAX_CHANNEL)
        self.assertTrue(any(red(pixel(bite, x)) for x in range(14, 27)))
        self.assertTrue(any(blue(pixel(drowned, x)) for x in range(14, 27)))
        self.assertFalse(any(red(pixel(drowned, x)) for x in range(42)),
                         'out-of-air must never look like a red creature kill')
        self.assertNotEqual(pixel(bite, 20), (56, 60, 64),
                            'the normal diver must not overwrite the death effect')

    def test_death_animations_move_then_leave_a_readable_cause_until_retry(self):
        for cause in ('air', 'creature'):
            g = self.dead(cause)
            first = g.frame()
            g.step(.4)
            self.assertNotEqual(g.frame(), first)
            g.pause(True)
            frozen = g.frame()
            g.step(5)
            self.assertEqual(g.frame(), frozen)
            g.pause(False)
            g.step(5)
            if cause == 'creature':
                p = pixel(g, int(round(g.x)))
                self.assertGreater(p[0], p[2] + 8, 'persistent red death marker')
            else:
                self.assertTrue(all(pixel(g, x)[2] > pixel(g, x)[0] + 8 for x in range(3)),
                                'empty blue tank is the persistent air-death marker')


class TestFeedbackEdges(unittest.TestCase):
    def test_both_end_states_clip_at_strip_edges_and_keep_brightness_limit(self):
        for x in (0.0, 3.0, 40.7, 41.0):
            for cause in ('Caught', 'Out of air'):
                g = bw.Game(seed=7)
                g.start()
                g.x = x
                g._lose(cause)
                for _ in range(40):
                    frame = g.frame()
                    self.assertEqual(len(frame), 126)
                    self.assertLessEqual(max(frame), bw.MAX_CHANNEL)
                    g.step(.1)


if __name__ == '__main__':
    unittest.main()
