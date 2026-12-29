"""Data update coordinator for DayBetter Services."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, poll_interval_for_entry
from .daybetter_api import DayBetterApi, DayBetterApiError, DayBetterAuthError

_LOGGER = logging.getLogger(__name__)


class DayBetterCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch DayBetter cloud data on a staggered interval of at least 5 minutes."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: DayBetterApi,
    ) -> None:
        """Initialize the coordinator."""
        interval = poll_interval_for_entry(entry.entry_id)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=interval,
        )
        self.api = api
        _LOGGER.debug(
            "DayBetter polling interval for entry %s is %s seconds",
            entry.entry_id,
            int(interval.total_seconds()),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest device snapshot and drop devices removed from the account."""
        try:
            snapshot = await self.api.fetch_snapshot()
        except DayBetterAuthError as err:
            raise ConfigEntryAuthFailed from err
        except DayBetterApiError as err:
            raise UpdateFailed(str(err)) from err

        self._async_remove_stale_devices(set(snapshot.get("devices", {})))
        return snapshot

    def _async_remove_stale_devices(self, current_ids: set[str]) -> None:
        """Remove registry devices that are no longer returned by the cloud."""
        device_registry = dr.async_get(self.hass)
        for device_entry in dr.async_entries_for_config_entry(
            device_registry, self.config_entry.entry_id
        ):
            identifiers = {
                identifier[1]
                for identifier in device_entry.identifiers
                if identifier[0] == DOMAIN
            }
            if identifiers and identifiers.isdisjoint(current_ids):
                _LOGGER.info(
                    "Removing DayBetter device %s because it is no longer in the account",
                    device_entry.name or device_entry.id,
                )
                device_registry.async_remove_device(device_entry.id)
