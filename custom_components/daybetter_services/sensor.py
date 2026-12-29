"""Support for DayBetter temperature & humidity sensors."""

from __future__ import annotations

import logging
from typing import Any, Literal

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature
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
    device_model_name,
    is_device_online,
)

_LOGGER = logging.getLogger("custom_components.daybetter_services")

PARALLEL_UPDATES = 0

SensorKind = Literal["temperature", "humidity", "battery"]


def _safe_int(value: Any) -> int | None:
    """Cast a raw value to int if possible."""
    if value is None:
        return None
    try:
        if isinstance(value, str):
            value = value.strip()
            if value == "":
                return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _read_first_existing(dev: dict[str, Any], keys: list[str]) -> Any | None:
    """Try to read value from multiple possible keys (top-level or nested)."""
    for key in keys:
        value = dev.get(key)
        if value is not None:
            return value

    for container_key in ("deviceData", "data", "sensorData", "status", "extend", "extra"):
        container = dev.get(container_key)
        if not isinstance(container, dict):
            continue
        for key in keys:
            value = container.get(key)
            if value is not None:
                return value

    return None


def _convert_temp(raw: Any) -> float | None:
    """Convert raw temperature to Celsius.

    Raw values are usually tenths of a degree. If the absolute value is
    greater than 100, divide by 10.
    """
    raw_i = _safe_int(raw)
    if raw_i is None:
        return None
    if abs(raw_i) > 100:
        return raw_i / 10
    return float(raw_i)


def _convert_humidity(raw: Any) -> float | None:
    """Convert raw humidity to %RH."""
    raw_i = _safe_int(raw)
    if raw_i is None:
        return None
    if abs(raw_i) > 100:
        return raw_i / 10
    return float(raw_i)


def _convert_battery(raw: Any) -> int | None:
    """Convert raw battery to %."""
    raw_i = _safe_int(raw)
    if raw_i is None:
        return None
    if raw_i > 100 and raw_i <= 1000:
        return int(raw_i / 10)
    return raw_i


def _sensor_kinds(device: dict[str, Any]) -> list[SensorKind]:
    """Return the sensor entities that should exist for a device."""
    kinds: list[SensorKind] = []
    temp_raw = _read_first_existing(device, ["temp", "temperature", "tempC", "temp_c", "t"])
    hum_raw = _read_first_existing(device, ["humi", "humidity", "hum", "rh", "h"])
    bat_raw = _read_first_existing(device, ["battery", "bat", "batteryLevel", "bettery"])
    if temp_raw is not None:
        kinds.append("temperature")
    if hum_raw is not None:
        kinds.append("humidity")
    if bat_raw is not None:
        kinds.append("battery")
    if not kinds:
        kinds.extend(["temperature", "humidity"])
    return kinds


class DayBetterSensor(CoordinatorEntity[DayBetterCoordinator], SensorEntity):
    """Representation of a DayBetter temperature/humidity/battery sensor."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_force_update = True

    def __init__(
        self,
        coordinator: DayBetterCoordinator,
        device_id: str,
        kind: SensorKind,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._kind = kind
        device = self._device or {}

        if kind == "temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_translation_key = "temperature"
            self._attr_suggested_display_precision = 1
        elif kind == "humidity":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_translation_key = "humidity"
            self._attr_suggested_display_precision = 0
        else:
            self._attr_device_class = SensorDeviceClass.BATTERY
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_translation_key = "battery"
            self._attr_suggested_display_precision = 0

        self._attr_unique_id = f"{self._device_id}_{self._kind}"
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=device_display_name(device),
            manufacturer="DayBetter",
            model=device_model_name(device, "sensor"),
        )

    @property
    def _device(self) -> dict[str, Any] | None:
        return self.coordinator.data.get("devices", {}).get(self._device_id)

    @property
    def available(self) -> bool:
        """Return True when the coordinator and the device are online."""
        return super().available and is_device_online(self._device)

    @property
    def native_value(self) -> float | int | None:
        dev = self._device
        if not dev:
            return None

        if self._kind == "temperature":
            raw = _read_first_existing(dev, ["temp", "temperature", "tempC", "temp_c", "t"])
            return _convert_temp(raw)
        if self._kind == "humidity":
            raw = _read_first_existing(dev, ["humi", "humidity", "hum", "rh", "h"])
            return _convert_humidity(raw)
        raw = _read_first_existing(dev, ["battery", "bat", "batteryLevel", "bettery"])
        return _convert_battery(raw)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up DayBetter sensors from a config entry."""
    runtime = hass.data[DOMAIN][entry.entry_id]
    coordinator: DayBetterCoordinator = runtime["coordinator"]
    known_ids: set[str] = set()

    @callback
    def _async_add_sensors() -> None:
        devices = coordinator.data.get("devices", {})
        pids_data = coordinator.data.get("pids", {})
        new_entities: list[DayBetterSensor] = []
        for device in devices.values():
            if classify_device(device, pids_data) != "sensor":
                continue
            device_id = device_identifier(device)
            for kind in _sensor_kinds(device):
                unique_id = f"{device_id}_{kind}"
                if unique_id in known_ids:
                    continue
                known_ids.add(unique_id)
                new_entities.append(DayBetterSensor(coordinator, device_id, kind))
        if new_entities:
            _LOGGER.debug("Adding %d DayBetter sensor entities", len(new_entities))
            async_add_entities(new_entities)

    _async_add_sensors()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_sensors))
