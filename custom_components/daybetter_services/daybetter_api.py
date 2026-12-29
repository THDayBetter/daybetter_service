"""DayBetter API client."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .device_classify import classify_device, device_identifier

_LOGGER = logging.getLogger("custom_components.daybetter_services")

API_BASE = "https://a.dbiot.org/daybetter/hass/api/v1.0/hass"


class DayBetterApiError(Exception):
    """Raised when the DayBetter cloud API request fails."""


class DayBetterAuthError(DayBetterApiError):
    """Raised when the DayBetter token is invalid or expired."""


class DayBetterApi:
    """DayBetter API client."""

    def __init__(self, hass, token: str) -> None:
        """Initialize the API client."""
        self.hass = hass
        self.token = token

    async def _post(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """POST to the DayBetter cloud API and return the JSON body."""
        session = async_get_clientsession(self.hass)
        url = f"{API_BASE}/{path}"
        headers = {"Authorization": f"Bearer {self.token}"}
        request = (
            session.post(url, headers=headers)
            if payload is None
            else session.post(url, headers=headers, json=payload)
        )
        async with request as resp:
            try:
                data = await resp.json(content_type=None)
            except Exception as err:  # noqa: BLE001
                text = await resp.text()
                raise DayBetterApiError(
                    f"Invalid JSON from {path}: HTTP {resp.status} {text}"
                ) from err

            if not isinstance(data, dict):
                raise DayBetterApiError(f"Unexpected payload from {path}: {data}")
            code = data.get("code")
            if resp.status in (401, 403) or code in (401, 403, "401", "403"):
                raise DayBetterAuthError(
                    f"Authentication failed for {path}: {data}"
                )
            if resp.status != 200:
                raise DayBetterApiError(f"HTTP {resp.status} from {path}: {data}")
            if code not in (None, 1, "1") and data.get("data") is None:
                raise DayBetterApiError(f"API error from {path}: {data}")
            return data

    async def fetch_devices(self) -> list[dict[str, Any]]:
        """Get list of devices."""
        payload = await self._post("devices")
        devices = payload.get("data", [])
        if devices is None:
            return []
        if not isinstance(devices, list):
            raise DayBetterApiError(f"Unexpected devices payload: {devices}")
        return [item for item in devices if isinstance(item, dict)]

    async def fetch_pids(self) -> dict[str, Any]:
        """Get list of PIDs for different device types."""
        payload = await self._post("pids")
        pids = payload.get("data", {})
        if pids is None:
            return {}
        if not isinstance(pids, dict):
            raise DayBetterApiError(f"Unexpected pids payload: {pids}")
        return pids

    async def fetch_device_statuses(self) -> list[dict[str, Any]]:
        """Fetch device statuses (includes temp/humi for sensors)."""
        payload = await self._post("status")
        statuses = self._normalize_status_payload(payload.get("data"))
        if statuses and not any(
            s.get("temp") is not None or s.get("humi") is not None
            for s in statuses
        ):
            _LOGGER.debug("fetch_device_statuses: raw response top keys=%s", list(payload.keys()))
            for key in ("sensorData", "sensors", "sensor", "thData", "extData"):
                extra = payload.get(key)
                if isinstance(extra, list) and extra:
                    statuses = self._normalize_status_payload(extra)
                    if statuses:
                        _LOGGER.debug("fetch_device_statuses: using data from key %s", key)
                        break
                elif isinstance(extra, dict):
                    vals = [v for v in extra.values() if isinstance(v, dict)]
                    if vals and any(v.get("temp") is not None or v.get("humi") is not None for v in vals):
                        statuses = vals
                        _LOGGER.debug("fetch_device_statuses: using data from key %s", key)
                        break
        return statuses

    @staticmethod
    def _normalize_status_payload(raw: Any) -> list[dict[str, Any]]:
        """Normalize hass/status payload as a list, a dict, or an id map."""
        if raw is None:
            return []
        if isinstance(raw, list):
            return [x for x in raw if isinstance(x, dict)]
        if isinstance(raw, dict):
            vals = list(raw.values())
            if vals and all(isinstance(v, dict) for v in vals):
                return vals
            return [raw]
        return []

    async def fetch_snapshot(self) -> dict[str, Any]:
        """Fetch devices, statuses and PIDs, then merge them into one snapshot."""
        devices = await self.fetch_devices()
        statuses = await self.fetch_device_statuses()
        try:
            pids_data = await self.fetch_pids()
        except DayBetterAuthError:
            raise
        except DayBetterApiError as err:
            _LOGGER.warning("Failed to fetch DayBetter PID catalog: %s", err)
            pids_data = {}

        status_by_name: dict[str, Any] = {}
        for status in statuses:
            key = status.get("deviceName")
            if key is None:
                continue
            name = str(key).strip()
            status_by_name[name] = status
            status_by_name[name.casefold()] = status

        merged_devices: dict[str, dict[str, Any]] = {}
        sensor_devices: list[dict[str, Any]] = []
        for device in devices:
            merged = device.copy()
            status = self._find_status_for_sensor(device, statuses, status_by_name)
            if status:
                merged.update(status)
            identifier = device_identifier(merged)
            merged_devices[identifier] = merged
            if classify_device(merged, pids_data) == "sensor":
                sensor_devices.append(merged)

        self._attach_orphan_sensor_statuses(sensor_devices, statuses)
        return {"devices": merged_devices, "pids": pids_data}

    async def fetch_sensor_data(self) -> list[dict[str, Any]]:
        """Fetch and merge sensor devices with their latest status."""
        snapshot = await self.fetch_snapshot()
        pids_data = snapshot["pids"]
        return [
            device
            for device in snapshot["devices"].values()
            if classify_device(device, pids_data) == "sensor"
        ]

    @staticmethod
    def _merged_has_temp_or_humi(device: dict[str, Any]) -> bool:
        """Return True when the merged device already has temperature or humidity."""
        keys = ("temp", "humi", "temperature", "humidity")
        for key in keys:
            value = device.get(key)
            if value is not None and value != "":
                return True
        for container_key in ("deviceData", "data", "sensorData"):
            inner = device.get(container_key)
            if isinstance(inner, dict):
                for key in keys:
                    value = inner.get(key)
                    if value is not None and value != "":
                        return True
        return False

    @staticmethod
    def _status_has_sensor_payload(status: dict[str, Any]) -> bool:
        keys = ("temp", "humi", "temperature", "humidity", "battery", "bettery")
        for key in keys:
            value = status.get(key)
            if value is not None and value != "":
                return True
        for container_key in ("deviceData", "data", "sensorData", "extData", "extend", "ext"):
            inner = status.get(container_key)
            if isinstance(inner, dict):
                for key in keys:
                    value = inner.get(key)
                    if value is not None and value != "":
                        return True
        return False

    def _attach_orphan_sensor_statuses(
        self,
        merged: list[dict[str, Any]],
        statuses: list[dict[str, Any]],
    ) -> None:
        """Attach a leftover sensor status row when a single sensor did not match."""
        if len(merged) != 1:
            return
        if self._merged_has_temp_or_humi(merged[0]):
            return
        candidates = [s for s in statuses if self._status_has_sensor_payload(s)]
        if not candidates:
            _LOGGER.debug(
                "fetch_sensor_data: no status row contains temp/humi among %d statuses",
                len(statuses),
            )
            return
        best = max(
            candidates,
            key=lambda status: sum(
                1
                for key in ("temp", "humi", "temperature", "humidity", "battery", "bettery")
                if status.get(key) not in (None, "")
            ),
        )
        merged[0].update(best)

    @staticmethod
    def _find_status_for_sensor(
        dev: dict[str, Any],
        statuses: list[dict[str, Any]],
        status_by_name: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Match a hass/status row to a hass/devices row."""
        device_name = dev.get("deviceName")
        device_id = dev.get("deviceId")
        group_name = dev.get("deviceGroupName")

        if device_name:
            name = str(device_name).strip()
            if name in status_by_name:
                return status_by_name[name]
            folded = name.casefold()
            if folded in status_by_name:
                return status_by_name[folded]

        for status in statuses:
            status_name = status.get("deviceName")
            status_id = status.get("deviceId")
            if device_name and status_name is not None:
                if str(device_name).strip() == str(status_name).strip():
                    return status
                if str(device_name).strip().casefold() == str(status_name).strip().casefold():
                    return status
            if device_id is not None and str(status_id) == str(device_id):
                return status
            if device_id is not None and status_name is not None and str(status_name).strip() == str(device_id):
                return status
            if group_name and status_name is not None:
                if str(group_name).strip() == str(status_name).strip():
                    return status
                if str(group_name).strip().casefold() == str(status_name).strip().casefold():
                    return status
        return None

    async def control_device(
        self,
        device_name: str,
        action: bool,
        brightness: int | None,
        hs_color: tuple[float, float] | None,
        color_temp: int | None,
    ) -> dict[str, Any]:
        """Control a device."""
        if color_temp is not None:
            kelvin = int(1000000 / color_temp)
            payload = {
                "deviceName": device_name,
                "type": 4,
                "kelvin": kelvin,
            }
        elif hs_color is not None:
            hue, saturation = hs_color
            value = (brightness / 255) if brightness is not None else 1.0
            payload = {
                "deviceName": device_name,
                "type": 3,
                "hue": hue,
                "saturation": saturation / 100,
                "brightness": value,
            }
        elif brightness is not None:
            payload = {
                "deviceName": device_name,
                "type": 2,
                "brightness": brightness,
            }
        else:
            payload = {"deviceName": device_name, "type": 1, "on": action}

        try:
            return await self._post("control", payload)
        except DayBetterApiError as err:
            _LOGGER.error("Failed to control DayBetter device %s: %s", device_name, err)
            return {"code": 0, "message": str(err)}
