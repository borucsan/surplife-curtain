# Surplife Curtain — BLE protocol notes

Reverse-engineering notes for the Surplife **"SMART LED Curtain Lights"**
(2×2 m, 400 LEDs, 20×20 grid). Derived from the live `btsnoop_hci.log`
capture and the Surplife APK v1.6.5 in this folder, plus prior community work
(ge0rg/surplife-curtain, lambdafu/surplife, marcelrv's gist).

## Device

- BLE name: `IOTBT<last 3 hex digits of MAC>` — e.g. `08:65:F0:62:F6:88` → `IOTBT688`.
- Manufacturer ID in advertising: `0x005A` (Zengge).
- Firmware reported as `BT.80.00C2.0B.05,V3`-style; this device reports model
  `0xC2`, firmware `06.24.66`.

## GATT profile

| Service | Characteristic | Purpose |
| ------- | -------------- | ------- |
| `0000ffff` | `0000ff01` (write) | commands (app → device) |
| `0000ffff` | `0000ff02` (notify) | status responses (device → app) |
| `0000fe00` | `0000ff11` / `0000ff22` | OTA (unused by the app) |

The app negotiates MTU 186 early in the handshake.

## Transport framing ("LowerTransportLayer")

The `com.zengge.hagallbjarkan.protocol.zgble` package implements the framing.
This device uses the **V1** variant (9-byte header).

### Write frame (V1)

```
[0] ctrl = 0x01        transport version 1
[1] seq                per-connection counter
[2] seg_hi = 0x80      single/last segment, index 0
[3] seg_lo = 0x00
[4] total_len_hi       payload length (big-endian 16-bit)
[5] total_len_lo
[6] seg_len_hi         this segment length + 1 (= total_len + 1)
[7] seg_len_lo
[8] cmd_id = 0x0a      application command
[9..] payload          command bytes
```

### Response frame

Same 9-byte header; `cmd_id` distinguishes the response:

- `0x15` — request/response ack (handshake, info query)
- `0x16` — device status-changed notification (power/colour/effect changes)

The response payload starts with the echo opcode (`ea 81 …` for status,
`e2 32 …` for the info reply).

## Commands (payload bytes, before framing)

### Time sync — `10 14 …` (12 bytes)

```
10 14 YY MM DD HH MM SS DOW 00 0F CS
```
- `YY` year-2000, `DOW` ISO weekday (1=Mon), `CS` = `sum(first 11 bytes) & 0xff`.

Example (2026-11-30 19:28:16, Monday):
`10 14 1a 0b 1e 13 1c 10 01 00 0f b6`

### Handshake / status query — `ea 81 8a 8b 59`

Triggers a `0x15 ea 81 …` status report.

### Power — `71 xx`

- `71 23` = on
- `71 24` = off

### Solid colour — `e2 0b <HSV16>`

Sets all 400 pixels to one colour. `HSV16` is a big-endian 16-bit value:

```
(hue << 9) | (saturation << 5) | value
```
- hue `0..127` (7 bits) → 0..360°
- saturation `0..15` (4 bits) → 0..100 %
- value `0..31` (5 bits) → 0..100 %

Known values (from ge0rg): `0x001f` white, `0x01ff` red, `0x29ff` yellow,
`0x51ff` green, `0xa1ff` blue, `0xc9ff` pink, `0x0000` black.

### Preset pattern — `e0 02 00 <id> <speed> <brightness>`

- `id` `0x01..0x11` (17 slots; `0x01` = solid colour, higher = patterns)
- `speed` `0..100`
- `brightness` `0..100`

Observed in capture: `e0 02 00 02/03/05/06 50 50`.

### Query info — `e2 31`

Reply `e2 32 <cols BE16> <rows BE16> <…>` — e.g.
`e2 32 00 14 00 14 00 00 00 21` → 20×20.

## Status response — `ea 81 …` (25 bytes)

```
0  ea     status opcode
1  81     device category
2  01     (type/mode flag)
3  00     reserved
4  c2     device model (curtain controller)
5  06     firmware major
6  24     firmware minor
7  66     firmware build
8  NN     active effect id (0x01 = solid colour, 0x02-0x11 patterns)
9  NN     brightness 0-100
10 f0     delimiter
11..      (further fields, not fully mapped)
```

## Colour conversions

```python
def hsv_from_hs(hue, saturation):   # HA 0-360 / 0-100 → device units
    return round(hue/360*127), round(saturation/100*15)

def value_from_brightness(b):        # HA 0-255 → 0-31
    return round(b/255*31)
```

## Capture reference

`research/btsnoop_hci.log` — HCI capture of a real session against
`08:65:F0:62:F6:88`. Decoded with `tshark`:

```
tshark -r btsnoop_hci.log -Y "btatt && (bthci_acl.src.bd_addr==08:65:f0:62:f6:88 \
  || bthci_acl.dst.bd_addr==08:65:f0:62:f6:88)" \
  -T fields -e btatt.opcode -e btatt.handle -e btatt.value
```

Key writes (handle `0x0003`, opcode `0x52` = Write Command):

| seq | payload |
| --- | ------- |
| 01 | `10141a0b1e131c1001000fb6` time sync |
| 02 | `ea818a8b59` handshake |
| 03 | `7123` power on |
| 04 | `e231` query info |
| 05-07 | `e20b15ff`, `e20b15ff`, `e20b119f` colour |
| 08-0b | `e0020002/03/06/055050` patterns |
| 0c-0e | `e20b01ff`, `e20b15ff`, `e20b119f` colour |
| 0f | `7124` power off |
