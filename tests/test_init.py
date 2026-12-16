"""Setup, entities and commands, against a fake purifier session."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import threading

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.dyson_hushjet.client import CannotConnect, InvalidAuth
from homeassistant.components.fan import (
    ATTR_PERCENTAGE,
    ATTR_PRESET_MODE,
    DOMAIN as FAN_DOMAIN,
    SERVICE_SET_PERCENTAGE,
    SERVICE_SET_PRESET_MODE,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import homeassistant.util.dt as dt_util

from .conftest import FakeClient, fixture_payload, log_payloads

FAN = "fan.dyson_hushjet_purifier_compact"
NIGHT = "switch.dyson_hushjet_purifier_compact_night_mode"
PM25 = "sensor.dyson_hushjet_purifier_compact_pm2_5"
PM10 = "sensor.dyson_hushjet_purifier_compact_pm10"
HEPA = "sensor.dyson_hushjet_purifier_compact_electrostatic_filter_life"
CARBON = "sensor.dyson_hushjet_purifier_compact_carbon_filter_life"


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_entities_show_the_recorded_state(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    fan = hass.states.get(FAN)
    assert fan.state == STATE_ON
    assert fan.attributes[ATTR_PRESET_MODE] == "auto"
    assert fan.attributes[ATTR_PERCENTAGE] is None
    assert hass.states.get(NIGHT).state == STATE_OFF
    assert hass.states.get(PM25).state == "3"
    assert hass.states.get(PM10).state == "3"
    assert hass.states.get(HEPA).state == "100"
    assert hass.states.get(CARBON).state == "100"


async def test_pushed_changes_reach_the_entities(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    client = fake_client.instances[0]
    client.on_message(fixture_payload("state_change.json"))
    await hass.async_block_till_done()
    assert hass.states.get(FAN).state == STATE_OFF
    for message in log_payloads("log-set-speed-20261103-122421.jsonl"):
        client.on_message(message)
        await hass.async_block_till_done()
        if hass.states.get(FAN).attributes.get(ATTR_PERCENTAGE) == 30:
            break
    else:
        pytest.fail("the recorded speed 3 never showed as 30 %")
    assert hass.states.get(FAN).attributes[ATTR_PRESET_MODE] is None


@pytest.mark.parametrize(
    ("domain", "service", "data", "expected"),
    [
        (FAN_DOMAIN, SERVICE_TURN_OFF, {}, {"fpwr": "OFF"}),
        (FAN_DOMAIN, SERVICE_TURN_ON, {}, {"fpwr": "ON"}),
        (
            FAN_DOMAIN,
            SERVICE_SET_PERCENTAGE,
            {ATTR_PERCENTAGE: 30},
            {"fpwr": "ON", "auto": "OFF", "fnsp": "0003"},
        ),
        (
            FAN_DOMAIN,
            SERVICE_SET_PERCENTAGE,
            {ATTR_PERCENTAGE: 25},
            {"fpwr": "ON", "auto": "OFF", "fnsp": "0003"},
        ),
        (
            FAN_DOMAIN,
            SERVICE_SET_PERCENTAGE,
            {ATTR_PERCENTAGE: 100},
            {"fpwr": "ON", "auto": "OFF", "fnsp": "0010"},
        ),
        (FAN_DOMAIN, SERVICE_SET_PERCENTAGE, {ATTR_PERCENTAGE: 0}, {"fpwr": "OFF"}),
        (
            FAN_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_PERCENTAGE: 10},
            {"fpwr": "ON", "auto": "OFF", "fnsp": "0001"},
        ),
        (
            FAN_DOMAIN,
            SERVICE_SET_PRESET_MODE,
            {ATTR_PRESET_MODE: "auto"},
            {"fpwr": "ON", "auto": "ON"},
        ),
        (FAN_DOMAIN, SERVICE_TURN_ON, {ATTR_PRESET_MODE: "auto"}, {"fpwr": "ON", "auto": "ON"}),
        ("switch", SERVICE_TURN_ON, {}, {"nmod": "ON"}),
        ("switch", SERVICE_TURN_OFF, {}, {"nmod": "OFF"}),
    ],
)
async def test_commands(
    hass: HomeAssistant,
    fake_client: type[FakeClient],
    config_entry: MockConfigEntry,
    domain: str,
    service: str,
    data: dict,
    expected: dict,
) -> None:
    await setup(hass, config_entry)
    entity = FAN if domain == FAN_DOMAIN else NIGHT
    await hass.services.async_call(domain, service, {ATTR_ENTITY_ID: entity, **data}, blocking=True)
    assert fake_client.instances[0].sets == [expected]


async def test_polling_asks_for_sensors_and_sometimes_the_state(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    client = fake_client.instances[0]
    client.requests.clear()
    now = dt_util.utcnow()
    for tick in range(1, 6):
        async_fire_time_changed(hass, now + timedelta(seconds=61 * tick))
        await hass.async_block_till_done()
    assert client.requests.count("REQUEST-PRODUCT-ENVIRONMENT-CURRENT-SENSOR-DATA") == 5
    assert client.requests.count("REQUEST-CURRENT-STATE") == 1


async def test_connection_lost_then_back(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    first = fake_client.instances[0]
    first.on_disconnect()
    await hass.async_block_till_done()
    assert hass.states.get(FAN).state == STATE_UNAVAILABLE
    with pytest.raises(HomeAssistantError):
        await config_entry.runtime_data.async_set_state({"fpwr": "OFF"})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert len(fake_client.instances) == 2
    assert hass.states.get(FAN).state == STATE_ON


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (CannotConnect("timeout"), ConfigEntryState.SETUP_RETRY),
        (InvalidAuth("refused"), ConfigEntryState.SETUP_ERROR),
    ],
)
async def test_setup_failures(
    hass: HomeAssistant,
    fake_client: type[FakeClient],
    config_entry: MockConfigEntry,
    error: Exception,
    state: ConfigEntryState,
) -> None:
    fake_client.connect_error = error
    await setup(hass, config_entry)
    assert config_entry.state is state


async def test_unload_closes_the_session(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert not fake_client.instances[0].connected


async def test_a_silent_session_is_replaced(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    assert hass.states.get(FAN).state == STATE_ON
    # From now on the purifier accepts requests but never answers.
    now = dt_util.utcnow()
    config_entry.runtime_data._last_message = hass.loop.time() - 200
    async_fire_time_changed(hass, now + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert hass.states.get(FAN).state == STATE_UNAVAILABLE
    assert not fake_client.instances[0].connected
    async_fire_time_changed(hass, now + timedelta(seconds=61 + 6))
    await hass.async_block_till_done()
    assert len(fake_client.instances) == 2
    assert hass.states.get(FAN).state == STATE_ON


async def test_pushes_do_not_delay_the_sensor_poll(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    client = fake_client.instances[0]
    client.requests.clear()
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=30))
    client.on_message(fixture_payload("state_change.json"))
    await hass.async_block_till_done()
    assert hass.states.get(FAN).state == STATE_OFF
    async_fire_time_changed(hass, now + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert client.requests == ["REQUEST-PRODUCT-ENVIRONMENT-CURRENT-SENSOR-DATA"]


async def test_a_refused_password_on_reconnect_asks_for_reauth(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    fake_client.instances[0].on_disconnect()
    fake_client.connect_error = InvalidAuth("refused")
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=6))
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
    # No more attempts with the old password.
    async_fire_time_changed(hass, now + timedelta(seconds=6 + 11))
    await hass.async_block_till_done()
    assert len(fake_client.instances) == 2


async def test_a_session_lost_while_connecting_is_retried(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    fake_client.instances[0].on_disconnect()
    fake_client.lose_on_connect = True
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert len(fake_client.instances) == 2
    assert hass.states.get(FAN).state == STATE_UNAVAILABLE
    fake_client.lose_on_connect = False
    async_fire_time_changed(hass, now + timedelta(seconds=6 + 11))
    await hass.async_block_till_done()
    assert len(fake_client.instances) == 3
    assert hass.states.get(FAN).state == STATE_ON


async def test_unload_during_a_reconnect_leaves_no_session(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    fake_client.instances[0].on_disconnect()
    gate = fake_client.connect_gate = threading.Event()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    async with asyncio.timeout(5):
        while len(fake_client.instances) < 2:
            await asyncio.sleep(0.01)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    gate.set()
    await hass.async_block_till_done()
    assert not fake_client.instances[1].connected
