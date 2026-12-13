"""Matching entity states to Spritmonitor's tyres, driving style and roads, and charge costs."""
from datetime import datetime, timedelta

import pytest

from custom_components.spritmonitor.charging import ChargeTracker
from custom_components.spritmonitor.entry_fields import (
    COUNTRY_IDS,
    NOT_CONVERTIBLE,
    convert_consumption,
    convert_quantity,
    convert_speed,
    speed_unit,
    is_on,
    map_driving_style,
    map_streets,
    map_tires,
)

T0 = datetime(2026, 12, 1, 18, 0)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


@pytest.mark.parametrize(("state", "expected"), [
    ("wintertires", "wintertires"), ("Winter", "wintertires"), ("winter tyres", "wintertires"),
    ("Summer", "summertires"), ("Sommerreifen", "summertires"), ("All season", "allyeartires"),
    ("all_year", "allyeartires"), ("Ganzjahresreifen", "allyeartires"), ("unknown", None), (None, None),
])
def test_tires(state, expected):
    assert map_tires(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ("Eco", "slow"), ("slow", "slow"), ("Normal", "normal"), ("Comfort", "normal"),
    ("Sport", "fast"), ("sport+", "fast"), ("unavailable", None),
])
def test_driving_style(state, expected):
    assert map_driving_style(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ("motorway, city", ["autobahn", "city"]), ("city and country", ["city", "land"]),
    ("autobahn,land", ["autobahn", "land"]), (["land", "city"], ["city", "land"]),
    ("Autobahn / Stadt / Landstraße", ["autobahn", "city", "land"]), ("", []), (None, []),
])
def test_streets(state, expected):
    assert map_streets(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ("on", True), ("heat", True), ("cool", True), ("heat_cool", True),
    ("off", False), ("idle", False), ("unavailable", False), (None, False),
])
def test_is_on(state, expected):
    assert is_on(state) is expected


def tracker():
    car = ChargeTracker(seed="entry")
    car.update_odometer(10_000, at(-60))
    car.update_meter(100.0, at(-60))
    return car


def test_cost_at_the_price_of_the_moment():
    """A charge across off-peak (7p) and peak (30p) costs what each kWh cost when it went in."""
    car = tracker()
    car.update_price(0.07, at(0))
    car.update_meter(105.0, at(60))
    car.update_price(0.30, at(61))
    car.update_meter(110.0, at(120))
    [charge] = car.update_odometer(10_030, at(600))
    assert charge.priced_cost == 1.85  # 5 x 0.07 + 5 x 0.30


def test_energy_before_the_price_is_known_gets_the_average_price():
    car = tracker()
    car.update_meter(105.0, at(60))  # no price yet
    car.update_price(0.10, at(61))
    car.update_meter(110.0, at(120))
    [charge] = car.update_odometer(10_030, at(600))
    assert charge.priced_cost == 1.0


def test_cost_sensor_sessions_are_added_up():
    car = tracker()
    car.update_cost_meter(0.0, at(0))
    car.update_meter(105.0, at(60))
    car.update_cost_meter(1.20, at(60))
    car.update_cost_meter(0.0, at(70))  # next session starts from zero
    car.update_cost_meter(0.45, at(180))
    [charge] = car.update_odometer(10_030, at(600))
    assert charge.metered_cost == 1.65


def test_cost_sensor_ignored_without_a_charge():
    car = tracker()
    car.update_cost_meter(0.0, at(0))
    car.update_cost_meter(3.0, at(10))
    assert car.open is None


def test_charging_time_and_power_leave_out_pauses():
    car = tracker()
    for minutes, kwh in ((10, 101.0), (20, 102.0), (30, 103.0), (200, 104.0), (210, 105.0)):
        car.update_meter(kwh, at(minutes))
    [charge] = car.update_odometer(10_030, at(600))
    # 3 kWh metered over 30 minutes between readings (the 170-minute pause isn't counted): 6 kW.
    # The first kWh of each session has no known start, so the duration comes from that power.
    assert charge.charging_power == 6.0
    assert charge.charging_minutes == 50


@pytest.mark.parametrize(("value", "unit", "vehicle_unit", "expected"), [
    (17.5, "kWh/100km", "kWh/100km", 17.5),
    (3.5, "mi/kWh", "kWh/100km", 17.75),
    (17.75, "kWh/100km", "mi/kWh", 3.5),
    (160, "Wh/km", "km/kWh", 6.25),
    (250, "Wh/mi", "kWh/100km", 15.53),
    (6.25, "km/kWh", "kWh/100km", 16.0),
    (5.0, "l/100km", "km/l", 20.0),
    (17.5, None, "kWh/100km", 17.5),  # no sensor unit: as it is
    (17.5, "kWh/100km", None, 17.5),  # vehicle's unit unknown: as it is
    (6.1, "l/100km", "kWh/100km", NOT_CONVERTIBLE),  # fuel against electricity
    (4.0, "furlongs", "kWh/100km", NOT_CONVERTIBLE),
])
def test_consumption_units(value, unit, vehicle_unit, expected):
    assert convert_consumption(value, unit, vehicle_unit) == expected


@pytest.mark.parametrize(("value", "unit", "target", "expected"), [
    (48.3, "km/h", "mph", 30.0), (30.0, "mph", "km/h", 48.3), (50.0, "km/h", "km/h", 50.0),
    (50.0, None, "mph", 50.0), (50.0, "km/h", None, 50.0), (50.0, "m/s", "km/h", NOT_CONVERTIBLE),
])
def test_speed_units(value, unit, target, expected):
    assert convert_speed(value, unit, target) == expected


@pytest.mark.parametrize(("consumption", "distance", "expected"), [
    # Review of #43: the speed follows the trip computer's consumption unit, not the vehicle's
    ("mi/kWh", "km", "mph"), ("MPG (US)", "km", "mph"), ("MPG (Imp)", "km", "mph"), ("mi/kg", "km", "mph"),
    ("kWh/100km", "mi", "km/h"), ("km/kWh", "mi", "km/h"), ("l/100km", "mi", "km/h"), ("km/l", "mi", "km/h"),
    ("kg/100km", "mi", "km/h"), ("km/kg", "mi", "km/h"),
    # Only without a consumption unit does the vehicle's distance unit decide
    ("", "mi", "mph"), (None, "km", "km/h"), (None, None, None),
])
def test_speed_unit_follows_the_trip_computer(consumption, distance, expected):
    assert speed_unit(consumption, distance) == expected


def test_gas_consumption_units():
    assert convert_consumption(5.0, "kg/100km", "km/kg") == 20.0
    assert convert_consumption(20.0, "km/kg", "mi/kg") == 12.43
    assert convert_consumption(5.0, "kg/100km", "kWh/100km") is NOT_CONVERTIBLE


def test_quantity_units():
    assert convert_quantity(4200, "Wh") == 4.2
    assert convert_quantity(4.2, "kWh") == 4.2
    assert convert_quantity(6.0, "L") == 6.0


def test_country_ids_match_spritmonitor():
    """API 1.2.1: 43 ids, 1 = D (Germany) to 43 = AUS, each once."""
    assert sorted(COUNTRY_IDS.values()) == list(range(1, 44))
    assert (COUNTRY_IDS["DE"], COUNTRY_IDS["GB"], COUNTRY_IDS["AU"]) == (1, 12, 43)


def test_car_measured_charge_priced_when_the_battery_rose():
    """Without a meter, the battery's rises show when the car charged: plugged in at the peak
    rate (30p) but charged in the cheap slot (7p), the charge costs the slot's rate."""
    car = ChargeTracker(seed="entry")
    car.update_odometer(10_000, at(-60))
    car.update_vehicle_energy(30.0, at(-60))
    car.update_battery(40, at(-60))
    car.update_price(0.30, at(0))  # plugged in at 17:00, peak
    car.update_price(0.07, at(390))  # cheap slot from 23:30
    for minutes, level in ((400, 50), (450, 60), (500, 70)):
        car.update_battery(level, at(minutes))
    car.update_vehicle_energy(21.0, at(510))
    [charge] = car.update_odometer(10_030, at(900))
    assert charge.source == "vehicle"
    assert charge.priced_cost == 1.47  # 21 kWh x 0.07


def test_car_measured_charge_across_two_rates():
    car = ChargeTracker(seed="entry")
    car.update_odometer(10_000, at(-60))
    car.update_vehicle_energy(30.0, at(-60))
    car.update_battery(40, at(-60))
    car.update_price(0.07, at(0))
    car.update_battery(50, at(60))  # 10 points at 7p
    car.update_price(0.30, at(61))
    car.update_battery(60, at(120))  # 10 points at 30p
    car.update_vehicle_energy(14.0, at(125))
    [charge] = car.update_odometer(10_030, at(900))
    assert charge.priced_cost == 2.59  # 14 kWh at the 18.5p average


def test_car_measured_charge_without_a_price():
    car = ChargeTracker(seed="entry")
    car.update_odometer(10_000, at(-60))
    car.update_vehicle_energy(30.0, at(-60))
    car.update_battery(40, at(-60))
    car.update_battery(60, at(60))
    car.update_vehicle_energy(14.0, at(65))
    [charge] = car.update_odometer(10_030, at(900))
    assert charge.priced_cost is None
