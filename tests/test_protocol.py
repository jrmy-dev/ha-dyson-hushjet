"""The protocol module against messages recorded from a real HJ10."""

from __future__ import annotations

import pytest

from custom_components.dyson_hushjet import protocol

from .conftest import LOG_NAMES, SERIAL, fixture_payload, log_entries, log_payloads


def state_from(*messages: dict) -> protocol.DeviceState:
    state = protocol.DeviceState()
    for message in messages:
        state.apply(message)
    return state


def test_topics() -> None:
    topics = protocol.topics(SERIAL)
    assert topics.current == f"897/{SERIAL}/status/current"
    assert topics.faults == f"897/{SERIAL}/status/faults"
    assert topics.command == f"897/{SERIAL}/command"
    assert all("#" not in topic and "+" not in topic for topic in topics.subscriptions)


def test_messages_match_what_was_sent_to_the_purifier() -> None:
    sent = [e for e in log_entries("log-set-speed-20261103-122421.jsonl") if e["kind"] == "tx"]
    assert protocol.request(protocol.REQUEST_STATE, "2026-11-03T11:24:24Z") == sent[0]["payload"]
    assert protocol.request(protocol.REQUEST_SENSORS, "2026-11-03T11:24:24Z") == sent[1]["payload"]
    assert protocol.state_set({"fnsp": "0003"}, "2026-11-03T11:24:25Z") == sent[3]["payload"]


def test_the_purifier_answered_the_speed_command_and_left_auto() -> None:
    payloads = log_payloads("log-set-speed-20261103-122421.jsonl")
    state = protocol.DeviceState()
    seen = []
    for payload in payloads:
        state.apply(payload)
        seen.append((state.auto, state.speed))
    assert (False, 3) in seen


@pytest.mark.parametrize("name", [name for name in LOG_NAMES if log_payloads(name)])
def test_every_recorded_session_gives_a_state(name: str) -> None:
    # Two recordings hold no message at all: wildcard subscriptions the purifier ignored.
    state = protocol.DeviceState()
    for payload in log_payloads(name):
        state.apply(payload)
    assert state.has_state


def test_current_state() -> None:
    state = state_from(fixture_payload("current_state.json"))
    assert state.is_on is True
    assert state.auto is True
    assert state.speed is None
    assert state.night_mode is False
    assert state.hepa_filter_life == 100
    assert state.carbon_filter_life == 100
    assert state.pm25 is None


def test_a_state_change_with_equal_pairs_changes_nothing() -> None:
    state = state_from(fixture_payload("current_state.json"))
    empty = next(
        p
        for p in log_payloads("log-listen-20261103-121749.jsonl")
        if p["msg"] == "STATE-CHANGE"
        and all(pair[0] == pair[1] for pair in p["product-state"].values())
    )
    assert state.apply(empty) is False


def test_power_off_from_the_buttons() -> None:
    state = state_from(fixture_payload("current_state.json"), fixture_payload("state_change.json"))
    assert state.is_on is False


def test_button_session_ends_in_night_mode_and_auto() -> None:
    state = state_from(*log_payloads("log-listen-20261103-121749.jsonl"))
    assert (state.is_on, state.auto, state.speed, state.night_mode) == (True, True, None, True)


def test_app_session_ends_back_in_auto() -> None:
    state = state_from(*log_payloads("log-listen-20261103-123132.jsonl"))
    assert (state.is_on, state.auto, state.speed) == (True, True, None)


def test_sensors() -> None:
    state = state_from(fixture_payload("environmental_current_sensor_data.json"))
    assert (state.pm25, state.pm10) == (3, 3)


def test_sensors_fall_back_to_pm25_and_pm10() -> None:
    state = state_from(
        {"msg": "ENVIRONMENTAL-CURRENT-SENSOR-DATA", "data": {"pm25": "0012", "pm10": "0020"}}
    )
    assert (state.pm25, state.pm10) == (12, 20)


def test_unknown_and_malformed_messages_are_ignored() -> None:
    state = protocol.DeviceState()
    assert state.apply({"msg": "CURRENT-FAULTS"}) is False
    assert state.apply({"msg": "STATE-CHANGE", "product-state": "nope"}) is False
    assert state.apply(["not", "a", "dict"]) is False
    assert not state.has_state


def test_commands() -> None:
    assert protocol.power(True) == {"fpwr": "ON"}
    assert protocol.power(False) == {"fpwr": "OFF"}
    assert protocol.speed(4) == {"fpwr": "ON", "auto": "OFF", "fnsp": "0004"}
    assert protocol.auto_mode() == {"fpwr": "ON", "auto": "ON"}
    assert protocol.night_mode(True) == {"nmod": "ON"}
    for bad in (0, 11):
        with pytest.raises(ValueError):
            protocol.speed(bad)
