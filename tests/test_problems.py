"""Problems that would otherwise only be in the log are shown as repair issues."""
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.spritmonitor.const import DOMAIN

from .test_charging_log import EV, charge, drive_off
from .test_charging_log_details import sent
from .test_refuel_form import POST_URL, add_fueling, setup_vehicle


def issue(hass, issue_id):
    return ir.async_get(hass).async_get_issue(DOMAIN, issue_id)


async def test_rejected_entry_is_shown_until_the_next_one_is_stored(hass, aioclient_mock):
    """In an automation the error only reaches the log and the trace, so it's a repair issue too."""
    entry, device = await setup_vehicle(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(POST_URL, json={"errors": 1, "errormessages": {"quantity": "Value is invalid"}})
    with pytest.raises(HomeAssistantError):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                          odometer=31_120, fuelsort_id=7, quantity_unit_id=1)
    found = issue(hass, f"add_fueling_failed_{entry.entry_id}")
    assert "quantity: Value is invalid" in found.translation_placeholders["reason"]
    assert found.translation_placeholders["name"] == entry.title

    aioclient_mock.clear_requests()
    aioclient_mock.post(POST_URL, json={"id": 1})
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, fuelsort_id=7, quantity_unit_id=1)
    assert issue(hass, f"add_fueling_failed_{entry.entry_id}") is None


async def test_unreachable_spritmonitor_is_shown(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(POST_URL, exc=TimeoutError())
    with pytest.raises(HomeAssistantError, match="Connection error"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                          odometer=31_120, fuelsort_id=7, quantity_unit_id=1)
    assert issue(hass, f"add_fueling_failed_{entry.entry_id}")


async def test_entry_that_cant_be_completed_is_shown(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    with pytest.raises(HomeAssistantError, match="Give the trip"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full")
    assert "Give the trip" in issue(hass, f"add_fueling_failed_{entry.entry_id}").translation_placeholders["reason"]


async def test_refused_token_is_left_to_the_reauthentication_prompt(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(POST_URL, status=403, json={"message": "Invalid application identifier"})
    with pytest.raises(HomeAssistantError):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                          odometer=31_120, fuelsort_id=7, quantity_unit_id=1)
    assert issue(hass, f"add_fueling_failed_{entry.entry_id}") is None
    assert any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


async def test_unknown_country_is_shown_and_cleared(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, country="JP")
    found = issue(hass, f"value_left_out_{entry.entry_id}_country")
    assert found.translation_placeholders == {"name": entry.title, "field": "country", "value": "JP"}

    await add_fueling(hass, vehicle_device=device, date="2026-12-13", quantity=40.5, type="full",
                      odometer=31_600, country="GB")
    assert issue(hass, f"value_left_out_{entry.entry_id}_country") is None


async def test_unconvertible_trip_computer_value_is_shown(hass, aioclient_mock, freezer):
    hass.states.async_set("sensor.mg_consumption", "6.1", {"unit_of_measurement": "L/100km"})
    params = await sent(hass, aioclient_mock, freezer, {"bc_consumption_entity": "sensor.mg_consumption"},
                        vehicle={**EV, "bcconsumptionunit": "kWh/100km"})
    assert "bc_consumption" not in params
    [entry] = hass.config_entries.async_entries(DOMAIN)
    found = issue(hass, f"value_left_out_{entry.entry_id}_bc_consumption")
    assert found.translation_placeholders["value"] == "L/100km → kWh/100km"

    # The sensor is fixed: the next charge clears it
    hass.states.async_set("sensor.mg_consumption", "17.2", {"unit_of_measurement": "kWh/100km"})
    await charge(hass, freezer, start_meter=510.0, battery="90")
    await drive_off(hass, freezer, odometer="10050")
    assert issue(hass, f"value_left_out_{entry.entry_id}_bc_consumption") is None


async def test_removing_the_vehicle_removes_its_issues(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    with pytest.raises(HomeAssistantError):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full")
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, country="JP")
    assert issue(hass, f"value_left_out_{entry.entry_id}_country")
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert issue(hass, f"add_fueling_failed_{entry.entry_id}") is None
    assert issue(hass, f"value_left_out_{entry.entry_id}_country") is None
