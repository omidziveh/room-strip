#!/usr/bin/env python3
"""_bench_beat.py — prove the rhythm mode offline: geometry, scoring, fairness.

No strip, no hook, no director: `Beat` is driven by explicit timestamps, so every
claim about hit windows and lives is arithmetic, not vibes. The interesting checks
are the last two — a bot that survives proves the game is winnable by timing alone,
and the same game with no input must die on schedule (otherwise "fair" just means
"nothing can be missed").
"""
import math
import sys

import beat as B

FPS = B.FPS
FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print('  FAIL', msg)


def crossing(note):
    return note['born'] + (B.SPAWN_X - B.PAD_C) / note['v']


print('== geometry: window, perfect band, miss ==')
g = B.Beat(seed=1)
g.start(0.0)
g.tick(0.95)                     # first note exists (spawned at 0.9)
print(f'  notes after first spawn: {len(g.notes)}')
check(len(g.notes) >= 1, 'no note spawned')
note = g.notes[0]
t_cross = crossing(note)
print(f'  note lane {note["lane"]} v {note["v"]:.1f} crossing at t={t_cross:.3f}s')
res = g.press(note['lane'], t_cross)
print(f'  exact crossing -> {res}')
check(res == 'perfect', f'exact crossing must be perfect, got {res}')

g = B.Beat(seed=1)
g.start(0.0)
g.tick(0.95)
note = g.notes[0]
res = g.press(note['lane'], crossing(note) - 1.0 / note['v'])     # one cell early
print(f'  one cell early -> {res}')
check(res == 'hit', f'one cell off must still hit, got {res}')

g = B.Beat(seed=1)
g.start(0.0)
g.tick(0.95)
note = g.notes[0]
res = g.press(note['lane'], crossing(note) - 2.0 / note['v'])     # two cells early
print(f'  two cells early -> {res}')
check(res == 'stray', f'outside the window must be a stray, got {res}')
check(g.hits == 0, 'a stray must not score')

g = B.Beat(seed=1)
g.start(0.0)
g.tick(0.95)
note = g.notes[0]
res = g.press((note['lane'] + 1) % 3, crossing(note))            # wrong lane
print(f'  wrong lane -> {res}')
check(res == 'stray', f'wrong lane must not hit, got {res}')

g = B.Beat(seed=1)
g.start(0.0)
g.tick(0.95)
note = g.notes[0]
g.tick(crossing(note) + 0.3)
print(f'  after passing: notes {len(g.notes)} misses {g.misses} lives {g.lives}')
check(g.misses == 1 and g.lives == B.LIVES - 1, 'a passed note must cost a life')

print('== idle is not punished, playing without input dies ==')
g = B.Beat(seed=1)
for k in range(60 * FPS):
    g.tick(k / FPS)
print(f'  60 s no input: state {g.state} notes {len(g.notes)} lives {g.lives}')
check(g.state == 'ready' and not g.notes, 'idle must not start the game')

g = B.Beat(seed=1)
g.press(0, 0.0)                  # start it, then never touch it again
died = None
for k in range(40 * FPS):
    t = k / FPS
    g.tick(t)
    if g.state == 'over' and died is None:
        died = t
print(f'  started then ignored: over at t={died}')
check(died is not None and died < 15.0, f'no-input death time {died} is not on schedule')

print('== level ramp + in-flight speed is frozen ==')
g = B.Beat(seed=3)
g.start(0.0)
t = 1.0
hits = 0
while hits < 13 and t < 60:
    t += 1.0 / 120
    if g.state == 'ready':
        g.press(0, t)                  # a round ended: start the next one
    g.tick(t)
    for nt in list(g.notes):
        if abs(g.x_of(nt, t) - B.PAD_C) < 0.3:
            r = g.press(nt['lane'], t)
            if r in ('hit', 'perfect'):
                hits += 1
print(f'  hits {g.hits} level {g.level} speed {g.speed():.1f}')
check(g.level == 1, f'level should be 1 after 12 hits, is {g.level}')
check(abs(g.speed() - 10.0) < 1e-6, 'speed must rise with level')
g.tick(t + 0.02)
v_in_flight = {round(nt['v'], 3) for nt in g.notes}
print(f'  in-flight speeds after level-up: {v_in_flight}')
check(all(abs(v - 10.0) <= 1e-6 or abs(v - 9.0) <= 1e-6 for v in v_in_flight),
      'a level-up must not teleport a note already in flight')

print('== pairs: both keys inside 90 ms = combo ==')
# play normally at level 2 (where pairs unlock) and count what actually arrives
g = B.Beat(seed=5, start_level=2)
g.press(0, 0.0)
seen = {}
for k in range(60 * FPS):
    t = k / FPS
    for nt in list(g.notes):
        if nt.get('group'):
            seen.setdefault(nt['group'], set()).add(nt['lane'])
        if 0.0 <= t - crossing(nt) <= 1.0 / FPS:
            g.press(nt['lane'], t)
    g.tick(t)
pairs = sum(1 for lanes in seen.values() if len(lanes) == 2)
print(f'  pairs that arrived: {pairs}, combos counted: {g.combos}, '
      f'strays {g.strays}, misses {g.misses}')
check(pairs >= 1, 'no pair was ever generated, so the combo branch is untested')
check(g.combos >= 1, 'two keys in the same frame must count a combo')
check(g.combos <= pairs, f'more combos ({g.combos}) than pairs ({pairs})')

print('== bot: 60 s at 40 fps, no lives lost ==')
g = B.Beat(seed=11)
g.press(0, 0.0)
t = 0.0
over = None
for k in range(60 * FPS):
    t = k / FPS
    for nt in list(g.notes):
        if nt.get('hit'):
            continue
        t_cross = crossing(nt)
        if 0.0 <= t - t_cross <= 1.0 / FPS:
            g.press(nt['lane'], t)
    g.tick(t)
    if g.state == 'over' and over is None:
        over = t
print(f'  state {g.state} at t={t:.1f} over_at={over} hits {g.hits} '
      f'perfects {g.perfects} misses {g.misses} lv {g.level} '
      f'best_combo {g.best_combo} combos {g.combos}')
check(over is None, f'the bot died at {over}s — the game is unfair')
check(g.misses == 0, f'the bot missed {g.misses} notes at perfect timing')
check(g.hits > 50, f'the bot only landed {g.hits} notes in a minute')
check(g.level >= 2, f'the bot only reached level {g.level}')

print('== frame sanity ==')
g = B.Beat(seed=13)
g.press(0, 0.0)
for k in range(int(2.5 * FPS)):          # bot-play 2.5 s so notes are in flight
    t = k / FPS
    for nt in list(g.notes):
        if 0.0 <= t - crossing(nt) <= 1.0 / FPS:
            g.press(nt['lane'], t)
    g.tick(t)
f = g.frame(t)
lit = sum(1 for i in range(B.N) if sum(f[i * 3:i * 3 + 3]) > 0.01)
print(f'  state {g.state} max {max(f):.3f} min {min(f):.3f} lit cells {lit} '
      f'notes {len(g.notes)}')
check(all(0.0 <= v <= 1.0 for v in f), 'frame value outside 0..1')
check(all(v == v for v in f), 'NaN in frame')
check(max(f) > 0.3, f'no bright note on the strip during play (max {max(f):.3f})')
check(lit > 5, f'too few lit cells during play ({lit})')

print()
if FAIL:
    print(f'FAILED {len(FAIL)} check(s)')
    sys.exit(1)
print('all beat checks passed')
