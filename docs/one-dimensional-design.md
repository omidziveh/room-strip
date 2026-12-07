# Designing for one dimension

A strip is not a small screen. It has 42 emitters along 70 cm, which at 60 cm from
the eye is about **1.6° of visual angle per pixel** — comparable to the foveal grain,
and far too coarse for glyphs. What it does have is *position*, *colour*, *brightness*
and *time* along a single axis, and those four are enough for state.

This document is the design grounding: the lineage the strip sits in, the prior art
that solved some of the same problems, and the rules that came out of both.

## The three channels

| | Maps | Good for | Fails at |
|---|---|---|---|
| **Colour** | a category | which state am I in | needs a legend; this is what makes a light a dashboard |
| **Position** | a quantity | how much / how far | ambiguity below ~1/20 of the strip |
| **Time** | a rhythm or rate | activity, waiting, progress | hard to read at a glance |
| **Brightness** | intensity | immediacy, glare budget | not a category — it is urgency, not identity |

The `index` channel exists because almost every other look used colour, and colour
needs a key. One number mapped to position needs no key at all.


Two questions drove the survey: has this been built, and what has anyone invented
for a strip that only has an axis?

The answer to the first is "yes, repeatedly, and none of it solved state hand-back".
That gap is the reason this project exists in the shape it does.

## 1. Same idea, same hardware: WLED notification effects

- **protyposis — Visual smart home notifications with WLED** (2023)
  https://protyposis.net/blog/visual-smart-home-notifications-with-wled/
  https://github.com/protyposis/node-red-contrib-wled-notification
  Motivation: washing machine finished, phone muted, nothing looked at. Wants "a short light pattern
  in a specific colour, then continue with whatever it did before" — i.e. exactly the comet-over-mode
  requirement. Their whole blog post is an argument for what he already built: sending per-pixel UDP
  realtime instead of fighting bulb-level effects, because Hue/Tradfri effects have no completion
  event, no state restore, no way to recolour mid-effect. Their effect set is just **blink**, with
  frequency, cycle count and colour as parameters.
  **The lesson for us: state hand-back was the hard part for them; the director already solves it.**

- **Universal-WLED-On-Air-Sign** https://github.com/OrganicGCode/Universal-WLED-On-Air-Sign
- **wled-telegram-bot** https://github.com/Tarbian/wled-telegram-bot
- **HA thread: visual notification effects with WLED**
  https://community.home-assistant.io/t/visual-notifications-effects-with-wled/567591

## 2. One axis as a game platform (the strongest inspiration)

- **1DPlay — commercial one-dimensional LED game system** https://1dplay.com/
  Three games on a 3–5 m strip, dial/button input, field-updatable firmware:
  - *1D Pong* (2-player): two paddles, one axis, ball speeds up with skill.
  - *Valley Flyer*: steer a ship through a **narrowing valley**, clearance is the whole game,
    3 stages, boss finale.
  - *Beat The Light*: **rhythm** — hit the colours in time as bars fall down the line, later levels
    ask for colour *combos* (press two to match purple/white).
  This is precisely the "timing axis instead of space axis" test from the skill, already shipped.

- **ogermer/1d-pong** (ESP32, 55 LEDs, 2 buttons) https://github.com/ogermer/1d-pong
  - zones **shrink after each point** (difficulty without speed)
  - **early-hit bonus**: hit as the ball enters your zone, it speeds up
  - **13 attract-mode animations** to draw players in — a demo/screensaver layer we have none of
  - modular animation system, hit/miss/score feedback

- **TWANG!** Arduino LED strip game https://jasongraphix.com/journal/twang-building-an-arduino-based-led-strip-game/
- LED Arcade / LED Race (WS2811) https://www.electroniclinic.com/led-arcade-game-using-arduino-and-ws2812b-led-strips/
- **1D LED Game Console with ESP32** https://www.hackster.io/techtalkies1/1d-led-game-console-with-esp32-a4db2c

## 3. The ambient-device lineage (what this genre is called)

- **Ambient device — Wikipedia** https://en.wikipedia.org/wiki/Ambient_device
  Ambient Devices' **Ambient Orb** (2002, NYT "Idea of the Year"): a frosted sphere mapping one
  number (NASDAQ) onto a linear **colour** spectrum — green up, red down, amber flat. Pre-attentive
  processing, "glanceable", minimal mental effort. Predecessors: Xerox PARC, Weiser & Brown's
  *Calm Computing*; research objects Dangling String, Water Lamp, Digital Family Portrait.
  Later consumer devices: Nabaztag (2005, lights + ear position), Chumby (2008), LaMetric/Tidbyt.
  **Key line: the design problem is "mapping internet content into a single, usually one-dimensional
  spectrum (angle, colour)" with insignificant cognitive load.** Our strip is that, with 42 samples.

- **Calm technology — Amber Case** https://calmtech.com/ (principles: smallest possible attention,
  inform and create calm, use the periphery, communicate without speaking, the right amount of
  technology; the periphery ↔ centre transition). Tea kettle as the canonical example.

- **Pousman & Stasko, A Taxonomy of Ambient Information Systems (AVI 2006)**
  https://courses.ischool.berkeley.edu/i262/f13/readings_pdf/taxonomy_for_ambient_media_pousman.pdf
  Four design dimensions: **Information Capacity**, **Notification Level**, **Representational
  Fidelity** (indexical / iconic / symbolic), **Aesthetic Emphasis**. Four patterns:
  Symbolic Sculptural Display, Multiple-Information Consolidator, Information Monitor, High-Throughput
  Textual Display. Notification levels (from Matthews et al.): **ignore → change blind → make aware →
  interrupt → demand attention**.
  Also: simultaneous visual displays cap out around 25–30 elements for learnability — worth knowing
  before encoding many channels on 42 pixels.

## 4. Status-light craft

- **Build a CI status light the calm way** https://emberglow.dev/blog/ci-status-light
  - four states only: building = solid blue, passing = solid green, failed = solid red,
    **needs-you = pulsing amber** (the state everyone forgets; blocked-on-a-human looks idle from
    across the room)
  - "**the moment your light needs a legend, it stops being ambient and becomes another dashboard**"
  - push (webhook) vs pull (poll 10–20 s) — polling is fine at human timescales
- **Status Display For Home Office** https://hackaday.io/project/176347-status-display-for-home-office
  (two red + two green LEDs, one switch — the "can I be interrupted" signal, no animation at all)
- Hackaday status-LED tag https://hackaday.com/tag/status-led/

## 5. WLED's own effect vocabulary (174 effects, mine for 1D ideas)

Full list: https://kno.wled.ge/features/effects/ — the 1D-relevant subset worth stealing:

| effect | what it gives us |
|---|---|
| Percent | lights a percentage of the strip — the same primitive as our /bar |
| Loading | sawtooth travelling along the strip |
| Sunrise | gradual sunrise/sunset over the whole run — a *time* ramp, not a state |
| Scanner / Lighthouse / Meteor / Sinelon (dual) | travelling head + decaying trail = our comet family |
| Breathe | the breath we use for chat |
| Pacifica / Lake / Ripple | calm water, ambient motion with no information |
| Traffic Light | the three-state status read as a place on the axis |
| ICU / Halloween Eyes | two eyes at the ends — personality with 2 pixels |
| Tetrix / Game of Life | playable/simulated games on a 1D segment |
| Washing Machine | spin up, slow, reverse — a *process* animation |
| Candle / Candle Multi | per-pixel flicker, warm |
| Fireworks 1D | burst with flare from a firing side |
| Dissolve (rnd) | fill/empty in random order — nice for "loading" and "done" |
| Twinklefox / Colortwinkles | sparse sparkle without a background wash |

## What the survey changed here

The gaps this survey found are now the modes that exist, which is the honest test
of whether a survey was worth doing:

1. **An attract layer** — `attract.py` cycles calm looks and cross-fades between
   them, so the strip is worth leaving on with nothing running. 1D Pong ships 13 of
   these; ours is deliberately fewer and slower.
2. **A rhythm mode** — `beat.py`, the genre the 1D format was missing. Notes arrive
   along the axis, accuracy reads as brightness, and higher levels ask for colour
   combos. Nothing to read, only timing.
3. **A "blocked on you" state** — `/ask` on the director. Emberglow's point is the
   one this project took most seriously: waiting-on-a-human must look different from
   idle, and it must outrank a notification, because a comet says *something happened*
   and this says *nothing moves until you answer*. It pulses until cleared.
4. **An indexical channel** — `/index`, position = a real quantity. In the taxonomy's
   sense this is the most "ambient device" thing the strip can do, and it is one
   number rather than a subsystem.
5. **A calm budget, enforced in code** — `looks.LEVEL` and `BAR_MAXLVL` are named
   constants rather than values scattered through renderers, so "this is too bright
   to leave on" is an argument you can have with the source rather than with a slider.

Still not built, and deliberately: a two-player axis (two PCs, one paddle each, the
ball over UDP — the friendship-lamp idea with a game attached) and a presence
channel in the LuvLink/Filimin lineage. Both are recorded here because they are good
ideas that have a natural home in this architecture: a new channel on the director
and a new mode, in that order.

## The one rule that survived everything

> The moment a light needs a legend, it stops being ambient and becomes another
> dashboard.

Every channel here obeys it: one number, no legend; one colour per state, learned
once; the state that matters most (`ask`) is the only one allowed to keep moving.
