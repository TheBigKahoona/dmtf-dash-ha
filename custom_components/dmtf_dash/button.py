"""Buttons for DMTF DASH."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DashCoordinator


@dataclass(frozen=True, kw_only=True)
class DashButtonDescription:
    """Description of a DMTF DASH action button."""

    key: str
    name: str
    icon: str
    command: str
    entity_category: EntityCategory | None = None


BUTTONS: tuple[DashButtonDescription, ...] = (
    DashButtonDescription(
        key="query",
        name="Query Status",
        icon="mdi:refresh",
        command="status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DashButtonDescription(key="on", name="Power On", icon="mdi:power", command="on"),
    DashButtonDescription(
        key="off",
        name="Power Off (Soft Graceful)",
        icon="mdi:power-standby",
        command="off",
    ),
    DashButtonDescription(
        key="softoff",
        name="Power Off (Soft)",
        icon="mdi:power-sleep",
        command="softoff",
    ),
    DashButtonDescription(
        key="hardoff",
        name="Power Off (Hard)",
        icon="mdi:power-plug-off",
        command="hardoff",
    ),
    DashButtonDescription(key="reset", name="Reset", icon="mdi:restart", command="reset"),
    DashButtonDescription(key="cycle", name="Power Cycle", icon="mdi:restart-alert", command="cycle"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up DMTF DASH buttons."""
    coordinator: DashCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [DashActionButton(coordinator, entry, desc) for desc in BUTTONS]
    )


class DashActionButton(CoordinatorEntity[DashCoordinator], ButtonEntity):
    """Button entity to query or control a DASH device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DashCoordinator,
        entry: ConfigEntry,
        desc: DashButtonDescription,
    ) -> None:
        super().__init__(coordinator)
        self._desc = desc
        self._attr_unique_id = f"{entry.entry_id}_{desc.key}"
        self._attr_name = desc.name
        self._attr_icon = desc.icon
        self._attr_entity_category = desc.entity_category
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="DMTF DASH",
            model="WS-Man Out-of-Band Controller",
        )

    async def async_press(self) -> None:
        """Handle button press."""
        if self._desc.command == "status":
            self.coordinator.last_action_status = "Querying status..."
            self.coordinator.async_update_listeners()
            await self.coordinator.async_request_refresh()
            if self.coordinator.last_update_success:
                state = (self.coordinator.data or {}).get("state", "Unknown")
                self.coordinator.last_action_status = f"Updated: {state}"
            else:
                self.coordinator.last_action_status = "Update failed (unreachable)"
            self.coordinator.async_update_listeners()
            return

        await self.coordinator.async_send_power_action(self._desc.command)
