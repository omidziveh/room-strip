# Hardware

Everything here is commodity. The interesting part of this project is the software;
this page is the wiring plus the mistakes, so you do not repeat them.

## Bill of materials

| Part | Notes |
|---|---|
| **ESP32 dev board** (WROOM-32 / CH340) | Any 4 MB ESP32 works. The CH340 variant is cheapest and fine. |
| **5 V addressable strip**, WS2812B-class | The strip here is 42 pixels over 70 cm (≈60 LEDs/m), 3-wire: `5V` / `Din` / `GND`. |
| **5 V supply, ≥ 2 A** | 42 pixels at ~60 mA full white is ~2.5 A. In practice the brightness budget caps it far below that. |
| **3-wire JST or solder joints** | The strip end is bare pads. |
| **Diffuser** | An aluminium channel with a frosted cover. 70 cm over 17×7 mm reads as one even line. |

The build reuses the 5 V supply from the strip's original BLE controller — the hub
is bypassed entirely.

## Wiring

```
   5 V ────────────────┬── strip 5V
                       └── ESP32 VIN (or 5V pin)
   GND ────────────────┴── strip GND ── ESP32 GND
   ESP32 GPIO16 ─────────── strip Din
```

- **The strip's data line goes to the ESP32, not the hub.** The original hub is left
  unplugged; its supply feeds the strip.
- **GPIO16** is the data pin in this build. Any free GPIO works — set it in WLED's
  LED Preferences to match.
- **Ground must be common.** A strip powered from a separate supply with no shared
  ground shows random colours or nothing at all.
- Inject power at both ends once you pass ~1 m of strip; there is visible voltage
  droop at the far end otherwise. At 70 cm it is not needed.

## Firmware

Stock **WLED 16.0.1**, no patches. Flash it, join it to 2.4 GHz WiFi (the ESP32 has no
5 GHz radio), then in LED Preferences:

1. **LED count** — 42 here.
2. **GPIO** — 16.
3. **LED type** — WS2812B first. If colours are wrong, try SK6812/RGBW; the strip's
   silkscreen is unmarked, so this is settled empirically.
4. **Brightness limiter** — leave it on.

The node's address is what `STRIP_NODE_IP` should point at. Set a DHCP reservation, or
give it a static lease, so the address does not move.

## Mistakes that cost an evening

**The BLE hub is a different control plane.** The strip ships with a hub that takes an
IR remote and Bluetooth. That hub speaks its own protocol and is not WLED. Bypassing it
is the whole point: once the ESP32 drives `Din`, the hub has nothing to do.

**A radio remote cannot be learned by a 433 MHz receiver if the remote is not 433 MHz.**
An entire day went into sniffing a lamp remote with an RXB61. The receiver's DATA line
read hard-low and decoded nothing — which does not falsify the band, it just means that
rig was electrically dead. The lesson: a receive chain that has never decoded *anything*
cannot rule anything out.

**The master `bri` of a WLED state is also the realtime master dimmer.** A night-light
preset saved at `bri: 20` silently halves every realtime frame later, because realtime
data overrides per-pixel colour but not the master dimmer. Dim looks put their dimming
in the **colour**; anything returning to streaming posts `{"bri": 255}` first. This bug
looked like "the strip is dimmer than it used to be" for two days.

**`bri` in the boot preset becomes the dimmer after a reboot.** The boot preset here
stays at 255 and is dim through its colour for exactly this reason.

**`time.sleep()` on Windows is not a frame clock.** The default timer resolution is
15.625 ms, so a 40 ms frame lands at 31 or 47 ms and animation looks steppy for reasons
that have nothing to do with the maths. `engine/precise.py` asks for a 1 ms timer and
schedules against `perf_counter` deadlines.

## What the node does by itself

WLED's own effects run at the node's clock (~42 fps measured on this board) with no PC
involved, which is what makes `attract.py` and `rainbow.py` post a *state* rather than
stream frames: a 130 ms scheduler stall on the laptop cannot make the strip stutter
when the strip is not waiting for the laptop. Effect ids are read from the node's
`GET /json/eff` and never guessed — `engine/_bench_native.py` checks them offline.
