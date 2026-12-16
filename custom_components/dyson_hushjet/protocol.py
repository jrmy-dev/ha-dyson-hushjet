"""Dyson HushJet Purifier Compact (HJ10) local protocol, without any I/O.

What the purifier sends and accepts was measured on a real unit; see
https://github.com/jrmy-dev/smartthings-edge-drivers/blob/main/docs/protocols/dyson-hj10.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

PRODUCT_TYPE = "897"
PORT = 1883

REQUEST_STATE = "REQUEST-CURRENT-STATE"
REQUEST_SENSORS = "REQUEST-PRODUCT-ENVIRONMENT-CURRENT-SENSOR-DATA"

SPEED_MIN = 1
SPEED_MAX = 10


@dataclass(frozen=True)
class Topics:
    """MQTT topics of one purifier."""

    current: str
    faults: str
    command: str

    @property
    def subscriptions(self) -> list[str]:
        # The purifier refuses wildcard subscriptions: each topic is subscribed by name.
        return [self.current, self.faults]


def topics(serial: str) -> Topics:
    """Return the topics of the purifier with this serial."""
    root = f"{PRODUCT_TYPE}/{serial}"
    return Topics(f"{root}/status/current", f"{root}/status/faults", f"{root}/command")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def request(msg: str, now: str | None = None) -> dict[str, Any]:
    """Return a request message (state or sensor data)."""
    return {"msg": msg, "time": now or _now()}


def state_set(data: dict[str, str], now: str | None = None) -> dict[str, Any]:
    """Return a STATE-SET message that writes these product-state keys."""
    return {"msg": "STATE-SET", "time": now or _now(), "mode-reason": "LAPP", "data": data}


def power(on: bool) -> dict[str, str]:
    """Return the STATE-SET data that turns the purifier on or off."""
    return {"fpwr": "ON" if on else "OFF"}


def speed(value: int) -> dict[str, str]:
    """Return the STATE-SET data for a manual speed from 1 to 10.

    `fnsp` alone already leaves auto mode on the HJ10; `fpwr` and `auto` are sent with it so
    the result does not depend on the current state.
    """
    if not SPEED_MIN <= value <= SPEED_MAX:
        raise ValueError(f"speed out of range: {value}")
    return {"fpwr": "ON", "auto": "OFF", "fnsp": f"{value:04d}"}


def auto_mode() -> dict[str, str]:
    """Return the STATE-SET data that turns the purifier on in auto mode."""
    return {"fpwr": "ON", "auto": "ON"}


def night_mode(on: bool) -> dict[str, str]:
    """Return the STATE-SET data that turns night mode on or off."""
    return {"nmod": "ON" if on else "OFF"}


def _number(value: str | None) -> int | None:
    """Return "0003" as 3, and None for "AUTO", "OFF", "INIT" or a missing key."""
    if value is None or not value.isdigit():
        return None
    return int(value)


@dataclass
class DeviceState:
    """What is known of one purifier, folded from the messages it sent."""

    product: dict[str, str] = field(default_factory=dict)
    sensors: dict[str, str] = field(default_factory=dict)

    def apply(self, message: Any) -> bool:
        """Fold one decoded message in; return whether anything changed."""
        if not isinstance(message, dict):
            return False
        msg = message.get("msg")
        if msg in ("CURRENT-STATE", "STATE-CHANGE"):
            return _merge(self.product, message.get("product-state"))
        if msg == "ENVIRONMENTAL-CURRENT-SENSOR-DATA":
            return _merge(self.sensors, message.get("data"))
        return False

    @property
    def has_state(self) -> bool:
        """Whether the product state was received at least once."""
        return "fpwr" in self.product

    @property
    def is_on(self) -> bool | None:
        value = self.product.get("fpwr")
        return None if value is None else value == "ON"

    @property
    def auto(self) -> bool | None:
        value = self.product.get("auto")
        return None if value is None else value == "ON"

    @property
    def night_mode(self) -> bool | None:
        value = self.product.get("nmod")
        return None if value is None else value == "ON"

    @property
    def speed(self) -> int | None:
        """Manual speed from 1 to 10, or None in auto mode (the purifier reports `AUTO`)."""
        return _number(self.product.get("fnsp"))

    @property
    def pm25(self) -> int | None:
        return _first_number(self.sensors, "p25r", "pm25")

    @property
    def pm10(self) -> int | None:
        return _first_number(self.sensors, "p10r", "pm10")

    @property
    def hepa_filter_life(self) -> int | None:
        return _percent(self.product.get("hflr"))

    @property
    def carbon_filter_life(self) -> int | None:
        return _percent(self.product.get("cflr"))


def _merge(target: dict[str, str], values: Any) -> bool:
    if not isinstance(values, dict):
        return False
    changed = False
    for key, value in values.items():
        # STATE-CHANGE carries [previous, current] pairs; the purifier also sends some where
        # every pair is equal, which change nothing.
        if isinstance(value, list) and len(value) == 2:
            value = value[1]
        if isinstance(value, str) and target.get(key) != value:
            target[key] = value
            changed = True
    return changed


def _first_number(values: dict[str, str], *keys: str) -> int | None:
    for key in keys:
        number = _number(values.get(key))
        if number is not None:
            return number
    return None


def _percent(value: str | None) -> int | None:
    number = _number(value)
    return None if number is None else min(number, 100)
