"""Night mode switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import protocol
from .coordinator import HushJetConfigEntry, HushJetCoordinator
from .entity import HushJetEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HushJetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([HushJetNightMode(entry.runtime_data)])


class HushJetNightMode(HushJetEntity, SwitchEntity):
    """Night mode, as set with the purifier's own button or the MyDyson app."""

    _attr_translation_key = "night_mode"

    def __init__(self, coordinator: HushJetCoordinator) -> None:
        super().__init__(coordinator, "night_mode")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.state.night_mode

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_state(protocol.night_mode(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_state(protocol.night_mode(False))
