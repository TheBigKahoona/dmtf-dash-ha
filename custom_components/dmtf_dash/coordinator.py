"""DataUpdateCoordinator for DMTF DASH."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_MISSED_POLLS_TOLERANCE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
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
        scan_interval = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{client.host}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.entry = entry
        self.client = client
        self.last_action_status: str = "Idle"
        self._consecutive_failures: int = 0
        self._last_good_data: dict[str, Any] | None = None

    def _handle_failure(self, error_msg: str, status: int | None = None) -> dict[str, Any]:
        self._consecutive_failures += 1
        if (
            self._last_good_data is not None
            and self._consecutive_failures <= DEFAULT_MISSED_POLLS_TOLERANCE
        ):
            _LOGGER.debug(
                "DASH poll failed for %s (%s) — keeping last good state (%s/%s)",
                self.client.host,
                error_msg,
                self._consecutive_failures,
                DEFAULT_MISSED_POLLS_TOLERANCE,
            )
            return self._last_good_data

        suffix = f" (HTTP {status})" if status is not None and f"HTTP {status}" not in error_msg else ""
        raise UpdateFailed(f"DASH unreachable at {self.client.host}: {error_msg}{suffix}")

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch live power state from the DASH NIC."""
        try:
            result = await self.hass.async_add_executor_job(self.client.get_power_status)
        except Exception as err:
            _LOGGER.debug("DASH status query failed for %s: %s", self.client.host, err)
            return self._handle_failure(str(err))

        if not result.get("ok"):
            status = result.get("status")
            _LOGGER.debug(
                "DASH status returned HTTP %s for %s",
                status,
                self.client.host,
            )
            return self._handle_failure(f"HTTP {status}", status=status)

        self._consecutive_failures = 0
        self._last_good_data = result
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

        if result.get("async_job"):
            self.last_action_status = (
                f"Accepted ({command} -> async job, HTTP {result.get('status')}, rv=4096)"
            )
        elif result.get("ok"):
            self.last_action_status = f"OK ({command} -> HTTP {result.get('status')})"
        else:
            self.last_action_status = (
                f"Failed ({command} -> HTTP {result.get('status')}, "
                f"rv={result.get('return_value')})"
            )

        await self.async_request_refresh()
        return result
