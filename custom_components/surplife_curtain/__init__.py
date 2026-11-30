"""The Surplife Curtain integration.

Controls Surplife "SMART LED Curtain Lights" (``IOTBT*``) over the Bluetooth
integration's shared BLE stack: a light entity for power / brightness /
colour, a number entity for pattern animation speed, and preset patterns
exposed through the light's effect list.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PLATFORMS
from .runtime import SurplifeRuntime

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Surplife Curtain from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    runtime = SurplifeRuntime(hass, entry)
    runtime.async_setup()
    hass.data[DOMAIN][entry.entry_id] = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime: SurplifeRuntime = hass.data[DOMAIN].pop(entry.entry_id)
        await runtime.async_close()
    return unload_ok
