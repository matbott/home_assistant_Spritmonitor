"""The real-world cases Spritmonitor reported in issue #38, end to end.

Each test feeds the charging log the sensor states a car and wallbox would produce, and checks
what reaches Spritmonitor. The figures are Spritmonitor's anonymised examples (rounded).
"""
from datetime import timedelta

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .test_charging_log import (
    BATTERY,
    METER,
    ODOMETER,
    OPTIONS,
    PLUG,
    car_states,
    log_sensor,
    mock_ev_api,
    posts,
    setup_ev,
)

KWH = {"unit_of_measurement": "kWh"}
KM = {"unit_of_measurement": "km"}
PERCENT = {"unit_of_measurement": "%"}


async def step(hass, freezer, minutes, entity, value, attributes=None):
    freezer.tick(timedelta(minutes=minutes))
    hass.states.async_set(entity, value, attributes or {})
    await hass.async_block_till_done()


async def test_interrupted_charge_8_5_then_1_8_kwh(hass, aioclient_mock, freezer):
    """8.5 kWh, then 1.8 kWh at the same odometer 1 h 45 min later: one entry of 10.3 kWh."""
    mock_ev_api(aioclient_mock)
    car_states(hass, meter="1000.0", plug="off")
    await setup_ev(hass)

    await step(hass, freezer, 5, PLUG, "on")
    await step(hass, freezer, 60, METER, "1008.5", KWH)
    await step(hass, freezer, 5, PLUG, "off")
    await step(hass, freezer, 100, PLUG, "on")  # 1 h 45 min after the first part ended
    await step(hass, freezer, 30, METER, "1010.3", KWH)
    await step(hass, freezer, 600, ODOMETER, "10025", KM)

    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["quantity"] == 10.3
    assert params["odometer"] == 10_000


async def test_interrupted_charge_36_6_then_0_7_kwh(hass, aioclient_mock, freezer):
    """36.6 kWh, then 0.7 kWh 25 minutes later: one entry of 37.3 kWh."""
    mock_ev_api(aioclient_mock)
    car_states(hass, meter="1000.0")
    await setup_ev(hass)

    await step(hass, freezer, 300, METER, "1036.6", KWH)
    await step(hass, freezer, 25, METER, "1037.3", KWH)
    await step(hass, freezer, 600, ODOMETER, "10025", KM)

    [(_, _, params, _)] = posts(aioclient_mock)
    assert params["quantity"] == 37.3


async def test_17_small_phev_entries_in_seven_weeks(hass, aioclient_mock, freezer):
    """PHEV: 17 entries under 1 kWh in seven weeks, from preconditioning and top-ups a few hours
    after a regular charge. Top-ups at the same odometer join that charge; small charges on
    their own stay below the minimum. Nothing under 1 kWh reaches Spritmonitor, and every
    skipped one is still recorded."""
    mock_ev_api(aioclient_mock)
    car_states(hass, meter="100.0", battery="30")
    await setup_ev(hass, options={**OPTIONS, "min_kwh": 1.0})

    meter, odometer, small = 100.0, 10_000, 0
    for week in range(7):
        # Regular overnight charge of 8 kWh
        meter += 8.0
        await step(hass, freezer, 60, METER, f"{meter:.1f}", KWH)
        # Two top-ups a few hours later at the same odometer (14 in seven weeks)
        for _ in range(2):
            meter += 0.4
            small += 1
            await step(hass, freezer, 180, METER, f"{meter:.1f}", KWH)
        odometer += 40
        await step(hass, freezer, 600, ODOMETER, str(odometer), KM)
        # Preconditioning on its own on three weekends (3 more)
        if week in (1, 3, 5):
            meter += 0.3
            small += 1
            await step(hass, freezer, 60, METER, f"{meter:.1f}", KWH)
            odometer += 10
            await step(hass, freezer, 120, ODOMETER, str(odometer), KM)
    assert small == 17

    quantities = [call[2]["quantity"] for call in posts(aioclient_mock)]
    assert quantities == [8.8] * 7
    skipped = [c for c in log_sensor(hass).attributes["recent_charges"] if c["result"] == "skipped"]
    assert skipped and all(c["reason"] == "below_minimum" for c in skipped)


async def _offline_drive_and_charges(hass, aioclient_mock, freezer, distance_km, energy_kwh):
    mock_ev_api(aioclient_mock)
    car_states(hass, odometer="20000", meter="5000.0")
    entry = await setup_ev(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)

    # Home Assistant offline for two weeks while the car drives and charges
    freezer.tick(timedelta(days=14))
    hass.states.async_set(ODOMETER, "unavailable")
    hass.states.async_set(METER, f"{5000 + energy_kwh:.1f}", KWH)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await step(hass, freezer, 5, ODOMETER, str(20_000 + distance_km), KM)
    await step(hass, freezer, 600, ODOMETER, str(20_000 + distance_km + 30), KM)
    return entry


async def test_270_kwh_over_1400_km_is_not_one_entry(hass, aioclient_mock, freezer):
    """~270 kWh over ~1,400 km (78 kWh battery) was filed as a single entry."""
    await _offline_drive_and_charges(hass, aioclient_mock, freezer, 1_400, 270)
    assert posts(aioclient_mock) == []


async def test_220_kwh_over_1280_km_is_not_one_entry(hass, aioclient_mock, freezer):
    """~220 kWh over ~1,280 km (45 kWh battery) was filed as a single entry."""
    await _offline_drive_and_charges(hass, aioclient_mock, freezer, 1_280, 220)
    assert posts(aioclient_mock) == []


async def test_refused_token_is_not_silent(hass, aioclient_mock, freezer):
    """77 refusals ("Invalid application identifier", HTTP 403) in six weeks went unnoticed.
    The first refusal asks for a new token, keeps the charge, and stops sending until then."""
    mock_ev_api(aioclient_mock, post={"status": 403, "json": {"message": "Invalid application identifier"}})
    car_states(hass, meter="1000.0")
    entry = await setup_ev(hass)

    for day in range(3):
        meter = 1000.0 + 10 * (day + 1)
        await step(hass, freezer, 60, METER, f"{meter:.1f}", KWH)
        await step(hass, freezer, 600, ODOMETER, str(10_000 + 30 * (day + 1)), KM)
        freezer.tick(timedelta(hours=12))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert len(posts(aioclient_mock)) == 1  # not one refusal per charge
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]
    assert len(entry.runtime_data.charging_log.pending) == 3  # nothing lost


async def test_deleted_charge_is_never_sent_again(hass, aioclient_mock, freezer):
    """A repeat with the same clientid re-adds an entry the user deleted. Once Spritmonitor has
    confirmed a charge with an id, the log never sends it again: not on later readings, not
    after a restart, and not with the next charge."""
    mock_ev_api(aioclient_mock)
    car_states(hass, meter="1000.0")
    entry = await setup_ev(hass)

    await step(hass, freezer, 60, METER, "1010.0", KWH)
    await step(hass, freezer, 600, ODOMETER, "10025", KM)
    [(_, _, first, _)] = posts(aioclient_mock)
    assert log_sensor(hass).attributes["last_charge"]["spritmonitor_id"] == 65912345

    # The user deletes it in Spritmonitor. More readings, retries and restarts follow:
    await step(hass, freezer, 30, BATTERY, "35", PERCENT)
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(posts(aioclient_mock)) == 1

    # The next charge is a new entry with its own clientid
    await step(hass, freezer, 60, METER, "1020.0", KWH)
    await step(hass, freezer, 600, ODOMETER, "10050", KM)
    clientids = [call[2]["clientid"] for call in posts(aioclient_mock)]
    assert len(clientids) == 2
    assert clientids[0] == first["clientid"] != clientids[1]
