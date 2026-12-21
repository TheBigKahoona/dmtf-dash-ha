"""Config flow for DMTF DASH integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_SAVE_ANYWAY,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DOMAIN,
    SETUP_TEST_TIMEOUT,
)
from .dash_client import DashClient

_LOGGER = logging.getLogger(__name__)


class DashConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DMTF DASH."""

    VERSION = 1

    def __init__(self) -> None:
        self._pending_input: dict[str, Any] = {}
        self._test_task: asyncio.Task[dict[str, Any]] | None = None
        self._test_error: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DashOptionsFlowHandler:
        """Return the options flow handler."""
        return DashOptionsFlowHandler()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show prerequisites confirmation before asking for credentials."""
        if user_input is not None:
            return await self.async_step_credentials()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({}),
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Prompt for DASH host/credentials and start connection test."""
        errors: dict[str, str] = {}
        defaults: dict[str, Any] = {
            CONF_NAME: "",
            CONF_HOST: "",
            CONF_PORT: DEFAULT_PORT,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
            CONF_SAVE_ANYWAY: False,
        }
        defaults.update(self._pending_input)

        if self._test_error:
            errors["base"] = self._test_error
            self._test_error = None

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input[CONF_PORT])
            name = user_input.get(CONF_NAME, "").strip() or f"DASH ({host})"
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            save_anyway = bool(user_input.get(CONF_SAVE_ANYWAY, False))

            self._pending_input = {
                CONF_NAME: name,
                CONF_HOST: host,
                CONF_PORT: port,
                CONF_USERNAME: username,
                CONF_PASSWORD: password,
                CONF_SAVE_ANYWAY: save_anyway,
            }

            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()

            self._test_task = None
            return await self.async_step_test_connection()

        schema = vol.Schema(
            {
                vol.Optional(CONF_NAME, default=defaults[CONF_NAME]): str,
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
            step_id="credentials",
            data_schema=schema,
            errors=errors,
        )

    async def _run_connection_test(self) -> dict[str, Any]:
        client = DashClient(
            host=self._pending_input[CONF_HOST],
            port=self._pending_input[CONF_PORT],
            username=self._pending_input[CONF_USERNAME],
            password=self._pending_input[CONF_PASSWORD],
            timeout=DEFAULT_TIMEOUT,
        )
        return await asyncio.wait_for(
            self.hass.async_add_executor_job(client.get_power_status),
            timeout=SETUP_TEST_TIMEOUT,
        )

    async def async_step_test_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Run the DASH handshake with a progress spinner."""
        if not self._test_task:
            self._test_task = self.hass.async_create_task(self._run_connection_test())

        if not self._test_task.done():
            return self.async_show_progress(
                step_id="test_connection",
                progress_action="testing_connection",
                progress_task=self._test_task,
            )

        try:
            result = self._test_task.result()
            if result.get("ok"):
                return self.async_show_progress_done(next_step_id="finish_success")
            self._test_error = (
                "invalid_auth" if result.get("status") == 401 else "cannot_connect"
            )
        except TimeoutError:
            _LOGGER.debug("DASH connection test timed out after %ss", SETUP_TEST_TIMEOUT)
            self._test_error = "timeout"
        except Exception as err:
            _LOGGER.debug("DASH connection test failed: %s", err)
            self._test_error = "cannot_connect"
        finally:
            self._test_task = None

        if self._pending_input.get(CONF_SAVE_ANYWAY):
            return self.async_show_progress_done(next_step_id="finish_success")

        return self.async_show_progress_done(next_step_id="credentials")

    async def async_step_finish_success(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Create the config entry."""
        data = self._pending_input
        return self.async_create_entry(
            title=data[CONF_NAME],
            data={
                CONF_NAME: data[CONF_NAME],
                CONF_HOST: data[CONF_HOST],
                CONF_PORT: data[CONF_PORT],
                CONF_USERNAME: data[CONF_USERNAME],
                CONF_PASSWORD: data[CONF_PASSWORD],
            },
        )


class DashOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options/reconfigure for an existing DASH entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage connection and polling options."""
        if user_input is not None:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                title=user_input[CONF_NAME].strip() or self.config_entry.title,
            )
            return self.async_create_entry(title="", data=user_input)

        data = self.config_entry.data
        opts = self.config_entry.options

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_NAME,
                    default=opts.get(CONF_NAME, data.get(CONF_NAME, self.config_entry.title)),
                ): str,
                vol.Required(
                    CONF_HOST,
                    default=opts.get(CONF_HOST, data[CONF_HOST]),
                ): str,
                vol.Required(
                    CONF_PORT,
                    default=int(opts.get(CONF_PORT, data.get(CONF_PORT, DEFAULT_PORT))),
                ): int,
                vol.Required(
                    CONF_USERNAME,
                    default=opts.get(CONF_USERNAME, data[CONF_USERNAME]),
                ): str,
                vol.Required(
                    CONF_PASSWORD,
                    default=opts.get(CONF_PASSWORD, data[CONF_PASSWORD]),
                ): str,
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                ): vol.All(vol.Coerce(int), vol.Range(min=15, max=3600)),
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema)