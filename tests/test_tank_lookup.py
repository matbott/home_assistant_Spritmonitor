"""Tests for finding the fuel and electricity tanks from tanks.json."""
from custom_components.spritmonitor import sensor as s
from custom_components.spritmonitor.const import API_TANKS_URL_TPL, DOMAIN
from custom_components.spritmonitor.tanks import resolve_tank_ids

from .conftest import VEHICLE, VEHICLE_ID, make_entry, mock_api, sensor_state, setup_entry

TANKS_URL = API_TANKS_URL_TPL.format(vehicle_id=VEHICLE_ID)


def tank(tank_id, fuelsorttype, **extra):
    return {"id": tank_id, "fuelsorttype": fuelsorttype, **extra}


PETROL, DIESEL, LPG, ELECTRICITY, ADBLUE = 2, 1, 3, 5, 6


# --- resolve_tank_ids ---------------------------------------------------------------------

def test_without_tanks_falls_back_to_usual_numbering():
    assert resolve_tank_ids(VEHICLE, None) == {"fuel": 1, "electric": 2}
    assert resolve_tank_ids(VEHICLE, []) == {"fuel": 1, "electric": 2}
    # Entries without a usable id count as no tank list at all
    assert resolve_tank_ids(VEHICLE, [{"fuelsorttype": PETROL}, "junk"]) == {"fuel": 1, "electric": 2}


def test_phev_with_electricity_as_tank_1():
    tanks = [tank(1, ELECTRICITY), tank(2, PETROL)]
    assert resolve_tank_ids({"maintank": 2}, tanks) == {"fuel": 2, "electric": 1}


def test_main_tank_wins_among_several_fuel_tanks():
    tanks = [tank(1, PETROL), tank(3, LPG)]
    assert resolve_tank_ids({"maintank": 3}, tanks) == {"fuel": 3, "electric": None}
    # If the main tank is the electricity tank, the first fuel tank is taken
    assert resolve_tank_ids({"maintank": 1}, [tank(1, ELECTRICITY), tank(4, PETROL)])["fuel"] == 4


def test_adblue_is_never_the_fuel_tank():
    tanks = [tank(2, ADBLUE), tank(1, DIESEL)]
    assert resolve_tank_ids({"maintank": 2}, tanks) == {"fuel": 1, "electric": None}


def test_ids_and_types_sent_as_text():
    tanks = [{"id": "2", "fuelsorttype": "5"}, {"id": "1", "fuelsorttype": "2"}]
    assert resolve_tank_ids({"maintank": "1"}, tanks) == {"fuel": 1, "electric": 2}


def test_vehicle_without_maintank():
    assert resolve_tank_ids({}, [tank(7, PETROL)]) == {"fuel": 7, "electric": None}
    assert resolve_tank_ids(None, [tank(7, ELECTRICITY)]) == {"fuel": None, "electric": 7}


# --- coordinator split --------------------------------------------------------------------

FUELINGS = [
    {"id": 10, "date": "01.01.2026", "trip": 500, "quantity": 30, "cost": 60, "tankid": 2},
    {"id": 11, "date": "01.02.2026", "trip": 500, "quantity": 28, "cost": 56, "tankid": 2},
    {"id": 20, "date": "02.01.2026", "trip": 40, "quantity": 10, "cost": 3, "tankid": 1},
    {"id": 21, "date": "02.02.2026", "trip": 60, "quantity": 12, "cost": 4, "tankid": "1"},
]


async def test_phev_split_follows_tank_types(hass, aioclient_mock):
    """A PHEV whose electricity tank is tank 1 and fuel tank is tank 2."""
    mock_api(
        aioclient_mock,
        vehicles=[{**VEHICLE, "maintank": 2}],
        fuelings=FUELINGS,
        extra={TANKS_URL: [tank(1, ELECTRICITY), tank(2, PETROL)]},
    )
    entry = make_entry(vehicle_type="phev")
    assert await setup_entry(hass, entry)

    data = hass.data[DOMAIN][entry.entry_id].data
    assert data["tank_ids"] == {"fuel": 2, "electric": 1}
    assert [f["id"] for f in data["gas_refuelings"]] == [11, 10]
    assert [f["id"] for f in data["electric_charges"]] == [21, 20]  # tank id sent as text too
    assert data["last_refueling"]["id"] == 11

    # Sensors now read the right tank: fuel 58 L over 2 refuels, charges 22 kWh over 2
    assert sensor_state(hass, "avg_refuel_quantity_fuel").state == "29.0"
    assert sensor_state(hass, "avg_refuel_quantity_electric").state == "11.0"


async def test_phev_falls_back_without_tanks(hass, aioclient_mock):
    mock_api(aioclient_mock, fuelings=FUELINGS)
    aioclient_mock.get(TANKS_URL, status=500)
    entry = make_entry(vehicle_type="phev")
    assert await setup_entry(hass, entry)

    data = hass.data[DOMAIN][entry.entry_id].data
    assert data["tanks"] is None
    assert data["tank_ids"] == {"fuel": 1, "electric": 2}
    assert [f["id"] for f in data["gas_refuelings"]] == [21, 20]
    assert [f["id"] for f in data["electric_charges"]] == [11, 10]


async def test_diesel_with_adblue_uses_only_the_diesel_tank(hass, aioclient_mock):
    fuelings = [
        {"id": 1, "date": "01.01.2026", "trip": 700, "quantity": 45, "cost": 80, "tankid": 1},
        {"id": 2, "date": "05.01.2026", "trip": 0, "quantity": 10, "cost": 9, "tankid": 2},
    ]
    mock_api(aioclient_mock, fuelings=fuelings, extra={TANKS_URL: [tank(1, DIESEL), tank(2, ADBLUE)]})
    entry = make_entry()
    assert await setup_entry(hass, entry)

    data = hass.data[DOMAIN][entry.entry_id].data
    assert [f["id"] for f in data["refuelings"]] == [1]
    assert data["electric_charges"] == []


async def test_bi_fuel_car_uses_its_main_tank(hass, aioclient_mock):
    fuelings = [
        {"id": 1, "date": "01.01.2026", "trip": 300, "quantity": 30, "cost": 50, "tankid": 1},
        {"id": 2, "date": "02.01.2026", "trip": 400, "quantity": 40, "cost": 35, "tankid": 3},
    ]
    mock_api(
        aioclient_mock,
        vehicles=[{**VEHICLE, "maintank": 3}],
        fuelings=fuelings,
        extra={TANKS_URL: [tank(1, PETROL), tank(3, LPG)]},
    )
    entry = make_entry()
    assert await setup_entry(hass, entry)
    assert [f["id"] for f in hass.data[DOMAIN][entry.entry_id].data["refuelings"]] == [2]


def test_cost_sensors_pick_the_same_tank_as_the_split():
    tanks = [tank(1, ELECTRICITY, costsum=100, costtripsum=1000), tank(2, PETROL, costsum=900, costtripsum=6000),
             tank(3, LPG, costsum=50, costtripsum=900)]
    data = {"vehicle": {"maintank": 2}, "tanks": tanks}
    ids = resolve_tank_ids(data["vehicle"], tanks)
    assert s.get_tank(data, "fuel")["id"] == ids["fuel"] == 2
    assert s.get_tank(data, "electric")["id"] == ids["electric"] == 1
    assert s.get_tank({"vehicle": {}, "tanks": [tank(1, PETROL)]}, "electric") is None
