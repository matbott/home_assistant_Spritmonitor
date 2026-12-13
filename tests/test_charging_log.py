"""The charging log in Home Assistant: options, sending, log-only mode, retries and restarts."""
from datetime import timedelta
import re

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.spritmonitor.const import (
    API_BASE_URL,
    API_FUELSORTS_URL,
    API_TANK_FUELINGS_URL_TPL,
    API_TANKS_URL_TPL,
    DOMAIN,
    EVENT_CHARGE_LOGGED,
)

from .conftest import ENTRY_DATA, VEHICLE, VEHICLE_ID, mock_api

EV = {**VEHICLE, "make": "MG", "model": "S6", "maintank": 1, "maintanktype": 5,
      "consumptionunit": "kWh/100km", "quantityunit": "kWh"}
TANKS = [{"id": 1, "fuelsorttype": 5, "quantityunittype": 3, "name": "Electricity"}]
TANK_FUELINGS = [
    {"id": 7, "type": "notfull", "date": "20.11.2026", "odometer": 9_800, "trip": 210, "quantity": 30,
     "fuelsortid": 24, "tankid": 1},
]
FUELSORTS = [{"id": 7, "type": 2, "name": "Super"}, {"id": 19, "type": 5, "name": "Strom"}]
POST_URL = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/1/fueling.json"

METER = "sensor.wallbox_energy"
ODOMETER = "sensor.car_odometer"
BATTERY = "sensor.car_battery"
PLUG = "binary_sensor.car_plug"

OPTIONS = {
    "charging_log": "send",
    "energy_meter": METER,
    "odometer": ODOMETER,
    "battery_level": BATTERY,
    "plug": PLUG,
    "min_kwh": 0.5,
}


def mock_ev_api(aioclient_mock, tank_fuelings=None, post=None, vehicle=None):
    mock_api(
        aioclient_mock,
        vehicles=[vehicle or EV],
        fuelings=[],
        extra={
            API_TANKS_URL_TPL.format(vehicle_id=VEHICLE_ID): TANKS,
            API_FUELSORTS_URL: FUELSORTS,
            API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=1): (
                TANK_FUELINGS if tank_fuelings is None else tank_fuelings
            ),
        },
    )
    aioclient_mock.post(POST_URL, **(post or {"json": {"id": 65912345}}))


def car_states(hass, odometer="10000", meter="500.0", battery="40", plug="on", odometer_unit="km"):
    hass.states.async_set(ODOMETER, odometer, {"unit_of_measurement": odometer_unit})
    hass.states.async_set(METER, meter, {"unit_of_measurement": "kWh", "device_class": "energy"})
    hass.states.async_set(BATTERY, battery, {"unit_of_measurement": "%", "device_class": "battery"})
    hass.states.async_set(PLUG, plug)


async def setup_ev(hass, options=None, vehicle_type="electric"):
    entry = MockConfigEntry(
        domain=DOMAIN, title="MG S6", unique_id=f"spritmonitor_{VEHICLE_ID}",
        data={**ENTRY_DATA, "vehicle_type": vehicle_type},
        options=OPTIONS if options is None else options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def charge(hass, freezer, kwh=10.0, battery="80", start_meter=500.0):
    """Charge the parked car: the meter rises over two hours."""
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(METER, str(start_meter + kwh / 2), {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(METER, str(start_meter + kwh), {"unit_of_measurement": "kWh"})
    hass.states.async_set(BATTERY, battery, {"unit_of_measurement": "%"})
    await hass.async_block_till_done()


async def drive_off(hass, freezer, odometer="10025"):
    freezer.tick(timedelta(hours=10))
    hass.states.async_set(ODOMETER, odometer, {"unit_of_measurement": "km"})
    await hass.async_block_till_done()


async def open_page(hass, entry, page):
    """Open one page of the vehicle's options through the menu."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": page})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == page
    return result


def log_sensor(hass):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"spritmonitor_{VEHICLE_ID}_charging_log")
    assert entity_id, "charging log sensor was not created"
    return hass.states.get(entity_id)


def posts(aioclient_mock):
    return [call for call in aioclient_mock.mock_calls if call[0] == "POST"]


# --- options -----------------------------------------------------------------------------------


async def test_options_flow_turns_the_log_on(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass, options={})
    assert entry.runtime_data.charging_log is None

    result = await open_page(hass, entry, "charging_log")

    # Turning it on needs the odometer and an energy source
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"charging_log": "send", "battery_level": BATTERY, "min_kwh": 0.5}
    )
    assert result["errors"] == {"odometer": "odometer_required", "base": "energy_required"}

    result = await hass.config_entries.options.async_configure(result["flow_id"], OPTIONS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    # Saving reloads the vehicle with the log running
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.charging_log is not None
    assert log_sensor(hass).state == "idle"


async def test_off_needs_nothing(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    entry = await setup_ev(hass, options={})
    result = await open_page(hass, entry, "charging_log")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"charging_log": "off", "min_kwh": 0.5})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_no_options_for_combustion_vehicles(hass, aioclient_mock):
    mock_api(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="x")
    entry.add_to_hass(hass)
    from custom_components.spritmonitor.config_flow import SpritmonitorConfigFlow

    assert not SpritmonitorConfigFlow.async_supports_options_flow(entry)


async def test_no_log_and_no_sensor_when_off(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    await setup_ev(hass, options={"charging_log": "off"})
    assert not er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"spritmonitor_{VEHICLE_ID}_charging_log")


# --- sending -----------------------------------------------------------------------------------


async def test_charge_is_sent_once_the_car_drives_off(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    events = []
    hass.bus.async_listen(EVENT_CHARGE_LOGGED, events.append)
    await setup_ev(hass)

    await charge(hass, freezer)
    assert log_sensor(hass).state == "charge_open"
    assert log_sensor(hass).attributes["open_charge"]["energy_kwh"] == 10.0
    assert posts(aioclient_mock) == []

    await drive_off(hass, freezer)
    [(_, url, params, _)] = posts(aioclient_mock)
    assert str(url) == POST_URL
    assert params["odometer"] == 10_000
    # Review of #45: no trip, Spritmonitor works it out from the odometer and the entry before it
    assert "trip" not in params
    assert params["quantity"] == 10.0
    assert params["type"] == "notfull"
    assert params["percent"] == 80
    assert params["fuelsortid"] == 24  # same fuel sort as the previous charge
    assert params["quantityunitid"] == 5
    assert params["charge_info"] == "ac,source_wallbox"
    assert re.fullmatch(r"[0-9a-f]{32}", params["clientid"])
    assert params["date"] == dt_util.as_local(dt_util.utcnow() - timedelta(hours=10)).strftime("%d.%m.%Y")

    state = log_sensor(hass)
    assert state.state == "idle"
    assert state.attributes["last_charge"]["result"] == "sent"
    assert state.attributes["last_charge"]["spritmonitor_id"] == 65912345
    assert [e.data["result"] for e in events] == ["sent"]


async def test_full_charge_and_first_entry(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, tank_fuelings=[])
    car_states(hass)
    await setup_ev(hass)
    await charge(hass, freezer, battery="100")
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    # The tank's first entry; Spritmonitor needs it as the starting point
    assert params["type"] == "first" and "trip" not in params
    assert params["fuelsortid"] == 19


async def test_full_charge(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass)
    await charge(hass, freezer, battery="99")
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    # Spritmonitor turns "full" with a level below 100 % into a partial entry
    assert (params["type"], params["percent"]) == ("full", 100)


async def test_odometer_converted_to_the_vehicles_unit(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, vehicle={**EV, "tripunit": "mi"}, tank_fuelings=[
        {**TANK_FUELINGS[0], "odometer": 6_000}])
    car_states(hass)  # the car reports km
    await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["odometer"] == 6214  # 10,000 km
    assert "trip" not in params


async def test_small_charge_is_not_sent(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass)
    await charge(hass, freezer, kwh=0.3, battery="40")
    await drive_off(hass, freezer)
    assert posts(aioclient_mock) == []
    last = log_sensor(hass).attributes["last_charge"]
    assert (last["result"], last["reason"]) == ("skipped", "below_minimum")


async def test_log_only_sends_nothing(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass, options={**OPTIONS, "charging_log": "log_only"})
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    assert posts(aioclient_mock) == []

    last = log_sensor(hass).attributes["last_charge"]
    assert last["result"] == "logged_only"
    assert last["would_send"]["quantity"] == 10.0
    assert last["would_send"]["odometer"] == 10_000 and "trip" not in last["would_send"]


async def test_charge_is_not_logged_while_another_car_is_plugged_in(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass, plug="off")
    await setup_ev(hass)
    await charge(hass, freezer)
    assert log_sensor(hass).state == "idle"


# --- failures ----------------------------------------------------------------------------------


async def test_failed_send_is_retried_and_reported(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, post={"status": 500, "text": "Server error"})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    assert log_sensor(hass).state == "retrying"
    issue_id = f"charging_log_failing_{entry.entry_id}"

    for minutes in (5, 15):
        freezer.tick(timedelta(minutes=minutes))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(posts(aioclient_mock)) == 3
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

    # Spritmonitor is back: the next retry stores it and clears the issue
    aioclient_mock.clear_requests()
    mock_ev_api(aioclient_mock)
    freezer.tick(timedelta(minutes=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["quantity"] == 10.0
    assert log_sensor(hass).state == "idle"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_connection_error_is_retried(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, post={"exc": TimeoutError()})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    assert entry.runtime_data.charging_log.pending


async def test_rejected_charge_is_reported_not_retried(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, post={"json": {"errors": 1, "errormessages": {"quantity": "Value is invalid"}}})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)

    assert len(posts(aioclient_mock)) == 1
    assert log_sensor(hass).state == "idle"
    last = log_sensor(hass).attributes["last_charge"]
    assert (last["result"], last["reason"]) == ("rejected", "quantity: Value is invalid")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"charging_log_rejected_{entry.entry_id}")
    assert issue.translation_placeholders["reason"] == "quantity: Value is invalid"


async def test_refused_token_asks_for_a_new_one_and_keeps_the_charge(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, post={"status": 403, "json": {"message": "Invalid application identifier"}})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)

    assert any(flow["context"]["source"] == "reauth" for flow in hass.config_entries.flow.async_progress())
    assert len(entry.runtime_data.charging_log.pending) == 1


# --- restarts ----------------------------------------------------------------------------------


async def test_open_charge_survives_a_restart_and_is_sent_once(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    clientid = entry.runtime_data.charging_log.tracker.open.clientid

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert log_sensor(hass).state == "charge_open"

    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["clientid"] == clientid
    assert params["quantity"] == 10.0

    # A confirmed charge is never sent again
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(posts(aioclient_mock)) == 1


async def test_unsent_charge_is_sent_after_a_restart(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock, post={"status": 502, "text": "Bad gateway"})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)

    aioclient_mock.clear_requests()
    mock_ev_api(aioclient_mock)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(posts(aioclient_mock)) == 1
    assert entry.runtime_data.charging_log.pending == []


async def test_readings_wait_for_the_odometer(hass, aioclient_mock, freezer):
    """The car integration may start after this one; energy waits for a known position."""
    mock_ev_api(aioclient_mock)
    car_states(hass, odometer="unavailable")
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    assert entry.runtime_data.charging_log.tracker.open is None

    hass.states.async_set(ODOMETER, "10000", {"unit_of_measurement": "km"})
    await hass.async_block_till_done()
    assert entry.runtime_data.charging_log.tracker.open.energy_kwh == 10.0


async def test_charges_missed_while_offline_are_not_summed(hass, aioclient_mock, freezer):
    """Issue #38: while Home Assistant was offline the car drove 1,400 km and charged; that
    energy can't be told apart from the drive, so it isn't sent as one huge charge."""
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)

    freezer.tick(timedelta(days=5))
    # On restart the wallbox reports before the car does
    hass.states.async_set(ODOMETER, "unavailable")
    hass.states.async_set(METER, "720.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(ODOMETER, "11400", {"unit_of_measurement": "km"})
    await hass.async_block_till_done()

    assert entry.runtime_data.charging_log.tracker.open is None
    await drive_off(hass, freezer, odometer="11450")
    assert posts(aioclient_mock) == []


async def test_wh_meter_is_converted(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    hass.states.async_set(METER, "500000", {"unit_of_measurement": "Wh"})
    await setup_ev(hass)
    freezer.tick(timedelta(hours=2))
    hass.states.async_set(METER, "507500", {"unit_of_measurement": "Wh"})
    await hass.async_block_till_done()
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["quantity"] == 7.5


@pytest.mark.parametrize("vehicle_type", ["phev"])
async def test_phev_charges_go_to_the_electricity_tank(hass, aioclient_mock, freezer, vehicle_type):
    phev_tanks = [{"id": 1, "fuelsorttype": 2}, {"id": 2, "fuelsorttype": 5}]
    mock_api(aioclient_mock, vehicles=[{**EV, "maintank": 1}], fuelings=[], extra={
        API_TANKS_URL_TPL.format(vehicle_id=VEHICLE_ID): phev_tanks,
        API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=2): TANK_FUELINGS,
    })
    phev_post = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/2/fueling.json"
    aioclient_mock.post(phev_post, json={"id": 1})
    car_states(hass)
    await setup_ev(hass, vehicle_type=vehicle_type)
    await charge(hass, freezer, kwh=8.0)
    await drive_off(hass, freezer)
    [(_, url, _, _)] = posts(aioclient_mock)
    assert str(url) == phev_post


async def test_public_charge_uses_the_cars_own_figure(hass, aioclient_mock, freezer):
    """No wallbox reading: the car's energy of the last charge is sent, marked as measured by the car."""
    mock_ev_api(aioclient_mock)
    car_energy = "sensor.car_last_charge_energy"
    car_states(hass)
    hass.states.async_set(car_energy, "30.1", {"unit_of_measurement": "kWh"})
    options = {**OPTIONS, "vehicle_energy": car_energy}
    del options["energy_meter"], options["plug"]
    await setup_ev(hass, options=options)

    freezer.tick(timedelta(hours=1))
    hass.states.async_set(BATTERY, "75", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    hass.states.async_set(car_energy, "27.4", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    await drive_off(hass, freezer)

    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["quantity"] == 27.4
    assert params["charge_info"] == "source_vehicle"


async def test_log_only_preview_when_spritmonitor_is_unreachable(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass, options={**OPTIONS, "charging_log": "log_only"})
    aioclient_mock.clear_requests()
    aioclient_mock.get(API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=1), status=500)
    await charge(hass, freezer)
    await drive_off(hass, freezer)

    last = log_sensor(hass).attributes["last_charge"]
    assert last["result"] == "logged_only"
    assert last["energy_kwh"] == 10.0
    assert "HTTP 500" in last["reason"]


async def test_unsent_charges_are_kept_when_the_log_stops_sending(hass, aioclient_mock, freezer):
    """No silent changes: switching away from "send" keeps unsent charges and says so."""
    mock_ev_api(aioclient_mock, post={"status": 500, "text": "down"})
    car_states(hass)
    entry = await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    assert entry.runtime_data.charging_log.pending
    issue_id = f"charging_log_unsent_{entry.entry_id}"

    # Log only: kept, not sent, and a repair issue says how many are waiting
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "charging_log": "log_only"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.charging_log.pending) == 1
    assert log_sensor(hass).attributes["unsent_charges"] == 1
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id).translation_placeholders["count"] == "1"

    # Off: still kept, still reported
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "charging_log": "off"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

    # Back to send: it goes out and the issue clears
    aioclient_mock.clear_requests()
    mock_ev_api(aioclient_mock)
    hass.config_entries.async_update_entry(entry, options=OPTIONS)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(posts(aioclient_mock)) == 1
    assert entry.runtime_data.charging_log.pending == []
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_charges_while_the_log_was_off_are_not_logged_later(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass)
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "charging_log": "off"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    hass.states.async_set(METER, "530.0", {"unit_of_measurement": "kWh"})  # charged while off
    hass.config_entries.async_update_entry(entry, options=OPTIONS)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await drive_off(hass, freezer)
    assert posts(aioclient_mock) == []


async def test_skipped_charges_stay_visible(hass, aioclient_mock, freezer):
    """A charge that isn't sent is recorded, and doesn't push the previous ones out of sight."""
    mock_ev_api(aioclient_mock)
    car_states(hass)
    events = []
    hass.bus.async_listen(EVENT_CHARGE_LOGGED, events.append)
    await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    await charge(hass, freezer, kwh=0.3, start_meter=510.0, battery="80")
    await drive_off(hass, freezer, odometer="10050")

    recent = log_sensor(hass).attributes["recent_charges"]
    assert [(c["result"], c.get("reason")) for c in recent] == [("skipped", "below_minimum"), ("sent", None)]
    assert log_sensor(hass).attributes["last_charge"] == recent[0]
    assert [e.data["result"] for e in events] == ["sent", "skipped"]


async def test_battery_level_needed_without_a_meter(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    entry = await setup_ev(hass, options={})
    result = await open_page(hass, entry, "charging_log")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "charging_log": "send", "odometer": ODOMETER, "vehicle_energy": "sensor.car_last_charge_energy",
        "min_kwh": 0.5,
    })
    assert result["errors"] == {"battery_level": "battery_required"}


async def test_refused_token_while_reading_asks_for_a_new_one(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=1), status=401)
    await charge(hass, freezer)
    await drive_off(hass, freezer)

    assert any(flow["context"]["source"] == "reauth" for flow in hass.config_entries.flow.async_progress())
    assert len(entry.runtime_data.charging_log.pending) == 1
    assert posts(aioclient_mock) == []


async def test_ev_without_tank_list_uses_its_main_tank(hass, aioclient_mock, freezer):
    mock_api(aioclient_mock, vehicles=[{**EV, "maintank": 3}], fuelings=[], extra={
        API_TANKS_URL_TPL.format(vehicle_id=VEHICLE_ID): [],
        API_TANK_FUELINGS_URL_TPL.format(vehicle_id=VEHICLE_ID, tank_id=3): TANK_FUELINGS,
    })
    post_url = f"{API_BASE_URL}/vehicle/{VEHICLE_ID}/tank/3/fueling.json"
    aioclient_mock.post(post_url, json={"id": 2})
    car_states(hass)
    await setup_ev(hass)
    await charge(hass, freezer)
    await drive_off(hass, freezer)
    [(_, url, _, _)] = posts(aioclient_mock)
    assert str(url) == post_url
