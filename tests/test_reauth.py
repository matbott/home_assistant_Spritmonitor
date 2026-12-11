"""Tests for re-authentication when Spritmonitor rejects the token or application id."""
import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from custom_components.spritmonitor.const import (
    API_BASE_URL,
    API_FUELINGS_URL_TPL,
    API_VEHICLES_URL,
    CONF_APP_TOKEN,
    CONF_BEARER_TOKEN,
    DOMAIN,
    SERVICE_ADD_FUELING,
    TOKEN_URL,
)

from .conftest import VEHICLE, VEHICLE_ID, make_entry, mock_api, setup_entry

FUELING_URL = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/1/fueling.json"


def reauth_flows(hass, entry):
    return [
        f for f in hass.config_entries.flow.async_progress()
        if f["context"].get("source") == SOURCE_REAUTH and f["context"].get("entry_id") == entry.entry_id
    ]


async def start_reauth(hass, entry):
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    [flow] = reauth_flows(hass, entry)
    return flow


# --- the coordinator asks for re-authentication ------------------------------------------

@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_token_at_setup_starts_reauth(hass, aioclient_mock, status):
    aioclient_mock.get(API_VEHICLES_URL, status=status)
    entry = make_entry()
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert len(reauth_flows(hass, entry)) == 1


async def test_rejected_fuelings_request_starts_reauth(hass, aioclient_mock):
    aioclient_mock.get(API_VEHICLES_URL, json=[VEHICLE])
    aioclient_mock.get(API_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID), status=403)
    entry = make_entry()
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert len(reauth_flows(hass, entry)) == 1


async def test_token_revoked_while_running_starts_reauth(hass, aioclient_mock):
    mock_api(aioclient_mock)
    entry = make_entry()
    assert await setup_entry(hass, entry)
    assert not reauth_flows(hass, entry)

    aioclient_mock.clear_requests()
    aioclient_mock.get(API_VEHICLES_URL, status=401)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert not coordinator.last_update_success
    assert len(reauth_flows(hass, entry)) == 1


async def test_server_errors_still_just_retry(hass, aioclient_mock):
    aioclient_mock.get(API_VEHICLES_URL, status=500)
    entry = make_entry()
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not reauth_flows(hass, entry)


# --- the re-authentication form ----------------------------------------------------------

async def test_reauth_updates_token_and_reloads(hass, aioclient_mock):
    aioclient_mock.get(API_VEHICLES_URL, status=401)
    entry = make_entry()
    await setup_entry(hass, entry)
    [flow] = reauth_flows(hass, entry)

    result = await hass.config_entries.flow.async_configure(flow["flow_id"])
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"] == {"token_url": TOKEN_URL, "name": "VW Golf"}

    # Spritmonitor accepts the new token
    aioclient_mock.clear_requests()
    mock_api(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_BEARER_TOKEN: "  new-token ", CONF_APP_TOKEN: "app-token"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_BEARER_TOKEN] == "Bearer new-token"
    assert entry.data[CONF_APP_TOKEN] == "app-token"
    assert entry.data["vehicle_id"] == VEHICLE_ID  # the rest of the entry is kept
    assert entry.state is ConfigEntryState.LOADED
    # The new token is what's sent to Spritmonitor from now on
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer new-token"


async def test_reauth_can_change_the_application_id(hass, aioclient_mock):
    mock_api(aioclient_mock)
    entry = make_entry()
    assert await setup_entry(hass, entry)
    flow = await start_reauth(hass, entry)

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_BEARER_TOKEN: "Bearer secret", CONF_APP_TOKEN: " other-app "}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_APP_TOKEN] == "other-app"


@pytest.mark.parametrize(
    ("mock", "error"),
    [
        ({"status": 401}, "invalid_auth"),
        ({"status": 403}, "invalid_auth"),
        ({"json": [{**VEHICLE, "id": 1}]}, "invalid_auth"),  # works, but not for this vehicle
        ({"exc": aiohttp.ClientError()}, "cannot_connect"),
        ({"exc": ValueError()}, "cannot_connect"),
    ],
)
async def test_reauth_errors_keep_the_form_open(hass, aioclient_mock, mock, error):
    mock_api(aioclient_mock)
    entry = make_entry()
    assert await setup_entry(hass, entry)
    flow = await start_reauth(hass, entry)

    aioclient_mock.clear_requests()
    aioclient_mock.get(API_VEHICLES_URL, **mock)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_BEARER_TOKEN: "wrong", CONF_APP_TOKEN: "app-token"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert entry.data[CONF_BEARER_TOKEN] == "Bearer secret"  # unchanged


# --- the add_fueling action --------------------------------------------------------------

async def test_refused_add_fueling_starts_reauth(hass, aioclient_mock):
    mock_api(aioclient_mock)
    entry = make_entry()
    assert await setup_entry(hass, entry)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, str(VEHICLE_ID))})

    aioclient_mock.post(FUELING_URL, status=403, json={"message": "Invalid application identifier"})
    with pytest.raises(HomeAssistantError, match="rejected the Application ID or Bearer Token"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ADD_FUELING,
            {
                "vehicle_device": device.id, "tank_id": 1, "date": "2026-03-10 08:00:00",
                "trip": 412.5, "quantity": 31.2, "type": "full", "fuelsort_id": 19,
                "quantity_unit_id": 5,
            },
            blocking=True,
        )
    await hass.async_block_till_done()
    assert len(reauth_flows(hass, entry)) == 1
