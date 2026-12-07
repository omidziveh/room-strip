"""Blackwater expeditions: familiar rules, fresh encounters and optional greed.

No I/O or wall clock. The original Game remains the simulation/render foundation;
this layer owns encounter generation, the relic/decoy and expedition accounting.
"""
import math

from blackwater_core import Game, PATROL_SPEED, INVESTIGATE_SPEED, CHASE_SPEED


class ExpeditionGame(Game):
    def __init__(self, seed=1, bank=0, best=0):
        super().__init__(seed=seed, bank=bank, best=best)
        self.depth = 0
        self.bonus_pot = 0
        self.expedition_base = 0
        self._cashed_out = False
        self.patrol_speed = PATROL_SPEED
        self.investigate_speed = INVESTIGATE_SPEED
        self.chase_speed = CHASE_SPEED
        self.relic_carried = False
        self.relic_value = 0
        self.rattle_in = 0.0
        self.decoy_x = None
        self.decoy_left = 0.0
        self.decoy_cooldown = 0.0
        for t in self.treasures:          # the ready screen renders before start()
            t.setdefault('kind', 'gold')

    def _relic(self):
        return next((t for t in self.treasures if t.get('kind') == 'relic'), None)

    @property
    def multiplier(self):
        return min(6, max(2, self.depth + 1))

    def start(self):
        if self.phase in ('ready', 'lost') or self._cashed_out:
            self.depth = 1
            self.bonus_pot = 0
            self.expedition_base = 0
        elif self.phase == 'banked' and self._bank_haul > 0:
            self.depth += 1
        self._cashed_out = False
        super().start()
        # Random gaps, not one coin jittering inside each of five familiar zones.
        # A shallow starter and a deep target keep the risk/reward curve; the three
        # middle sites can roam. Sorted slack preserves >=4-cell spacing by design.
        first = self.rng.uniform(8.0, 12.0)
        last = self.rng.uniform(35.0, 40.0)
        slack = last - first - 16.0
        offsets = sorted(self.rng.uniform(0.0, slack) for _ in range(3))
        positions = [first] + [first + 4.0 * i + off
                               for i, off in enumerate(offsets, 1)] + [last]
        values = (1, 2, 3, 5, 8)
        relic_index = self.rng.choice((3, 4))
        self.treasures = [
            {'x': x, 'value': 12 if i == relic_index else values[i],
             'taken': False, 'reveal_until': 0.0,
             'kind': 'relic' if i == relic_index else 'gold'}
            for i, x in enumerate(positions)]
        self.creature_x = self.rng.uniform(21.0, 40.0)
        self.creature_dir = self.rng.choice((-1, 1))
        tier = min(5, max(0, self.depth - 1))
        self.patrol_speed = min(3.2, self.rng.uniform(1.9, 2.7) + tier * .1)
        self.investigate_speed = min(3.6, INVESTIGATE_SPEED + tier * .12)
        self.chase_speed = min(4.5, CHASE_SPEED + tier * .08)
        self.relic_carried = False
        self.relic_value = 0
        self.rattle_in = 0.0
        self.decoy_x = None
        self.decoy_left = 0.0
        self.decoy_cooldown = 0.0

    def _bank(self):
        haul = self.cargo
        super()._bank()
        self.expedition_base += haul
        self.bonus_pot += haul * (self.multiplier - 1)
        self.relic_carried = False
        self.relic_value = 0
        self.decoy_left = 0.0
        self.message = (f'Banked {haul}. Bonus at risk {self.bonus_pot}. '
                        'Enter: deeper / C: cash out')

    def _lose(self, message):
        super()._lose(message)
        self.bonus_pot = 0
        self.relic_carried = False
        self.relic_value = 0
        self.decoy_left = 0.0

    def cash_out(self):
        if self.phase != 'banked' or self._cashed_out:
            return False
        bonus = self.bonus_pot
        self.bank += bonus
        self.bonus_pot = 0
        self._cashed_out = True
        self.message = f'Bonus +{bonus} cashed out. Enter: new expedition'
        return True

    def _hear(self, x):
        self.creature_mode = 'investigate'
        self.creature_target = max(7.0, min(41.0, x))
        self.creature_linger = 0.0
        self.warning = 0.0
        self.creature_dir = 1 if self.creature_x < self.creature_target else -1

    def _ping(self):
        # Sonar is a lure, not a free reset of the warning on a visible chase.
        preserve = self.decoy_left > 0 or (self.creature_mode == 'chase' and not self.hidden)
        previous = (self.creature_mode, self.creature_target, self.creature_dir,
                    self.warning, self.chase_t, self.creature_linger)
        super()._ping()
        if preserve:
            (self.creature_mode, self.creature_target, self.creature_dir,
             self.warning, self.chase_t, self.creature_linger) = previous

    def _substep(self, dt, direction):
        self.decoy_left = max(0.0, self.decoy_left - dt)
        self.decoy_cooldown = max(0.0, self.decoy_cooldown - dt)
        relic = self._relic()
        was_taken = bool(relic and relic['taken'])
        super()._substep(dt, direction)
        if self.phase != 'diving' or relic is None:
            return
        if relic['taken'] and not was_taken:
            self.relic_carried = True
            self.relic_value = relic['value']
            self.rattle_in = 3.4
            self.message = 'Relic aboard — gold tremor warns before each rattle; S to shed it'
        elif self.relic_carried:
            self.rattle_in -= dt
            if self.rattle_in <= 0:
                if self.decoy_left <= 0 and (self.creature_mode != 'chase' or self.hidden):
                    self._hear(self.x)
                self.rattle_in += 3.4
                self.message = 'Relic rattled — the creature heard that position'

    def _update_creature(self, dt, direction):
        # Paid decoy distraction must genuinely allow crossing the one-dimensional lane.
        super()._update_creature(dt, 0 if self.decoy_left > 0 else direction)

    def drop_loot(self):
        if self.phase != 'diving' or self.paused or self.cargo <= 0 or self.decoy_cooldown > 0:
            return False
        cost = self.relic_value if self.relic_carried else 1
        self.cargo -= cost
        self.relic_carried = False
        self.relic_value = 0
        self.rattle_in = 0.0
        self.decoy_x = self.x
        self.decoy_left = 2.0
        self.decoy_cooldown = 2.6
        self._hear(self.decoy_x)
        self.message = f'Decoy active — sacrificed {cost}; two seconds to move'
        return True

    def _draw_treasures(self, buf):
        super()._draw_treasures(buf)
        for t in self.treasures:
            if t.get('kind') == 'relic' and self.revealed(t):
                px = round(t['x'])
                level = 85 + 25 * math.cos(self.time * 2 * math.pi / 1.4)
                self._put(buf, px, (2, 2, 4))  # hollow, unlike a solid gold coin
                for dx in (-1, 1):
                    self._put(buf, px + dx, (level, level * .62, 6))

    def frame(self):
        buf = bytearray(super().frame())
        if self.phase != 'diving':
            return bytes(buf)
        diver = round(self.x)
        if self.relic_carried and self.warning <= 0 and self.creature_mode != 'chase':
            level = (65 + 40 * math.cos(self.time * 2 * math.pi / .65)
                     if self.rattle_in <= 1 else 25)
            for dx in (-2, 2):
                self._put(buf, diver + dx, (level, level * .58, 4))
        if self.decoy_left > 0 and self.decoy_x is not None:
            # Bright green: this must read at a glance for the two seconds it buys.
            px = round(self.decoy_x)
            for dx, level in ((-1, 88), (0, 110), (1, 88)):
                if px + dx != diver:
                    self._put(buf, px + dx, (4, level, 26))
        return bytes(buf)

    def snapshot(self):
        return super().snapshot() | {
            'ruleset': 'expedition-v3', 'depth': self.depth,
            'multiplier': self.multiplier, 'bonus_pot': self.bonus_pot,
            'expedition_score': self.expedition_base + self.bonus_pot,
            'cashed_out': self._cashed_out,
            'relic_carried': self.relic_carried,
            'relic_warning': self.relic_carried and 0 < self.rattle_in <= 1,
            'rattle_in': round(max(0, self.rattle_in), 3),
            'decoy_left': round(self.decoy_left, 3),
            'decoy_cooldown': round(self.decoy_cooldown, 3)}

