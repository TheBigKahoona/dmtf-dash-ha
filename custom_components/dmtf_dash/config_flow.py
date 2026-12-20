"""Config flow for DMTF DASH integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResult

from .const import CONF_SAVE_ANYWAY, DEFAULT_PORT, DEFAULT_TIMEOUT, DOMAIN
from .dash_client import DashClient

_LOGGER = logging.getLogger(__name__)


class DashConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DMTF DASH."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial setup step."""
        errors: dict[str, str] = {}
        defaults: dict[str, Any] = {
            CONF_HOST: "",
            CONF_PORT: DEFAULT_PORT,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
            CONF_SAVE_ANYWAY: False,
        }

        if user_input is not None:
            defaults.update(user_input)
            host = user_input[CONF_HOST].strip()
            port = int(user_input[CONF_PORT])
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            save_anyway = bool(user_input.get(CONF_SAVE_ANYWAY, False))

            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()

            client = DashClient(
                host=host,
                port=port,
                username=username,
                password=password,
                timeout=DEFAULT_TIMEOUT,
            )

            try:
                result = await self.hass.async_add_executor_job(client.get_power_status)
                if result.get("ok"):
                    return self.async_create_entry(
                        title=f"DASH ({host})",
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_USERNAME: username,
                            CONF_PASSWORD: password,
                        },
                    )
                if result.get("status") == 401:
                    errors["base"] = "invalid_auth"
                else:
                    errors["base"] = "cannot_connect"
            except Exception as err:
                _LOGGER.debug("DASH connection test failed: %s", err)
                errors["base"] = "cannot_connect"

            if save_anyway:
                return self.async_create_entry(
                    title=f"DASH ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults[CONF_HOST]): str,
                vol.Required(CONF_PORT, default=defaults[CONF_PORT]): int,
                vol.Required(CONF_USERNAME, default=defaults[CONF_USERNAME]): str,
                vol.Required(CONF_PASSWORD, default=defaults[CONF_PASSWORD]): str,
                vol.Optional(
                    CONF_SAVE_ANYWAY, default=defaults[CONF_SAVE_ANYWAY]
                ): bool,
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )