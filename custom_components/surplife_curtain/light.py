"""Light entity for the Surplife curtain."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
import homeassistant.util.color as color_util

from .const import DOMAIN, EFFECT_LIST, EFFECT_TO_ID
from .coordinator import SurplifeCurtainEntity
from .runtime import SurplifeRuntime, WedgedError

_LOGGER = logging.getLogger(__name__)

# Debounce window for colour/effect changes: dragging the colour wheel emits
# a burst of turn_on events; only the last one within this window is sent,
# so the cheap BLE controller isn't flooded (which makes it wedge).
_DEBOUNCE_S = 0.2


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one light entity per device."""
    runtime: SurplifeRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SurplifeCurtainLight(runtime)])


class SurplifeCurtainLight(SurplifeCurtainEntity, LightEntity):
    """Power / brightness / colour / effects for one curtain."""

    _attr_has_entity_name = True
    _attr_supported_color_modes = {ColorMode.HS}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = EFFECT_LIST

    def __init__(self, runtime: SurplifeRuntime) -> None:
        super().__init__(runtime)
        self._attr_unique_id = f"{runtime.address}_light"
        self._attr_is_on = False
        self._attr_brightness = 255
        self._attr_hs_color = (0, 100)
        self._attr_color_mode = ColorMode.HS
        self._attr_effect = None

        # Logical state persisted across on/off cycles.
        self._brightness = 255
        self._hs_color: tuple[float, float] = (0.0, 100.0)
        self._effect: str | None = None
        self._pending_task: asyncio.Task | None = None
        self._device_on = False  # whether the curtain is believed powered

    # ── Turn on / off ────────────────────────────────────────────────

    async def async_turn_on(self, **kwargs) -> None:
        effect = kwargs.get(ATTR_EFFECT)
        brightness = kwargs.get(ATTR_BRIGHTNESS, self._brightness or 255)
        hs_color = kwargs.get(ATTR_HS_COLOR)
        rgb_color = kwargs.get(ATTR_RGB_COLOR)
        if rgb_color is not None and hs_color is None:
            hs_color = color_util.color_RGB_to_hs(*rgb_color)

        if effect is not None and effect != "None":
            self._effect = effect
        elif hs_color is not None:
            self._effect = None
            self._hs_color = hs_color

        effect_id = EFFECT_TO_ID[self._effect] if self._effect else None
        if hs_color is None:
            hs_color = self._hs_color

        # Optimistic state update (keeps the UI responsive).
        self._brightness = brightness
        self._attr_is_on = True
        self._attr_brightness = brightness
        self._attr_hs_color = hs_color
        self._attr_color_mode = ColorMode.HS
        self._attr_effect = self._effect
        self.async_write_ha_state()

        self._schedule_send(effect_id, hs_color, brightness)

    async def async_turn_off(self, **kwargs) -> None:
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()
        self._attr_is_on = False
        self.async_write_ha_state()
        try:
            await self._runtime.async_power(False)
            self._device_on = False
        except WedgedError:
            pass
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to turn off: %s", err)

    # ── Debounced command dispatch ───────────────────────────────────

    def _schedule_send(self, effect_id, hs_color, brightness) -> None:
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()
        self._pending_task = asyncio.create_task(
            self._send_debounced(effect_id, hs_color, brightness))

    async def _send_debounced(self, effect_id, hs_color, brightness) -> None:
        try:
            await asyncio.sleep(_DEBOUNCE_S)
        except asyncio.CancelledError:
            return
        if not self._attr_is_on:
            return  # turned off while the debounce was pending
        try:
            if not self._device_on:
                await self._runtime.async_power(True)
                self._device_on = True
            if effect_id is not None:
                b100 = max(0, min(100, round(brightness / 255 * 100)))
                await self._runtime.async_set_effect(
                    effect_id, self._runtime.speed, b100)
            else:
                await self._runtime.async_set_color(
                    hs_color[0], hs_color[1], brightness)
        except WedgedError:
            self._device_on = False
            self._attr_is_on = False
            self.async_write_ha_state()
        except Exception as err:  # noqa: BLE001 - surface in logs only
            _LOGGER.debug("Failed to apply state: %s", err)
