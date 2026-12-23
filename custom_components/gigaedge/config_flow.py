"""Pair a local assistant."""
from homeassistant import config_entries
from homeassistant.helpers import selector
try:
    import probatio as vol
except ImportError:  # Older HA Core versions use Voluptuous schemas.
    import voluptuous as vol

from . import DOMAIN
from .client import request


class GigaEdgeFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                await request(user_input)
            except ValueError:
                errors["base"] = "invalid_auth"
            except (OSError, EOFError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"{user_input['host'].lower()}:{user_input['port']}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Гига Ёж", data=user_input)
        schema = {
            vol.Required("host"): str,
            vol.Required("port", default=10350): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            vol.Required("agent_key"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        }
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)
