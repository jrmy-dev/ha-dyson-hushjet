"""The config flow, against a fake purifier session."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dyson_hushjet.client import CannotConnect, InvalidAuth
from custom_components.dyson_hushjet.const import CONF_SERIAL, DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.selector import TextSelectorType

from .conftest import FakeClient

USER_INPUT = {CONF_HOST: " 192.0.2.10 ", CONF_SERIAL: "serial-redacted", CONF_PASSWORD: "pw"}


@pytest.fixture(autouse=True)
def no_setup():
    with patch("custom_components.dyson_hushjet.async_setup_entry", return_value=True):
        yield


async def test_user_flow_creates_the_entry(
    hass: HomeAssistant, fake_client: type[FakeClient]
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "SERIAL-REDACTED"
    assert result["data"] == {
        CONF_HOST: "192.0.2.10",
        CONF_SERIAL: "SERIAL-REDACTED",
        CONF_PASSWORD: "pw",
    }
    client = fake_client.instances[0]
    assert (client.host, client.serial) == ("192.0.2.10", "SERIAL-REDACTED")
    assert not client.connected


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (InvalidAuth("refused"), "invalid_auth"),
        (CannotConnect("timeout"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_then_recovers(
    hass: HomeAssistant, fake_client: type[FakeClient], error: Exception, key: str
) -> None:
    fake_client.connect_error = error
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}
    fake_client.connect_error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_no_state_for_this_serial_is_cannot_connect(
    hass: HomeAssistant, fake_client: type[FakeClient]
) -> None:
    fake_client.on_connect_messages = []
    with patch("custom_components.dyson_hushjet.config_flow.STATE_TIMEOUT_S", 0.05):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}
    assert not fake_client.instances[0].connected


async def test_the_same_purifier_cannot_be_added_twice(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_changes_host_and_password(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.20", CONF_PASSWORD: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_HOST] == "192.0.2.20"
    assert config_entry.data[CONF_PASSWORD] == "new"
    assert config_entry.data[CONF_SERIAL] == "SERIAL-REDACTED"


async def test_reauth_updates_the_password(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_PASSWORD] == "new"


async def test_every_password_field_is_masked(
    hass: HomeAssistant, fake_client: type[FakeClient], config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    forms = [
        await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER}),
        await config_entry.start_reconfigure_flow(hass),
        await config_entry.start_reauth_flow(hass),
    ]
    for form in forms:
        field = next(v for k, v in form["data_schema"].schema.items() if k == CONF_PASSWORD)
        assert field.config["type"] == TextSelectorType.PASSWORD, form["step_id"]
