"""Support for DayBetter switches."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DayBetterCoordinator
from .device_classify import (
    classify_device,
    device_display_name,
    device_identifier,
    device_is_on,
    device_model_name,
    is_device_online,
)

_LOGGER = logging.getLogger("custom_components.daybetter_services")

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up DayBetter switches from a config entry."""
    runtime = hass.data[DOMAIN][entry.entry_id]
    coordinator: DayBetterCoordinator = runtime["coordinator"]
    known_ids: set[str] = set()

    @callback
    def _async_add_switches() -> None:
        devices = coordinator.data.get("devices", {})
        pids_data = coordinator.data.get("pids", {})
        new_entities: list[DayBetterSwitch] = []
        for device in devices.values():
            identifier = device_identifier(device)
            if classify_device(device, pids_data) == "switch" and identifier not in known_ids:
                known_ids.add(identifier)
                new_entities.append(DayBetterSwitch(coordinator, identifier))
        if new_entities:
            async_add_entities(new_entities)

    _async_add_switches()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_switches))


class DayBetterSwitch(CoordinatorEntity[DayBetterCoordinator], SwitchEntity):
    """Representation of a DayBetter switch."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: DayBetterCoordinator, device_id: str) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)
        self._device_id = device_id
        device = self._device or {}
        self._attr_unique_id = str(device.get("deviceName") or device_id)
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_display_name(device),
            manufacturer="DayBetter",
            model=device_model_name(device, "switch"),
        )

    @property
    def _device(self) -> dict[str, Any] | None:
        """Return the latest coordinator snapshot for this switch."""
        return self.coordinator.data.get("devices", {}).get(self._device_id)

    @property
    def available(self) -> bool:
        """Return True when the coordinator and the device are online."""
        return super().available and is_device_online(self._device)

    @property
    def is_on(self) -> bool:
        """Return true if switch is on."""
        return device_is_on(self._device)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        device = self._device
        if not device or not device.get("deviceName"):
            return
        result = await self.coordinator.api.control_device(
            device["deviceName"],
            True,
            None,
            None,
            None,
        )
        if result.get("code", 1):
            device["on"] = True
            device["deviceState"] = 1
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        device = self._device
        if not device or not device.get("deviceName"):
            return
        result = await self.coordinator.api.control_device(
            device["deviceName"],
            False,
            None,
            None,
            None,
        )
        if result.get("code", 1):
            device["on"] = False
            device["deviceState"] = 0
            self.async_write_ha_state()
