"""Keeps one purifier session alive and shares its state with the entities."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import protocol
from .client import CannotConnect, HushJetClient, InvalidAuth
from .const import CONF_SERIAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# The purifier never pushes sensor data on its own: it has to be asked.
SENSORS_INTERVAL = timedelta(seconds=60)
# State changes are pushed; the state is asked again now and then in case one was missed.
STATE_EVERY_N_POLLS = 5
RECONNECT_MIN_S = 5
# Sensor requests are answered within a second; this much silence means the session is dead,
# even when TCP still looks open.
SILENCE_TIMEOUT_S = 150
RECONNECT_MAX_S = 300

type HushJetConfigEntry = ConfigEntry[HushJetCoordinator]


class HushJetCoordinator(DataUpdateCoordinator[protocol.DeviceState]):
    """Owns the MQTT session of one purifier.

    Updates are pushed by the purifier; the periodic refresh only sends requests, and the
    answers arrive as pushes.
    """

    config_entry: HushJetConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HushJetConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SENSORS_INTERVAL,
        )
        self.serial: str = entry.data[CONF_SERIAL]
        self.state = protocol.DeviceState()
        self._client: HushJetClient | None = None
        self._polls = 0
        self._reconnect_delay = RECONNECT_MIN_S
        self._cancel_reconnect: CALLBACK_TYPE | None = None
        self._stopping = False
        self._last_message = 0.0

    def _new_client(self) -> HushJetClient:
        data = self.config_entry.data
        return HushJetClient(
            self.hass.loop,
            data[CONF_HOST],
            self.serial,
            data[CONF_PASSWORD],
            self._handle_message,
            self._handle_disconnect,
        )

    async def async_connect(self) -> None:
        """Open the session. Raises CannotConnect or InvalidAuth."""
        client = self._new_client()
        await self.hass.async_add_executor_job(client.connect)
        # Checked and stored in one loop step: a loss reported after this reaches
        # _handle_disconnect with the client stored, one reported before is seen here.
        if self._stopping or client.closed:
            await self.hass.async_add_executor_job(client.disconnect)
            if self._stopping:
                return
            raise CannotConnect("session lost right after connecting")
        self._client = client
        self._last_message = self.hass.loop.time()
        self._reconnect_delay = RECONNECT_MIN_S

    async def async_shutdown(self) -> None:
        self._stopping = True
        if self._cancel_reconnect:
            self._cancel_reconnect()
            self._cancel_reconnect = None
        await super().async_shutdown()
        if self._client:
            client, self._client = self._client, None
            await self.hass.async_add_executor_job(client.disconnect)

    async def _async_update_data(self) -> protocol.DeviceState:
        if self._client is None:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="not_connected")
        if self.hass.loop.time() - self._last_message > SILENCE_TIMEOUT_S:
            _LOGGER.warning("No answer from the purifier %s, reconnecting", self.serial)
            self._drop_session()
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="not_connected")
        self._polls += 1
        try:
            if self._polls % STATE_EVERY_N_POLLS == 0:
                self._client.request(protocol.REQUEST_STATE)
            self._client.request(protocol.REQUEST_SENSORS)
        except CannotConnect as err:
            raise UpdateFailed(str(err)) from err
        return self.state

    async def async_set_state(self, data: dict[str, str]) -> None:
        """Send a STATE-SET; the purifier answers with a STATE-CHANGE push."""
        if self._client is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_connected")
        try:
            self._client.set_state(data)
        except CannotConnect as err:
            raise HomeAssistantError(str(err)) from err

    @callback
    def _handle_message(self, message: dict[str, Any]) -> None:
        # Not gated on self._client: the answers to the first requests can arrive before
        # async_connect has stored the new client.
        if self._stopping:
            return
        self._last_message = self.hass.loop.time()
        changed = self.state.apply(message)
        if not self.state.has_state:
            return
        # Answers to requests always count as an update, so that the entities come back after
        # a reconnect even when nothing changed meanwhile.
        answer = message.get("msg") in ("CURRENT-STATE", "ENVIRONMENTAL-CURRENT-SENSOR-DATA")
        if not (changed or answer):
            return
        if self.last_update_success and self.data is not None:
            # async_set_updated_data would push the next poll back, and frequent pushes
            # would then starve the sensor requests.
            self.async_update_listeners()
        else:
            self.async_set_updated_data(self.state)

    @callback
    def _handle_disconnect(self) -> None:
        if self._stopping or self._client is None:
            return
        _LOGGER.warning("Lost the connection to the purifier %s", self.serial)
        self._drop_session()
        self.async_set_update_error(UpdateFailed("connection lost"))

    @callback
    def _drop_session(self) -> None:
        """Close the current session and try a new one later."""
        if self._client is None:
            return
        client, self._client = self._client, None
        self.hass.async_add_executor_job(client.disconnect)
        self._schedule_reconnect()

    @callback
    def _schedule_reconnect(self) -> None:
        delay = self._reconnect_delay
        self._reconnect_delay = min(delay * 2, RECONNECT_MAX_S)
        self._cancel_reconnect = async_call_later(self.hass, delay, self._reconnect)

    async def _reconnect(self, _now: Any) -> None:
        self._cancel_reconnect = None
        if self._stopping:
            return
        try:
            await self.async_connect()
        except InvalidAuth:
            # The local password changes when the purifier's Wi-Fi is set up again.
            _LOGGER.warning("The purifier %s refused the local password", self.serial)
            self.config_entry.async_start_reauth(self.hass)
            return
        except Exception as err:  # noqa: BLE001 - any failure means: try again later
            _LOGGER.debug("Reconnect to %s failed: %s", self.serial, err)
            self._schedule_reconnect()
            return
        if self._client is not None:
            _LOGGER.info("Reconnected to the purifier %s", self.serial)
