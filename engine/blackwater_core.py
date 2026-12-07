"""BLACKWATER deterministic simulation and renderer.

The game is a one-dimensional stealth dive on 42 RGB pixels.  This module owns
only the simulation and the pixel frame: no sockets, files, wall clock, Tk or
threads.  The runtime is responsible for pacing, input, persistence and for
sending `frame()` bytes to the director.

Public API
----------
Game(seed=1, bank=0, best=0)
start()                          begin the next dive
pause(value=True)                freeze every simulation clock
step(dt, direction=0, ping=False) advance by dt seconds
frame()                          bytes, exactly 126 = 42 * 3, RGB per pixel
snapshot()                       JSON-safe state summary

Coordinates are logical pixels: x in [0, 41], home at x <= 3.  `best` is the
largest single-dive haul ever banked (not the lifetime bank).  In the terminal
`banked`/`lost` phases `step()` advances only the cosmetic reward/fade clock;
the dive clock, air, creature and input remain frozen until `start()`.
"""

from __future__ import annotations

import math
import random

# ------------------------------------------------------------------ contract
N = 42
MAX_CHANNEL = 110          # per-channel comfort ceiling for the real strip

HOME_X_MAX = 3.0
START_X = 3.0
SPEED = 3.8
AIR_S = 32.0
# Stopping is how you hide, and it costs: you hold your breath.  Swimming is 1x,
# standing still is HOLD_BREATH x, so every safe pause is paid for out of the same
# tank as distance - that is the greed trade, not a timer bolted on top.
HOLD_BREATH = 1.25

TREASURE_X = (10.0, 17.0, 25.0, 33.0, 39.0)
TREASURE_VALUES = (1, 2, 3, 5, 8)
TREASURE_JITTER = 0.45
PICKUP_R = 0.65

SONAR_SPEED = 14.0
SONAR_COOLDOWN = 2.2
REVEAL_S = 2.5

CREATURE_START = 36.0
PATROL_MIN = 7.0
PATROL_MAX = 41.0
PATROL_SPEED = 2.4
INVESTIGATE_SPEED = 3.0
CHASE_SPEED = 4.1
ALERT_RADIUS = 5.5
CAPTURE_R = 0.6
WARNING_S = 1.0
HIDE_S = 0.18
INVESTIGATE_LINGER_S = 1.2
CHASE_MEMORY_S = 3.0

MAX_SUBSTEP = 1.0 / 120.0


class Game:
    """One deterministic BLACKWATER run."""

    def __init__(self, seed=1, bank=0, best=0):
        self.seed = int(seed)
        self.rng = random.Random(self.seed)
        self.bank = max(0, int(bank))
        self.best = max(0, int(best))

        self.phase = "ready"
        self.paused = False
        self.time = 0.0
        self.x = START_X
        self.oxygen = AIR_S
        self.cargo = 0
        self.dive = 0
        self.message = "Ready"
        self.death_cause = None
        self.hidden = False
        self.cooldown = 0.0
        self.creature_x = CREATURE_START
        self.creature_dir = 1
        self.creature_mode = "patrol"
        self.creature_target = CREATURE_START
        self.creature_linger = 0.0
        self.warning = 0.0
        self.waves = []
        self.still_t = 0.0
        self.chase_t = 0.0
        self.treasures = []
        for target, value in zip(TREASURE_X, TREASURE_VALUES):
            self.treasures.append({
                "x": target + self.rng.uniform(-TREASURE_JITTER, TREASURE_JITTER),
                "value": int(value),
                "taken": False,
                "reveal_until": 0.0,
            })
        self._last_pickup_x = 0.0
        self._bank_haul = 0
        self._reward_from = 0.0
        self._fx_t = 0.0
        self._loss_x = START_X

    # ------------------------------------------------------------------ state
    def start(self):
        """Begin the next dive from the home edge.  Also clears a pause."""
        self.phase = "diving"
        self.paused = False
        self.time = 0.0
        self.x = START_X
        self.oxygen = AIR_S
        self.cargo = 0
        self.hidden = False
        self.cooldown = 0.0
        self.warning = 0.0
        self.message = ""
        self.death_cause = None
        self.dive += 1
        self.creature_x = CREATURE_START
        self.creature_dir = 1
        self.creature_mode = "patrol"
        self.creature_target = CREATURE_START
        self.creature_linger = 0.0
        self.waves = []
        self.still_t = 0.0
        self.chase_t = 0.0
        for t in self.treasures:
            t["taken"] = False
            t["reveal_until"] = 0.0
        self._last_pickup_x = 0.0
        self._bank_haul = 0
        self._fx_t = 0.0

    def pause(self, value=True):
        """Freeze or resume every simulation clock (air included)."""
        self.paused = bool(value)

    def step(self, dt, direction=0, ping=False):
        """Advance the simulation by `dt` seconds.

        Invalid timesteps raise ValueError instead of silently corrupting
        state.  Long steps are subdivided so collisions and warnings cannot be
        tunnelled through.
        """
        try:
            dt = float(dt)
        except (TypeError, ValueError):
            raise ValueError("dt must be a finite, non-negative number of seconds")
        if not math.isfinite(dt) or dt < 0.0:
            raise ValueError("dt must be a finite, non-negative number of seconds")
        try:
            direction = float(direction)
        except (TypeError, ValueError):
            raise ValueError("direction must be a finite number")
        if not math.isfinite(direction):
            raise ValueError("direction must be a finite number")
        direction = max(-1.0, min(1.0, direction))

        if self.phase != "diving" or self.paused or dt == 0.0:
            if (self.phase in ("banked", "lost") and not self.paused
                    and dt > 0.0):
                self._fx_t += dt
            return
        if ping and self.cooldown <= 0.0:
            self._ping()

        substeps = max(1, int(math.ceil(dt / MAX_SUBSTEP)))
        h = dt / substeps
        for _ in range(substeps):
            if self.phase != "diving":
                break
            self._substep(h, direction)

    def _substep(self, dt, direction):
        prev_x = self.x
        prev_creature = self.creature_x
        self.time += dt
        self.x = max(0.0, min(float(N - 1), self.x + SPEED * direction * dt))
        if direction == 0.0:
            self.still_t += dt
            if self.still_t >= HIDE_S:
                self.hidden = True
        else:
            self.still_t = 0.0
            self.hidden = False
        self.oxygen = max(0.0, self.oxygen - dt * (1.0 if direction else HOLD_BREATH))
        self.cooldown = max(0.0, self.cooldown - dt)
        self._update_waves(dt)
        self._update_creature(dt, direction)
        if (self.creature_mode == "chase" and self.warning <= 0.0
                and self._swept_hit(prev_creature, self.creature_x,
                                    prev_x, self.x, CAPTURE_R)):
            self._lose("Caught")
            return
        for t in self.treasures:
            if not t["taken"] and abs(self.x - t["x"]) <= PICKUP_R:
                t["taken"] = True
                self.cargo += t["value"]
                self._last_pickup_x = t["x"]
        if direction < 0.0 and self.x <= HOME_X_MAX:
            self._bank()
            return
        if self.oxygen <= 0.0:
            self._lose("Out of air")

    def _update_waves(self, dt):
        for wave in self.waves:
            wave["left"] = max(0.0, wave["left"] - SONAR_SPEED * dt)
            wave["right"] = min(float(N - 1), wave["right"] + SONAR_SPEED * dt)
            for i, t in enumerate(self.treasures):
                if i in wave["hits"] or t["taken"]:
                    continue
                if wave["left"] <= t["x"] <= wave["right"]:
                    wave["hits"].append(i)
                    t["reveal_until"] = self.time + REVEAL_S

    def _ping(self):
        """Emit one expanding sonar wave and lure the creature to this spot."""
        self.waves.append({
            "origin": self.x,
            "left": self.x,
            "right": self.x,
            "hits": [],
        })
        self.cooldown = SONAR_COOLDOWN
        self.creature_mode = "investigate"
        self.creature_target = max(PATROL_MIN, min(PATROL_MAX, self.x))
        self.creature_linger = 0.0
        if self.creature_x > self.creature_target:
            self.creature_dir = -1
        elif self.creature_x < self.creature_target:
            self.creature_dir = 1
        self.warning = 0.0

    def revealed(self, treasure):
        """True while a sonar wave has this treasure lit."""
        return (not treasure["taken"]) and treasure["reveal_until"] > self.time

    # ----------------------------------------------------------------- render
    @staticmethod
    def _put(buf, x, rgb):
        x = int(x)
        if 0 <= x < N:
            i = 3 * x
            for k in range(3):
                buf[i + k] = max(0, min(MAX_CHANNEL, int(rgb[k])))

    def _draw_home(self, buf):
        filled = int(math.ceil(self.oxygen / AIR_S * 3.0 - 1e-9))
        filled = max(0, min(3, filled))
        for i in range(3):
            self._put(buf, i, (0, 46, 46) if i < filled else (0, 6, 10))

    def _draw_sonar(self, buf):
        for wave in self.waves:
            for front in (wave["left"], wave["right"]):
                if 0.0 < front < float(N - 1):
                    px = int(round(front))
                    self._put(buf, px, (6, 34, 72))
                    self._put(buf, px - 1, (2, 12, 30))
                    self._put(buf, px + 1, (2, 12, 30))

    def _draw_treasures(self, buf):
        for t in self.treasures:
            if self.revealed(t):
                px = int(round(t["x"]))
                self._put(buf, px, (110, 82, 22))
                self._put(buf, px - 1, (34, 24, 6))
                self._put(buf, px + 1, (34, 24, 6))

    def _draw_creature(self, buf):
        dist = abs(self.creature_x - self.x)
        if dist > 8.0:
            return
        level = int(round(10.0 + 22.0 * (1.0 - dist / 8.0)))
        px = int(round(self.creature_x))
        self._put(buf, px, (level, 5, 9))
        if dist < 3.0:
            self._put(buf, px - 1, (max(3, level // 3), 2, 4))
            self._put(buf, px + 1, (max(3, level // 3), 2, 4))

    def _draw_cargo(self, buf):
        if self.cargo <= 0:
            return
        level = min(110, 30 + 14 * int(self.cargo))
        self._put(buf, 3, (level, int(level * 0.58), int(level * 0.12)))
        self._put(buf, 4, (level // 2, int(level * 0.30), int(level * 0.08)))

    def _draw_loss(self, buf):
        """The end state owns the scene: no living diver can overwrite its cue."""
        age = self._fx_t
        px = int(round(self._loss_x))
        if self.death_cause == 'creature':
            # Two red jaws close once, then a red scar remains until the next dive.
            self._put(buf, px, (max(18, int(60 * (1 - min(age / 1.8, 1)))), 2, 3))
            if age < .65:
                gap = 5.0 * (1.0 - age / .65)
                for side in (-1, 1):
                    jaw = int(round(self._loss_x + side * gap))
                    self._put(buf, jaw, (110, 8, 12))
                    self._put(buf, jaw + side, (40, 3, 5))
            elif age < 1.8:
                fade = 1.0 - (age - .65) / 1.15
                for dx in (-1, 0, 1):
                    self._put(buf, px + dx, (max(18, 110 * fade), 3, 5))
        else:
            # The empty blue tank stays readable; bubbles travel left toward home.
            for cell in range(3):
                self._put(buf, cell, (0, 10, 24))
            fade = max(0.0, 1.0 - age / 1.1)
            if fade > 0:
                self._put(buf, px, (8 * fade, 62 * fade, 100 * fade))
            for delay in (0.0, .28, .56):
                travel = age - delay
                if 0 <= travel < 2.4:
                    bubble = int(round(self._loss_x - 1.0 - 12.0 * travel))
                    if bubble > 2:
                        self._put(buf, bubble, (3, 32, 76))
                        self._put(buf, bubble + 1, (0, 9, 24))

    def _draw_reward(self, buf):
        if self.phase != "banked" or self._bank_haul <= 0 or self._fx_t >= 1.4:
            return
        progress = min(1.0, self._fx_t / 1.2)
        fade = 1.0 - 0.35 * progress
        px = int(round(self._reward_from * (1.0 - progress)))
        self._put(buf, px - 1, (34 * fade, 23 * fade, 5 * fade))
        self._put(buf, px, (110 * fade, 74 * fade, 16 * fade))
        self._put(buf, px + 1, (34 * fade, 23 * fade, 5 * fade))

    def _draw_warning(self, buf):
        if self.warning <= 0.0 and self.creature_mode != "chase":
            return
        dpx = int(round(self.x))
        cpx = int(round(self.creature_x))
        for px in (dpx, cpx):
            self._put(buf, px - 2, (110, 26, 3))
            self._put(buf, px - 1, (96, 20, 2))
            self._put(buf, px + 1, (96, 20, 2))
            self._put(buf, px + 2, (24, 5, 0))

    @property
    def air_percent(self):
        return round(max(0.0, min(100.0, self.oxygen / AIR_S * 100.0)), 1)

    @property
    def air_state(self):
        fraction = self.oxygen / AIR_S
        return 'critical' if fraction <= .25 else ('reserve' if fraction <= .5 else 'normal')

    def _draw_diver(self, buf):
        px = int(round(max(0.0, min(float(N - 1), self.x))))
        state = self.air_state
        if state == 'critical':
            # Local breathing, never a strip-wide flash. Simulation time means pause
            # freezes this cue too. The trough stays visible, even when hidden.
            pulse = .81 + .19 * math.cos(self.time * 2 * math.pi / 1.4)
            center = tuple(int(c * pulse) for c in (110, 22, 80))
        elif state == 'reserve':
            center = (110, 68, 8)
        else:
            center = (110, 110, 110)
        if self.hidden:
            center = ((56, 60, 64) if state == 'normal'
                      else tuple(int(c * .54) for c in center))
        halo = tuple(max(1, int(c * .24)) for c in center)
        self._put(buf, px - 1, halo)
        self._put(buf, px, center)
        self._put(buf, px + 1, halo)
        if px == int(START_X):          # keep all three home air cells visible
            filled = int(math.ceil(self.oxygen / AIR_S * 3.0 - 1e-9))
            self._put(buf, px - 1, (0, 46, 46) if filled >= 3 else (0, 6, 10))

    def frame(self):
        """Return exactly 42 RGB pixels as 126 bytes, never above the cap."""
        buf = bytearray(N * 3)
        for i in range(N):
            self._put(buf, i, (1, 2, 4))
        for x in (6, 13, 21, 29, 37):       # sparse ocean texture
            self._put(buf, x, (0, 3, 7))
        self._draw_home(buf)
        if self.phase == 'lost':
            self._draw_loss(buf)
            return bytes(buf)
        self._draw_sonar(buf)
        self._draw_treasures(buf)
        self._draw_creature(buf)
        self._draw_cargo(buf)
        self._draw_reward(buf)
        self._draw_warning(buf)
        self._draw_diver(buf)
        return bytes(buf)

    @staticmethod
    def _swept_hit(a0, a1, b0, b1, radius):
        """True if two points moving linearly in the same interval come
        within `radius` at some time (including one passing through the other)."""
        d0 = a0 - b0
        d1 = a1 - b1
        if d0 * d1 <= 0.0:
            return True
        return min(abs(d0), abs(d1)) <= radius

    def _update_creature(self, dt, direction):
        if not self.hidden and direction != 0.0:
            if (self.creature_mode != "chase"
                    and abs(self.creature_x - self.x) <= ALERT_RADIUS):
                self.creature_mode = "chase"
                self.warning = WARNING_S
                self.chase_t = CHASE_MEMORY_S

        if self.creature_mode == "patrol":
            self.creature_x += self.creature_dir * getattr(self, 'patrol_speed', PATROL_SPEED) * dt
        elif self.creature_mode == "investigate":
            dist = self.creature_target - self.creature_x
            step = getattr(self, 'investigate_speed', INVESTIGATE_SPEED) * dt
            if abs(dist) <= step:
                self.creature_x = self.creature_target
                if self.creature_linger <= 0.0:
                    self.creature_linger = INVESTIGATE_LINGER_S
                self.creature_linger -= dt
                if self.creature_linger <= 0.0:
                    self.creature_mode = "patrol"
            else:
                self.creature_dir = 1 if dist > 0 else -1
                self.creature_x += self.creature_dir * step
        elif self.creature_mode == "chase":
            if self.hidden:
                self.creature_mode = "patrol"
                self.warning = 0.0
                self.chase_t = 0.0
            else:
                dist = self.x - self.creature_x
                if abs(dist) > 1e-9:
                    self.creature_dir = 1 if dist > 0 else -1
                self.creature_x += self.creature_dir * getattr(self, 'chase_speed', CHASE_SPEED) * dt
                self.warning = max(0.0, self.warning - dt)
                self.chase_t = max(0.0, self.chase_t - dt)
                if self.chase_t <= 0.0:
                    self.creature_mode = "patrol"
                    self.warning = 0.0
        if self.creature_x >= PATROL_MAX:
            self.creature_x = PATROL_MAX
            self.creature_dir = -1
        elif self.creature_x <= PATROL_MIN:
            self.creature_x = PATROL_MIN
            self.creature_dir = 1

    def _bank(self):
        """End a dive at home.  Zero is a valid haul; only cargo moves."""
        haul = self.cargo
        self.bank += haul
        if haul > self.best:
            self.best = haul
        self.phase = "banked"
        self.cargo = 0
        self.warning = 0.0
        self.message = "Banked +%d" % haul
        self._bank_haul = haul
        self._reward_from = max(4.0, self._last_pickup_x)
        self._fx_t = 0.0

    def _lose(self, message):
        """End the dive; only unbanked cargo is lost."""
        self.phase = "lost"
        self.cargo = 0
        self.hidden = True
        self.warning = 0.0
        self.message = message
        self.death_cause = {'Caught': 'creature', 'Out of air': 'air'}.get(message)
        self._loss_x = self.x
        self._fx_t = 0.0

    # ------------------------------------------------------------------ state
    def snapshot(self):
        """JSON-safe public state; this is the contract consumed by the UI."""
        return {
            "phase": self.phase,
            "paused": bool(self.paused),
            "time": round(self.time, 4),
            "x": round(self.x, 4),
            "oxygen": round(self.oxygen, 4),
            "air_percent": self.air_percent,
            "air_state": self.air_state,
            "feedback_version": 2,
            "cargo": int(self.cargo),
            "bank": int(self.bank),
            "best": int(self.best),
            "dive": int(self.dive),
            "message": self.message,
            "death_cause": self.death_cause,
            "hidden": bool(self.hidden),
            "cooldown": round(self.cooldown, 4),
        }
