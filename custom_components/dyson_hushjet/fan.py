"""The purifier's fan: power, ten speeds and auto mode."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from . import protocol
from .coordinator import HushJetConfigEntry, HushJetCoordinator
from .entity import HushJetEntity

PRESET_AUTO = "auto"
SPEED_RANGE = (protocol.SPEED_MIN, protocol.SPEED_MAX)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HushJetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([HushJetFan(entry.runtime_data)])


class HushJetFan(HushJetEntity, FanEntity):
    """The purifier itself, as a fan."""

    _attr_name = None
    _attr_speed_count = protocol.SPEED_MAX
    _attr_preset_modes = [PRESET_AUTO]
    _attr_supported_features = (
        FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
        | FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
    )

    def __init__(self, coordinator: HushJetCoordinator) -> None:
        super().__init__(coordinator, "fan")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.state.is_on

    @property
    def percentage(self) -> int | None:
        state = self.coordinator.state
        if not state.is_on:
            return 0
        if state.speed is None:
            # Auto mode: the purifier does not report the speed it chose.
            return None
        return ranged_value_to_percentage(SPEED_RANGE, state.speed)

    @property
    def preset_mode(self) -> str | None:
        return PRESET_AUTO if self.coordinator.state.auto else None

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        elif percentage is not None:
            await self.async_set_percentage(percentage)
        else:
            await self.coordinator.async_set_state(protocol.power(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_state(protocol.power(False))

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage == 0:
            await self.async_turn_off()
            return
        speed = math.ceil(percentage_to_ranged_value(SPEED_RANGE, percentage))
        await self.coordinator.async_set_state(protocol.speed(speed))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        # Home Assistant already rejects any preset not in preset_modes.
        await self.coordinator.async_set_state(protocol.auto_mode())
