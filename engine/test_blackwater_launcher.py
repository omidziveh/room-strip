"""The user-facing launch path must not allocate a console at all.

The launcher lives in `scripts/` at the repo root; the engine lives in `engine/`.
Both this test and the launcher resolve those through `paths`, so the layout is
stated once.
"""
from pathlib import Path
import unittest

import paths


class LauncherTests(unittest.TestCase):
    def test_default_launcher_is_vbs_not_a_console_batch_file(self):
        vbs = paths.SCRIPTS / 'launch_blackwater.vbs'
        self.assertTrue(vbs.exists(), f'console-free launcher missing: {vbs}')
        code = vbs.read_text(encoding='ascii')
        self.assertIn('launch_blackwater.ps1', code)
        self.assertIn(', 0, False', code)
        self.assertNotIn('cmd.exe', code.lower())
        self.assertFalse((paths.SCRIPTS / 'launch_blackwater.cmd').exists(),
                         'a console-opening shortcut is still an obvious launcher')

    def test_launching_the_game_never_stops_or_reserves_ambient_lighting(self):
        launcher = (paths.SCRIPTS / 'launch_blackwater.ps1').read_text(encoding='utf-8')
        for forbidden in ('wled_mode', 'current_mode', 'blackwater_restore'):
            self.assertNotIn(forbidden, launcher,
                             f'the launcher still manages ambient lighting ({forbidden})')
        switcher = paths.wled_mode_ps1().read_text(encoding='utf-8')
        branch = switcher[:switcher.index("$Mode -eq 'off'")]
        self.assertIn("$Mode -eq 'blackwater'", branch,
                      'the blackwater branch must run before anything is killed')
        self.assertNotIn('Set-Content', branch.split("$Mode -eq 'blackwater'")[1][:900],
                         'the game must not record itself as the logon mode')


if __name__ == '__main__':
    unittest.main()
