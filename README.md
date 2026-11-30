# Surplife Curtain — Home Assistant integration

A [HACS](https://hacs.xyz/) integration that turns the Surplife **"SMART LED
Curtain Lights"** (2×2 m / 400 LED, BLE name `IOTBT…`) into a native Home
Assistant light — a drop-in alternative to the official Surplife app.

It talks directly to the curtain over Bluetooth Low Energy, using Home
Assistant's shared Bluetooth stack (works with the built-in Raspberry Pi
adapter **and** ESPHome Bluetooth proxies — no separate hub or app required).

## Features

- **Light entity** — on/off, brightness, colour (HS), and 17 preset patterns
  exposed through the `effect` list.
- **Effect speed** — a `number` entity to set the pattern animation speed.
- **Native BLE** — no MQTT bridge, no app, no cloud. Uses HA's existing
  `bluetooth` integration (`bluetooth_adapters`).
- **Persistent connection** — one long-lived BLE session per device. The
  firmware wedges after ~6–7 connect cycles per boot, so the integration
  never reconnects per command and never polls.
- **Wedge watchdog** — repeated timeouts mark the device unavailable and back
  off reconnects, instead of hammering a frozen controller.

## Installation

### HACS (recommended)

1. Add this repository as a **custom repository** in HACS (category:
   *Integration*).
2. Install **Surplife Curtain**.
3. Restart Home Assistant.

### Manual

Copy `custom_components/surplife_curtain` into
`<config>/custom_components/surplife_curtain` and restart Home Assistant.

## Configuration

1. **Settings → Devices & Services → Add Integration → Surplife Curtain**.
2. Pick your curtain from the list (it advertises as `IOTBT<last 3 hex of
   MAC>`, e.g. `IOTBT688`), or enter its Bluetooth address manually.
3. That's it — a `light.*` entity and a `number.*` speed entity appear.

> The device must be powered on and within Bluetooth range of your HA host or
> an ESPHome Bluetooth proxy.

## Entities

| Entity | Description |
| ------ | ----------- |
| `light.<name>_curtain` | on/off, brightness, HS colour, effect list |
| `number.<name>_effect_speed` | pattern animation speed 0–100 % |

## Status

This is an early release. Implemented and verified against a live BLE capture
(firmware `06.24.66`, model `0xC2`, 20×20 grid):

- power on/off (`71 23` / `71 24`)
- solid colour (`e2 0b <HSV16>`, 7-bit hue / 4-bit saturation / 5-bit value)
- preset patterns (`e0 02 00 <id> <speed> <brightness>`)
- time sync + status handshake (`10 14 …`, `ea 81 8a 8b 59`)

Not yet implemented: scrolling text, bitmap/animation upload, pixel-mask
drawing, music mode. Effect names are placeholders for now — rename them once
you identify what each slot renders.

## Reverse engineering

The protocol is documented in [`research/protocol_notes.md`](research/protocol_notes.md),
including the transport framing and command reference, derived from:

- a live `btsnoop_hci.log` capture of the device (`research/`),
- the Surplife APK (decompiled transport layer, `com.zengge.hagallbjarkan`),
- prior work by [ge0rg/surplife-curtain](https://codeberg.org/ge0rg/surplife-curtain),
  [lambdafu/surplife](https://github.com/lambdafu/surplife) and the
  [marcelrv protocol notes](https://gist.github.com/marcelrv/36f9d2c66a273289211cc5fa73b00018).

## License

MIT.
