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


# --- the car's own per-charge figure (review of #42) -------------------------------------------


def test_car_figure_sessions_are_added_up_after_a_re_plug():
    """Issue #38's interrupted charge with only the car's figure: 8.5 kWh, unplug, re-plug,
    1.8 kWh. The figure covers one session each time, so the entry must be 10.3 kWh."""
    car = parked_car(has_plug=True)
    car.update_vehicle_energy(30.0, at(-60))
    car.update_plug(True, at(0))
    car.update_battery(60, at(50))
    car.update_vehicle_energy(8.5, at(60))
    car.update_plug(False, at(70))
    car.update_plug(True, at(165))  # 1 h 45 min later, same odometer
    car.update_battery(64, at(175))
    car.update_vehicle_energy(1.8, at(180))
    [charge] = drive_off(car)
    assert (charge.source, charge.energy_kwh) == (SOURCE_VEHICLE, 10.3)


def test_car_figure_sessions_are_added_up_when_the_figure_drops():
    """Without a plug sensor, a drop in the figure marks the new session."""
    car = parked_car()
    car.update_vehicle_energy(30.0, at(-60))
    car.update_battery(80, at(50))
    car.update_vehicle_energy(36.6, at(60))
    car.update_vehicle_energy(0.7, at(85))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 37.3


def test_car_figure_rising_during_one_session_is_not_added_up():
    car = parked_car(has_plug=True)
    car.update_vehicle_energy(30.0, at(-60))
    car.update_plug(True, at(0))
    car.update_battery(45, at(10))
    for minutes, kwh in ((20, 2.0), (40, 5.0), (60, 8.5)):
        car.update_vehicle_energy(kwh, at(minutes))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 8.5


def test_car_figure_reported_just_before_the_battery_rise_counts():
    """A car that wakes once after a public charge reports both values together, in any order."""
    car = parked_car()
    car.update_vehicle_energy(30.1, at(-60))
    car.update_vehicle_energy(41.2, at(60))
    car.update_battery(80, at(61))
    [charge] = drive_off(car)
    assert (charge.source, charge.energy_kwh) == (SOURCE_VEHICLE, 41.2)


def test_late_car_figure_does_not_open_a_charge_at_the_next_stop():
    """Review of #42: the charge at 10,000 closes before the car's figure arrives. The figure
    then turns up while the car is parked at 10,015, and must not become a charge there."""
    car = parked_car()
    car.update_vehicle_energy(12.0, at(-60))
    car.update_battery(80, at(60))
    [skipped] = drive_off(car, distance=15, minutes=120)
    assert (skipped.skip_reason, skipped.odometer) == (SKIP_NO_ENERGY, 10_000)

    car.update_vehicle_energy(30.0, at(180))  # late, parked at 10,015
    assert car.open is None
    assert drive_off(car, minutes=600) == []


def test_old_car_figure_change_is_not_used_by_a_later_charge():
    car = parked_car()
    car.update_vehicle_energy(12.0, at(-60))
    car.update_vehicle_energy(30.0, at(0))
    car.update_battery(60, at(60))  # an hour later: not the same charge
    [charge] = drive_off(car)
    assert charge.skip_reason == SKIP_NO_ENERGY


def test_car_figure_survives_a_restart_mid_charge():
    car = parked_car(has_plug=True)
    car.update_vehicle_energy(30.0, at(-60))
    car.update_plug(True, at(0))
    car.update_battery(60, at(50))
    car.update_vehicle_energy(8.5, at(60))
    car.update_plug(False, at(70))
    car.update_plug(True, at(165))
    restarted = ChargeTracker.from_dict(car.to_dict(), seed="entry", min_kwh=0.5, has_plug=True)
    restarted.update_vehicle_energy(1.8, at(180))
    [charge] = drive_off(restarted)
    assert charge.energy_kwh == 10.3


def test_re_plug_starts_a_new_car_figure_session_even_if_it_is_bigger():
    car = parked_car(has_plug=True)
    car.update_vehicle_energy(30.0, at(-60))
    car.update_plug(True, at(0))
    car.update_battery(60, at(50))
    car.update_vehicle_energy(8.5, at(60))
    car.update_plug(False, at(70))
    car.update_plug(True, at(165))
    car.update_vehicle_energy(9.0, at(300))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 17.5


def test_next_charge_after_a_drive_is_counted():
    """A meter only reports when it changes. Its last reading from before the drive is still the
    right starting point for the next charge, as long as it was watched during the drive."""
    car = parked_car(meter=100.0)
    car.update_meter(110.0, at(60))
    [first] = drive_off(car, minutes=120)
    car.update_meter(118.0, at(600))  # first reading since before the drive
    [second] = drive_off(car, minutes=900)
    assert (first.energy_kwh, second.energy_kwh) == (10.0, 8.0)


def test_meter_unavailable_during_a_drive_is_not_trusted():
    car = parked_car(meter=100.0)
    car.update_meter(None, at(60))  # unavailable while the car drives
    drive_off(car, minutes=120)
    car.update_meter(130.0, at(600))
    assert car.open is None


def test_late_figure_just_before_the_next_charge_is_not_added_to_it():
    """Review of #42: the previous charge's figure (30 kWh) arrives at the next stop, and a new
    charge starts there within minutes. Its own figure (25 kWh) replaces the late one rather
    than being added to it: 25 kWh, not 55 kWh."""
    car = parked_car()
    car.update_vehicle_energy(12.0, at(-60))
    car.update_battery(80, at(60))
    [skipped] = drive_off(car, distance=15, minutes=120)  # figure not in yet
    assert skipped.skip_reason == SKIP_NO_ENERGY

    car.update_vehicle_energy(30.0, at(180))  # late figure of the charge at 10,000
    car.update_battery(35, at(181))  # car parked at 10,015 after the drive
    car.update_battery(40, at(185))  # a new charge starts
    car.update_vehicle_energy(25.0, at(300))
    [charge] = drive_off(car, minutes=600)
    assert (charge.energy_kwh, charge.odometer) == (25.0, 10_015)


def test_provisional_figure_replaced_even_when_bigger():
    car = parked_car()
    car.update_vehicle_energy(12.0, at(-60))
    car.update_vehicle_energy(30.0, at(0))  # late figure of an earlier charge
    car.update_battery(60, at(5))
    car.update_vehicle_energy(41.0, at(90))
    [charge] = drive_off(car)
    assert charge.energy_kwh == 41.0
