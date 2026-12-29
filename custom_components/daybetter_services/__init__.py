"""The DayBetter Services integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .coordinator import DayBetterCoordinator
from .daybetter_api import DayBetterApi

PLATFORMS: list[Platform] = [Platform.LIGHT, Platform.SWITCH, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up DayBetter Services from a config entry."""
    api = DayBetterApi(hass, entry.data["token"])
    coordinator = DayBetterCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "coordinator": coordinator,
        "devices": list(coordinator.data.get("devices", {}).values()),
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow removing a device that is no longer reported by the cloud."""
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}
    coordinator: DayBetterCoordinator | None = runtime.get("coordinator")
    known_ids: set[str] = set()
    if coordinator is not None and coordinator.data:
        known_ids = set(coordinator.data.get("devices", {}))
    return not any(
        identifier[0] == DOMAIN and identifier[1] in known_ids
        for identifier in device_entry.identifiers
    )
