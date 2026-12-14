# Contenido para: __init__.py

import logging
import aiohttp
from dataclasses import dataclass
from datetime import timedelta, datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.const import Platform, UnitOfEnergy
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    API_VEHICLES_URL,
    API_REMINDERS_URL,
    API_FUELINGS_URL_TPL,
    API_COSTSDISTRIBUTION_URL_TPL,
    API_COSTSNOTES_URL_TPL,
    COSTSNOTES_FETCH_LIMIT,
    CONF_VEHICLE_ID,
    CONF_APP_TOKEN,
    CONF_BEARER_TOKEN,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    CONF_VEHICLE_TYPE,
    VEHICLE_TYPE_ELECTRIC,
    API_TANKS_URL_TPL,
    AUTH_ERROR_STATUSES,
    CONF_CHARGING_LOG,
    CHARGING_LOG_OFF,
    VEHICLE_TYPE_COMBUSTION,
)

from .charging_log import ChargingLog
from .problems import clear_all as clear_all_problems
from .services import async_setup_services
from .tanks import resolve_tank_ids

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]

@dataclass
class SpritmonitorData:
    """What a vehicle keeps on its config entry (entry.runtime_data)."""

    coordinator: DataUpdateCoordinator[dict]
    # Only when the charging log is turned on in the vehicle's options
    charging_log: ChargingLog | None = None


type SpritmonitorConfigEntry = ConfigEntry[SpritmonitorData]


def _raise_if_rejected(response: aiohttp.ClientResponse) -> None:
    """Ask the user to re-enter their token when Spritmonitor refuses it.

    Raising ConfigEntryAuthFailed makes Home Assistant start the re-authentication flow instead
    of retrying with a token that will keep failing.
    """
    if response.status in AUTH_ERROR_STATUSES:
        raise ConfigEntryAuthFailed(
            f"Spritmonitor rejected the Application ID or Bearer Token (HTTP {response.status})"
        )


def _tank_id_of(fueling: dict) -> int | None:
    """The tank a fueling belongs to (the API may send the id as a number or a string)."""
    try:
        return int(fueling.get('tankid'))
    except (TypeError, ValueError):
        return None

async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Integration setup."""
    async_setup_services(hass)
    return True

async def async_setup_entry(hass: HomeAssistant, entry: SpritmonitorConfigEntry) -> bool:
    """Set up Spritmonitor from a config entry."""

    vehicle_id = entry.data[CONF_VEHICLE_ID]
    app_token = entry.data[CONF_APP_TOKEN]
    bearer_token = entry.data[CONF_BEARER_TOKEN]
    vehicle_type = entry.data.get(CONF_VEHICLE_TYPE)
    update_interval_hours = entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
    
    headers = {
        "Accept": "application/json",
        "Application-Id": app_token,
        "Authorization": bearer_token
    }

    session = async_get_clientsession(hass)

    # Cost type names (e.g. "Service", "Insurance") rarely change, so they are cached and only
    # fetched again when an entry uses a cost type that is not known yet.
    cost_types_cache = {}

    def _sm_date_key(entry):
        try:
            return datetime.strptime(entry.get('date', ''), '%d.%m.%Y')
        except (ValueError, TypeError):
            return datetime.min

    async def _async_fetch_cost_types(costs_notes):
        used_ids = {str(e['costtype']) for e in costs_notes if e.get('costtype') is not None}
        if used_ids <= cost_types_cache.keys():
            return cost_types_cache
        url = API_COSTSDISTRIBUTION_URL_TPL.format(vehicle_id=vehicle_id)
        try:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                if response.status == 200:
                    result = await response.json()
                    if isinstance(result, list):
                        for cost_type in result:
                            if isinstance(cost_type, dict) and cost_type.get('id') is not None and cost_type.get('name'):
                                cost_types_cache[str(cost_type['id'])] = cost_type['name']
        except Exception as e:
            _LOGGER.debug("Could not fetch cost types: %s", e)
        return cost_types_cache

    async def _async_fetch_costs_notes():
        """Fetch the cost/note entries (services, repairs, insurance...). Optional: failures are ignored."""
        url = API_COSTSNOTES_URL_TPL.format(vehicle_id=vehicle_id)
        try:
            async with session.get(f"{url}?limit={COSTSNOTES_FETCH_LIMIT}", headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                if response.status != 200:
                    return None
                result = await response.json()
                if not isinstance(result, list):
                    return None
                return sorted([e for e in result if isinstance(e, dict)], key=_sm_date_key, reverse=True)
        except Exception as e:
            _LOGGER.debug("Could not fetch costs/notes: %s", e)
            return None

    async def async_update_data():
        """Fetch and process data from the API endpoint."""
        try:
            async with session.get(API_VEHICLES_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                _raise_if_rejected(response)
                response.raise_for_status()
                vehicles = await response.json()
                vehicle_info = next((v for v in vehicles if v["id"] == vehicle_id), None)
                if not vehicle_info:
                    raise UpdateFailed(f"Vehicle with ID {vehicle_id} not found")
            
            trip_unit = vehicle_info.get("tripunit")
            if vehicle_type == VEHICLE_TYPE_ELECTRIC:
                quantity_unit = UnitOfEnergy.KILO_WATT_HOUR
            else:
                quantity_unit = "L" if trip_unit == "km" else "gal"
            quantity_unit = vehicle_info.get("quantityunit", quantity_unit)
            consumption_unit_raw = vehicle_info.get("consumptionunit", "")
            consumption_unit = consumption_unit_raw.replace('km/l', 'km/L').replace('l/100km', 'L/100km')
            units = {"trip": trip_unit, "quantity": quantity_unit, "consumption": consumption_unit}

            fuelings_url = API_FUELINGS_URL_TPL.format(vehicle_id=vehicle_id)
            async with session.get(f"{fuelings_url}?limit=20", headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                _raise_if_rejected(response)
                response.raise_for_status()
                all_fuelings = await response.json()

            # The vehicle's tanks with their types and lifetime totals. Optional: without them the
            # fuelings are split by the usual tank numbering and the cost sensors fall back to
            # the recent fuelings.
            tanks = None
            try:
                tanks_url = API_TANKS_URL_TPL.format(vehicle_id=vehicle_id)
                async with session.get(tanks_url, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                    if response.status == 200:
                        result = await response.json()
                        if isinstance(result, list):
                            tanks = [t for t in result if isinstance(t, dict)]
            except Exception as e:
                _LOGGER.debug("Could not fetch tanks: %s", e)

            tank_ids = resolve_tank_ids(vehicle_info, tanks)
            if not tanks:
                _LOGGER.debug("No tank list available, assuming tank 1 = fuel and tank 2 = electricity")

            def _newest_first(entries):
                return sorted(entries, key=lambda x: datetime.strptime(x['date'], '%d.%m.%Y'), reverse=True)

            def _for_tank(tank_id):
                if tank_id is None:
                    return []
                return _newest_first([f for f in all_fuelings if _tank_id_of(f) == tank_id])

            if vehicle_type == VEHICLE_TYPE_ELECTRIC:
                # A pure EV: every entry is a charge.
                gas_refuelings = []
                electric_charges = _newest_first(all_fuelings)
            else:
                # Combustion and PHEV: split by tank, using the tank types from tanks.json.
                gas_refuelings = _for_tank(tank_ids["fuel"])
                electric_charges = _for_tank(tank_ids["electric"])

            last_gas_refueling = gas_refuelings[0] if gas_refuelings else None
            last_electric_charge = electric_charges[0] if electric_charges else None
            
            # Para compatibilidad, 'refuelings' es la lista principal del vehículo
            if vehicle_type == VEHICLE_TYPE_ELECTRIC:
                refuelings = electric_charges
            else:
                refuelings = gas_refuelings
            last_refueling = refuelings[0] if refuelings else None

            reminders = None
            try:
                async with session.get(API_REMINDERS_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as response:
                    if response.status == 200:
                        all_reminders = await response.json()
                        reminders = [r for r in all_reminders if r.get('vehicle') == vehicle_id]
            except Exception as e:
                _LOGGER.debug("Could not fetch reminders: %s", e)

            costs_notes = await _async_fetch_costs_notes()
            cost_types = await _async_fetch_cost_types(costs_notes) if costs_notes else {}

            return {
                "costs_notes": costs_notes, "cost_types": cost_types,
                "vehicle": vehicle_info, "units": units, "last_refueling": last_refueling,
                "refuelings": refuelings, "gas_refuelings": gas_refuelings,
                "last_gas_refueling": last_gas_refueling, "electric_charges": electric_charges,
                "last_electric_charge": last_electric_charge, "reminders": reminders,
                "tanks": tanks, "tank_ids": tank_ids,
            }
        except ConfigEntryAuthFailed:
            # Must not be turned into UpdateFailed below, or Home Assistant would keep retrying
            # instead of asking for a new token.
            raise
        except aiohttp.ClientError as e:
            raise UpdateFailed(f"Connection error with Spritmonitor: {e}")
        except Exception as e:
            _LOGGER.exception("Unexpected error fetching Spritmonitor data")
            raise UpdateFailed(f"Error fetching data from Spritmonitor: {e}")

    coordinator = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name=f"spritmonitor_{vehicle_id}",
        update_method=async_update_data,
        update_interval=timedelta(hours=update_interval_hours),
    )

    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = SpritmonitorData(coordinator)

    # The charging log is opt-in per vehicle, in the options; it needs an electricity tank
    if entry.options.get(CONF_CHARGING_LOG, CHARGING_LOG_OFF) != CHARGING_LOG_OFF and vehicle_type != VEHICLE_TYPE_COMBUSTION:
        charging_log = ChargingLog(hass, entry, coordinator)
        await charging_log.async_start()
        entry.async_on_unload(charging_log.async_stop)
        entry.runtime_data.charging_log = charging_log
    else:
        await ChargingLog.async_turned_off(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SpritmonitorConfigEntry) -> None:
    """Forget the charging log's stored state and the vehicle's repair issues when it's removed."""
    await ChargingLog.async_remove_store(hass, entry.entry_id)
    clear_all_problems(hass, entry.entry_id)

async def async_unload_entry(hass: HomeAssistant, entry: SpritmonitorConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)