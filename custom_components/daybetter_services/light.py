"""Support for DayBetter lights."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_HS_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util.color import color_RGB_to_hs

from .const import DOMAIN
from .coordinator import DayBetterCoordinator
from .device_classify import (
    classify_device,
    device_display_name,
    device_identifier,
    device_is_on,
    device_model_name,
    device_pid,
    is_device_online,
)

_LOGGER = logging.getLogger("custom_components.daybetter_services")

PARALLEL_UPDATES = 1


def _rgb_hex_to_hs(value: Any) -> tuple[float, float] | None:
    """Convert a cloud RGB hex string to Home Assistant hue/saturation."""
    if value in (None, ""):
        return None
    text = str(value).strip().lstrip("#")
    if len(text) != 6:
        return None
    try:
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
    except ValueError:
        return None
    return color_RGB_to_hs(red, green, blue)


def _brightness_to_ha(value: Any) -> int | None:
    """Convert a cloud brightness value to Home Assistant 0-255."""
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if 0 <= number <= 1:
        return max(0, min(255, round(number * 255)))
    if 1 < number <= 100:
        return max(0, min(255, round(number * 255 / 100)))
    return max(0, min(255, round(number)))


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up DayBetter lights from a config entry."""
    runtime = hass.data[DOMAIN][entry.entry_id]
    coordinator: DayBetterCoordinator = runtime["coordinator"]
    known_ids: set[str] = set()
    warned_ids: set[str] = set()

    @callback
    def _async_add_lights() -> None:
        devices = coordinator.data.get("devices", {})
        pids_data = coordinator.data.get("pids", {})
        new_entities: list[DayBetterLight] = []
        for device in devices.values():
            identifier = device_identifier(device)
            kind = classify_device(device, pids_data)
            if kind == "light" and identifier not in known_ids:
                known_ids.add(identifier)
                new_entities.append(DayBetterLight(coordinator, identifier))
            elif kind is None and identifier not in warned_ids:
                warned_ids.add(identifier)
                _LOGGER.warning(
                    "Skip unclassified DayBetter device: name=%s pid=%s",
                    device_display_name(device),
                    device_pid(device),
                )
        if new_entities:
            async_add_entities(new_entities)

    _async_add_lights()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_lights))


class DayBetterLight(CoordinatorEntity[DayBetterCoordinator], LightEntity):
    """Representation of a DayBetter light."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: DayBetterCoordinator, device_id: str) -> None:
        """Initialize the light."""
        super().__init__(coordinator)
        self._device_id = device_id
        device = self._device or {}
        self._attr_unique_id = str(device.get("deviceName") or device_id)
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_display_name(device),
            manufacturer="DayBetter",
            model=device_model_name(device, "light"),
        )
        self._brightness = 255
        self._hs_color = (0.0, 0.0)
        self._color_temp = 300

        device_features = device.get("deviceFeatures", [])
        if not isinstance(device_features, list):
            device_features = []

        # Home Assistant validates supported_color_modes combinations.
        # Declare only the most specific mode the device supports.
        supported_modes: set[ColorMode] = set()
        if 3 in device_features:
            supported_modes = {ColorMode.HS}
        elif 4 in device_features:
            supported_modes = {ColorMode.COLOR_TEMP}
        elif 2 in device_features:
            supported_modes = {ColorMode.BRIGHTNESS}
        else:
            supported_modes = {ColorMode.BRIGHTNESS}

        self._attr_supported_color_modes = supported_modes

        if ColorMode.HS in supported_modes:
            self._attr_color_mode = ColorMode.HS
        elif ColorMode.COLOR_TEMP in supported_modes:
            self._attr_color_mode = ColorMode.COLOR_TEMP
        elif ColorMode.BRIGHTNESS in supported_modes:
            self._attr_color_mode = ColorMode.BRIGHTNESS
        else:
            self._attr_color_mode = ColorMode.UNKNOWN

        if ColorMode.COLOR_TEMP in supported_modes:
            self._min_mireds = 150
            self._max_mireds = 500

        self._device_features = device_features

    @property
    def _device(self) -> dict[str, Any] | None:
        """Return the latest coordinator snapshot for this light."""
        return self.coordinator.data.get("devices", {}).get(self._device_id)

    @property
    def available(self) -> bool:
        """Return True when the coordinator and the device are online."""
        return super().available and is_device_online(self._device)

    @property
    def is_on(self) -> bool:
        """Return true if light is on."""
        return device_is_on(self._device)

    @property
    def brightness(self) -> int | None:
        """Return the brightness of the light."""
        if not (
            self._attr_supported_color_modes
            and (
                ColorMode.BRIGHTNESS in self._attr_supported_color_modes
                or ColorMode.HS in self._attr_supported_color_modes
                or ColorMode.COLOR_TEMP in self._attr_supported_color_modes
            )
        ):
            return None
        device = self._device or {}
        converted = _brightness_to_ha(device.get("brightness"))
        if converted is not None:
            return converted
        return self._brightness

    @property
    def hs_color(self) -> tuple[float, float] | None:
        """Return the hue and saturation color value."""
        if self._attr_supported_color_modes and ColorMode.HS in self._attr_supported_color_modes:
            device = self._device or {}
            hue = device.get("hue")
            saturation = device.get("saturation")
            if hue is not None and saturation is not None:
                try:
                    sat = float(saturation)
                    if 0 <= sat <= 1:
                        sat *= 100
                    return (float(hue), sat)
                except (TypeError, ValueError):
                    pass
            converted = _rgb_hex_to_hs(device.get("rgb"))
            if converted is not None:
                return converted
            return self._hs_color
        return None

    @property
    def color_temp(self) -> int | None:
        """Return the color temperature."""
        if self._attr_supported_color_modes and ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            return self._color_temp
        return None

    @property
    def min_mireds(self) -> int:
        """Return the coldest color temp that this light supports."""
        if self._attr_supported_color_modes and ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            return getattr(self, "_min_mireds", 153)
        return 153

    @property
    def max_mireds(self) -> int:
        """Return the warmest color temp that this light supports."""
        if self._attr_supported_color_modes and ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            return getattr(self, "_max_mireds", 500)
        return 500

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the light on."""
        device = self._device
        if not device or not device.get("deviceName"):
            return

        brightness = kwargs.get(ATTR_BRIGHTNESS)
        has_brightness = (
            self._attr_supported_color_modes
            and (
                ColorMode.BRIGHTNESS in self._attr_supported_color_modes
                or ColorMode.HS in self._attr_supported_color_modes
                or ColorMode.COLOR_TEMP in self._attr_supported_color_modes
            )
        )
        if brightness is not None and has_brightness:
            self._brightness = brightness

        hs_color = kwargs.get(ATTR_HS_COLOR)
        if hs_color is not None and self._attr_supported_color_modes and ColorMode.HS in self._attr_supported_color_modes:
            self._hs_color = hs_color

        color_temp = kwargs.get("color_temp")
        if color_temp is not None and self._attr_supported_color_modes and ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            self._color_temp = color_temp

        result = await self.coordinator.api.control_device(
            device["deviceName"],
            True,
            brightness if has_brightness else None,
            hs_color if self._attr_supported_color_modes and ColorMode.HS in self._attr_supported_color_modes else None,
            color_temp if self._attr_supported_color_modes and ColorMode.COLOR_TEMP in self._attr_supported_color_modes else None,
        )

        if result.get("code", 1):
            device["on"] = True
            device["deviceState"] = 1
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the light off."""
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
