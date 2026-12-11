"""Charge detection rules, including the real-world cases Spritmonitor reported in issue #38."""
from datetime import datetime, timedelta
import re

from custom_components.spritmonitor.charging import (
    SKIP_BELOW_MINIMUM,
    SKIP_NO_ENERGY,
    SOURCE_VEHICLE,
    SOURCE_WALLBOX,
    ChargeTracker,
    make_clientid,
)

T0 = datetime(2026, 12, 1, 18, 0)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def parked_car(odometer=10_000, meter=500.0, battery=40, has_plug=False, min_kwh=0.5):
    """A tracker that already knows where the car is and what the meter says."""
    tracker = ChargeTracker(seed="entry", min_kwh=min_kwh, has_plug=has_plug)
    tracker.update_odometer(odometer, at(-60))
    tracker.update_meter(meter, at(-60))
    tracker.update_battery(battery, at(-60))
    if has_plug:
        tracker.update_plug(False, at(-60))
    return tracker


def drive_off(tracker, distance=25, minutes=600):
    return tracker.update_odometer(tracker.odometer + distance, at(minutes))


def test_simple_home_charge():
    car = parked_car()
    car.update_meter(504.0, at(60))
    car.update_battery(60, at(60))
    car.update_meter(510.0, at(120))
    car.update_battery(80, at(120))
    assert car.open is not None

    [charge] = drive_off(car)
    assert charge.skip_reason is None
    assert charge.energy_kwh == 10.0
    assert charge.source == SOURCE_WALLBOX
    assert charge.odometer == 10_000  # where the car stood while charging, not after driving
    assert (charge.battery_start, charge.battery_end) == (40, 80)
    assert charge.start == at(60) and charge.end == at(120)
    assert re.fullmatch(r"[0-9a-f]{32}", charge.clientid)
    assert charge.clientid == make_clientid("entry", at(60))
    assert not charge.is_full
    assert car.open is None


def test_nothing_is_logged_until_the_car_moves():
    car = parked_car()
    car.update_meter(520.0, at(60))
    assert car.update_odometer(10_000, at(100)) == []
    assert car.update_odometer(10_000.4, at(110)) == []  # rounding noise is not driving
    assert car.open is not None


def test_full_charge():
    car = parked_car()
    car.update_meter(540.0, at(60))
    car.update_battery(100, at(200))
    [charge] = drive_off(car)
    assert charge.is_full


def test_interrupted_charge_is_one_entry():
    """Issue #38: 8.5 kWh, then 1.8 kWh at the same odometer 1 h 45 min later."""
    car = parked_car(has_plug=True)
    car.update_plug(True, at(0))
    car.update_meter(508.5, at(60))
    car.update_plug(False, at(70))  # unplugged...
    car.update_plug(True, at(170))  # ...and plugged back in without driving
    car.update_meter(510.3, at(175))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 10.3
    assert charge.end == at(175)


def test_short_second_part_is_merged():
    """Issue #38: 36.6 kWh, then 0.7 kWh 25 minutes later."""
    car = parked_car()
    car.update_meter(536.6, at(300))
    car.update_meter(537.3, at(325))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 37.3


def test_phev_top_ups_after_a_charge_join_it():
    """Issue #38: small 0.1-0.8 kWh entries a few hours after a regular charge, same odometer."""
    car = parked_car(meter=100.0)
    car.update_meter(108.0, at(120))
    for hours in (4, 6, 8):
        car.update_meter(car.meter + 0.3, at(hours * 60))
    [charge] = drive_off(car, minutes=12 * 60)
    assert charge.energy_kwh == 8.9


def test_small_charge_on_its_own_is_skipped():
    """Preconditioning on a separate stop stays below the minimum and isn't sent."""
    car = parked_car()
    car.update_meter(500.4, at(30))
    [charge] = drive_off(car)
    assert charge.skip_reason == SKIP_BELOW_MINIMUM
    assert charge.energy_kwh == 0.4


def test_minimum_is_configurable():
    car = parked_car(min_kwh=0.2)
    car.update_meter(500.4, at(30))
    [charge] = drive_off(car)
    assert charge.skip_reason is None


def test_missed_charges_are_not_summed_after_downtime():
    """Issue #38: ~270 kWh over ~1,400 km filed as one entry. Here Home Assistant was offline
    while the car drove 1,400 km and charged several times; that energy can't be placed."""
    car = parked_car(odometer=5_000, meter=1_000.0)
    saved = car.to_dict()

    restarted = ChargeTracker.from_dict(saved, seed="entry", min_kwh=0.5, has_plug=False)
    # The charging log feeds the odometer first after a restart
    assert restarted.update_odometer(6_400, at(3 * 24 * 60)) == []
    restarted.update_meter(1_220.0, at(3 * 24 * 60))
    assert restarted.open is None
    assert drive_off(restarted, minutes=4 * 24 * 60) == []


def test_charge_while_home_assistant_was_offline_is_kept():
    """The car stayed put, so the meter's increase while Home Assistant was down is a charge."""
    car = parked_car()
    car.update_meter(505.0, at(30))
    restarted = ChargeTracker.from_dict(car.to_dict(), seed="entry", min_kwh=0.5, has_plug=False)
    restarted.update_odometer(10_000, at(600))
    restarted.update_meter(530.0, at(600))
    [charge] = drive_off(restarted, minutes=700)
    assert charge.energy_kwh == 30.0
    assert charge.clientid == car.open.clientid


def test_another_car_on_the_wallbox_is_not_logged():
    car = parked_car(has_plug=True)  # this car is not plugged in
    car.update_meter(530.0, at(60))
    assert car.open is None
    assert drive_off(car) == []


def test_plug_sensor_unavailable_does_not_lose_the_charge():
    car = parked_car(has_plug=True)
    car.update_plug(True, at(0))
    car.update_meter(505.0, at(30))
    car.update_plug(None, at(40))  # unavailable
    car.update_meter(512.0, at(90))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 12.0


def test_glitches_are_ignored():
    car = parked_car()
    car.update_meter(510.0, at(60))
    # Odometer reading 0 or going backwards doesn't close the charge
    assert car.update_odometer(0, at(70)) == []
    assert car.update_odometer(9_990, at(71)) == []
    assert car.update_odometer(None, at(72)) == []
    # A battery level of 0 is a glitch, not a reading
    car.update_battery(0, at(80))
    assert car.battery == 40
    # A lifetime meter briefly reading 0 and coming back is not 510 kWh of charging
    car.update_meter(0.0, at(90))
    car.update_meter(510.0, at(95))
    # Nor is a jump that would need an impossible charging power
    car.update_meter(560.0, at(96))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 10.0


def test_per_session_meter_that_resets():
    car = parked_car(meter=12.0)
    car.update_meter(0.0, at(10))  # new session starts at 0
    car.update_meter(3.0, at(60))
    car.update_meter(7.5, at(120))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 7.5


def test_public_charge_uses_the_cars_own_figure():
    """Away from home the wallbox doesn't move; the car's per-charge energy is used instead."""
    car = parked_car()
    car.update_vehicle_energy(30.1, at(-60))
    car.update_battery(55, at(30))
    car.update_battery(80, at(60))
    car.update_vehicle_energy(41.2, at(65))
    [charge] = drive_off(car)
    assert charge.source == SOURCE_VEHICLE
    assert charge.energy_kwh == 41.2


def test_wallbox_wins_over_the_cars_figure():
    car = parked_car()
    car.update_vehicle_energy(30.1, at(-60))
    car.update_meter(520.0, at(60))
    car.update_vehicle_energy(19.0, at(65))
    [charge] = drive_off(car)
    assert (charge.source, charge.energy_kwh) == (SOURCE_WALLBOX, 20.0)


def test_battery_wobble_is_not_a_charge():
    car = parked_car()
    car.update_battery(41, at(30))
    assert car.open is not None
    assert drive_off(car) == []


def test_charge_without_measured_energy_is_reported_not_sent():
    """Battery level x capacity is never used: no meter and no car figure means nothing to send."""
    car = parked_car()
    car.update_battery(70, at(60))
    [charge] = drive_off(car)
    assert charge.skip_reason == SKIP_NO_ENERGY
    assert charge.energy_kwh is None


def test_open_charge_survives_a_restart():
    car = parked_car()
    car.update_meter(506.0, at(60))
    car.update_battery(55, at(60))
    restarted = ChargeTracker.from_dict(car.to_dict(), seed="entry", min_kwh=0.5, has_plug=False)
    assert restarted.open == car.open
    restarted.update_meter(511.0, at(120))
    [charge] = drive_off(restarted)
    assert charge.energy_kwh == 11.0
    assert charge.battery_end == 55


def test_unknown_odometer_at_start_is_filled_in():
    car = ChargeTracker(seed="entry")
    car.update_meter(100.0, at(0))
    car.update_meter(110.0, at(60))
    assert car.open.odometer is None
    car.update_odometer(2_000, at(70))
    assert car.open.odometer == 2_000
    [charge] = car.update_odometer(2_030, at(200))
    assert charge.odometer == 2_000
