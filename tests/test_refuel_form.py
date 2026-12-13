"""The refuel form (script blueprint) and what add_fueling now fills in by itself."""
from pathlib import Path
import re
import shutil

import pytest

from homeassistant.components import persistent_notification
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.spritmonitor.const import (
    API_BASE_URL,
    API_TANK_FUELINGS_URL_TPL,
    API_TANKS_URL_TPL,
    DOMAIN,
)
from custom_components.spritmonitor.entry_fields import COUNTRY_IDS, SPRITMONITOR_COUNTRY_CODES, country_id

from .conftest import VEHICLE, VEHICLE_ID, make_entry, mock_api, setup_entry

BLUEPRINT = Path(__file__).parent.parent / "blueprints" / "script" / "spritmonitor" / "log_refuel.yaml"
POST_URL = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/1/fueling.json"
TANKS = [{"id": 1, "fuelsorttype": 2, "name": "Petrol"}]
PREVIOUS = [
    {"id": 9, "type": "full", "date": "20.11.2026", "odometer": 30_500, "trip": 610, "quantity": 41.2,
     "fuelsortid": 7, "quantityunitid": 1, "tankid": 1},
]
ODOMETER = "sensor.golf_odometer"


async def setup_vehicle(hass, aioclient_mock, previous=None, vehicle=None):
    mock_api(aioclient_mock, vehicles=[vehicle or VEHICLE], extra={
        API_TANKS_URL_TPL.format(vehicle_id=VEHICLE_ID): TANKS,
        API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=1): PREVIOUS if previous is None else previous,
    })
    aioclient_mock.post(POST_URL, json={"id": 4242})
    entry = make_entry()
    assert await setup_entry(hass, entry)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, str(VEHICLE_ID))})
    return entry, device.id


def posted(aioclient_mock):
    return [call[2] for call in aioclient_mock.mock_calls if call[0] == "POST"]


async def add_fueling(hass, **data):
    return await hass.services.async_call(DOMAIN, "add_fueling", data, blocking=True, return_response=True)


# --- add_fueling fills in what it can ------------------------------------------------------------


async def test_fuel_sort_unit_and_tank_come_from_the_previous_entry(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock)
    result = await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                               odometer=31_120)
    [params] = posted(aioclient_mock)
    assert (params["fuelsortid"], params["quantityunitid"], params["odometer"]) == (7, 1, 31_120)
    # Review of #44: Spritmonitor works out the distance from the odometer itself
    assert "trip" not in params
    assert result == {"id": 4242}


async def test_given_values_win(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, tank_id=1, date="2026-12-12", quantity=40.5, type="full",
                      trip=600, fuelsort_id=2, quantity_unit_id=4)
    [params] = posted(aioclient_mock)
    assert (params["trip"], params["fuelsortid"], params["quantityunitid"]) == (600, 2, 4)
    # Nothing had to be looked up
    assert not [c for c in aioclient_mock.mock_calls if "tank/1/fuelings" in str(c[1])]


async def test_odometer_from_an_entity_in_the_vehicles_unit(hass, aioclient_mock):
    hass.states.async_set(ODOMETER, "50000", {"unit_of_measurement": "km"})
    _, device = await setup_vehicle(hass, aioclient_mock, vehicle={**VEHICLE, "tripunit": "mi"},
                                    previous=[{**PREVIOUS[0], "odometer": 30_500}])
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer_entity=ODOMETER)
    [params] = posted(aioclient_mock)
    assert params["odometer"] == 31068.6  # 50,000 km in miles
    assert "trip" not in params


async def test_first_entry_on_a_tank_has_no_trip(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock, previous=[])
    with pytest.raises(HomeAssistantError, match="fuelsort_id"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="first",
                          odometer=1000)
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="first",
                      odometer=1000, fuelsort_id=7, quantity_unit_id=1)
    [params] = posted(aioclient_mock)
    assert "trip" not in params


async def test_trip_needs_an_odometer(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock)
    with pytest.raises(HomeAssistantError, match="Give the trip, or the odometer"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full")


async def test_earlier_refuel_is_left_to_spritmonitor(hass, aioclient_mock):
    """Review of #44: a refuel entered late, with an odometer before the latest entries, is
    accepted; Spritmonitor places it in date order and works out its distance."""
    _, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, date="2026-11-01", quantity=40.5, type="full",
                      odometer=30_000)
    [params] = posted(aioclient_mock)
    assert params["odometer"] == 30_000 and "trip" not in params


async def test_given_trip_is_sent_as_a_correction(hass, aioclient_mock):
    """A smaller trip than the odometer gap is kept on purpose, e.g. part driven on the other fuel."""
    _, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, trip=450)
    [params] = posted(aioclient_mock)
    assert params["trip"] == 450


async def test_unreadable_odometer_entity(hass, aioclient_mock):
    hass.states.async_set(ODOMETER, "unavailable")
    _, device = await setup_vehicle(hass, aioclient_mock)
    with pytest.raises(HomeAssistantError, match="Can't read the odometer"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                          odometer_entity=ODOMETER)


async def test_refused_token_while_reading_previous_entries(hass, aioclient_mock):
    entry, device = await setup_vehicle(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.get(API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=1), status=401)
    with pytest.raises(HomeAssistantError, match="rejected the Application ID"):
        await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                          odometer=31_000)
    assert any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


@pytest.mark.parametrize(("country", "expected"), [
    ("12", 12), (12, 12), ("GB", 12), ("d", 1), ("BiH", 36),
    # ISO codes too (review of #44): they mean the same country where both tables have the code
    ("DE", 1), ("AT", 2), ("us", 40),
])
async def test_country_letter_codes_become_the_id(hass, aioclient_mock, country, expected):
    """Spritmonitor ignores a letter code, so it's turned into the numeric id."""
    _, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, country=country)
    [params] = posted(aioclient_mock)
    assert params["country"] == expected


async def test_unknown_country_is_left_out_not_refused(hass, aioclient_mock, caplog):
    """Review of #44: an unknown country must not lose the refuel, as before 4.8.0 it was
    simply ignored. It's sent without a country, with a warning in the log."""
    _, device = await setup_vehicle(hass, aioclient_mock)
    await add_fueling(hass, vehicle_device=device, date="2026-12-12", quantity=40.5, type="full",
                      odometer=31_120, country="JP")
    [params] = posted(aioclient_mock)
    assert "country" not in params
    assert "Unknown country 'JP'" in caplog.text


def test_country_tables_agree():
    assert sorted(COUNTRY_IDS.values()) == sorted(SPRITMONITOR_COUNTRY_CODES.values()) == list(range(1, 44))
    assert country_id("44") is None and country_id("0") == 0


# --- the refuel form -------------------------------------------------------------------------------


async def setup_form(hass, device, **inputs):
    target = Path(hass.config.path("blueprints/script/spritmonitor/log_refuel.yaml"))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(BLUEPRINT, target)
    assert await async_setup_component(hass, "persistent_notification", {})
    assert await async_setup_component(hass, "script", {"script": {"log_refuel": {"use_blueprint": {
        "path": "spritmonitor/log_refuel.yaml", "input": {"vehicle": device, **inputs},
    }}}})
    await hass.async_block_till_done()


async def run_form(hass, **fields):
    await hass.services.async_call("script", "log_refuel", fields, blocking=True)
    await hass.async_block_till_done()


async def test_form_with_an_odometer_sensor(hass, aioclient_mock):
    hass.states.async_set(ODOMETER, "31120", {"unit_of_measurement": "km"})
    _, device = await setup_vehicle(hass, aioclient_mock)
    await setup_form(hass, device, odometer_entity=ODOMETER)

    await run_form(hass, quantity=40.5, price=61.15, station="Tesco Ashford")
    [params] = posted(aioclient_mock)
    assert params["date"] == dt_util.now().strftime("%d.%m.%Y")
    assert (params["quantity"], params["type"], params["odometer"]) == (40.5, "full", 31120.0)
    assert "trip" not in params
    assert (params["price"], params["pricetype"], params["stationname"]) == (61.15, 0, "Tesco Ashford")
    assert (params["fuelsortid"], params["quantityunitid"]) == (7, 1)
    assert re.fullmatch(r"[0-9a-f]{32}", params["clientid"])
    assert "note" not in params

    [notification] = persistent_notification._async_get_or_create_notifications(hass).values()
    assert "40.5" in notification["message"] and "Tesco Ashford" in notification["message"]
    assert "4242" in notification["message"]


async def test_form_with_a_typed_odometer_and_a_partial_fill(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock)
    await setup_form(hass, device, confirm=False)

    await run_form(hass, quantity=20, full=False, odometer=31_000, note="Half tank")
    [params] = posted(aioclient_mock)
    assert (params["type"], params["odometer"], params["note"]) == ("notfull", 31000.0, "Half tank")
    assert "price" not in params and "pricetype" not in params and "stationname" not in params
    assert not persistent_notification._async_get_or_create_notifications(hass)


async def test_two_alike_refuels_stay_two_entries(hass, aioclient_mock, freezer):
    """Review of #44: two real refuels with the same amount on the same day (the odometer
    sensor not updated yet) must not merge, so each run has its own clientid."""
    hass.states.async_set(ODOMETER, "31120", {"unit_of_measurement": "km"})
    _, device = await setup_vehicle(hass, aioclient_mock)
    await setup_form(hass, device, odometer_entity=ODOMETER)
    await run_form(hass, quantity=40.5)
    freezer.tick(60)
    await run_form(hass, quantity=40.5)
    first, second = posted(aioclient_mock)
    assert first["clientid"] != second["clientid"]


async def test_form_for_another_tank(hass, aioclient_mock):
    _, device = await setup_vehicle(hass, aioclient_mock)
    aioclient_mock.get(API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=2), json=[
        {"odometer": 30_000, "fuelsortid": 21, "quantityunitid": 1}])
    adblue_url = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/2/fueling.json"
    aioclient_mock.post(adblue_url, json={"id": 7})
    await setup_form(hass, device, tank="2", confirm=False)
    await run_form(hass, quantity=5, odometer=31_000)
    [call] = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert str(call[1]) == adblue_url
    assert call[2]["fuelsortid"] == 21
