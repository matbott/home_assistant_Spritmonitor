"""Every request to Spritmonitor carries this integration's own User-Agent (#38)."""
import json
from pathlib import Path

from homeassistant import config_entries
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.helpers import device_registry as dr

from custom_components.spritmonitor.api import user_agent
from custom_components.spritmonitor.const import API_BASE_URL, API_VEHICLES_URL, DOMAIN, SERVICE_ADD_FUELING

from .conftest import ENTRY_DATA, VEHICLE, VEHICLE_ID, make_entry, mock_api, setup_entry

MANIFEST = Path(__file__).parents[1] / "custom_components" / "spritmonitor" / "manifest.json"
VERSION = json.loads(MANIFEST.read_text())["version"]
EXPECTED = f"HomeAssistant-Spritmonitor/{VERSION} HomeAssistant/{HA_VERSION}"


async def test_user_agent_has_the_manifest_version(hass, aioclient_mock):
    mock_api(aioclient_mock)
    assert await setup_entry(hass, make_entry())
    assert user_agent(hass) == EXPECTED


async def test_user_agent_before_the_integration_is_loaded(hass):
    # Never fails a request: without the version it still names the integration
    assert user_agent(hass) == f"HomeAssistant-Spritmonitor HomeAssistant/{HA_VERSION}"


async def test_every_request_sends_it(hass, aioclient_mock):
    mock_api(aioclient_mock)
    assert await setup_entry(hass, make_entry())
    fueling_url = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/1/fueling.json"
    aioclient_mock.post(fueling_url, json={"id": 65912345})
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, str(VEHICLE_ID))})
    await hass.services.async_call(
        DOMAIN, SERVICE_ADD_FUELING,
        {"vehicle_device": device.id, "tank_id": 1, "date": "2026-12-16 07:15:00", "trip": 65,
         "quantity": 21.03, "type": "notfull", "fuelsort_id": 19, "quantity_unit_id": 5},
        blocking=True,
    )
    calls = aioclient_mock.mock_calls
    assert any(call[0] == "POST" for call in calls)
    assert {call[3]["User-Agent"] for call in calls} == {EXPECTED}


async def test_setup_form_sends_it(hass, aioclient_mock):
    aioclient_mock.get(API_VEHICLES_URL, json=[VEHICLE])
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}, data={**ENTRY_DATA}
    )
    assert aioclient_mock.mock_calls[0][3]["User-Agent"] == EXPECTED
