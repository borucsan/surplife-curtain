"""Coordinator entity base for Surplife Curtain."""

from __future__ import annotations

import logging

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .runtime import SurplifeRuntime

_LOGGER = logging.getLogger(__name__)


class SurplifeCurtainEntity(CoordinatorEntity):
    """Base entity wired to the runtime's passive status coordinator."""

    def __init__(self, runtime: SurplifeRuntime):
        super().__init__(runtime.coordinator)
        self._runtime = runtime

    @property
    def available(self) -> bool:
        """Unavailable while the device is known-disconnected or wedged."""
        return self._runtime.status.get("connected", True)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._runtime.address)},
            "connections": {("bluetooth", self._runtime.address)},
            "name": self._runtime.title,
            "manufacturer": "Surplife",
            "model": "LED Curtain 20x20",
        }
