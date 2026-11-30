"""Number entity for the curtain's effect animation speed."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import SurplifeCurtainEntity
from .runtime import SurplifeRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one speed number entity per device."""
    runtime: SurplifeRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SurplifeCurtainSpeed(runtime)])


class SurplifeCurtainSpeed(SurplifeCurtainEntity, NumberEntity):
    """Animation speed (0-100%) for preset patterns."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER
    _attr_has_entity_name = True
    _attr_name = "Effect speed"

    def __init__(self, runtime: SurplifeRuntime) -> None:
        super().__init__(runtime)
        self._attr_unique_id = f"{runtime.address}_speed"

    @property
    def native_value(self) -> int:
        return self._runtime.speed

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self._runtime.async_set_speed(int(value))
        except Exception:  # noqa: BLE001 - device may be out of range
            return
        self.async_write_ha_state()
