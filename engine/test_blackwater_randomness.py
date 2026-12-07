"""Visible encounter variety, not tiny sub-pixel jitter in fixed zones."""
import unittest
from blackwater_expedition import ExpeditionGame


class LayoutVariety(unittest.TestCase):
    def test_middle_treasures_use_broad_positions_not_fixed_narrow_zones(self):
        worlds = []
        for seed in range(200):
            game = ExpeditionGame(seed)
            game.start()
            xs = [t['x'] for t in game.treasures]
            worlds.append(xs)
            self.assertTrue(8 <= xs[0] <= 12, 'keep an accessible shallow starter')
            self.assertTrue(35 <= xs[-1] <= 40, 'keep a deeper greed decision')
            self.assertTrue(all(b-a >= 4 for a,b in zip(xs,xs[1:])),
                            'a 42-cell display needs separated sites')
        for rank in (1, 2, 3):
            span = max(w[rank] for w in worlds) - min(w[rank] for w in worlds)
            self.assertGreater(span, 9, f'treasure {rank} is still confined to a narrow zone')
        self.assertGreater(len({tuple(round(x) for x in w) for w in worlds}), 180)

    def test_creature_can_spawn_across_a_wider_safe_range_in_either_direction(self):
        starts, directions = [], set()
        for seed in range(200):
            game = ExpeditionGame(seed)
            game.start()
            x, heading = game.creature_x, game.creature_dir
            starts.append(x)
            directions.add(heading)
            self.assertGreaterEqual(x - game.x, 18, 'never ambush the launch point')
            game.step(.1, direction=0)
            self.assertGreater((game.creature_x - x) * heading, 0,
                               'the drawn initial heading must really be used')
        self.assertLess(min(starts), 22)
        self.assertGreater(max(starts), 39)
        self.assertEqual(directions, {-1, 1})


if __name__ == '__main__':
    unittest.main()
