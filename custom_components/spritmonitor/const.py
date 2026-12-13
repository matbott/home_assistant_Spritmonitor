# Contenido para: const.py

"""Constants for the Spritmonitor integration."""
import logging
import re

import voluptuous as vol

from .entry_fields import country_id
import homeassistant.helpers.config_validation as cv

# Domain for the integration
DOMAIN = "spritmonitor"
MANUFACTURER = "matbott & 🤖"

# Default values
DEFAULT_APP_TOKEN = "095369dede84c55797c22d4854ca6efe"
DEFAULT_UPDATE_INTERVAL = 6

# Reference distance for "cost per 100 km/mi" sensors (matches Spritmonitor's own display)
COST_REFERENCE_DISTANCE = 100

# API Configuration
API_BASE_URL = "https://api.spritmonitor.de/v1"
API_VEHICLES_URL = f"{API_BASE_URL}/vehicles.json"
API_REMINDERS_URL = f"{API_BASE_URL}/reminders.json"
# Lifetime costs grouped by cost type; its names are translated into the user's language
# (costtypes.json only returns German names).
API_COSTSDISTRIBUTION_URL_TPL = f"{API_BASE_URL}/vehicle/{{vehicle_id}}/costsdistribution.json"
API_COSTSNOTES_URL_TPL = f"{API_BASE_URL}/vehicle/{{vehicle_id}}/costsnotes.json"
COSTSNOTES_FETCH_LIMIT = 100

# HTTP statuses with which Spritmonitor rejects the Application ID or Bearer Token
# (e.g. 403 "Invalid application identifier"). They need the user to re-enter them.
AUTH_ERROR_STATUSES = (401, 403)

# Website page where users create API access tokens (Bearer Token)
TOKEN_URL = "https://www.spritmonitor.de/de/mein_account/passwort_aendern.html"

# --- URL DE FUELINGS CORREGIDA (VUELTA A LA ORIGINAL) ---
API_FUELINGS_URL_TPL = f"{API_BASE_URL}/vehicle/{{vehicle_id}}/fuelings.json"
# Per-tank lifetime totals, incl. costsum / costtripsum used for the cost per distance sensors
API_TANKS_URL_TPL = f"{API_BASE_URL}/vehicle/{{vehicle_id}}/tanks.json"

# Tank fuelsorttype ids (see tank schema in the Spritmonitor API)
TANK_TYPE_ELECTRICITY = 5
TANK_TYPE_ADBLUE = 6

# --- LÍNEA ANTIGUA ELIMINADA ---
# API_FUELINGS_URL = f"{API_BASE_URL}/fuelings.json"

# Configuration keys
CONF_VEHICLE_ID = "vehicle_id"
CONF_APP_TOKEN = "app_token"
CONF_BEARER_TOKEN = "bearer_token"
CONF_UPDATE_INTERVAL = "update_interval"
CONF_VEHICLE_TYPE = "vehicle_type"
CONF_CURRENCY = "currency"

BEARER_PREFIX = "Bearer "

# Vehicle Types
VEHICLE_TYPE_COMBUSTION = "combustion"
VEHICLE_TYPE_ELECTRIC = "electric"
VEHICLE_TYPE_PHEV = "phev"

# Charging log (options of an electric or plug-in hybrid vehicle)
CONF_CHARGING_LOG = "charging_log"
CHARGING_LOG_OFF = "off"
CHARGING_LOG_LOG_ONLY = "log_only"
CHARGING_LOG_SEND = "send"
CHARGING_LOG_MODES = [CHARGING_LOG_OFF, CHARGING_LOG_LOG_ONLY, CHARGING_LOG_SEND]
CONF_ENERGY_METER = "energy_meter"
CONF_VEHICLE_ENERGY = "vehicle_energy"
CONF_BATTERY_LEVEL = "battery_level"
CONF_ODOMETER = "odometer"
CONF_PLUG = "plug"
CONF_MIN_KWH = "min_kwh"
DEFAULT_MIN_KWH = 0.5

# Charging log: what goes into each entry (fixed values, or read from an entity)
CONF_NOTE = "note"
CONF_TIRES = "tires"
CONF_TIRES_ENTITY = "tires_entity"
CONF_DRIVING_STYLE = "driving_style"
CONF_DRIVING_STYLE_ENTITY = "driving_style_entity"
CONF_STREETS = "streets"
CONF_STREETS_ENTITY = "streets_entity"
CONF_AC_ENTITY = "ac_entity"
CONF_HEATING_ENTITY = "heating_entity"
CONF_TRAILER_ENTITY = "trailer_entity"
CONF_BC_CONSUMPTION = "bc_consumption_entity"
CONF_BC_QUANTITY = "bc_quantity_entity"
CONF_BC_SPEED = "bc_speed_entity"
NOT_SET = "none"

# Charging log: where the car charged
CONF_LOCATION_TRACKER = "location_tracker"
CONF_HOME_STATION = "home_station"
CONF_HOME_LOCATION = "home_location"
CONF_HOME_COUNTRY = "home_country"
CONF_SEND_POSITION = "send_position"

# Charging log: cost
CONF_COST_MODE = "cost_mode"
COST_NONE = "none"
COST_FIXED = "fixed"
COST_PRICE_ENTITY = "price_entity"
COST_COST_ENTITY = "cost_entity"
COST_MODES = [COST_NONE, COST_FIXED, COST_PRICE_ENTITY, COST_COST_ENTITY]
CONF_PRICE_PER_KWH = "price_per_kwh"
CONF_PRICE_ENTITY = "price_entity_id"
CONF_COST_ENTITY = "cost_entity_id"

# Fired for every charge the charging log finishes (sent, logged only, skipped, rejected)
EVENT_CHARGE_LOGGED = "spritmonitor_charge_logged"
API_FUELSORTS_URL = f"{API_BASE_URL}/fuelsorts.json"
API_TANK_FUELINGS_URL_TPL = f"{API_BASE_URL}/vehicle/{{vehicle_id}}/tank/{{tank_id}}/fuelings.json"
# Fuel sort "electricity", used when neither an earlier charge nor fuelsorts.json says otherwise
DEFAULT_ELECTRICITY_FUELSORT_ID = 19
QUANTITY_UNIT_KWH = 5

# Service constants
SERVICE_ADD_FUELING = "add_fueling"
def _country(value):
    """Spritmonitor's numeric country id. A code ("GB", "D", "DE") is turned into it, since
    Spritmonitor ignores letter codes and would store the entry without a country.

    An unknown value never fails the action (before 4.8.0 any value was accepted): it's logged
    and the entry is stored without a country, as Spritmonitor would have done.
    """
    if value is None or str(value).strip() == "":
        return None
    if (number := country_id(value)) is None:
        logging.getLogger(__package__).warning(
            "Unknown country %r: the entry is stored without a country. Use a Spritmonitor country "
            "id (1 to 43) or a country code such as GB, D or DE", value,
        )
    return number


def _clientid(value):
    """An optional id the caller generates for the entry, so a retry can't store it twice.

    Spritmonitor wants exactly 32 hexadecimal digits (e.g. an MD5 hash) and silently ignores
    anything else, so a wrong value is rejected here instead. An empty value means none.
    """
    if value is None:
        return None
    value = cv.string(value).strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9a-fA-F]{32}", value):
        raise vol.Invalid("clientid must be exactly 32 hexadecimal digits, for example an MD5 hash")
    return value


SERVICE_ADD_FUELING_SCHEMA = vol.Schema(
    {
        vol.Required("vehicle_device"): cv.string,
        # Optional since 4.8.0: the vehicle's fuel tank (an electric car's battery) by default
        vol.Optional("tank_id"): vol.Any(vol.Coerce(int), None),
        vol.Required("date"): cv.datetime,
        # Optional since 4.8.0: worked out from the odometer and the previous entry on the tank
        vol.Optional("trip"): vol.Any(vol.Coerce(float), None),
        vol.Required("quantity"): vol.Coerce(float),
        vol.Required("type"): cv.string,
        # Optional since 4.8.0: the same as the previous entry on the tank
        vol.Optional("fuelsort_id"): vol.Any(vol.Coerce(int), None),
        vol.Optional("quantity_unit_id"): vol.Any(vol.Coerce(int), None),
        vol.Optional("odometer"): vol.Any(vol.Coerce(float), None),
        # Read when odometer isn't given, converted to the vehicle's distance unit
        vol.Optional("odometer_entity"): vol.Any(cv.entity_id, None),
        vol.Optional("price"): vol.Any(vol.Coerce(float), None),
        vol.Optional("currency_id"): vol.Any(vol.Coerce(int), None),
        vol.Optional("pricetype"): vol.Any(vol.Coerce(int), None),
        vol.Optional("note"): vol.Any(cv.string, None),
        vol.Optional("stationname"): vol.Any(cv.string, None),
        vol.Optional("location"): vol.Any(cv.string, None),
        vol.Optional("country"): _country,
        vol.Optional("bc_consumption"): vol.Any(vol.Coerce(float), None),
        vol.Optional("bc_quantity"): vol.Any(vol.Coerce(float), None),
        vol.Optional("bc_speed"): vol.Any(vol.Coerce(float), None),
        vol.Optional("latitude"): vol.Any(vol.Coerce(float), None),
        vol.Optional("longitude"): vol.Any(vol.Coerce(float), None),
        vol.Optional("percentage"): vol.Any(vol.Coerce(int), None),
        vol.Optional("charging_power"): vol.Any(vol.Coerce(float), None),
        vol.Optional("charging_duration"): vol.Any(vol.Coerce(int), None),
        vol.Optional("charge_info_ac_dc"): vol.Any(cv.string, None),
        vol.Optional("charge_info_source"): vol.Any(cv.string, None),
        vol.Optional("streets"): vol.Any([cv.string], None),
        vol.Optional("attributes_tires"): vol.Any(cv.string, None),
        vol.Optional("attributes_driving_style"): vol.Any(cv.string, None),
        vol.Optional("attributes_ac"): vol.Any(bool, None),
        vol.Optional("attributes_heating"): vol.Any(bool, None),
        vol.Optional("attributes_trailer"): vol.Any(bool, None),
        vol.Optional("clientid"): _clientid,
    }
)
