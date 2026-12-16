"""One local MQTT session to a HushJet purifier."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
import threading
from typing import Any
import uuid

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from . import protocol

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 10
KEEPALIVE_S = 60


class CannotConnect(Exception):
    """The purifier did not answer on its local MQTT port."""


class InvalidAuth(Exception):
    """The purifier refused the serial or the local password."""


class HushJetClient:
    """One MQTT session, from connect to disconnect.

    paho runs the session on its own thread; every callback is handed to the event loop, so
    `on_message` and `on_disconnect` run there. The session is not reconnected by paho: a lost
    session is reported, and the caller opens a new client, which gets a fresh client id (the
    broker is reported to reset a reconnect that reuses one).
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        host: str,
        serial: str,
        password: str,
        on_message: Callable[[dict[str, Any]], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        self._loop = loop
        self._host = host
        self._topics = protocol.topics(serial)
        self._on_message = on_message
        self._on_disconnect = on_disconnect
        self._connack = threading.Event()
        self._connack_code: mqtt.ReasonCode | None = None
        self._closing = False
        self._opened = False
        self._client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            # The HJ10 refuses client ids longer than 23 characters, the MQTT 3.1.1 minimum.
            client_id=f"ha-hushjet-{uuid.uuid4().hex[:12]}",
            protocol=mqtt.MQTTv311,
        )
        self._client.username_pw_set(serial, password)
        # paho must never reconnect by itself: that would reuse the client id.
        self._client.reconnect_delay_set(min_delay=86400, max_delay=86400)
        self._client.on_connect = self._handle_connect
        self._client.on_message = self._handle_message
        self._client.on_disconnect = self._handle_disconnect

    def connect(self) -> None:
        """Open the session. Blocking: run it in an executor.

        Raises CannotConnect or InvalidAuth.
        """
        try:
            self._client.connect(self._host, protocol.PORT, keepalive=KEEPALIVE_S)
        except OSError as err:
            raise CannotConnect(str(err)) from err
        self._client.loop_start()
        if not self._connack.wait(CONNECT_TIMEOUT_S):
            self.disconnect()
            raise CannotConnect("no CONNACK")
        code = self._connack_code
        if code is not None and code.is_failure:
            self.disconnect()
            # MQTT 3.1.1 return codes 4 and 5: bad user name or password, not authorized.
            if code.value in (4, 5, 134, 135):
                raise InvalidAuth(str(code))
            raise CannotConnect(str(code))

    @property
    def closed(self) -> bool:
        """The session was closed or lost; it never comes back."""
        return self._closing

    def disconnect(self) -> None:
        """Close the session. Blocking: run it in an executor."""
        self._closing = True
        self._client.disconnect()
        self._client.loop_stop()

    def request(self, msg: str) -> None:
        """Ask for the product state or the sensor data."""
        self._publish(protocol.request(msg))

    def set_state(self, data: dict[str, str]) -> None:
        """Write product-state keys."""
        self._publish(protocol.state_set(data))

    def _publish(self, payload: dict[str, Any]) -> None:
        info = self._client.publish(self._topics.command, json.dumps(payload), qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise CannotConnect(mqtt.error_string(info.rc))

    # paho thread

    def _handle_connect(self, client, userdata, flags, reason_code, properties) -> None:
        self._connack_code = reason_code
        _LOGGER.debug("Connected to %s: %s", self._host, reason_code)
        if not reason_code.is_failure:
            self._opened = True
            for topic in self._topics.subscriptions:
                client.subscribe(topic, qos=1)
            for msg in (protocol.REQUEST_STATE, protocol.REQUEST_SENSORS):
                client.publish(self._topics.command, json.dumps(protocol.request(msg)), qos=1)
        self._connack.set()

    def _handle_message(self, client, userdata, message: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(message.payload)
        except ValueError:
            _LOGGER.debug("Ignoring a message that is not JSON on %s", message.topic)
            return
        if not isinstance(payload, dict):
            _LOGGER.debug("Ignoring a message that is not a JSON object on %s", message.topic)
            return
        _LOGGER.debug("Received %s from %s", payload.get("msg"), self._host)
        self._loop.call_soon_threadsafe(self._on_message, payload)

    def _handle_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        # A refused or timed-out connect is reported by connect() itself.
        if self._closing or not self._opened:
            return
        self._closing = True
        _LOGGER.debug("Session to %s lost: %s", self._host, reason_code)
        self._loop.call_soon_threadsafe(self._on_disconnect)
