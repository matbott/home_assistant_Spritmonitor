"""Tests for clientid, the returned entry id and rejection reasons on spritmonitor.add_fueling."""
import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from custom_components.spritmonitor.const import API_BASE_URL, DOMAIN, SERVICE_ADD_FUELING
from custom_components.spritmonitor.services import _describe_rejection

from .conftest import VEHICLE_ID, make_entry, mock_api, setup_entry

FUELING_URL = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/1/fueling.json"
CLIENT_ID = "285fc6b922a80aaa2ef14050fa7c1633"


@pytest.fixture
async def device_id(hass, aioclient_mock):
    mock_api(aioclient_mock)
    assert await setup_entry(hass, make_entry())
    return dr.async_get(hass).async_get_device(identifiers={(DOMAIN, str(VEHICLE_ID))}).id


def charge(device_id, **extra):
    return {
        "vehicle_device": device_id, "tank_id": 1, "date": "2026-12-11 07:15:00",
        "trip": 40.4, "quantity": 21.3, "type": "notfull", "fuelsort_id": 19, "quantity_unit_id": 5,
        **extra,
    }


def posted(aioclient_mock):
    [call] = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    return call[2]


async def add(hass, data, **kwargs):
    return await hass.services.async_call(DOMAIN, SERVICE_ADD_FUELING, data, blocking=True, **kwargs)


# --- clientid -----------------------------------------------------------------------------

@pytest.mark.parametrize("clientid", [CLIENT_ID, CLIENT_ID.upper(), f"  {CLIENT_ID} "])
async def test_clientid_is_sent(hass, aioclient_mock, device_id, clientid):
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    await add(hass, charge(device_id, clientid=clientid))
    assert posted(aioclient_mock)["clientid"] == clientid.strip()


@pytest.mark.parametrize("clientid", ["", None])
async def test_empty_clientid_is_not_sent(hass, aioclient_mock, device_id, clientid):
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    await add(hass, charge(device_id, clientid=clientid))
    assert "clientid" not in posted(aioclient_mock)


async def test_without_clientid_nothing_changes(hass, aioclient_mock, device_id):
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    await add(hass, charge(device_id))
    assert "clientid" not in posted(aioclient_mock)


@pytest.mark.parametrize(
    "clientid",
    ["abc", CLIENT_ID + "0", CLIENT_ID[:-1] + "g", "3f2b8c1d-9e7a-4f6b-8c0d-2e4f6a8b0c1d"],
    ids=["too short", "too long", "not hex", "uuid with dashes"],
)
async def test_invalid_clientid_is_refused_before_sending(hass, aioclient_mock, device_id, clientid):
    """Spritmonitor would silently ignore it, losing the protection against duplicates."""
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    with pytest.raises(vol.Invalid, match="32 hexadecimal digits"):
        await add(hass, charge(device_id, clientid=clientid))
    assert not [c for c in aioclient_mock.mock_calls if c[0] == "POST"]


# --- returned entry id --------------------------------------------------------------------

async def test_returns_the_entry_id(hass, aioclient_mock, device_id):
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    response = await add(hass, charge(device_id, clientid=CLIENT_ID), return_response=True)
    assert response == {"id": 65912345}


async def test_older_success_reply_still_works(hass, aioclient_mock, device_id):
    """Before v1.2.0 a successful add answered {"errors": 0} without an id."""
    aioclient_mock.post(FUELING_URL, json={"errors": 0})
    assert await add(hass, charge(device_id), return_response=True) == {"id": None}


async def test_works_without_asking_for_a_response(hass, aioclient_mock, device_id):
    aioclient_mock.post(FUELING_URL, json={"id": 65912345})
    assert await add(hass, charge(device_id)) is None


# --- rejection reasons --------------------------------------------------------------------

async def test_rejection_shows_spritmonitors_reasons(hass, aioclient_mock, device_id):
    aioclient_mock.post(
        FUELING_URL,
        json={"errors": 2, "errormessages": {
            "quantity": {"isEmpty": "Value is required and can't be empty"},
            "trip": {"notGreaterThan": "Trip must be greater than 0"},
        }},
    )
    with pytest.raises(HomeAssistantError) as err:
        await add(hass, charge(device_id))
    assert str(err.value) == (
        "Spritmonitor rejected the fueling: quantity: Value is required and can't be empty, "
        "trip: Trip must be greater than 0"
    )


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ({"errors": 1, "errormessages": ["Odometer lower than previous entry"]}, "Odometer lower than previous entry"),
        ({"errors": 1, "errormessages": {"date": ["Invalid date", "Out of range"]}}, "date: Invalid date; Out of range"),
        ({"errors": 1, "errormessages": {"type": "Unknown type"}}, "type: Unknown type"),
        ({"errors": 1, "errormessages": "Vehicle is locked"}, "Vehicle is locked"),
        ({"errors": 3}, "3 field(s) rejected"),
        ({"errors": True}, "no reason given"),
    ],
)
def test_describe_rejection(reply, expected):
    assert _describe_rejection(reply) == expected
