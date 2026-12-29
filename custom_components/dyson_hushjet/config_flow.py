"""Set up a purifier from its IP address, serial number and local password."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .client import CannotConnect, HushJetClient, InvalidAuth
from .const import CONF_SERIAL, DOMAIN, MODEL

_LOGGER = logging.getLogger(__name__)

STATE_TIMEOUT_S = 10

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def validate(hass: HomeAssistant, host: str, serial: str, password: str) -> None:
    """Connect once and wait for the product state.

    Raises CannotConnect or InvalidAuth.
    """
    received = asyncio.Event()

    def on_message(message: dict[str, Any]) -> None:
        if message.get("msg") == "CURRENT-STATE":
            received.set()

    client = HushJetClient(hass.loop, host, serial, password, on_message, lambda: None)
    await hass.async_add_executor_job(client.connect)
    try:
        async with asyncio.timeout(STATE_TIMEOUT_S):
            await received.wait()
    except TimeoutError as err:
        # Connected, but nothing on the topics of this serial: most likely another product.
        raise CannotConnect("no state received") from err
    finally:
        await hass.async_add_executor_job(client.disconnect)


def _schema(defaults: dict[str, Any], with_serial: bool) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, vol.UNDEFINED)): str,
    }
    if with_serial:
        fields[vol.Required(CONF_SERIAL, default=defaults.get(CONF_SERIAL, vol.UNDEFINED))] = str
    fields[vol.Required(CONF_PASSWORD)] = PASSWORD_SELECTOR
    return vol.Schema(fields)


class HushJetConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow for the Dyson HushJet."""

    VERSION = 1

    async def _try(self, host: str, serial: str, password: str) -> dict[str, str]:
        try:
            await validate(self.hass, host, serial, password)
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except CannotConnect:
            return {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error while connecting to the purifier")
            return {"base": "unknown"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            serial = user_input[CONF_SERIAL].strip().upper()
            await self.async_set_unique_id(serial)
            self._abort_if_unique_id_configured()
            errors = await self._try(host, serial, user_input[CONF_PASSWORD])
            if not errors:
                return self.async_create_entry(
                    title=f"Dyson {MODEL}",
                    data={
                        CONF_HOST: host,
                        CONF_SERIAL: serial,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}, with_serial=True),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the IP address or the local password."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            errors = await self._try(host, entry.data[CONF_SERIAL], user_input[CONF_PASSWORD])
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_HOST: host, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(user_input or dict(entry.data), with_serial=False),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the local password again, e.g. after the purifier's Wi-Fi was reset."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._try(
                entry.data[CONF_HOST], entry.data[CONF_SERIAL], user_input[CONF_PASSWORD]
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
        )
