"""Matching entity states to Spritmonitor's tyres, driving style and roads, and charge costs."""
from datetime import datetime, timedelta

import pytest

from custom_components.spritmonitor.charging import ChargeTracker
from custom_components.spritmonitor.entry_fields import is_on, map_driving_style, map_streets, map_tires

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
