"""Request headers for the Spritmonitor API."""

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration

from .const import DOMAIN

USER_AGENT_PRODUCT = "HomeAssistant-Spritmonitor"


@callback
def user_agent(hass: HomeAssistant) -> str:
    """This integration's User-Agent, e.g. "HomeAssistant-Spritmonitor/4.8.0 HomeAssistant/2026.12.2".

    Spritmonitor asked for it (#38): with Home Assistant's default User-Agent they can't tell
    this integration's requests from a user's own rest_command, or see which version sent them.
    The version comes from manifest.json.
    """
    try:
        version = async_get_loaded_integration(hass, DOMAIN).version
    except IntegrationNotLoaded:
        version = None
    product = f"{USER_AGENT_PRODUCT}/{version}" if version else USER_AGENT_PRODUCT
    return f"{product} HomeAssistant/{HA_VERSION}"


@callback
def build_headers(hass: HomeAssistant, app_token: str, bearer_token: str) -> dict:
    """Headers for a Spritmonitor API call."""
    return {
        "Accept": "application/json",
        "Application-Id": app_token,
        "Authorization": bearer_token,
        "User-Agent": user_agent(hass),
    }
