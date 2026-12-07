"""Unittest suite for the BLACKWATER deterministic core.

Run:  python -m unittest -v test_blackwater_core
"""
import json
import math
import unittest

import blackwater_core as bw


class TestRenderBasics(unittest.TestCase):
    def test_frame_shape_channel_cap_and_sparse_dark_ocean(self):
        g = bw.Game(seed=1)
        f = g.frame()
        self.assertIsInstance(f, bytes)
        self.assertEqual(len(f), bw.N * 3)
        self.assertGreaterEqual(min(f), 0)
        self.assertLessEqual(max(f), bw.MAX_CHANNEL)
        pix = [tuple(f[i:i + 3]) for i in range(0, len(f), 3)]
        lit = [i for i, p in enumerate(pix) if sum(p) > 24]
        self.assertLessEqual(len(lit), 10)
        self.assertGreaterEqual(sum(1 for p in pix if 0 < sum(p) <= 12), 30)

    def test_home_is_three_cyan_cells_showing_air_thirds(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        f = g.frame()
        home = [tuple(f[i * 3:i * 3 + 3]) for i in range(3)]
        for r, gg, b in home:
            self.assertLessEqual(r, 8)
            self.assertGreaterEqual(gg, 35)
            self.assertGreaterEqual(b, 35)

        g.oxygen = 10.0
        f = g.frame()
        lit = [tuple(f[i * 3:i * 3 + 3]) for i in range(3)]
        self.assertEqual(sum(1 for p in lit if p[1] >= 30), 1)

        g.oxygen = 0.0
        f = g.frame()
        dark_home = [tuple(f[i * 3:i * 3 + 3]) for i in range(3)]
        self.assertEqual(sum(1 for p in dark_home if p[1] >= 30), 0)
        for r, gg, b in dark_home:
            self.assertEqual(r, 0)
            self.assertGreaterEqual(gg, 4)
            self.assertGreaterEqual(b, 4)

class TestRenderSignals(unittest.TestCase):
    def test_hidden_diver_is_dim_pale_blue_and_drawn_last(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.hidden = True
        g.treasures[2]["taken"] = False
        g.treasures[2]["reveal_until"] = g.time + 10.0
        g.x = g.treasures[2]["x"]
        f = g.frame()
        px = int(round(g.x))
        center = tuple(f[px * 3:px * 3 + 3])
        self.assertGreaterEqual(min(center), 35)
        self.assertGreater(center[2], center[0])
        self.assertLess(max(center), 90)

        g2 = bw.Game(seed=1)
        g2.start()
        g2.x = 20.0
        moving = tuple(g2.frame()[60:63])
        self.assertGreater(sum(center), 0)
        self.assertLess(sum(center), sum(moving))

    def test_revealed_treasure_is_warm_gold_and_unrevealed_stays_dark(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 36.0
        gold = g.treasures[1]
        gold["reveal_until"] = g.time + 1.0
        dark = g.treasures[2]
        dark["reveal_until"] = 0.0
        f = g.frame()
        gp = int(round(gold["x"]))
        px = tuple(f[gp * 3:gp * 3 + 3])
        self.assertGreaterEqual(px[0], 70)
        self.assertGreater(px[0], px[1])
        self.assertGreater(px[1], px[2])
        dp = int(round(dark["x"]))
        dpx = tuple(f[dp * 3:dp * 3 + 3])
        self.assertLess(sum(dpx), 20)

    def test_active_sonar_fronts_are_blue(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 36.0
        for t in g.treasures:
            t["taken"] = True          # isolate sonar from gold/diver pixels
        g.step(0.3, direction=0, ping=True)
        f = g.frame()
        left = int(round(g.waves[0]["left"]))
        right = int(round(g.waves[0]["right"]))
        for px in (left, right):
            r, gg, b = f[px * 3:px * 3 + 3]
            self.assertGreaterEqual(b, 40)
            self.assertGreater(b, r + 25)
            self.assertLess(gg, b + 1)

    def test_nearby_creature_is_faintly_readable_even_without_sonar(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 23.0
        f = g.frame()
        cp = int(round(g.creature_x))
        px = tuple(f[cp * 3:cp * 3 + 3])
        self.assertGreaterEqual(px[0], 8)
        self.assertGreater(px[0], px[2])
        self.assertLess(max(px), 60)
        self.assertLess(sum(px), 60)

        g.creature_x = 39.0
        f = g.frame()
        far = tuple(f[39 * 3:39 * 3 + 3])
        self.assertLess(sum(far), 14)


class TestRenderFeedback(unittest.TestCase):
    def test_warning_is_strong_orange_and_diver_stays_on_top(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 24.0
        g.creature_dir = -1
        g.step(0.2, direction=1)
        self.assertGreater(g.warning, 0.0)
        f = g.frame()
        start = max(0, int(round(g.x)) - 5)
        end = min(bw.N, int(round(g.creature_x)) + 6)
        warm = []
        for px in range(start, end):
            r, gg, b = f[px * 3:px * 3 + 3]
            if r >= 85 and r > gg + 40 and r > b + 40:
                warm.append(px)
        self.assertTrue(warm, "warning must be clearly visible")

        g.creature_x = g.x
        g.warning = 0.5
        g.creature_mode = "chase"
        f = g.frame()
        px = int(round(g.x))
        self.assertEqual(tuple(f[px * 3:px * 3 + 3]), (110, 110, 110))
        halo = tuple(f[(px - 2) * 3:(px - 2) * 3 + 3])
        self.assertGreater(halo[0], halo[2] + 40)

    def test_creature_loss_is_local_red_jaws_that_fade_to_a_marker(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.cargo = 4
        g.creature_x = 24.0
        g.step(1.3, direction=1)
        self.assertEqual(g.phase, "lost")
        f = g.frame()
        warm = []
        for px in range(16, 25):
            r, gg, b = f[px * 3:px * 3 + 3]
            if r >= 40 and r > gg + 15 and r > b + 25:
                warm.append(px)
        self.assertTrue(warm)
        self.assertLessEqual(len(warm), 6)

        frozen = g.snapshot()
        g.step(2.5)
        f = g.frame()
        for px in range(16, 25):
            r, gg, b = f[px * 3:px * 3 + 3]
            self.assertFalse(r >= 40 and r > b + 25, px)
        self.assertEqual(g.snapshot(), frozen)

    def test_cargo_has_a_small_warm_cue_and_clears_when_banked(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        empty = g.frame()
        self.assertLess(sum(empty[3 * 3:3 * 3 + 3]), 20)
        g.cargo = 4
        f = g.frame()
        p3 = tuple(f[3 * 3:3 * 3 + 3])
        p4 = tuple(f[4 * 3:4 * 3 + 3])
        self.assertGreaterEqual(p3[0], 40)
        self.assertGreater(p3[0], p3[1])
        self.assertGreater(p3[1], p3[2])
        self.assertGreater(sum(p4), 10)
        g.cargo = 0
        g.treasures[0]["taken"] = True
        g.treasures[0]["reveal_until"] = 0.0
        f = g.frame()
        self.assertLess(sum(f[3 * 3:3 * 3 + 3]), 20)

    def test_bank_reward_is_a_small_gold_mote_travelling_home(self):
        g = bw.Game(seed=1)
        g.start()
        for _ in range(300):
            g.step(0.01, direction=1)
            if g.cargo:
                break
        self.assertGreater(g.cargo, 0)
        for _ in range(600):
            g.step(0.01, direction=-1)
            if g.phase == "banked":
                break
        self.assertEqual(g.phase, "banked")
        self.assertEqual(g.bank, 1)

        f = g.frame()
        warm = [px for px in range(bw.N)
                if (lambda p: p[0] >= 70 and p[0] > p[1] + 25 and p[1] > p[2])(
                    tuple(f[px * 3:px * 3 + 3]))]
        self.assertTrue(warm)
        first = max(warm)
        self.assertGreaterEqual(first, 7)
        self.assertLessEqual(len(warm), 6)

        g.step(0.3)
        f = g.frame()
        warm2 = [px for px in range(bw.N)
                 if (lambda p: p[0] >= 70 and p[0] > p[1] + 25 and p[1] > p[2])(
                     tuple(f[px * 3:px * 3 + 3]))]
        self.assertTrue(warm2)
        self.assertLess(max(warm2), first)

        g.step(2.0)
        f = g.frame()
        warm3 = [px for px in range(bw.N)
                 if (lambda p: p[0] >= 70 and p[0] > p[1] + 25 and p[1] > p[2])(
                     tuple(f[px * 3:px * 3 + 3]))]
        self.assertEqual(warm3, [])


class TestPlayability(unittest.TestCase):
    @staticmethod
    def _script(seed):
        g = bw.Game(seed=seed)
        g.start()
        g.step(0.3, direction=1)
        g.step(0.3, direction=1, ping=True)
        g.step(0.5, direction=0)
        g.pause(True)
        g.step(2.0, direction=1)
        g.pause(False)
        g.step(0.7, direction=-1)
        g.step(1.2, direction=0)
        return g

    def test_identical_runs_reproduce_snapshot_and_pixels(self):
        a = self._script(seed=17)
        b = self._script(seed=17)
        self.assertEqual(a.snapshot(), b.snapshot())
        self.assertEqual(a.frame(), b.frame())
        self.assertEqual(a.creature_x, b.creature_x)
        self.assertEqual([t["x"] for t in a.treasures],
                         [t["x"] for t in b.treasures])

    def test_conservative_bot_banks_first_treasure_on_multiple_seeds(self):
        for seed in (1, 2, 3, 4, 5, 6):
            g = bw.Game(seed=seed)
            g.start()
            for _ in range(600):
                g.step(0.01, direction=1)
                if g.cargo:
                    break
            self.assertGreater(g.cargo, 0, "seed %s: first treasure" % seed)
            self.assertEqual(g.cargo, 1)
            for _ in range(900):
                g.step(0.01, direction=-1)
                if g.phase != "diving":
                    break
            self.assertEqual(g.phase, "banked", "seed %s" % seed)
            self.assertEqual(g.bank, 1, "seed %s" % seed)
            self.assertEqual(g.best, 1, "seed %s" % seed)
            self.assertEqual(g.cargo, 0)
            self.assertGreater(g.dive, 0)


class TestPause(unittest.TestCase):
    def test_pause_freezes_every_simulation_clock(self):
        g = bw.Game(seed=3)
        g.start()
        g.x = 20.0
        g.step(0.1, direction=0, ping=True)
        g.step(0.2, direction=0)
        before = (
            g.time, g.x, g.oxygen, g.cooldown, g.creature_x,
            g.creature_dir, g.creature_mode, g.creature_linger,
            g.warning, g.hidden, g.still_t,
            g.waves[0]["left"], g.waves[0]["right"],
        )
        g.pause(True)
        g.step(10.0, direction=1, ping=True)
        after = (
            g.time, g.x, g.oxygen, g.cooldown, g.creature_x,
            g.creature_dir, g.creature_mode, g.creature_linger,
            g.warning, g.hidden, g.still_t,
            g.waves[0]["left"], g.waves[0]["right"],
        )
        self.assertEqual(before, after)
        self.assertTrue(g.snapshot()["paused"])
        g.pause(False)
        self.assertFalse(g.snapshot()["paused"])
        g.step(0.1, direction=1)
        self.assertGreater(g.x, after[1])


class TestStealthAndWarning(unittest.TestCase):
    def test_stillness_hides_after_018s_and_motion_reveals(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.step(0.10, direction=0)
        self.assertFalse(g.hidden)
        g.step(0.10, direction=0)
        self.assertTrue(g.hidden)
        g.step(0.05, direction=0)
        self.assertTrue(g.hidden)
        g.step(0.05, direction=1)
        self.assertFalse(g.hidden)
        self.assertLess(g.still_t, bw.HIDE_S)

    def test_stationary_diver_survives_creature_crossing(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 21.5
        g.creature_dir = -1
        g.step(0.2, direction=0)
        self.assertTrue(g.hidden)
        g.step(2.0, direction=0)
        self.assertLess(g.creature_x, 19.0)
        self.assertEqual(g.phase, "diving")
        self.assertTrue(g.hidden)
        self.assertEqual(g.cargo, 0)

    def test_creature_does_not_camp_on_a_hidden_diver_at_the_ping_origin(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 21.0
        g.creature_dir = -1
        g.step(0.05, direction=0, ping=True)
        g.step(3.0, direction=0)
        self.assertTrue(g.hidden)
        self.assertEqual(g.phase, "diving")
        self.assertLess(g.creature_x, 19.0)

    def test_moving_warned_diver_is_caught_only_after_warning(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 24.0
        g.creature_dir = -1
        g.step(0.1, direction=1)
        self.assertEqual(g.creature_mode, "chase")
        self.assertGreaterEqual(g.warning, 0.7)
        self.assertEqual(g.phase, "diving")

        g.step(0.55, direction=1)      # contact happens, capture must wait
        self.assertEqual(g.phase, "diving")
        self.assertGreater(g.warning, 0.0)

        g.step(0.5, direction=1)
        self.assertEqual(g.phase, "lost")
        self.assertEqual(g.message, "Caught")

    def test_stopping_in_the_danger_zone_cancels_capture(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 22.0
        g.creature_dir = -1
        g.step(0.1, direction=1)
        self.assertEqual(g.creature_mode, "chase")
        g.step(0.2, direction=0)       # hide before the warning expires
        self.assertTrue(g.hidden)
        self.assertEqual(g.warning, 0.0)
        g.step(1.5, direction=0)
        self.assertEqual(g.phase, "diving")

    def test_swept_collision_detects_crossing_and_large_steps_cannot_tunnel(self):
        self.assertTrue(bw.Game._swept_hit(0.0, 10.0, 5.0, 5.0, 0.5))
        self.assertTrue(bw.Game._swept_hit(10.0, 0.0, 5.0, 5.0, 0.5))
        self.assertFalse(bw.Game._swept_hit(0.0, 2.0, 10.0, 12.0, 0.5))

        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 24.0
        g.creature_dir = -1
        g.step(2.0, direction=1)
        self.assertEqual(g.phase, "lost")


class TestSonar(unittest.TestCase):
    def test_ping_makes_two_fronts_with_cooldown(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.step(0.1, ping=True)
        self.assertEqual(len(g.waves), 1)
        w = g.waves[0]
        self.assertAlmostEqual(w["origin"], 20.0)
        self.assertAlmostEqual(w["left"], 20.0 - bw.SONAR_SPEED * 0.1, places=5)
        self.assertAlmostEqual(w["right"], 20.0 + bw.SONAR_SPEED * 0.1, places=5)
        self.assertAlmostEqual(g.cooldown, bw.SONAR_COOLDOWN - 0.1, places=5)

        g.step(0.05, ping=True)
        self.assertEqual(len(g.waves), 1, "ping during cooldown must be ignored")

        g.step(2.2)
        self.assertEqual(g.cooldown, 0.0)
        g.step(0.05, ping=True)
        self.assertEqual(len(g.waves), 2)

    def test_reveal_happens_on_wave_arrival_not_globally(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.step(0.05, ping=True)
        near = g.treasures[1]     # ~17
        mid = g.treasures[2]      # ~25
        far = g.treasures[4]      # ~39
        self.assertFalse(g.revealed(near))
        self.assertFalse(g.revealed(mid))
        self.assertFalse(g.revealed(far))

        g.step(0.25)              # total 0.30 s: left front ~15.8
        self.assertTrue(g.revealed(near))
        self.assertFalse(g.revealed(mid))
        self.assertFalse(g.revealed(far))

        g.step(0.25)              # total 0.55 s: right front ~27.7
        self.assertTrue(g.revealed(mid))
        self.assertFalse(g.revealed(far))

        g.step(1.0)               # total 1.55 s: right front reached the end
        self.assertTrue(g.revealed(far))

        g.step(bw.REVEAL_S)       # every reveal has expired
        self.assertFalse(g.revealed(near))
        self.assertFalse(g.revealed(far))

    def test_ping_lures_creature_to_origin_not_to_diver(self):
        g = bw.Game(seed=1)
        g.start()
        g.x = 20.0
        g.creature_x = 30.0
        g.creature_dir = -1
        g.step(0.05, ping=True)
        self.assertEqual(g.creature_mode, "investigate")
        self.assertAlmostEqual(g.creature_target, 20.0)

        g.x = 33.0                # diver relocates and hides
        g.step(2.0, direction=0)
        self.assertLess(g.creature_x, 25.0)
        self.assertGreater(g.creature_x, 22.0)
        self.assertGreater(g.x - g.creature_x, 7.0)
        self.assertEqual(g.phase, "diving")
        self.assertGreater(len(g.waves), 0)


class TestCreaturePatrol(unittest.TestCase):
    def test_creature_starts_near_thirty_six_and_patrols(self):
        g = bw.Game(seed=5)
        g.start()
        self.assertTrue(35.5 <= g.creature_x <= 36.5)
        self.assertEqual(g.creature_mode, "patrol")
        g.step(1.0)
        self.assertAlmostEqual(g.creature_x, 36.0 + bw.PATROL_SPEED, places=5)
        self.assertEqual(g.creature_dir, 1)

    def test_patrol_turns_at_both_bounds_without_escaping(self):
        g = bw.Game(seed=5)
        g.start()
        g.step(5.0)
        self.assertAlmostEqual(g.creature_x, 34.0, places=5)
        self.assertEqual(g.creature_dir, -1)
        g.step(10.0)
        self.assertAlmostEqual(g.creature_x, 10.0, places=5)
        self.assertEqual(g.creature_dir, -1)
        seen = []
        for _ in range(600):
            g.step(0.05)
            seen.append(g.creature_x)
        self.assertGreaterEqual(min(seen), bw.PATROL_MIN - 1e-6)
        self.assertLessEqual(max(seen), bw.PATROL_MAX + 1e-6)

    def test_creature_resets_on_new_dive_and_is_frozen_outside_diving(self):
        g = bw.Game(seed=5)
        g.start()
        g.step(3.0)
        moved = g.creature_x
        g.start()
        self.assertAlmostEqual(g.creature_x, 36.0)
        self.assertEqual(g.creature_dir, 1)
        self.assertEqual(g.creature_mode, "patrol")
        self.assertNotEqual(moved, g.creature_x)
        g.phase = "ready"
        still = g.creature_x
        g.step(4.0)
        self.assertEqual(g.creature_x, still)


class TestBanking(unittest.TestCase):
    def test_returning_home_banks_cargo_and_best(self):
        g = bw.Game(seed=1, bank=2, best=4)
        g.start()
        g.cargo = 5
        g.x = 4.0
        g.step(0.5, direction=-1)
        self.assertEqual(g.phase, "banked")
        self.assertEqual(g.cargo, 0)
        self.assertEqual(g.bank, 7)
        self.assertEqual(g.best, 5)
        self.assertIn("5", g.message)

        frozen = g.snapshot()
        g.step(3.0, direction=1)
        self.assertEqual(g.snapshot(), frozen)
        self.assertEqual(g.phase, "banked")

        g.start()
        self.assertEqual((g.phase, g.dive, g.cargo, g.bank, g.best),
                         ("diving", 2, 0, 7, 5))
        self.assertTrue(all(not t["taken"] for t in g.treasures))

    def test_zero_cargo_is_allowed_and_best_is_biggest_haul(self):
        g = bw.Game(seed=1, bank=3, best=8)
        g.start()
        g.x = 4.0
        g.step(1.0, direction=-1)
        self.assertEqual(g.phase, "banked")
        self.assertEqual((g.bank, g.best, g.cargo), (3, 8, 0))

        g.start()
        g.cargo = 6
        g.x = 4.0
        g.step(1.0, direction=-1)
        self.assertEqual((g.bank, g.best), (9, 8))
        g.start()
        g.cargo = 9
        g.x = 4.0
        g.step(1.0, direction=-1)
        self.assertEqual((g.bank, g.best), (18, 9))

    def test_standing_at_home_does_not_bank(self):
        g = bw.Game(seed=1)
        g.start()
        g.cargo = 2
        g.step(0.5, direction=0)
        self.assertEqual(g.phase, "diving")
        self.assertEqual(g.cargo, 2)


class TestTreasures(unittest.TestCase):
    def test_sites_are_seeded_near_design_points(self):
        for seed in (1, 2, 3):
            g = bw.Game(seed=seed)
            xs = [t["x"] for t in g.treasures]
            vals = [t["value"] for t in g.treasures]
            self.assertEqual(vals, list(bw.TREASURE_VALUES))
            self.assertEqual(xs, sorted(xs))
            for x, target in zip(xs, bw.TREASURE_X):
                self.assertLessEqual(abs(x - target), bw.TREASURE_JITTER + 1e-9)
                self.assertTrue(0 <= x <= bw.N - 1)
        self.assertNotEqual(
            [t["x"] for t in bw.Game(seed=1).treasures],
            [t["x"] for t in bw.Game(seed=2).treasures],
        )

    def test_auto_pickup_radius_and_once_only(self):
        g = bw.Game(seed=1)
        g.start()
        t = g.treasures[0]
        g.x = t["x"] - (bw.PICKUP_R + 0.01)
        g.step(1.0 / 120.0)
        self.assertEqual(g.cargo, 0)
        self.assertFalse(t["taken"])
        g.x = t["x"] - (bw.PICKUP_R - 0.04)
        g.step(1.0 / 120.0)
        self.assertEqual(g.cargo, t["value"])
        self.assertTrue(t["taken"])
        g.step(1.0 / 120.0)
        self.assertEqual(g.cargo, t["value"])

    def test_long_step_collects_every_crossed_treasure_once(self):
        g = bw.Game(seed=1)
        g.start()
        g.step(5.0, direction=1)
        self.assertAlmostEqual(g.x, 3.0 + 5.0 * bw.SPEED, places=5)
        self.assertEqual(g.cargo, bw.TREASURE_VALUES[0] + bw.TREASURE_VALUES[1])
        self.assertEqual([t["taken"] for t in g.treasures],
                         [True, True, False, False, False])
        self.assertEqual(g.cargo, sum(t["value"] for t in g.treasures if t["taken"]))


class TestMovementAndTime(unittest.TestCase):
    def test_swim_speed_and_direction_clamp(self):
        g = bw.Game(seed=1)
        g.start()
        g.step(1.0, direction=1)
        self.assertAlmostEqual(g.x, bw.START_X + bw.SPEED, places=6)
        self.assertAlmostEqual(g.time, 1.0, places=6)
        self.assertAlmostEqual(g.oxygen, bw.AIR_S - 1.0, places=6)

        g.x = 20.0
        g.step(1.0, direction=-9)
        self.assertAlmostEqual(g.x, 20.0 - bw.SPEED, places=6)

        g.x = 3.0
        g.step(1.0, direction=4)
        self.assertAlmostEqual(g.x, 3.0 + bw.SPEED, places=6)

    def test_long_step_matches_subdivided_steps(self):
        a = bw.Game(seed=7)
        b = bw.Game(seed=7)
        a.start()
        b.start()
        a.step(2.0, direction=1)
        for _ in range(200):
            b.step(0.01, direction=1)
        for attr in ("x", "time", "oxygen"):
            self.assertAlmostEqual(getattr(a, attr), getattr(b, attr), places=6)
        self.assertEqual(a.cargo, b.cargo)

    def test_invalid_and_zero_timesteps(self):
        g = bw.Game(seed=1)
        g.start()
        baseline = g.snapshot()
        g.step(0.0, direction=1, ping=True)
        self.assertEqual(g.snapshot(), baseline)
        for bad in (-0.001, float("nan"), float("inf"), "soon", None):
            with self.assertRaises(ValueError):
                g.step(bad, direction=1)
        with self.assertRaises(ValueError):
            g.step(0.1, direction=float("nan"))
        self.assertEqual(g.snapshot(), baseline)

    def test_step_only_advances_while_diving_and_unpaused(self):
        g = bw.Game(seed=1)
        g.start()
        g.pause(True)
        frozen = g.snapshot()
        g.step(5.0, direction=1)
        self.assertEqual(g.snapshot(), frozen)
        g.pause(False)
        g.step(0.5, direction=1)
        self.assertGreater(g.x, frozen["x"])


class TestStartAndPhases(unittest.TestCase):
    def test_start_enters_diving_with_fresh_state(self):
        g = bw.Game(seed=2, bank=4, best=3)
        g.start()
        self.assertEqual(g.phase, "diving")
        self.assertFalse(g.paused)
        self.assertEqual(g.dive, 1)
        self.assertAlmostEqual(g.x, bw.START_X)
        self.assertAlmostEqual(g.oxygen, bw.AIR_S)
        self.assertAlmostEqual(g.time, 0.0)
        self.assertEqual(g.cargo, 0)
        self.assertFalse(g.hidden)
        self.assertEqual(g.bank, 4)
        self.assertEqual(g.best, 3)
        self.assertIsInstance(g.message, str)

    def test_non_diving_phases_ignore_step_until_start(self):
        g = bw.Game(seed=2)
        for phase in ("ready", "banked", "lost"):
            g.phase = phase
            before = (g.time, g.x, g.oxygen, g.creature_x, g.cooldown)
            g.step(2.5, direction=1, ping=True)
            after = (g.time, g.x, g.oxygen, g.creature_x, g.cooldown)
            self.assertEqual(before, after, phase)
        g.start()
        g.step(0.5, direction=1)
        self.assertGreater(g.time, 0.0)
        self.assertGreater(g.x, bw.START_X)


class TestContract(unittest.TestCase):
    def test_initial_snapshot_contract(self):
        g = bw.Game(seed=3, bank=11, best=7)
        self.assertEqual(bw.N, 42)
        self.assertEqual(
            (g.phase, g.paused, g.cargo, g.bank, g.best, g.dive),
            ("ready", False, 0, 11, 7, 0),
        )
        self.assertAlmostEqual(g.x, 3.0)
        self.assertAlmostEqual(g.oxygen, bw.AIR_S)
        snap = g.snapshot()
        required = {
            "phase", "paused", "time", "x", "oxygen", "cargo",
            "bank", "best", "dive", "message", "hidden", "cooldown",
        }
        self.assertTrue(required <= set(snap))
        json.dumps(snap, allow_nan=False)
        self.assertEqual(snap["phase"], "ready")


class TestBreathCost(unittest.TestCase):
    """Hiding is the safe move, so it has to cost something."""

    def test_stopping_burns_air_faster_than_swimming(self):
        moving = bw.Game(seed=1)
        moving.start()
        moving.x = 20.0
        still = bw.Game(seed=1)
        still.start()
        still.x = 20.0
        moving.step(1.0, direction=1)
        still.step(1.0, direction=0)
        self.assertAlmostEqual(moving.oxygen, bw.AIR_S - 1.0, places=6)
        self.assertAlmostEqual(still.oxygen, bw.AIR_S - bw.HOLD_BREATH, places=6)
        self.assertLess(still.oxygen, moving.oxygen, 'standing still must cost more air')


if __name__ == "__main__":
    unittest.main()
