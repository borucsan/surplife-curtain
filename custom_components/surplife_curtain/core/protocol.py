"""BLE protocol constants, framing and commands for Surplife LED curtains.

Reverse-engineered from the Surplife Android app (package
``com.zengge.hagallbjarkan``) and verified against a live BLE capture of a
2x2m / 400 LED "SMART LED Curtain Lights" (firmware 06.24.66, model 0xC2).

The curtain advertises as ``IOTBT<last 3 hex digits of MAC>`` and exposes a
single GATT service (``0000ffff``) with:

* ``0000ff01`` write characteristic — commands (app -> device)
* ``0000ff02`` notify characteristic — status responses (device -> app)

Transport framing ("LowerTransportLayer", V1 variant):

.. code-block:: text

    [ctrl=0x01][seq][seg_hi=0x80][seg_lo=0x00]
    [total_len BE16][seg_len BE16 = total_len+1][cmd_id=0x0a]
    [payload ...]

The device responds with a 9-byte header too; the ``cmd_id`` byte
distinguishes the response type (0x15 = status, 0x16 = device status change)
and the payload starts with the echo opcode (``ea 81 ...`` for status).

See ``research/protocol_notes.md`` for the full derivation and the captured
traces.
"""

from __future__ import annotations

import datetime

# ── GATT ─────────────────────────────────────────────────────────────
WRITE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"

BLE_NAME_PREFIX = "IOTBT"
BLE_MANUFACTURER_ID = 0x005A

# Curtain geometry: 20x20 = 400 individually addressable LEDs.
COLS = 20
ROWS = 20

# Application command id (present in the transport header).
CMD_ID = 0x0A

# Response command ids (transport header byte 8).
RESP_STATUS = 0x15
RESP_DEVICE_STATUS = 0x16

# ── Command opcodes (payload first byte) ─────────────────────────────
OP_TIME_SYNC = 0x10
OP_HANDSHAKE = 0xEA
OP_POWER = 0x71
OP_COLOR = 0xE2
OP_EFFECT = 0xE0

# Power subcommands.
POWER_ON = 0x23
POWER_OFF = 0x24

# Color subcommand (opcode 0xe2, sub 0x0b): solid colour for all pixels.
COLOR_SUB = 0x0B
# Effect subcommand (opcode 0xe0, sub 0x02): preset pattern.
EFFECT_SUB = 0x02

# Handshake "hello" magic bytes.
HANDSHAKE = bytes.fromhex("ea818a8b59")


# ── Framing ──────────────────────────────────────────────────────────

def build_frame(payload: bytes, seq: int, cmd_id: int = CMD_ID) -> bytes:
    """Wrap a command payload in the V1 transport header.

    ``payload`` is the raw command bytes (e.g. ``71 23``); the ``cmd_id``
    (``0x0a``) travels in the header, not in the payload.
    """
    n = len(payload)
    header = bytes(
        [
            0x01,  # ctrl: transport version 1
            seq & 0xFF,  # seq (per-connection counter)
            0x80, 0x00,  # segment number: single/last segment, index 0
            (n >> 8) & 0xFF, n & 0xFF,  # total length (payload)
            ((n + 1) >> 8) & 0xFF, (n + 1) & 0xFF,  # this segment length +1
            cmd_id,
        ]
    )
    return header + payload


def parse_response(raw: bytes) -> tuple[int, bytes]:
    """Parse a raw notification frame, returning ``(cmd_id, payload)``.

    Handles both V1 (9-byte header, ctrl bit0 set) and the older V0
    (8-byte header) so older firmware revisions keep working.
    """
    if not raw:
        return 0, b""
    version = raw[0] & 0x03
    if version == 1 and len(raw) >= 9:
        total_len = (raw[4] << 8) | raw[5]
        cmd_id = raw[8]
        payload = raw[9 : 9 + total_len]
    else:
        # V0: 8-byte header [ctrl][seq][seg 2][total 2][seg_len][cmd_id]
        total_len = (raw[4] << 8) | raw[5]
        cmd_id = raw[7]
        payload = raw[8 : 8 + total_len]
    return cmd_id, payload


# ── Command builders (raw payloads) ──────────────────────────────────

def cmd_time_sync(dt: datetime.datetime | None = None) -> bytes:
    """``10 14`` device time sync (12 bytes, trailing checksum).

    The curtain stores the time for its internal timer/alarm feature.
    """
    if dt is None:
        dt = datetime.datetime.now()
    body = bytes(
        [
            0x10,
            0x14,
            dt.year - 2000,
            dt.month,
            dt.day,
            dt.hour,
            dt.minute,
            dt.second,
            dt.isoweekday(),
            0x00,
            0x0F,
        ]
    )
    return body + bytes([sum(body) & 0xFF])


def cmd_handshake() -> bytes:
    """``ea 81 8a 8b 59`` — status/keep-alive query."""
    return HANDSHAKE


def cmd_power(on: bool) -> bytes:
    """``71 23`` (on) / ``71 24`` (off)."""
    return bytes([OP_POWER, POWER_ON if on else POWER_OFF])


def cmd_color(hue: int, saturation: int, value: int) -> bytes:
    """``e2 0b <hsv16>`` — set all 400 pixels to one colour.

    Args are in *device* units: hue 0-127, saturation 0-15, value 0-31.
    """
    hsv = ((hue & 0x7F) << 9) | ((saturation & 0x0F) << 5) | (value & 0x1F)
    return bytes([OP_COLOR, COLOR_SUB, (hsv >> 8) & 0xFF, hsv & 0xFF])


def cmd_effect(effect_id: int, speed: int = 50, brightness: int = 100) -> bytes:
    """``e0 02 00 <id> <speed> <brightness>`` — preset pattern.

    ``effect_id`` 0x01-0x11, ``speed`` 0-100, ``brightness`` 0-100.
    """
    return bytes(
        [
            OP_EFFECT,
            EFFECT_SUB,
            0x00,
            effect_id & 0xFF,
            max(0, min(100, speed)),
            max(0, min(100, brightness)),
        ]
    )


def cmd_query_info() -> bytes:
    """``e2 31`` — query grid/version info (device replies ``e2 32``)."""
    return bytes([0xE2, 0x31])


# ── Response parsing ─────────────────────────────────────────────────

def _is_status(payload: bytes) -> bool:
    """True when the payload is a ``ea 81`` status report."""
    return len(payload) >= 2 and payload[0] == 0xEA and payload[1] == 0x81


def match_status_15(cmd_id: int, payload: bytes) -> bool:
    """Request/response ack (``cmd_id 0x15``): handshake / info replies."""
    return cmd_id == RESP_STATUS and _is_status(payload)


def match_status_16(cmd_id: int, payload: bytes) -> bool:
    """Device status-changed notification (``cmd_id 0x16``): power/colour/etc."""
    return cmd_id == RESP_DEVICE_STATUS and _is_status(payload)


def match_info(cmd_id: int, payload: bytes) -> bool:
    """True when the response is the ``e2 32`` info reply (``cmd_id 0x15``)."""
    return cmd_id == RESP_STATUS and len(payload) >= 2 and payload[0] == 0xE2 and payload[1] == 0x32


def parse_status(payload: bytes) -> dict:
    """Extract state from a ``ea 81`` status payload.

    Payload layout (verified against capture):

    .. code-block:: text

        0  ea     status opcode
        1  81     device category
        2  01     (mode/type flag)
        3  00     reserved
        4  c2     device model (curtain controller)
        5  06     firmware major
        6  24     firmware minor
        7  66     firmware build
        8  NN     active effect id (0x01 = solid colour, 0x02-0x11 patterns)
        9  NN     brightness 0-100
        10 f0     delimiter
    """
    status: dict = {
        "effect": 0,
        "brightness": 100,
        "firmware": None,
    }
    if len(payload) < 11:
        return status
    status["firmware"] = (
        f"{payload[5]:02x}.{payload[6]:02x}.{payload[7]:02x}")
    status["effect"] = payload[8]
    status["brightness"] = payload[9]
    return status


def parse_info(payload: bytes) -> dict:
    """Extract grid size from an ``e2 32`` info reply (``00 14 00 14 ...``)."""
    info: dict = {"cols": COLS, "rows": ROWS}
    if len(payload) >= 6 and payload[0] == 0xE2 and payload[1] == 0x32:
        info["cols"] = (payload[2] << 8) | payload[3]
        info["rows"] = (payload[4] << 8) | payload[5]
    return info


# ── Colour conversion helpers ────────────────────────────────────────

def hsv_from_hs(hue: float, saturation: float) -> tuple[int, int]:
    """Convert HA hue (0-360) / saturation (0-100) to device units."""
    h = int(round(hue / 360.0 * 127)) & 0x7F
    s = int(round(saturation / 100.0 * 15)) & 0x0F
    return h, s


def value_from_brightness(brightness: int) -> int:
    """Convert HA brightness (0-255) to the 5-bit device value (0-31)."""
    return int(round(brightness / 255.0 * 31)) & 0x1F


def brightness_from_value(value: int) -> int:
    """Convert the 5-bit device value (0-31) back to HA brightness (0-255)."""
    return int(round((value & 0x1F) / 31.0 * 255))
