"""Compare a blind old-route replay with simple responsive expedition policies."""
import json
from pathlib import Path
from collections import Counter
from blackwater_core import Game
from blackwater_expedition import ExpeditionGame

DT = 1 / 60


def policy(g, memory, target=38.8, decoys=False):
    returning = memory.get('returning', False)
    if g.x >= target - .1:
        returning = True
    memory['returning'] = returning
    d = -1 if returning else 1
    if abs(g.creature_x - g.x) < 5.0:
        d = 0
        memory['wait'] = g.time + 1.2
    elif g.time < memory.get('wait', 0):
        d = 0
    if decoys and g.cargo and abs(g.creature_x - g.x) < 4 and g.decoy_left <= 0:
        if g.drop_loot():
            d = -1 if returning else 1
            memory['wait'] = 0
    if decoys and g.decoy_left > .1:
        d = -1 if returning else 1
    ping = g.cooldown <= 0 and abs(g.creature_x - g.x) > 14
    return d, ping


def run(cls, seed, target=38.8, decoys=False, tape=None):
    g = cls(seed=seed); g.start()
    memory = {}; recorded = []
    for i in range(3000):
        if tape is not None:
            if i >= len(tape):
                break
            d, ping = tape[i]
        else:
            d, ping = policy(g, memory, target, decoys)
        recorded.append((d, ping))
        g.step(DT, d, ping)
        if g.phase != 'diving':
            break
    total = sum(t['value'] for t in g.treasures)
    return {'phase': g.phase, 'cause': g.death_cause, 'haul': g.bank,
            'all': g.phase == 'banked' and g.bank == total,
            'air_left': round(g.oxygen, 2)}, recorded


def audit(count=100):
    _, tape = run(Game, 1)
    result = {}
    for name, kwargs in (('blind_old_tape', {'tape': tape}),
                         ('responsive_all_loot', {}),
                         ('responsive_with_decoy', {'decoys': True}),
                         ('responsive_mid_depth', {'target': 25, 'decoys': True}),
                         ('shallow_starter', {'target': 12})):
        rows = [run(ExpeditionGame, seed, **kwargs)[0] for seed in range(1, count + 1)]
        result[name] = {'dives': count, 'returned': sum(r['phase'] == 'banked' for r in rows),
                        'full_clears': sum(r['all'] for r in rows),
                        'mean_banked': round(sum(r['haul'] for r in rows) / count, 2),
                        'causes': dict(Counter(r['cause'] for r in rows if r['phase'] == 'lost'))}
    return result


if __name__ == '__main__':
    result = audit()
    path = Path(__file__).with_name('BLACKWATER-EXPEDITION-BENCH.json')
    path.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))
