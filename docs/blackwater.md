# Blackwater — a stealth dive on one axis

A one-dimensional stealth dive on the 42-pixel strip under your monitor.
The strip is the game; a large transparent screen HUD carries the numbers.
No separate controller window, taskbar item or command prompt opens.

## Start

Launch it with `scripts\wled_mode.ps1 -Mode blackwater`. The HUD appears ready on
the desk monitor; press **Ctrl+Alt+Space** to take control and dive. Startup is
never modified by the game, and nothing on the desk is replaced.

## The controls

| Key | Does |
|---|---|
| **Ctrl+Alt+Space** | Enter/resume play from any app; while playing, pause and return to work |
| **Enter** | Begin the next dive / resume while the HUD has keyboard focus |
| **A** / **←** | Swim toward home (left) |
| **D** / **→** | Swim out into the dark (right) |
| **Space** | Sonar ping — reveals, but also attracts |
| *let go of movement* | Stay still: after ~0.2 s you are hidden |
| **S** or **↓** | Shed the relic, or spend 1 coin on a decoy |
| **C** | Cash out the expedition bonus (only at home) |
| **P** | Pause with the HUD still visible; Enter resumes |
| **Esc** | Pause, hide the HUD, **give the strip back** to your normal lighting and return to the previous app |
| **Ctrl+Q** / **Alt+F4** | Quit while playing and restore previous lighting |

The strip belongs to the game **only while you are playing it**: the director gives
the game a temporary channel, and Escape (or losing focus) releases it immediately,
so `desk` / `music` / a held colour light the strip again. Nothing is stopped or
reserved underneath — the ambient engine keeps running the whole time.

**Ctrl+Alt+Space is the only global shortcut** — deliberately no F keys, so it works
on a keyboard without them. `Ctrl+Alt+B`, `Ctrl+Shift+Space` and `Ctrl+Alt+Enter` are
registered as fallbacks, and `engine/blackwater_hud.json` changes the list. All gameplay keys are normal local key events
on the focused, borderless HUD. They are never polled or hooked in other apps.
Clicking elsewhere / alt-tabbing pauses, clears movement and hides the HUD.
Return deliberately with the shortcut; focus returning by itself cannot resume the dive.
A second launch never resets the running game; use the shortcut to return to it.

## How it is built

`blackwater_core.py` is the whole game and it is pure: no sockets, no files, no clock,
no Tk. It takes a tick duration and an integer input, and returns the next state plus
42 RGB cells. Every design question is therefore testable offline, and the fairness
benchmarks run headless.

`blackwater_run.py` is the runtime: a 30 fps loop, a read-only poll of the director's
`/state` to prove the strip is still ours, and the `--sink`/`--seed` flags the tests use.
`blackwater_overlay.py` is the HUD — one borderless click-through window across all
monitors, painting only four corner cards.

Three decisions worth naming:

**The strip is borrowed, not owned.** The game sends on the director's dedicated
gameplay port and keeps re-proving ownership. Losing the answer for a quarter second
means it stops drawing. That is why a game can never leave the desk dark.

**Hidden is a position, not a state.** Letting go of movement hides you after ~0.2 s,
which makes "don't move" a real tactic rather than an input the creature can hear.

**Standing still costs more air than swimming** (1.25×). Time is the resource, so
waiting on the creature is paid from the same tank as distance — the tension is
economic, not twitch.

The replay audit in `BLACKWATER-REPLAYABILITY.md` recorded the original finding that
made this worse on purpose: a blind fixed route cleared 120/120 dives. Start state
now resets creature state but not the treasure layout, so a known route still has to
read each new encounter.

## What the lights mean

- **Left end, cyan** — home. Also your air supply: three cells, one goes out per
  third of the dive. When they are all out, the dive ends.
- **Standing still costs more air than swimming** (1.25×). Hiding is safe and
  always works — but the time you spend waiting on the creature is paid out of the
  same tank as distance.
- **Your diver shows remaining air:** white above 50%, amber from 25–50%,
  pink at 25% or below. Critical pink gently pulses every 1.4 s, never fully
  disappearing. Hiding dims the character without removing its air colour.
  The HUD also gives the exact air amount and percentage.
- **Gold pixels** — treasure, but only while a sonar wave is on them. Most of the
  strip is dark on purpose; you are diving by memory and echo.
- **Blue fronts sweeping outward** — that is your ping, travelling.
- **Red close by** — the creature. It heard the ping. **Stop moving.**
- **Orange warning** — it has noticed you and is closing. Stop *now*; moving
  while it is that close is how you get caught.
- **A gold streak running home** — you banked the haul.
- **Red jaws close on your position** — killed by the creature. A small red scar
  stays there until you retry.
- **Blue bubbles drift left as your diver disappears** — out of air. Three empty
  blue tank cells remain at home until you retry. The ordinary diver/sonar scene
  never draws over either death effect.
- **Hollow gold** (dark centre, two pulsing gold sides) — the **relic**. Solid gold is
  ordinary treasure. The relic is worth 12 but rattles: its shoulder lights flicker
  gold, then the creature hears exactly where you are.
- **Bright green** — a **decoy** you paid for. Two seconds of distraction, and it
  stays visibly where you dropped it.
- **Everything breathing amber** — the game is paused.

## The screen HUD (boxes over everything)

Large, opaque near-black cards over an otherwise fully transparent desktop, on the
desk monitor only (the laptop panel is left completely clear, even when it is the
primary display):
**AIR** (big seconds, percentage, thick bar, explicit LOW AIR / CRITICAL warning),
**CASH** (safe bank, dive, multiplier, bonus at risk), a priority status band, and
keyboard/pause hints. The middle stays clear; the panels remain mouse-click-through.

The hidden Tk owner remains alive only for the event loop; it never maps a normal
controller window. Windows grants the HUD keyboard focus on the explicit shortcut
shortcut. Painting and showing the welcome HUD do not steal focus.

`blackwater_hud.json` (optional) holds `monitor` (`external` / `internal` /
`primary`) and the `hotkeys` list; a missing or broken file falls back to the
built-in defaults instead of stopping the game.

`launch_blackwater.vbs` is the quiet entry for a future launcher. It delegates to
`launch_blackwater.ps1` (single-instance reservation/restore) and `pythonw.exe`
(no console). Do not recreate a CMD wrapper or install a logon item.

## Every dive is a different dive

Treasures, the relic, the creature's start, its **initial heading** and its patrol
pace are drawn fresh each dive. The five sites are no longer five familiar zones: a
shallow starter and a deep target stay in place for the risk curve, while the three
middle sites spread over the strip with random gaps (never closer than 4 cells), and
the creature can start anywhere from cell 21 to 40 heading either way — always at
least 18 cells from home, so a dive never begins with an ambush. Your recorded route (`rush, hide,
ping-lure, hide, return`) is still legal — it is just not one fixed answer any more:
replaying one recorded sequence of inputs clears only 10 of 100 varied encounters,
while reading each encounter and spending decoys returns 100 of 100 (bench numbers,
`BLACKWATER-EXPEDITION-BENCH.json`).

## The expedition: what you risk

Banking at home is always safe — that total never goes down.

The extra your multiplier earns is separate: it sits in a **bonus at risk** pot.
**Enter** after docking goes deeper (×2 → ×6, slightly faster creature) and piles up
that pot. **C** cashes it into your bank. A death empties the pot, never the bank, and
quitting while docked cashes it out for you.

## The rule that makes it interesting

Treasure is only yours when you carry it **home**. Being caught loses the cargo
of *this* dive — never your banked total.

So the real decision is never "can I reach that?" but **"how much further can I
push before I have to run home?"** The far, bright treasure is worth eight; the
near one is worth one. The game is the argument between those two.

Measured on the real rules (a cautious bot, 16 seeds): the shallow treasure is a
3.6 s round trip with most of the tank left; the whole strip is a 19.7 s swim; and
the deepest haul comes home with **0.1 s of air**. The one at the far end is
reachable — barely — which is exactly what makes it a decision instead of a chore.

## Fairness rules

- The creature cannot see you when you are still. Hiding always works — if you
  stop early enough.
- It is alerted by *movement* near it, and it always warns before it can catch
  you.
- Notifications, a lost window or a busy computer pause the dive instead of
  killing you, and the strip shows the pause so you know why.
- The far end of the strip is its patrol ground; home is safe.

## Files

| File | What |
|---|---|
| `blackwater_run.py` | overlay-only entry point, director client, saves, restore-on-exit |
| `blackwater_core.py` | the simulation and the 42-pixel renderer (no I/O) |
| `blackwater.py` | hidden-owner shell, focused HUD input, pause policy, score file |
| `blackwater_hotkey.py` | registered keyboard chord (no F keys) on its own message pump |
| `blackwater_settings.py` / `blackwater_hud.json` | monitor + hotkey choices |
| `blackwater_expedition.py` | fresh encounters, relic, decoy, expedition stakes |
| `bench_blackwater_expedition.py` | the replay-resistance numbers above |
| `blackwater_overlay.py` | the click-through screen HUD (boxes over the screen) |
| `launch_blackwater.vbs` / `launch_blackwater.ps1` | silent, single-instance launcher |
| `blackwater_score.json` | bank + best dive |
| `blackwater.log` | startup/runtime errors for console-free launches |
| `test_blackwater_core.py`, `test_blackwater_runtime.py` | automated tests |

Developer checks:

```
python -m unittest test_blackwater_core test_blackwater_runtime test_blackwater_wire test_blackwater_feedback test_blackwater_expedition test_blackwater_overlay test_blackwater_shell test_blackwater_hotkey test_blackwater_launcher -v
python bench_blackwater_expedition.py   # replay vs read-and-react, numbers only
python blackwater_run.py --demo 40     # headless bot, prints the dive it managed
```

`/state` on `http://127.0.0.1:8093` is a read-only JSON snapshot (loopback only).
It includes `death_cause` (`creature`, `air`, or null), `air_percent`, and
`air_state` (`normal`, `reserve`, `critical`).
The game never binds to the LAN, never installs a keyboard hook, and never
writes to the LED director's API.
