# room-strip

A 42-pixel addressable LED strip under a monitor, driven from a laptop — ambient
light that reads what you are doing, plus a small family of one-dimensional games.

The hardware is an ESP32 running stock [WLED](https://kno.wled.ge/). Everything
interesting is on the PC: a **director** owns the one socket to the strip, and any
number of **modes** stream frames to it or hand it an effect to play by itself.

[IMAGE: the strip under the monitor, warm ember at idle]

## Why it is built this way

> The strip is 70 cm of diffuser facing your eyes at 50–60 cm. It is not a display.
> It has 42 emitters, which is enough for *state* and never enough for *glyphs*.

Three constraints shaped the whole design.

**One owner of the wire.** Two senders FIFO into the same UDP port and the strip
flickers. So nothing talks to the ESP32 except the director, on
`127.0.0.1:21325`; modes are clients. A notification comet can then interrupt a
game and hand back cleanly, which is the one thing every "smart light notification"
project struggles with.

**Brightness is a budget, not a slider.** Anything that stays on for hours tops out
around 30 % of a pixel. Only the things you *asked* for — the rainbow, gameplay —
are allowed out of that budget.

**Time-driven looks belong on the node.** A laptop can lose the scheduler for 30–130 ms
under load. A look that is a pure function of time does not need re-deriving every
25 ms, so the director can post a WLED *state* and let the ESP32 play it on its own
clock. Content-driven looks — a screen mirror, a rhythm game — still stream frames.

## The architecture

```
                 ┌──────────────────────────────────────────────┐
   modes  ───────▶  director      127.0.0.1:21325  (DRGB frames) │
  (clients)      │  :21326 body  :21327 game                    │──▶ ESP32 / WLED
                 │  :8095 HTTP control + state                   │      :21324 UDP
                 │  :5568 sACN in          127.0.0.1:8091/8090   │
                 └──────────────────────────────────────────────┘
```

The director **composes** every source by priority rather than letting them fight:

```
solid > event > fx > ask > bar > dot > game > body > native > sacn > mode > black
```

Each rung is a different promise:

| Channel | Endpoint | What it is |
|---|---|---|
| `solid` | `/solid` | A **held** colour — the committed state (night light). Carries its own deadline so a crashed client still releases the strip. |
| `event` | `/pulse` | A 1.6 s comet. Says *something happened*. |
| `fx` | `/fx` | A one-shot gesture, e.g. the old-TV `crt_off` collapse. |
| `ask` | `/ask` | Amber pulse that **does not expire** — *nothing moves until you answer*. Blocked-on-a-human is the state everyone forgets. |
| `bar` | `/bar` | A state, not an animation: a download, a build, a Pomodoro. |
| `dot` | — | A single marker, composited as `max()` under everything: it can brighten, never steal. |
| `index` | `/index` | Maps a **quantity to position**, the one channel that is not colour. |
| `body` | `/native` | An agent's turn state — working / waiting / error / idle. |
| `native` | `/native` | An address, not a stream: post a WLED state and the node plays it. |
| `sacn` | :5568 | E1.31 input, so LEDfx / Hyperion / QLC+ can drive it without a second owner. |

Two rules the native regime encodes, both learned by breaking them:

- **A native state's master `bri` is also the realtime master dimmer.** A look that
  is dim on the node dims every later streamed frame. Dim looks put their dimming in
  the *colour*, and anything returning to streaming posts `HAND_BACK {"bri":255}` first.
- **Entering native posts `"live": false`** in the same request, so the effect lands
  immediately instead of waiting out WLED's 2 s realtime timeout.

## Modes

| Mode | File | What it does |
|---|---|---|
| **desk** | `desk.py` | The leave-on protocol. Reads the foreground app: a cyan breath that quickens with your typing, a tide that follows your scroll, phosphor matrix rain in a terminal. Idle three minutes → a 2 % ember. |
| **screen** | `screen.py` | Monitor mirror — averages colour zones into a band. Luma-weighted, with a brightness envelope so a dim screen gives dim LEDs. |
| **music** | `dance.py` | Audio-reactive: 42-band log spectrum from WASAPI loopback, bass pulse, colours from album art. |
| **attract** | `attract.py` | A demo reel for a strip nobody is looking at — cross-fades calm looks. |
| **rainbow** | `rainbow.py` | The one look deliberately *outside* the glare budget. |
| **beat** | `beat.py` | *Beat The Light* — rhythm on one axis, three lanes, colour combos at higher levels, 1DPlay-style. |
| **game** | `game.py` | LED-dot — a passive survival game. Walls creep in; the dot commits to the last pixel it can stop in and is slightly wrong about its brakes. |
| **dino** | `dino.py` | Chrome's dino on one axis: height becomes brightness, clearance becomes timing. |
| **blackwater** | `blackwater_run.py` | A stealth dive along the strip with a transparent HUD. **Borrows** the strip through the gameplay channel while you play, gives it back on Escape. |

## Two design notes worth reading

**[`docs/one-dimensional-design.md`](docs/one-dimensional-design.md)** — what a 42-cell
line can and cannot encode, and the prior art it sits in: Ambient Orb, calm technology,
Pousman & Stasko's taxonomy, 1D Pong, Beat The Light.

**[`docs/blackwater.md`](docs/blackwater.md)** — how the game is built and how to play it.

## Install

Windows, Python 3.10+. The pure-Python `director`, `desk`, `attract`, `rainbow`,
`beat` and `index` need **no packages at all**.

```powershell
git clone https://github.com/<you>/room-strip
cd room-strip
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt          # numpy + mss
#   pip install -r requirements-audio.txt   # music + volume modes
#   pip install -r requirements-media.txt   # album-art palette
```

Point it at your node. The address defaults to `192.168.43.69`; override it once
rather than editing code:

```powershell
setx STRIP_NODE_IP 192.168.1.50
```

Flash stock WLED to the ESP32, set **LED count** and **GPIO** in LED Preferences,
and set your strip's pixel type (WS2812B first). The repo's dimming budget assumes
42 pixels; adjust `N` in `director.py` and `--count` in the launchers otherwise.

### Run it

```powershell
.\scripts\wled_mode.ps1 -Mode desk      # start the desk protocol
.\scripts\wled_mode.ps1 -Mode off       # stop everything
.\scripts\wled_mode.ps1 -Mode music -PreserveStartup
```

Each mode is a supervised restart loop (`scripts\run_<mode>.cmd`) launched through a
hidden `.vbs`, so no console window appears and a crash re-attaches in ~3 s.
Switching stops the previous mode — including its `cmd` wrapper, which would
otherwise resurrect it. `-PreserveStartup` keeps it from becoming the logon mode;
without it, the chosen launcher is copied into your Startup folder.

To drive it from a phone on the same network, run `scripts\run_control.cmd` and open
`http://<pc-ip>:8090` — a one-page remote.

### Verify it

```powershell
cd engine
python -m pytest -q
```

138 tests, no hardware needed. They cover the pure render functions, the priority
composer, the game logic, the score store, the HUD geometry, the switcher's policy,
and the wire format. Several are Windows-specific (Tk overlay, hotkey registration)
and skip themselves elsewhere.

## Send it something

The director's HTTP API is localhost-only and deliberately small. Anything on the
machine — a script, a build step, a monitoring agent — can drive the strip:

```bash
curl "http://127.0.0.1:8095/pulse?app=build&color=255,60,60"   # something happened
curl "http://127.0.0.1:8095/bar?value=0.42&dur=120"            # a progress bar
curl "http://127.0.0.1:8095/ask?on&label=confirm"              # blocked on you
curl "http://127.0.0.1:8095/index?value=0.62"                  # marker at 62 % of the day
curl "http://127.0.0.1:8095/state"                             # who owns it right now
```

`/state` is the honest answer and cheap enough to poll at 10 Hz, which is how the
game proves the strip is still its own.

## The Hermes integration

`integrations/hermes/room_strip_body/` is an optional plugin for
[Hermes Agent](https://hermes-agent.nousresearch.com/). It writes the agent's turn
state to a file; `engine/hermes_body.py` reads it and streams the body look while
the agent's window fills a monitor. Working is a travelling dot, waiting a teal
breath, an error a soft double flash. Fail-open by contract: a broken state file
means the strip breathes, never a broken turn. Copy the folder into your Hermes
`plugins/` directory.

## Hardware

42 pixels of 5 V addressable strip (WS2812B-class), an ESP32 dev board, and the
hub's 5 V supply reused. Stock WLED 16.0.1, no custom firmware. The ESP32 is
2.4 GHz only. `docs/hardware.md` has the wiring and the mistakes made along the way.

## License

MIT — see [LICENSE](LICENSE).
