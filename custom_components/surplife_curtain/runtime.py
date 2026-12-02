"""Runtime data for one Surplife curtain device.

Owns a **persistent, always-connected BLE session** using the HA Bluetooth
integration's shared scanner and bleak-retry-connector.

Why persistent: the Surplife firmware (Zengge "zgble" transport) leaks a
resource per BLE connection and wedges after ~6-7 connect cycles per boot
(only a manual power cycle recovers). One long-lived session with all
commands batched through it matches the official app's behaviour. Periodic
polling is therefore forbidden.

A watchdog tracks consecutive write/wait timeouts: after ``WEDGE_THRESHOLD``
failures the device is presumed wedged, the entity goes unavailable and
reconnect attempts back off for ``WEDGE_COOLDOWN_S``.
"""

from __future__ import annotations

import asyncio
import logging
import time

from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)
from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_get_scanner,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    DEFAULT_EFFECT_SPEED,
    DOMAIN,
    KEEPALIVE_INTERVAL_S,
    RECONNECT_MAX_BACKOFF_S,
    RECONNECT_MIN_BACKOFF_S,
    WEDGE_COOLDOWN_S,
    WEDGE_THRESHOLD,
)
from .core.connection import SurplifeCurtainConnection
from .core.protocol import NOTIFY_UUID, WRITE_UUID

_LOGGER = logging.getLogger(__name__)


class TransportAdapter:
    """Adapts a bleak client to the connection's transport interface."""

    def __init__(self, client):
        self._client = client
        self._write_char = client.services.get_characteristic(WRITE_UUID)
        if self._write_char is None:
            raise RuntimeError("Write characteristic ff01 not found")

    async def write(self, packet: bytes) -> None:
        _LOGGER.debug(">> %s", packet.hex())
        await self._client.write_gatt_char(self._write_char, packet,
                                           response=False)


class WedgedError(Exception):
    """The device is presumed firmware-wedged (needs manual power cycle)."""


class DeviceNotFoundError(Exception):
    """The device is not advertising, so no BLE connection is possible."""


class PersistentConnection:
    """Long-lived BLE session with auto-reconnect and a wedge watchdog."""

    def __init__(self, runtime: "SurplifeRuntime"):
        self._runtime = runtime
        self._client = None
        self._conn: SurplifeCurtainConnection | None = None
        self._connect_lock = asyncio.Lock()
        self._command_lock = asyncio.Lock()
        self._consecutive_timeouts = 0
        self._wedged_until = 0.0
        self._backoff = RECONNECT_MIN_BACKOFF_S
        self._closed = False

    async def ensure_connected(self):
        """Return ``(client, conn)``, connecting if necessary."""
        if self._closed:
            raise RuntimeError("Connection closed")
        if time.monotonic() < self._wedged_until:
            remaining = self._wedged_until - time.monotonic()
            raise WedgedError(
                f"Device presumed wedged; retry in {remaining:.0f}s "
                "(power-cycle the curtain)")

        if self._conn is not None and self._client.is_connected:
            return self._client, self._conn

        async with self._connect_lock:
            if self._conn is not None and self._client.is_connected:
                return self._client, self._conn

            address = self._runtime.address
            device = self._runtime.device
            if device is None:
                device = async_ble_device_from_address(
                    self._runtime.hass, address, connectable=True)
            if device is None:
                raise DeviceNotFoundError(
                    f"Device {address} not in BLE range (off, out of range, "
                    "or connected to another app)")

            _LOGGER.debug("Connecting to %s", address)
            try:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    device,
                    address,
                    max_attempts=3,
                    scanner=async_get_scanner(self._runtime.hass),
                )
            except Exception as err:
                if time.monotonic() < self._wedged_until:
                    raise WedgedError(
                        f"Device presumed wedged: {err}") from err
                raise

            write_char = client.services.get_characteristic(WRITE_UUID)
            notify_char = client.services.get_characteristic(NOTIFY_UUID)
            if write_char is None or notify_char is None:
                raise RuntimeError("GATT characteristics ff01/ff02 not found")

            conn = SurplifeCurtainConnection(TransportAdapter(client))

            async def _cb(_sender: int, data: bytearray) -> None:
                conn.feed_notification(bytes(data))

            await client.start_notify(notify_char, _cb)
            try:
                await conn.init(self._runtime.apply_status)
            except TimeoutError:
                await self._disconnect_client()
                raise
            self._client = client
            self._conn = conn
            self._consecutive_timeouts = 0
            self._backoff = RECONNECT_MIN_BACKOFF_S
            self._runtime.apply_status({"wedged": False, "connected": True})
            client.set_disconnected_callback(self._on_disconnect)
            return client, conn

    def _on_disconnect(self, _client) -> None:
        """Called by bleak when the BLE link drops."""
        self._client = None
        self._conn = None
        _LOGGER.debug("Disconnected from %s", self._runtime.address)
        self._runtime.hass.loop.call_soon_threadsafe(
            self._runtime.apply_status, {"connected": False})

    @property
    def is_connected(self) -> bool:
        """True when a live BLE session exists."""
        return (
            self._client is not None
            and self._conn is not None
            and self._client.is_connected
        )

    async def send_keepalive(self) -> None:
        """Ping the device on the current connection (no reconnect)."""
        if not self.is_connected:
            return
        await self._conn.keepalive()

    async def drop(self) -> None:
        """Drop a dead link so the next command reconnects."""
        await self._disconnect_client()
        self._runtime.apply_status({"connected": False})

    async def _disconnect_client(self) -> None:
        if self._client is not None and self._client.is_connected:
            try:
                await self._client.disconnect()
            except Exception:  # noqa: BLE001 - best effort on shutdown
                pass
        self._client = None
        self._conn = None

    async def close(self) -> None:
        self._closed = True
        await self._disconnect_client()

    async def command(self, action):
        """Run ``async f(conn)`` on the persistent connection, serialized."""
        async with self._command_lock:
            return await self._command_locked(action)

    async def _command_locked(self, action):
        try:
            _client, conn = await self.ensure_connected()
        except (WedgedError, DeviceNotFoundError):
            raise
        except Exception as err:
            self._consecutive_timeouts += 1
            if self._consecutive_timeouts >= self._runtime.wedge_threshold:
                self._mark_wedged()
                raise WedgedError(str(err)) from err
            await self._schedule_backoff()
            raise
        try:
            result = await action(conn)
            self._consecutive_timeouts = 0
            return result
        except TimeoutError as err:
            self._consecutive_timeouts += 1
            _LOGGER.warning(
                "Command to %s timed out (%d/%d consecutive)",
                self._runtime.address, self._consecutive_timeouts,
                self._runtime.wedge_threshold)
            # A single slow response shouldn't tear the link down — only
            # escalate to a reconnect/wedge after repeated timeouts.
            if self._consecutive_timeouts >= self._runtime.wedge_threshold:
                self._mark_wedged()
                raise WedgedError(
                    "Device presumed wedged (repeated timeouts) — "
                    "power-cycle the curtain") from err
            raise
        except Exception:
            await self._disconnect_client()
            raise

    def _mark_wedged(self) -> None:
        self._wedged_until = time.monotonic() + self._runtime.wedge_cooldown
        self._consecutive_timeouts = 0
        _LOGGER.warning(
            "Device %s presumed firmware-wedged (panel frozen). "
            "Power-cycle the curtain; retrying in %ds.",
            self._runtime.address, self._runtime.wedge_cooldown)
        # Push a coordinator update so entities can flip to unavailable.
        self._runtime.apply_status({"wedged": True})
        asyncio.get_event_loop().create_task(self._disconnect_client())

    async def _schedule_backoff(self) -> None:
        await asyncio.sleep(self._backoff)
        self._backoff = min(self._backoff * 2, RECONNECT_MAX_BACKOFF_S)

    @property
    def wedged(self) -> bool:
        return time.monotonic() < self._wedged_until


class SurplifeRuntime:
    """Per-config-entry runtime: persistent connection + status holder."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data["address"]
        self.title: str = entry.title
        self._device = None
        self.status: dict = {
            "power": True,
            "brightness": 100,
            "effect": 0,
            "firmware": None,
            "cols": 20,
            "rows": 20,
            "connected": True,
        }
        self.speed: int = DEFAULT_EFFECT_SPEED
        self.wedge_threshold = WEDGE_THRESHOLD
        self.wedge_cooldown = WEDGE_COOLDOWN_S
        self._keepalive_task: asyncio.Task | None = None

        self.connection = PersistentConnection(self)
        self.coordinator = DataUpdateCoordinator(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{_address_suffix(self.address)}",
            update_method=None,       # no polling — see module docstring
            update_interval=None,
        )

    def apply_status(self, status: dict) -> None:
        """Merge a parsed status and push to subscribed entities."""
        self.status.update(status)
        self.coordinator.async_set_updated_data(dict(self.status))

    def async_setup(self) -> None:
        """Resolve the BLEDevice from the HA bluetooth integration (best effort)."""
        self._device = async_ble_device_from_address(
            self.hass, self.address, connectable=True)
        if self._device is None:
            _LOGGER.debug(
                "Device %s not in the Bluetooth cache yet; will resolve on "
                "first connect", self.address)
        self._keepalive_task = self.hass.loop.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        """Keep a live link alive, and auto-recover when it drops.

        On a live connection it pings periodically to prevent idle drops.
        When disconnected it attempts to reconnect (cheap when the device is
        not advertising) so the entity recovers on its own after a
        power-cycle, without a manual toggle.
        """
        while True:
            await asyncio.sleep(KEEPALIVE_INTERVAL_S)
            try:
                if self.connection.is_connected:
                    await self.connection.send_keepalive()
                else:
                    await self.connection.ensure_connected()
            except Exception:  # noqa: BLE001 - link died or not reachable
                # Drop a dead link so the entity reflects it and we retry
                # cleanly on the next cycle.
                try:
                    await self.connection.drop()
                except Exception:  # noqa: BLE001
                    pass

    async def async_close(self) -> None:
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
        await self.connection.close()

    @property
    def device(self):
        return self._device

    # ── Command helpers (called from the light entity) ───────────────

    async def async_power(self, on: bool) -> None:
        await self.connection.command(
            lambda conn: conn.power(on, self.apply_status))

    async def async_set_color(self, hue: float, saturation: float,
                              brightness: int) -> None:
        await self.connection.command(
            lambda conn: conn.set_color(
                hue, saturation, brightness, self.apply_status))

    async def async_set_effect(self, effect_id: int, speed: int,
                               brightness: int) -> None:
        await self.connection.command(
            lambda conn: conn.set_effect(
                effect_id, speed, brightness, self.apply_status))

    async def async_set_speed(self, speed: int) -> None:
        """Set animation speed; re-applies the active effect when in one."""
        self.speed = max(0, min(100, int(speed)))
        effect_id = self.status.get("effect", 0)
        if effect_id > 1:
            # Currently showing a pattern: re-apply with the new speed.
            brightness = self.status.get("brightness", 100)
            await self.async_set_effect(effect_id, self.speed, brightness)


def _address_suffix(address: str) -> str:
    return address.replace(":", "")[-4:].upper()


__all__ = [
    "DeviceNotFoundError",
    "PersistentConnection",
    "SurplifeRuntime",
    "TransportAdapter",
    "WedgedError",
]
