"""Entry details, charging place and cost of charges sent by the charging log."""
from datetime import timedelta

from homeassistant.data_entry_flow import FlowResultType

from .test_charging_log import (
    EV,
    METER,
    OPTIONS,
    TANK_FUELINGS,
    car_states,
    charge,
    drive_off,
    mock_ev_api,
    open_page,
    posts,
    setup_ev,
)

TRACKER = "device_tracker.mg_s6"
CLIMATE = "climate.mg_s6"
TYRES = "input_select.tyres"


async def sent(hass, aioclient_mock, freezer, options, tank_fuelings=None, before_charge=None, vehicle=None,
               **charge_args):
    """Set up with these options, charge, drive off, and return what was sent."""
    mock_ev_api(aioclient_mock, tank_fuelings=tank_fuelings, vehicle=vehicle)
    car_states(hass)
    await setup_ev(hass, options={**OPTIONS, **options})
    if before_charge:
        await before_charge()
    await charge(hass, freezer, **charge_args)
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    return params


# --- options pages -----------------------------------------------------------------------------


async def test_pages_save_only_their_own_options(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    entry = await setup_ev(hass, options={**OPTIONS, "note": "Old note", "tires": "wintertires"})

    result = await open_page(hass, entry, "details")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "tires": "summertires", "driving_style": "none", "streets": ["city"],
    })
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    # The cleared note is gone, the new choices are in, the charging log page is untouched
    assert "note" not in entry.options
    assert entry.options["tires"] == "summertires"
    assert entry.options["streets"] == ["city"]
    assert entry.options["energy_meter"] == METER


async def test_cost_page_checks_what_the_choice_needs(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    entry = await setup_ev(hass, options={**OPTIONS})
    for mode, field, error in (
        ("fixed", "price_per_kwh", "price_required"),
        ("price_entity", "price_entity_id", "entity_required"),
        ("cost_entity", "cost_entity_id", "entity_required"),
    ):
        result = await open_page(hass, entry, "cost")
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"cost_mode": mode})
        assert result["errors"] == {field: error}


async def test_place_page(hass, aioclient_mock):
    mock_ev_api(aioclient_mock)
    hass.config.country = "GB"
    entry = await setup_ev(hass, options={**OPTIONS})
    result = await open_page(hass, entry, "place")
    # Home Assistant's own country is suggested
    [country] = [key for key in result["data_schema"].schema if key == "home_country"]
    assert country.description == {"suggested_value": "GB"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "location_tracker": TRACKER, "home_station": "Ohme", "home_location": "Home", "send_position": False,
    })
    assert result["type"] is FlowResultType.CREATE_ENTRY


# --- entry details -----------------------------------------------------------------------------


async def test_nothing_extra_is_sent_by_default(hass, aioclient_mock, freezer):
    params = await sent(hass, aioclient_mock, freezer, {})
    for field in ("note", "attributes", "streets", "price", "position", "stationname", "location", "country"):
        assert field not in params


async def test_fixed_details(hass, aioclient_mock, freezer):
    params = await sent(hass, aioclient_mock, freezer, {
        "note": "  Home charge (HA)  ", "tires": "wintertires", "driving_style": "normal",
        "streets": ["land", "city"],
    })
    assert params["note"] == "Home charge (HA)"
    assert params["attributes"] == "wintertires,normal"
    assert params["streets"] == "city,land"


async def test_details_from_entities_win_over_fixed_ones(hass, aioclient_mock, freezer):
    hass.states.async_set(TYRES, "Winter")
    hass.states.async_set("input_select.style", "Sport")
    hass.states.async_set("sensor.roads", "motorway, city")
    params = await sent(hass, aioclient_mock, freezer, {
        "tires": "summertires", "tires_entity": TYRES, "driving_style_entity": "input_select.style",
        "streets": ["land"], "streets_entity": "sensor.roads",
    })
    assert params["attributes"] == "wintertires,fast"
    assert params["streets"] == "autobahn,city"


async def test_unreadable_entity_falls_back_to_the_fixed_choice(hass, aioclient_mock, freezer):
    hass.states.async_set(TYRES, "unavailable")
    params = await sent(hass, aioclient_mock, freezer, {"tires": "summertires", "tires_entity": TYRES})
    assert params["attributes"] == "summertires"


async def test_extras_used_since_the_last_charge(hass, aioclient_mock, freezer):
    """A/C ran on the drive before the charge, so it's ticked; the next entry starts afresh."""
    hass.states.async_set(CLIMATE, "off")
    hass.states.async_set("input_boolean.trailer", "off")

    async def drive_with_ac():
        hass.states.async_set(CLIMATE, "cool")
        await hass.async_block_till_done()
        hass.states.async_set(CLIMATE, "off")
        await hass.async_block_till_done()

    params = await sent(hass, aioclient_mock, freezer, {
        "ac_entity": CLIMATE, "trailer_entity": "input_boolean.trailer",
    }, before_charge=drive_with_ac)
    assert params["attributes"] == "ac"

    await charge(hass, freezer, start_meter=510.0, battery="90")
    await drive_off(hass, freezer, odometer="10050")
    assert "attributes" not in posts(aioclient_mock)[1][2]


async def test_trip_computer_converted_to_the_vehicles_units(hass, aioclient_mock, freezer):
    """Spritmonitor stores these as given. The vehicle counts miles, but its trip computer is in
    kWh/100 km, so the speed goes in km/h like the trip computer, not mph."""
    hass.states.async_set("sensor.mg_efficiency", "3.5", {"unit_of_measurement": "mi/kWh"})
    hass.states.async_set("sensor.mg_speed", "48.3", {"unit_of_measurement": "km/h"})
    hass.states.async_set("sensor.mg_used", "4200", {"unit_of_measurement": "Wh"})
    params = await sent(hass, aioclient_mock, freezer, {
        "bc_consumption_entity": "sensor.mg_efficiency", "bc_speed_entity": "sensor.mg_speed",
        "bc_quantity_entity": "sensor.mg_used",
    }, vehicle={**EV, "bcconsumptionunit": "kWh/100km", "tripunit": "mi"}, tank_fuelings=[
        {"odometer": 6_000, "fuelsortid": 19, "tankid": 1}])
    assert params["bc_consumption"] == 17.75
    assert params["bc_speed"] == 48.3
    assert params["bc_quantity"] == 4.2


async def test_trip_computer_in_an_unconvertible_unit_is_not_sent(hass, aioclient_mock, freezer):
    hass.states.async_set("sensor.mg_consumption", "6.1", {"unit_of_measurement": "L/100km"})
    params = await sent(hass, aioclient_mock, freezer, {"bc_consumption_entity": "sensor.mg_consumption"},
                        vehicle={**EV, "bcconsumptionunit": "kWh/100km"})
    assert "bc_consumption" not in params


async def test_trip_computer_values(hass, aioclient_mock, freezer):
    hass.states.async_set("sensor.mg_consumption", "17.4")
    hass.states.async_set("sensor.mg_speed", "unavailable")
    params = await sent(hass, aioclient_mock, freezer, {
        "bc_consumption_entity": "sensor.mg_consumption", "bc_speed_entity": "sensor.mg_speed",
    })
    assert params["bc_consumption"] == 17.4
    assert "bc_speed" not in params


async def test_charging_time_and_power(hass, aioclient_mock, freezer):
    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass)
    for minutes, kwh in ((180, "502.0"), (30, "505.5"), (30, "509.0")):
        freezer.tick(timedelta(minutes=minutes))
        hass.states.async_set(METER, kwh, {"unit_of_measurement": "kWh"})
        await hass.async_block_till_done()
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    # 7 kWh in the hour between readings: 7 kW, so the 9 kWh charge took about 77 minutes
    assert params["charging_power"] == 7.0
    assert params["charging_duration"] == 77


# --- place -------------------------------------------------------------------------------------


async def test_home_details_at_home(hass, aioclient_mock, freezer):
    hass.states.async_set(TRACKER, "home", {"latitude": 51.15, "longitude": 0.87})
    params = await sent(hass, aioclient_mock, freezer, {
        "location_tracker": TRACKER, "home_station": "Ohme", "home_location": "Home", "home_country": "GB",
    })
    # Spritmonitor's numeric id for GB; a letter code would be ignored
    assert (params["stationname"], params["location"], params["country"]) == ("Ohme", "Home", 12)
    assert "position" not in params  # off unless chosen


async def test_position_when_chosen(hass, aioclient_mock, freezer):
    hass.states.async_set(TRACKER, "home", {"latitude": 51.1465, "longitude": 0.8750})
    params = await sent(hass, aioclient_mock, freezer, {"location_tracker": TRACKER, "send_position": True})
    assert params["position"] == "51.146500,0.875000"


async def test_home_without_a_tracker_uses_home_coordinates(hass, aioclient_mock, freezer):
    hass.config.latitude, hass.config.longitude = 51.15, 0.87
    params = await sent(hass, aioclient_mock, freezer, {"home_station": "Ohme", "send_position": True})
    assert params["stationname"] == "Ohme"
    assert params["position"] == "51.150000,0.870000"


async def test_away_charge_gets_the_zone_name(hass, aioclient_mock, freezer):
    """The place is what the tracker said when the charge started, not after driving off."""
    hass.states.async_set(TRACKER, "Work", {"latitude": 51.5, "longitude": -0.1})
    params = await sent(hass, aioclient_mock, freezer, {
        "location_tracker": TRACKER, "home_station": "Ohme", "home_location": "Home",
    })
    assert params["location"] == "Work"
    assert "stationname" not in params


# --- cost --------------------------------------------------------------------------------------


async def test_fixed_price(hass, aioclient_mock, freezer):
    params = await sent(hass, aioclient_mock, freezer, {"cost_mode": "fixed", "price_per_kwh": 0.07},
                        tank_fuelings=[{**TANK_FUELINGS[0], "currencyid": 3}])
    assert (params["price"], params["pricetype"], params["currencyid"]) == (0.7, 0, 3)


async def test_no_currency_without_earlier_charges(hass, aioclient_mock, freezer):
    """Spritmonitor then uses the currency of the user's account."""
    params = await sent(hass, aioclient_mock, freezer, {"cost_mode": "fixed", "price_per_kwh": 0.07})
    assert params["price"] == 0.7
    assert "currencyid" not in params


async def test_price_from_a_tariff_sensor(hass, aioclient_mock, freezer):
    """The rate changes halfway: each half is costed at its own rate."""
    rate = "sensor.octopus_current_rate"
    hass.states.async_set(rate, "0.07", {"unit_of_measurement": "GBP/kWh"})

    mock_ev_api(aioclient_mock)
    car_states(hass)
    await setup_ev(hass, options={**OPTIONS, "cost_mode": "price_entity", "price_entity_id": rate})
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(METER, "505.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    hass.states.async_set(rate, "0.30", {"unit_of_measurement": "GBP/kWh"})
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(METER, "510.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["price"] == 1.85


async def test_cost_from_a_cost_sensor(hass, aioclient_mock, freezer):
    cost = "sensor.ohme_session_cost"
    hass.states.async_set(cost, "0.00")

    async def session_cost():
        freezer.tick(timedelta(minutes=30))
        hass.states.async_set(METER, "502.0", {"unit_of_measurement": "kWh"})
        await hass.async_block_till_done()
        hass.states.async_set(cost, "0.84")
        await hass.async_block_till_done()

    params = await sent(hass, aioclient_mock, freezer, {"cost_mode": "cost_entity", "cost_entity_id": cost},
                        before_charge=session_cost)
    assert params["price"] == 0.84


async def test_home_tariff_not_applied_to_a_public_charge(hass, aioclient_mock, freezer):
    car_energy = "sensor.car_last_charge_energy"
    mock_ev_api(aioclient_mock)
    car_states(hass)
    hass.states.async_set(car_energy, "30.0", {"unit_of_measurement": "kWh"})
    options = {**OPTIONS, "vehicle_energy": car_energy, "cost_mode": "fixed", "price_per_kwh": 0.07}
    await setup_ev(hass, options=options)
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.car_battery", "75", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    hass.states.async_set(car_energy, "25.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["charge_info"] == "source_vehicle"
    assert "price" not in params
    assert "charging_duration" not in params


async def test_country_spritmonitor_does_not_know_is_not_sent(hass, aioclient_mock, freezer):
    params = await sent(hass, aioclient_mock, freezer, {"home_station": "Ohme", "home_country": "JP"})
    assert "country" not in params


async def test_trip_computer_speed_in_mph_for_a_mi_per_kwh_trip_computer(hass, aioclient_mock, freezer):
    """Review of #43: a vehicle that counts km but has a trip computer in mi/kWh gets mph."""
    hass.states.async_set("sensor.mg_speed", "48.3", {"unit_of_measurement": "km/h"})
    params = await sent(hass, aioclient_mock, freezer, {"bc_speed_entity": "sensor.mg_speed"},
                        vehicle={**EV, "bcconsumptionunit": "mi/kWh", "tripunit": "km"})
    assert params["bc_speed"] == 30.0


async def _car_measured_charge(hass, aioclient_mock, freezer, zone, options):
    """A charge only the car measured (no wallbox meter), with the tracker in the given zone."""
    car_energy = "sensor.car_last_charge_energy"
    mock_ev_api(aioclient_mock)
    car_states(hass)
    hass.states.async_set(car_energy, "30.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set(TRACKER, zone, {"latitude": 51.15, "longitude": 0.87})
    all_options = {**OPTIONS, "vehicle_energy": car_energy, "location_tracker": TRACKER, **options}
    del all_options["energy_meter"]
    await setup_ev(hass, options=all_options)
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.car_battery", "75", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    hass.states.async_set(car_energy, "25.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    await drive_off(hass, freezer)
    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["charge_info"] == "source_vehicle"
    return params


async def test_home_tariff_applies_to_a_car_measured_charge_at_home(hass, aioclient_mock, freezer):
    """E.g. the wallbox is offline or has no meter: the tracker says home, so it's the home tariff."""
    params = await _car_measured_charge(hass, aioclient_mock, freezer, "home",
                                        {"cost_mode": "fixed", "price_per_kwh": 0.07})
    assert params["price"] == 1.75


async def test_price_sensor_applies_to_a_car_measured_charge_at_home(hass, aioclient_mock, freezer):
    rate = "input_number.octopus_electric_now"
    hass.states.async_set(rate, "0.0703", {"unit_of_measurement": "GBP/kWh"})
    params = await _car_measured_charge(hass, aioclient_mock, freezer, "home",
                                        {"cost_mode": "price_entity", "price_entity_id": rate})
    assert params["price"] == 1.76  # 25 kWh x 0.0703


async def test_home_tariff_not_applied_away_from_home(hass, aioclient_mock, freezer):
    params = await _car_measured_charge(hass, aioclient_mock, freezer, "Work",
                                        {"cost_mode": "fixed", "price_per_kwh": 0.07})
    assert "price" not in params
