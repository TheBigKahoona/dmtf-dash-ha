"""Sensors for DMTF DASH."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DashCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up DMTF DASH sensors."""
    coordinator: DashCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            DashPowerStateSensor(coordinator, entry),
            DashLastActionSensor(coordinator, entry),
        ]
    )


class _DashBaseSensor(CoordinatorEntity[DashCoordinator], SensorEntity):
    """Base class for DMTF DASH sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DashCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        host = entry.data[CONF_HOST]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"DASH ({host})",
            manufacturer="DMTF DASH",
            model="WS-Man Out-of-Band Controller",
        )


class DashPowerStateSensor(_DashBaseSensor):
    """Reports the target machine's power state."""

    _attr_name = "Power State"
    _attr_icon = "mdi:power"

    def __init__(self, coordinator: DashCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_power_state"

    @property
    def native_value(self) -> str:
        data = self.coordinator.data or {}
        return str(data.get("state", "Unknown"))


class DashLastActionSensor(_DashBaseSensor):
    """Reports pending or last completed command status."""

    _attr_name = "Command Status"
    _attr_icon = "mdi:information-outline"

    def __init__(self, coordinator: DashCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_command_status"

    @property
    def native_value(self) -> str:
        return self.coordinator.last_action_status