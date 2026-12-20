"""DataUpdateCoordinator for DMTF DASH."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DEFAULT_SCAN_INTERVAL, DOMAIN
from .dash_client import DashClient

_LOGGER = logging.getLogger(__name__)


class DashCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage polling and commands for a DASH device."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: DashClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.data[CONF_HOST]}",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.entry = entry
        self.client = client
        self.last_action_status: str = "Idle"

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch live power state from the DASH NIC."""
        try:
            result = await self.hass.async_add_executor_job(self.client.get_power_status)
        except Exception as err:
            _LOGGER.debug("DASH status query failed for %s: %s", self.client.host, err)
            return {"ok": False, "state": "Unavailable", "error": str(err)}

        if not result.get("ok"):
            _LOGGER.debug(
                "DASH status returned HTTP %s for %s",
                result.get("status"),
                self.client.host,
            )
            return {
                "ok": False,
                "state": "Unavailable",
                "status": result.get("status"),
                "error": f"HTTP {result.get('status')}",
            }

        return result

    async def async_send_power_action(self, command: str) -> dict[str, Any]:
        """Send a power command and refresh status."""
        self.last_action_status = f"Sending {command}..."
        self.async_update_listeners()

        try:
            result = await self.hass.async_add_executor_job(
                self.client.send_power_action, command
            )
        except Exception as err:
            self.last_action_status = f"Error ({command}): {err}"
            self.async_update_listeners()
            return {"ok": False, "error": str(err)}

        if result.get("ok"):
            self.last_action_status = f"OK ({command} -> HTTP {result.get('status')})"
        else:
            self.last_action_status = (
                f"Failed ({command} -> HTTP {result.get('status')}, "
                f"rv={result.get('return_value')})"
            )

        await self.async_request_refresh()
        return result