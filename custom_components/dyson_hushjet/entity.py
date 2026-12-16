"""Base entity of the Dyson HushJet integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL, MODEL_ID
from .coordinator import HushJetCoordinator


class HushJetEntity(CoordinatorEntity[HushJetCoordinator]):
    """An entity of one purifier."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HushJetCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.serial)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            model_id=MODEL_ID,
            serial_number=coordinator.serial,
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.state.has_state
