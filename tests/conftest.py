"""Shared fixtures: recorded purifier messages and a fake MQTT session."""

from __future__ import annotations

from collections.abc import Callable, Generator
import json
from pathlib import Path
import threading
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dyson_hushjet.client import CannotConnect
from custom_components.dyson_hushjet.const import CONF_SERIAL, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PASSWORD

FIXTURES = Path(__file__).parent / "fixtures"
SERIAL = "SERIAL-REDACTED"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load integrations from custom_components."""


def fixture_payload(name: str) -> dict[str, Any]:
    """The payload of a single-message recording."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["payload"]


def log_entries(name: str) -> list[dict[str, Any]]:
    """Every entry of a session recording, in order."""
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def log_payloads(name: str) -> list[dict[str, Any]]:
    """Every payload the purifier sent in a session recording, in order."""
    return [entry["payload"] for entry in log_entries(name) if entry["kind"] == "rx"]


LOG_NAMES = sorted(path.name for path in FIXTURES.glob("log-*.jsonl"))


class FakeClient:
    """Stands in for HushJetClient: records what is sent, replays what the purifier sends."""

    instances: list[FakeClient] = []
    connect_error: Exception | None = None
    on_connect_messages: list[dict[str, Any]] = []
    # Set to make connect() wait, from the executor thread, until the test lets it go on.
    connect_gate: threading.Event | None = None
    # The purifier drops the session between CONNACK and the end of connect().
    lose_on_connect = False

    def __init__(
        self,
        loop: Any,
        host: str,
        serial: str,
        password: str,
        on_message: Callable[[dict[str, Any]], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        self.loop = loop
        self.host = host
        self.serial = serial
        self.password = password
        self.on_message = on_message
        self.on_disconnect = on_disconnect
        self.requests: list[str] = []
        self.sets: list[dict[str, str]] = []
        self.connected = False
        self.closed = False
        FakeClient.instances.append(self)

    def connect(self) -> None:
        if FakeClient.connect_gate is not None:
            FakeClient.connect_gate.wait(5)
        if FakeClient.connect_error is not None:
            raise FakeClient.connect_error
        self.connected = True
        if FakeClient.lose_on_connect:
            self.connected = False
            self.closed = True
            return
        for message in FakeClient.on_connect_messages:
            self.loop.call_soon_threadsafe(self.on_message, message)

    def disconnect(self) -> None:
        self.connected = False
        self.closed = True

    def request(self, msg: str) -> None:
        if not self.connected:
            raise CannotConnect("not connected")
        self.requests.append(msg)

    def set_state(self, data: dict[str, str]) -> None:
        if not self.connected:
            raise CannotConnect("not connected")
        self.sets.append(data)


@pytest.fixture
def fake_client() -> Generator[type[FakeClient]]:
    """Replace the MQTT client everywhere; the purifier answers with its recorded state."""
    FakeClient.instances = []
    FakeClient.connect_error = None
    FakeClient.connect_gate = None
    FakeClient.lose_on_connect = False
    FakeClient.on_connect_messages = [
        fixture_payload("current_state.json"),
        fixture_payload("environmental_current_sensor_data.json"),
    ]
    with (
        patch("custom_components.dyson_hushjet.coordinator.HushJetClient", FakeClient),
        patch("custom_components.dyson_hushjet.config_flow.HushJetClient", FakeClient),
    ):
        yield FakeClient


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=SERIAL,
        title="Dyson HushJet Purifier Compact",
        data={CONF_HOST: "192.0.2.10", CONF_SERIAL: SERIAL, CONF_PASSWORD: "local-password"},
    )
