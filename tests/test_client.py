"""The MQTT client settings the purifier insists on."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

import paho.mqtt.client as mqtt

from custom_components.dyson_hushjet.client import HushJetClient


def test_client_id_is_fresh_and_short() -> None:
    loop = asyncio.new_event_loop()
    try:
        ids = {
            HushJetClient(loop, "192.0.2.10", "S", "pw", print, print)._client._client_id
            for _ in range(3)
        }
    finally:
        loop.close()
    assert len(ids) == 3
    # A real HJ10 answered "Client identifier not valid" to a 29-character id.
    assert all(len(client_id) <= 23 for client_id in ids)


def test_only_json_objects_reach_the_coordinator() -> None:
    loop = Mock()
    client = HushJetClient(loop, "192.0.2.10", "S", "pw", print, print)
    for payload in (b"not json", b"[]", b'"OK"', b"3", b'{"msg": "CURRENT-STATE"}'):
        message = mqtt.MQTTMessage(topic=b"897/S/status/current")
        message.payload = payload
        client._handle_message(None, None, message)
    loop.call_soon_threadsafe.assert_called_once_with(print, {"msg": "CURRENT-STATE"})
