"""Light entity for the Surplife curtain."""

from __future__ import annotations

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

    # ── Turn on / off ────────────────────────────────────────────────

    async def async_turn_on(self, **kwargs) -> None:
        effect = kwargs.get(ATTR_EFFECT)
        brightness = kwargs.get(ATTR_BRIGHTNESS, self._brightness or 255)
        hs_color = kwargs.get(ATTR_HS_COLOR)
        rgb_color = kwargs.get(ATTR_RGB_COLOR)
        if rgb_color is not None and hs_color is None:
            hs_color = color_util.color_RGB_to_hs(*rgb_color)

        # Update the logical mode. Brightness-only (or bare) turn-ons keep
        # the current mode and just re-apply it with the new brightness.
        if effect is not None and effect != "None":
            self._effect = effect
        elif hs_color is not None:
            self._effect = None
            self._hs_color = hs_color

        effect_id = EFFECT_TO_ID[self._effect] if self._effect else None
        if hs_color is None:
            hs_color = self._hs_color

        try:
            # Power on only when transitioning from off; during colour-wheel
            # drags the light is already on and this halves the BLE traffic.
            if not self._attr_is_on:
                await self._runtime.async_power(True)
            if effect_id is not None:
                b100 = max(0, min(100, round(brightness / 255 * 100)))
                await self._runtime.async_set_effect(
                    effect_id, self._runtime.speed, b100)
            else:
                await self._runtime.async_set_color(
                    hs_color[0], hs_color[1], brightness)
        except WedgedError:
            self._attr_is_on = False
            self.async_write_ha_state()
            return
        except Exception as err:  # noqa: BLE001 - surface in logs only
            _LOGGER.debug("Failed to turn on: %s", err)

        self._brightness = brightness
        self._attr_is_on = True
        self._attr_brightness = brightness
        # colour_mode/hs_color stay populated so HA's state model is stable;
        # `effect` reflects whether a pattern (vs solid colour) is active.
        self._attr_hs_color = hs_color
        self._attr_color_mode = ColorMode.HS
        self._attr_effect = self._effect
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        try:
            await self._runtime.async_power(False)
        except WedgedError:
            pass
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to turn off: %s", err)
        self._attr_is_on = False
        self.async_write_ha_state()
