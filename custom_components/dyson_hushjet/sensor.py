"""Particulate matter and filter life sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfDensity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HushJetConfigEntry, HushJetCoordinator
from .entity import HushJetEntity
from .protocol import DeviceState

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HushJetSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value_fn: Callable[[DeviceState], int | None]


SENSORS = (
    HushJetSensorDescription(
        key="pm25",
        device_class=SensorDeviceClass.PM25,
        native_unit_of_measurement=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda state: state.pm25,
    ),
    HushJetSensorDescription(
        key="pm10",
        device_class=SensorDeviceClass.PM10,
        native_unit_of_measurement=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda state: state.pm10,
    ),
    HushJetSensorDescription(
        key="hepa_filter_life",
        translation_key="hepa_filter_life",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda state: state.hepa_filter_life,
    ),
    HushJetSensorDescription(
        key="carbon_filter_life",
        translation_key="carbon_filter_life",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda state: state.carbon_filter_life,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HushJetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(HushJetSensor(coordinator, description) for description in SENSORS)


class HushJetSensor(HushJetEntity, SensorEntity):
    """One reading of the purifier."""

    entity_description: HushJetSensorDescription

    def __init__(
        self, coordinator: HushJetCoordinator, description: HushJetSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | None:
        return self.entity_description.value_fn(self.coordinator.state)
