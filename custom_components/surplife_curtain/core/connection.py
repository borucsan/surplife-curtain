"""Command sequencing for the Surplife curtain over an abstract transport.

The transport interface (implemented by the HA runtime):

    async def write(self, packet: bytes) -> None
        Send one framed packet to the GATT write characteristic (no response).

    async def read_notifications(self) -> AsyncIterator[bytes]
        Async iterator of raw notification payloads (with the 9-byte header).

This module only sequences commands and matches responses; it has no BLE
code, so the same logic works with bleak (CLI) and with HA's shared
Bluetooth stack (integration).
"""

from __future__ import annotations

import asyncio
import logging

from . import protocol as p

log = logging.getLogger(__name__)

RESPONSE_TIMEOUT = 5.0


class SurplifeCurtainConnection:
    """Command layer over a transport.

    Args:
        transport: object with ``async write(packet)`` and an async
            iterator of raw notification payloads.
        response_timeout: seconds to wait for each response.
    """

    def __init__(self, transport, response_timeout: float = RESPONSE_TIMEOUT):
        self._transport = transport
        self._timeout = response_timeout
        self._seq = 0
        self._pending: asyncio.Queue[bytes] = asyncio.Queue()

    def feed_notification(self, raw: bytes) -> None:
        """Feed one raw notification (called by the transport's notify hook)."""
        self._pending.put_nowait(raw)

    # ── Low-level send/receive ───────────────────────────────────────

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFF
        if self._seq == 0:
            self._seq = 1
        return self._seq

    def _wrap(self, payload: bytes) -> bytes:
        return p.build_frame(payload, self._next_seq())

    async def send(self, payload: bytes) -> None:
        """Send a command payload (wrapped; no response expected)."""
        await self._transport.write(self._wrap(payload))

    async def _wait_for(self, match_fn, timeout: float | None = None):
        """Wait for a notification whose parsed frame matches ``match_fn``."""
        timeout = timeout or self._timeout
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(
                    f"No matching response within {timeout:.1f}s")
            try:
                raw = await asyncio.wait_for(
                    self._pending.get(), timeout=remaining)
            except asyncio.TimeoutError:
                raise TimeoutError(
                    f"No matching response within {timeout:.1f}s") from None
            cmd_id, payload = p.parse_response(raw)
            if match_fn(cmd_id, payload):
                return cmd_id, payload

    async def send_and_wait(self, payload: bytes, match_fn,
                            timeout: float | None = None):
        """Send a command and wait for the expected response."""
        await self.send(payload)
        return await self._wait_for(match_fn, timeout)

    def drain(self) -> None:
        """Drop any queued notifications (used after init to clear strays)."""
        while not self._pending.empty():
            try:
                self._pending.get_nowait()
            except asyncio.QueueEmpty:
                break

    # ── Init handshake ───────────────────────────────────────────────

    async def init(self, status_callback) -> dict:
        """Perform the init handshake: time sync + status query.

        Args:
            status_callback: called with the parsed status dict from the
                first usable ``ea 81`` response.

        Returns the parsed status dict.
        """
        await self.send(p.cmd_time_sync())
        await self.send(p.cmd_handshake())
        _, payload = await self._wait_for(p.match_status_15)
        status = p.parse_status(payload)
        self.drain()
        status_callback(status)
        return status

    # ── Control commands ─────────────────────────────────────────────

    async def power(self, on: bool, status_callback) -> dict:
        """Set power; the ACK is a ``0x16 ea 81`` status."""
        _, payload = await self.send_and_wait(
            p.cmd_power(on), p.match_status_16)
        status = p.parse_status(payload)
        status_callback(status)
        return status

    async def set_color(self, hue: float, saturation: float,
                        brightness: int, status_callback) -> dict:
        """Set a solid colour (hue 0-360, saturation 0-100, brightness 0-255)."""
        h, s = p.hsv_from_hs(hue, saturation)
        v = p.value_from_brightness(brightness)
        _, payload = await self.send_and_wait(
            p.cmd_color(h, s, v), p.match_status_16)
        status = p.parse_status(payload)
        status_callback(status)
        return status

    async def set_effect(self, effect_id: int, speed: int,
                         brightness: int, status_callback) -> dict:
        """Set a preset pattern (effect_id 0x01-0x11, speed/brightness 0-100)."""
        _, payload = await self.send_and_wait(
            p.cmd_effect(effect_id, speed, brightness), p.match_status_16)
        status = p.parse_status(payload)
        status_callback(status)
        return status

    async def query_info(self) -> dict:
        """Query grid geometry (``e2 31`` -> ``e2 32``)."""
        _, payload = await self.send_and_wait(
            p.cmd_query_info(), p.match_info)
        return p.parse_info(payload)

    async def keepalive(self) -> None:
        """Send a keep-alive ping (status query). No response is awaited."""
        await self.send(p.cmd_handshake())
