#!/usr/bin/env python3
"""Offline checks for movie_watch.py - the decision table, no strip, no powershell.

    python test_movie_watch.py -v
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import movie_watch as mw                                   # noqa: E402

ON = 2.0
OFF = 4.0


def dec(mode='screen', fallback='desk'):
    return mw.Decider(mode, fallback, ON, OFF)


def run(d, t0, present, current_mode, step=1.0, until=None):
    """Feed steps from t0 to `until` (exclusive) and collect every action."""
    out = []
    t = t0
    while until is None or t < until:
        out += d.step(t, present, current_mode)
        t += step
    return out, t


class TestDecider(unittest.TestCase):
    def test_no_engage_before_confirm(self):
        d = dec()
        acts, _ = run(d, 0.0, True, 'desk', until=ON - 0.5)
        self.assertEqual(acts, [])
        self.assertFalse(d.engaged)

    def test_engage_switches_and_only_once(self):
        d = dec()
        acts, t = run(d, 0.0, True, 'desk', until=10.0)
        self.assertEqual(acts, [('switch', 'screen')])
        self.assertTrue(d.engaged)
        self.assertEqual(d.prev_mode, 'desk')
        self.assertTrue(d.switched)

    def test_flap_never_engages(self):
        d = dec()
        acts = []
        t = 0.0
        for cycle in range(6):                     # 1 s up, 1 s down, three times
            acts += d.step(t, True, 'desk')
            acts += d.step(t + 1.0, False, 'desk')
            t += 2.0
        self.assertEqual(acts, [])

    def test_no_release_before_confirm_off(self):
        d = dec()
        run(d, 0.0, True, 'desk', until=5.0)
        acts, _ = run(d, 5.0, False, 'screen', until=5.0 + OFF - 0.5)
        self.assertEqual(acts, [])
        self.assertTrue(d.engaged)

    def test_release_restores_previous_mode(self):
        d = dec()
        run(d, 0.0, True, 'desk', until=5.0)
        acts, _ = run(d, 5.0, False, 'screen', until=20.0)
        self.assertEqual(acts, [('restore', 'desk')])
        self.assertFalse(d.engaged)
        self.assertIsNone(d.prev_mode)

    def test_already_in_movie_mode_falls_back(self):
        d = dec()                                  # current mode is already screen
        acts, _ = run(d, 0.0, True, 'screen', until=5.0)
        self.assertEqual(acts, [])                   # nothing to switch
        self.assertTrue(d.engaged)
        self.assertFalse(d.switched)
        acts, _ = run(d, 5.0, False, 'screen', until=20.0)
        self.assertEqual(acts, [('restore', 'desk')])

    def test_previous_off_is_restored(self):
        d = dec()
        acts, _ = run(d, 0.0, True, 'off', until=5.0)
        self.assertEqual(acts, [('switch', 'screen')])
        acts, _ = run(d, 5.0, False, 'screen', until=20.0)
        self.assertEqual(acts, [('restore', 'off')])

    def test_second_film_after_the_first(self):
        d = dec()
        run(d, 0.0, True, 'desk', until=5.0)
        run(d, 5.0, False, 'screen', until=20.0)
        acts, _ = run(d, 20.0, True, 'desk', until=30.0)
        self.assertEqual(acts, [('switch', 'screen')])

    def test_mode_switch_during_film_does_not_become_prev(self):
        # he flips to attract mid-film: release still targets the pre-film mode
        d = dec()
        run(d, 0.0, True, 'desk', until=5.0)
        self.assertEqual(d.prev_mode, 'desk')
        d.step(6.0, True, 'attract')               # manual switch while engaged
        self.assertEqual(d.prev_mode, 'desk')
        acts, _ = run(d, 7.0, False, 'attract', until=30.0)
        self.assertEqual(acts, [('restore', 'desk')])

    def test_snapshot_shape(self):
        d = dec()
        run(d, 0.0, True, 'desk', until=5.0)
        snap = d.snapshot()
        self.assertEqual(set(snap), {'engaged', 'prev_mode', 'switched'})


class TestConfig(unittest.TestCase):
    def test_defaults_when_missing(self):
        cfg_defaults = dict(mw.DEFAULTS)
        with tempfile.TemporaryDirectory() as td:
            old = mw.CONFIG
            mw.CONFIG = Path(td) / 'movie_watch.json'
            try:
                cfg = mw.load_config()
            finally:
                mw.CONFIG = old
        self.assertEqual(cfg['apps'], ['kmplayer64.exe'])
        self.assertEqual(cfg['mode'], 'screen')
        self.assertEqual(cfg['fallback'], 'desk')
        self.assertEqual(cfg_defaults['port'], 21328)

    def test_partial_file_and_case(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'movie_watch.json'
            p.write_text(json.dumps({'apps': ['KMPlayer64.exe', 'vlc.exe'],
                                     'confirm_off_s': 9}), encoding='utf-8')
            old = mw.CONFIG
            mw.CONFIG = p
            try:
                cfg = mw.load_config()
            finally:
                mw.CONFIG = old
        self.assertEqual(cfg['apps'], ['kmplayer64.exe', 'vlc.exe'])
        self.assertEqual(cfg['confirm_off_s'], 9)
        self.assertEqual(cfg['fallback'], 'desk')          # untouched default

    def test_broken_file_keeps_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'movie_watch.json'
            p.write_text('{not json', encoding='utf-8')
            old = mw.CONFIG
            mw.CONFIG = p
            try:
                cfg = mw.load_config()
            finally:
                mw.CONFIG = old
        self.assertEqual(cfg['mode'], 'screen')


class TestStatus(unittest.TestCase):
    def test_set_takes_a_mapping_and_merges(self):
        s = mw.Status()
        s.set({'a': 1, 'b': 2})
        s.set({'b': 3, 'engaged': True})
        self.assertEqual(s.get(), {'a': 1, 'b': 3, 'engaged': True})
        snap = s.get()
        snap['a'] = 99                    # get() hands out a copy, not the live dict
        self.assertEqual(s.get()['a'], 1)


class TestLive(unittest.TestCase):
    def test_snapshot_sees_this_process(self):
        names = mw.running_exes()
        self.assertGreater(len(names), 5)
        self.assertTrue(any('python' in n for n in names), names)

    def test_dry_never_shells_out(self):
        real = mw.subprocess.run

        def boom(*a, **k):
            raise AssertionError('dry mode must not run powershell')

        mw.subprocess.run = boom
        try:
            self.assertTrue(mw.call_mode('screen', dry=True))
            self.assertTrue(mw.call_mode('desk', only_if='screen', dry=True))
        finally:
            mw.subprocess.run = real

    def test_switch_command_shape(self):
        seen = {}

        class P:
            returncode = 0
            stdout = 'mode -> desk'
            stderr = ''

        def fake(args, **k):
            seen['args'] = args
            return P()

        real = mw.subprocess.run
        mw.subprocess.run = fake
        try:
            mw.call_mode('desk', only_if='screen')
        finally:
            mw.subprocess.run = real
        args = seen['args']
        self.assertIn('-Mode', args)
        self.assertEqual(args[args.index('-Mode') + 1], 'desk')
        self.assertIn('-PreserveStartup', args)               # never the logon mode
        self.assertEqual(args[args.index('-OnlyIfCurrent') + 1], 'screen')

    def test_read_mode_returns_a_string(self):
        self.assertIsInstance(mw.read_mode(), str)
        self.assertTrue(mw.read_mode())


if __name__ == '__main__':
    unittest.main(verbosity=2)
