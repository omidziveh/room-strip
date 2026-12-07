"""Replayability tests; deterministic rules, changing situations."""
import importlib.util
import unittest


def new(seed=1, bank=0, best=0):
    from blackwater_expedition import ExpeditionGame
    return ExpeditionGame(seed=seed, bank=bank, best=best)


def world(g):
    return (tuple(round(t['x'], 3) for t in g.treasures),
            round(g.creature_x, 3), g.creature_dir, round(g.patrol_speed, 3))


class FreshEncounters(unittest.TestCase):
    def test_ready_screen_renders_before_first_start(self):
        g = new(2, bank=105, best=19)
        self.assertEqual(len(g.frame()), 126)
        self.assertEqual(g.phase, 'ready')
        self.assertEqual(g.bank, 105)

    def test_seed_reproduces_a_sequence_but_successive_dives_change(self):
        self.assertIsNotNone(importlib.util.find_spec('blackwater_expedition'),
                             'expedition game not implemented')
        a, b = new(13), new(13)
        worlds = []
        for _ in range(4):
            a.start(); b.start()
            self.assertEqual(world(a), world(b))
            worlds.append(world(a))
        self.assertEqual(len(set(worlds)), 4)

    def test_starts_are_safe_and_sites_separated(self):
        for seed in range(25):
            g = new(seed); g.start()
            self.assertGreaterEqual(g.creature_x - g.x, 18)
            self.assertIn(g.creature_dir, (-1, 1))
            self.assertEqual(len(g.treasures), 5)
            xs = [t['x'] for t in g.treasures]
            self.assertTrue(all(b - a >= 2 for a, b in zip(xs, xs[1:])))
            self.assertGreaterEqual(xs[0], 8)
            self.assertLessEqual(xs[-1], 40)
            self.assertEqual(sum(t.get('kind') == 'relic' for t in g.treasures), 1)
            self.assertLessEqual(g.patrol_speed, 3.2)


class RelicAndDecoy(unittest.TestCase):
    def carried_relic(self):
        g = new(2); g.start()
        relic = next(t for t in g.treasures if t['kind'] == 'relic')
        g.x = relic['x']; g.creature_x = 10
        g.step(.02)
        return g, relic

    def test_relic_rattles_with_warning_and_targets_last_position(self):
        g, relic = self.carried_relic()
        self.assertTrue(getattr(g, 'relic_carried', False), 'relic tracking is missing')
        self.assertGreater(g.rattle_in, 2.5, 'there must be time to discard it')
        g.rattle_in = .5
        g.step(.1)
        self.assertTrue(g.snapshot()['relic_warning'])
        before = g.creature_x
        origin = g.x
        g.step(.5)
        self.assertEqual(g.creature_mode, 'investigate')
        self.assertAlmostEqual(g.creature_target, origin, delta=.1)
        self.assertTrue(g.hidden, 'a rattle must not secretly switch off hiding')
        self.assertLess(g.creature_x - before, 3.0)

    def test_dropping_relic_is_costly_and_decoy_buys_a_crossing(self):
        g, relic = self.carried_relic()
        cargo, bank = g.cargo, g.bank
        self.assertTrue(hasattr(g, 'drop_loot'), 'paid decoy is missing')
        self.assertTrue(g.drop_loot())
        self.assertFalse(g.relic_carried)
        self.assertEqual(g.cargo, cargo - relic['value'])
        self.assertEqual(g.bank, bank)
        self.assertGreater(g.decoy_left, 1.5)
        # Isolate the decoy cost from unrelated pickups on a newly random route.
        for treasure in g.treasures:
            treasure['taken'] = True
        self.assertFalse(g.drop_loot(), 'cooldown prevents key-repeat from wasting coins')
        g.creature_x = g.x - 1
        for _ in range(90):
            g.step(1/60, direction=-1)
        self.assertEqual(g.phase, 'diving', 'a paid decoy must really allow passing')
        g.step(1.0)
        self.assertEqual(g.decoy_left, 0)
        self.assertEqual(g.cargo, 0)
        self.assertFalse(g.drop_loot())

    def test_coin_decoy_never_spends_banked_score_and_pause_freezes_it(self):
        g = new(5, bank=90); g.start()
        g.x = 20; g.cargo = 3
        self.assertTrue(g.drop_loot())
        self.assertEqual((g.bank, g.cargo), (90, 2))
        before = g.snapshot()
        g.pause(True); g.step(100, direction=1, ping=True)
        self.assertEqual(g.snapshot() | {'paused': False}, before)

    def test_sonar_lures_but_does_not_amnesia_a_visible_chase(self):
        g = new(4); g.start(); g.x = 20; g.creature_x = 24
        g.step(.2, direction=1)
        self.assertEqual(g.creature_mode, 'chase')
        warning = g.warning
        g.step(.01, direction=1, ping=True)
        self.assertEqual(g.creature_mode, 'chase')
        self.assertLessEqual(g.warning, warning)
        g.step(.25, direction=0)
        self.assertTrue(g.hidden)
        g.cooldown = 0; g.step(.01, ping=True)
        self.assertEqual(g.creature_mode, 'investigate')
        self.assertAlmostEqual(g.creature_target, g.x, delta=.1)


class ExpeditionAccounting(unittest.TestCase):
    def dock(self, g, haul):
        g.x = 3.05; g.creature_x = 36; g.cargo = haul
        g.step(.1, direction=-1)
        self.assertEqual(g.phase, 'banked')

    def test_bank_safe_bonus_risky_and_cashout_idempotent(self):
        g = new(1, bank=100); g.start()
        self.dock(g, 10)
        self.assertEqual(g.bank, 110)
        self.assertEqual(g.snapshot().get('bonus_pot'), 10,
                         'the extra multiplier earnings are a separate at-risk pot')
        self.assertTrue(g.cash_out())
        self.assertEqual((g.bank, g.bonus_pot), (120, 0))
        self.assertFalse(g.cash_out())
        g.start()
        self.assertEqual(g.depth, 1)

    def test_continuing_increases_stakes_and_death_never_takes_the_bank(self):
        g = new(1, bank=100); g.start(); self.dock(g, 10)
        old = world(g)
        g.start()
        self.assertEqual(g.depth, 2)
        self.assertEqual(g.bonus_pot, 10)
        self.assertNotEqual(world(g), old)
        self.dock(g, 10)
        self.assertEqual((g.bank, g.bonus_pot), (120, 30))
        g.start(); g.x = 20; g.oxygen = .01; g.step(.1)
        self.assertEqual((g.phase, g.bank, g.bonus_pot), ('lost', 120, 0))
        self.assertFalse(g.cash_out())
        g.start()
        self.assertEqual(g.depth, 1)

    def test_empty_returns_do_not_farm_depth_and_scaling_is_capped(self):
        g = new(8); g.start()
        for _ in range(5):
            self.dock(g, 0); g.start()
        self.assertEqual(g.depth, 1)
        for _ in range(15):
            self.dock(g, 1); g.start()
        self.assertLessEqual(g.patrol_speed, 3.2)
        self.assertLessEqual(g.multiplier, 6)
        self.assertGreaterEqual(g.warning if g.warning else 1.0, 1.0)


class ReplayAndReadability(unittest.TestCase):
    def test_old_blind_route_no_longer_clears_by_rote_but_decoys_are_viable(self):
        from bench_blackwater_expedition import audit
        result = audit(count=20)
        self.assertLess(result['blind_old_tape']['full_clears'], 10)
        self.assertEqual(result['responsive_with_decoy']['returned'], 20)
        self.assertEqual(result['shallow_starter']['returned'], 20)

    def test_coin_relic_and_decoy_have_distinct_shapes_and_colors(self):
        g = new(3); g.start(); g.x = 3
        plain = next(t for t in g.treasures if t['kind'] == 'gold')
        relic = next(t for t in g.treasures if t['kind'] == 'relic')
        for t in (plain, relic): t['reveal_until'] = 10
        f = g.frame()
        def at(x): return tuple(f[round(x)*3:round(x)*3+3])
        self.assertGreater(at(plain['x'])[0], 70, 'solid gold center')
        self.assertLess(max(at(relic['x'])), 10, 'hollow relic center')
        self.assertGreater(at(round(relic['x'])-1)[0], 50)
        self.assertGreater(at(round(relic['x'])+1)[0], 50)
        g.x = 20; g.cargo = 3; g.drop_loot(); g.x = 25
        f = g.frame(); green = tuple(f[60:63])
        self.assertGreater(green[1], green[0] + 60)
        self.assertGreater(green[1], green[2] + 60)
        g.x = 30                      # the dropped decoy must read without the diver on it
        f = g.frame()
        self.assertGreater(tuple(f[60:63])[1], 70, 'bright decoy even after the diver leaves')
        for _ in range(100):
            self.assertEqual(len(g.frame()), 126)
            self.assertLessEqual(max(g.frame()), 110)
            g.step(.02)

    def test_randomized_first_encounters_keep_full_warning_and_hiding_defense(self):
        for seed in range(40):
            g = new(seed); g.start()
            for _ in range(1000):
                g.step(1/60, direction=1)
                if g.warning > 0:
                    break
            self.assertEqual(g.phase, 'diving')
            self.assertGreater(g.time, 2.0)
            self.assertGreater(g.warning, .9)
            g.step(.3, direction=0)
            self.assertEqual(g.phase, 'diving')
            self.assertTrue(g.hidden)


class ExpeditionIntegration(unittest.TestCase):
    def test_runtime_builds_new_ruleset_and_session_keys_cash_out_safely(self):
        import blackwater_run as run
        self.assertTrue(hasattr(run, 'build_game'), 'runtime selection not implemented')
        g = run.build_game(seed=3, bank=50, best=9)
        self.assertEqual(g.snapshot()['ruleset'], 'expedition-v3')
        import tkinter as tk
        from types import SimpleNamespace
        from blackwater import Session, Controller
        root = tk.Tk()
        try:
            s = Session(g, bypass=True); s.set_focus(True); s.begin(); s.tick(.01, 1)
            ui = Controller(root, s, lambda frame: None)
            # This unit check exercises actions; real foreground routing is covered
            # by test_blackwater_shell's F8 + Windows-key-event integration checks.
            ui.check_focus = lambda: True
            s.set_focus(True); s.begin(); s.tick(.01, 1.02)
            g.x = 20; g.creature_x = 40; g.cargo = 3
            ui.on_key(SimpleNamespace(keysym='s'))
            self.assertEqual(g.cargo, 2)
            ui.on_key(SimpleNamespace(keysym='s'))
            self.assertEqual(g.cargo, 2, 'held S must not spend multiple coins')
            g.x = 3.05; g.step(.1, -1)
            before = g.bank; pot = g.bonus_pot
            ui.on_key(SimpleNamespace(keysym='c'))
            self.assertEqual(g.bank, before + pot)
            self.assertTrue(g.snapshot()['cashed_out'])
            self.assertTrue(s.manual_pause)
        finally:
            root.destroy()


class CashoutPersistence(unittest.TestCase):
    def test_docked_close_cashout_saves_bonus_but_live_drop_respects_focus(self):
        from pathlib import Path
        import tempfile
        from blackwater import Session, ScoreStore
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td:
            store = ScoreStore(Path(td) / 'score.json')
            g = new(2, bank=105, best=19)
            s = Session(g, store=store, bypass=True)
            s.set_focus(True); s.begin(); s.tick(.01, 1)
            g.x = 20; g.cargo = 5
            s.set_focus(False)
            self.assertFalse(s.drop_loot())
            self.assertEqual(g.cargo, 5)
            s.set_focus(True); s.begin(); s.tick(.01, 2)
            g.x = 3.05; g.step(.1, -1)
            bank, bonus = g.bank, g.bonus_pot
            self.assertTrue(s.cash_out())
            self.assertEqual(store.load(), {'bank': bank + bonus, 'best': 19})
            self.assertFalse(s.cash_out())


if __name__ == '__main__':
    unittest.main()
