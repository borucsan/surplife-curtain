"""Constants for the Surplife Curtain integration."""

from __future__ import annotations

DOMAIN = "surplife_curtain"

PLATFORMS = ["light", "number"]

# No periodic status polling: like the Surplife matrix, the curtain firmware
# leaks a resource per BLE connection and wedges after ~6-7 connect cycles
# per boot. State is maintained from command ACKs on a persistent,
# always-connected session instead of polling.

# Persistent-connection watchdog.
WEDGE_THRESHOLD = 3
WEDGE_COOLDOWN_S = 60
RECONNECT_MIN_BACKOFF_S = 3.0
RECONNECT_MAX_BACKOFF_S = 30.0

# Interval between keep-alive pings (ea 81 status query) on a live connection.
# Prevents the cheap BLE controller from dropping an idle link.
KEEPALIVE_INTERVAL_S = 30.0

# Default effect animation speed (0-100) when the user picks a pattern.
DEFAULT_EFFECT_SPEED = 50

# ── Effects (preset patterns, command ``e0 02 00 <id> <speed> <bright>``) ──
# Only a few ids are confidently named so far (from live captures /
# community notes); the rest are placeholders that map 1:1 to the device's
# pattern slots 1..17. Rename them once you see what each slot renders.
EFFECTS: dict[str, int] = {
    "blink": 0x01,
    "pattern_2": 0x02,
    "pattern_3": 0x03,
    "pattern_4": 0x04,
    "rainbow_scroll_down": 0x05,
    "pattern_6": 0x06,
    "pattern_7": 0x07,
    "move_up": 0x08,
    "pattern_9": 0x09,
    "pattern_10": 0x0A,
    "pattern_11": 0x0B,
    "pattern_12": 0x0C,
    "pattern_13": 0x0D,
    "pattern_14": 0x0E,
    "pattern_15": 0x0F,
    "pattern_16": 0x10,
    "pattern_17": 0x11,
}

EFFECT_LIST: list[str] = list(EFFECTS)
EFFECT_TO_ID: dict[str, int] = EFFECTS
ID_TO_EFFECT: dict[int, str] = {v: k for k, v in EFFECTS.items()}
