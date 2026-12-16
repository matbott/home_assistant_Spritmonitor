# Contenido para: config_flow.py

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol
import aiohttp
import logging

from .api import build_headers
from .const import (
    DOMAIN,
    DEFAULT_APP_TOKEN,
    DEFAULT_UPDATE_INTERVAL,
    API_VEHICLES_URL,
    TOKEN_URL,
    AUTH_ERROR_STATUSES,
    BEARER_PREFIX,
    CONF_VEHICLE_ID,
    CONF_APP_TOKEN,
    CONF_BEARER_TOKEN,
    CONF_UPDATE_INTERVAL,
    CONF_VEHICLE_TYPE,
    CONF_CURRENCY,
    VEHICLE_TYPE_COMBUSTION,
    VEHICLE_TYPE_ELECTRIC,
    VEHICLE_TYPE_PHEV,
    CONF_CHARGING_LOG,
    CHARGING_LOG_MODES,
    CHARGING_LOG_OFF,
    CONF_ENERGY_METER,
    CONF_VEHICLE_ENERGY,
    CONF_BATTERY_LEVEL,
    CONF_ODOMETER,
    CONF_PLUG,
    CONF_MIN_KWH,
    DEFAULT_MIN_KWH,
    CONF_NOTE,
    CONF_TIRES,
    CONF_TIRES_ENTITY,
    CONF_DRIVING_STYLE,
    CONF_DRIVING_STYLE_ENTITY,
    CONF_STREETS,
    CONF_STREETS_ENTITY,
    CONF_AC_ENTITY,
    CONF_HEATING_ENTITY,
    CONF_TRAILER_ENTITY,
    CONF_BC_CONSUMPTION,
    CONF_BC_QUANTITY,
    CONF_BC_SPEED,
    NOT_SET,
    CONF_LOCATION_TRACKER,
    CONF_HOME_STATION,
    CONF_HOME_LOCATION,
    CONF_HOME_COUNTRY,
    CONF_SEND_POSITION,
    CONF_COST_MODE,
    COST_MODES,
    COST_NONE,
    COST_FIXED,
    COST_PRICE_ENTITY,
    COST_COST_ENTITY,
    CONF_PRICE_PER_KWH,
    CONF_PRICE_ENTITY,
    CONF_COST_ENTITY,
)
from .entry_fields import COUNTRY_IDS, DRIVING_STYLES, STREETS, TIRES

_LOGGER = logging.getLogger(__name__)


class InvalidAuth(Exception):
    """Spritmonitor refused the Application ID or Bearer Token."""

def normalize_bearer_token(token: str) -> str:
    """Prepend the "Bearer " prefix if the user pasted the raw token only."""
    token = token.strip()
    if token.lower().startswith(BEARER_PREFIX.lower()):
        return token
    return f"{BEARER_PREFIX}{token}"

class SpritmonitorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return SpritmonitorOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry) -> bool:
        # The options hold the charging log, which needs an electricity tank
        return config_entry.data.get(CONF_VEHICLE_TYPE) != VEHICLE_TYPE_COMBUSTION

    async def async_step_user(self, user_input=None):
        errors = {}
        
        if user_input is not None:
            user_input[CONF_BEARER_TOKEN] = normalize_bearer_token(user_input[CONF_BEARER_TOKEN])
            # Checked before the try block: the abort it raises must not be caught as a
            # connection error below.
            await self.async_set_unique_id(f"spritmonitor_{user_input[CONF_VEHICLE_ID]}")
            self._abort_if_unique_id_configured()
            try:
                session = async_get_clientsession(self.hass)
                vehicle_info = await self._get_vehicle_info(
                    session, user_input[CONF_VEHICLE_ID], user_input[CONF_APP_TOKEN], user_input[CONF_BEARER_TOKEN]
                )
                if vehicle_info:
                    make = vehicle_info.get("make", "")
                    model = vehicle_info.get("model", "")
                    title = f"{make} {model}".strip() if make and model else f"Spritmonitor Vehicle {user_input[CONF_VEHICLE_ID]}"
                    return self.async_create_entry(title=title, data=user_input)
                else:
                    errors["base"] = "invalid_auth"
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except aiohttp.ClientError:
                errors["base"] = "cannot_connect"
            except Exception as e:
                _LOGGER.error("Error during configuration: %s", e)
                errors["base"] = "cannot_connect"

        # --- DATA_SCHEMA SIMPLIFICADO ---
        data_schema = vol.Schema({
            vol.Required(CONF_VEHICLE_ID): int,
            vol.Required(CONF_APP_TOKEN, default=DEFAULT_APP_TOKEN): str,
            vol.Required(CONF_BEARER_TOKEN): str,
            vol.Required(CONF_VEHICLE_TYPE, default=VEHICLE_TYPE_COMBUSTION): vol.In([
                VEHICLE_TYPE_COMBUSTION, 
                VEHICLE_TYPE_ELECTRIC,
                VEHICLE_TYPE_PHEV,
            ]),
            vol.Required(CONF_CURRENCY, default=self.hass.config.currency): str,
            vol.Required(CONF_UPDATE_INTERVAL, default=DEFAULT_UPDATE_INTERVAL): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=24)
            )
        })

        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors,
            description_placeholders={"token_url": TOKEN_URL},
        )

    async def async_step_reauth(self, entry_data):
        """Spritmonitor refused the stored token: ask the user for a new one."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}

        if user_input is not None:
            bearer_token = normalize_bearer_token(user_input[CONF_BEARER_TOKEN])
            app_token = user_input[CONF_APP_TOKEN].strip()
            try:
                session = async_get_clientsession(self.hass)
                vehicle_info = await self._get_vehicle_info(
                    session, entry.data[CONF_VEHICLE_ID], app_token, bearer_token
                )
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except aiohttp.ClientError:
                errors["base"] = "cannot_connect"
            except Exception as e:
                _LOGGER.error("Error during re-authentication: %s", e)
                errors["base"] = "cannot_connect"
            else:
                if vehicle_info:
                    # Saves the new token, reloads the vehicle and closes the prompt
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_BEARER_TOKEN: bearer_token, CONF_APP_TOKEN: app_token}
                    )
                # The new token works but belongs to an account without this vehicle
                errors["base"] = "invalid_auth"

        data_schema = vol.Schema({
            vol.Required(CONF_BEARER_TOKEN): str,
            vol.Required(CONF_APP_TOKEN, default=entry.data.get(CONF_APP_TOKEN, DEFAULT_APP_TOKEN)): str,
        })
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=data_schema, errors=errors,
            description_placeholders={"token_url": TOKEN_URL, "name": entry.title},
        )

    async def _get_vehicle_info(self, session: aiohttp.ClientSession, vehicle_id: int, app_token: str, bearer_token: str) -> dict | None:
        headers = build_headers(self.hass, app_token, bearer_token)
        async with session.get(API_VEHICLES_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
            if response.status in AUTH_ERROR_STATUSES:
                raise InvalidAuth
            response.raise_for_status()
            vehicles = await response.json()
            return next((v for v in vehicles if v["id"] == vehicle_id), None)

def _entity(domain=None, device_class: str | None = None) -> selector.EntitySelector:
    config = {}
    if domain:
        config["domain"] = domain
    if device_class:
        config["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def _choice(options: list[str], key: str, multiple: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, translation_key=key, multiple=multiple,
            mode=selector.SelectSelectorMode.LIST if multiple else selector.SelectSelectorMode.DROPDOWN,
        )
    )


_TEXT = selector.TextSelector()
# Entities whose state can say which tyres, driving style or roads (helpers, selects, templates)
_STATE_ENTITY = _entity(["input_select", "select", "sensor", "input_text", "text"])

CHARGING_LOG_SCHEMA = vol.Schema({
    vol.Required(CONF_CHARGING_LOG, default=CHARGING_LOG_OFF): selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=CHARGING_LOG_MODES, translation_key="charging_log_mode",
            mode=selector.SelectSelectorMode.LIST,
        )
    ),
    vol.Optional(CONF_ENERGY_METER): _entity("sensor", "energy"),
    vol.Optional(CONF_VEHICLE_ENERGY): _entity("sensor", "energy"),
    vol.Optional(CONF_ODOMETER): _entity("sensor"),
    vol.Optional(CONF_BATTERY_LEVEL): _entity("sensor", "battery"),
    vol.Optional(CONF_PLUG): _entity("binary_sensor"),
    vol.Required(CONF_MIN_KWH, default=DEFAULT_MIN_KWH): selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=10, step=0.1, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX
        )
    ),
})

DETAILS_SCHEMA = vol.Schema({
    vol.Optional(CONF_NOTE): _TEXT,
    vol.Required(CONF_TIRES, default=NOT_SET): _choice([NOT_SET, *TIRES], "tires"),
    vol.Optional(CONF_TIRES_ENTITY): _STATE_ENTITY,
    vol.Required(CONF_DRIVING_STYLE, default=NOT_SET): _choice([NOT_SET, *DRIVING_STYLES], "driving_style"),
    vol.Optional(CONF_DRIVING_STYLE_ENTITY): _STATE_ENTITY,
    vol.Optional(CONF_STREETS, default=[]): _choice(list(STREETS), "streets", multiple=True),
    vol.Optional(CONF_STREETS_ENTITY): _STATE_ENTITY,
    vol.Optional(CONF_AC_ENTITY): _entity(),
    vol.Optional(CONF_HEATING_ENTITY): _entity(),
    vol.Optional(CONF_TRAILER_ENTITY): _entity(),
    vol.Optional(CONF_BC_CONSUMPTION): _entity("sensor"),
    vol.Optional(CONF_BC_QUANTITY): _entity("sensor"),
    vol.Optional(CONF_BC_SPEED): _entity("sensor"),
})

PLACE_SCHEMA = vol.Schema({
    vol.Optional(CONF_LOCATION_TRACKER): _entity(["device_tracker", "person"]),
    vol.Optional(CONF_HOME_STATION): _TEXT,
    vol.Optional(CONF_HOME_LOCATION): _TEXT,
    # The countries Spritmonitor knows, named in the user's language by Home Assistant
    vol.Optional(CONF_HOME_COUNTRY): selector.CountrySelector(
        selector.CountrySelectorConfig(countries=list(COUNTRY_IDS))
    ),
    vol.Required(CONF_SEND_POSITION, default=False): selector.BooleanSelector(),
})

COST_SCHEMA = vol.Schema({
    vol.Required(CONF_COST_MODE, default=COST_NONE): _choice(COST_MODES, "cost_mode"),
    vol.Optional(CONF_PRICE_PER_KWH): selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=10, step=0.001, mode=selector.NumberSelectorMode.BOX)
    ),
    vol.Optional(CONF_PRICE_ENTITY): _entity(["sensor", "input_number", "number"]),
    vol.Optional(CONF_COST_ENTITY): _entity(["sensor", "input_number", "number"]),
})

# The options each page owns: saving a page replaces exactly these, so a cleared field is cleared
PAGES = {
    "charging_log": CHARGING_LOG_SCHEMA,
    "details": DETAILS_SCHEMA,
    "place": PLACE_SCHEMA,
    "cost": COST_SCHEMA,
}


class SpritmonitorOptionsFlow(config_entries.OptionsFlowWithReload):
    """Options of a vehicle: the charging log. Saving a page reloads the vehicle."""

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=list(PAGES))

    async def async_step_charging_log(self, user_input=None):
        errors = {}
        if user_input is not None and user_input[CONF_CHARGING_LOG] != CHARGING_LOG_OFF:
            if not user_input.get(CONF_ODOMETER):
                errors[CONF_ODOMETER] = "odometer_required"
            if not (user_input.get(CONF_ENERGY_METER) or user_input.get(CONF_VEHICLE_ENERGY)):
                errors["base"] = "energy_required"
            elif not user_input.get(CONF_ENERGY_METER) and not user_input.get(CONF_BATTERY_LEVEL):
                # Without a meter, the battery level is what shows the car is charging
                errors[CONF_BATTERY_LEVEL] = "battery_required"
        return self._page("charging_log", user_input, errors)

    async def async_step_details(self, user_input=None):
        return self._page("details", user_input, {})

    async def async_step_place(self, user_input=None):
        return self._page("place", user_input, {})

    async def async_step_cost(self, user_input=None):
        errors = {}
        if user_input is not None:
            mode = user_input[CONF_COST_MODE]
            if mode == COST_FIXED and not user_input.get(CONF_PRICE_PER_KWH):
                errors[CONF_PRICE_PER_KWH] = "price_required"
            elif mode == COST_PRICE_ENTITY and not user_input.get(CONF_PRICE_ENTITY):
                errors[CONF_PRICE_ENTITY] = "entity_required"
            elif mode == COST_COST_ENTITY and not user_input.get(CONF_COST_ENTITY):
                errors[CONF_COST_ENTITY] = "entity_required"
        return self._page("cost", user_input, errors)

    def _page(self, page: str, user_input, errors: dict):
        schema = PAGES[page]
        if user_input is not None and not errors:
            keys = {str(key) for key in schema.schema}
            options = {key: value for key, value in self.config_entry.options.items() if key not in keys}
            return self.async_create_entry(data={**options, **user_input})
        suggested = dict(user_input or self.config_entry.options)
        if page == "place" and CONF_HOME_COUNTRY not in suggested and self.hass.config.country in COUNTRY_IDS:
            # Start from Home Assistant's own country
            suggested[CONF_HOME_COUNTRY] = self.hass.config.country
        return self.async_show_form(
            step_id=page,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )
