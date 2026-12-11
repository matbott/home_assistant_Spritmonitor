# Contenido para: config_flow.py

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol
import aiohttp
import logging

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
)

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
    _attr_translation_domain = DOMAIN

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
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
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
                    self.hass.config_entries.async_update_entry(
                        entry,
                        data={**entry.data, CONF_BEARER_TOKEN: bearer_token, CONF_APP_TOKEN: app_token},
                    )
                    await self.hass.config_entries.async_reload(entry.entry_id)
                    return self.async_abort(reason="reauth_successful")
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
        headers = { "Application-Id": app_token, "Authorization": bearer_token }
        async with session.get(API_VEHICLES_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
            if response.status in AUTH_ERROR_STATUSES:
                raise InvalidAuth
            response.raise_for_status()
            vehicles = await response.json()
            return next((v for v in vehicles if v["id"] == vehicle_id), None)