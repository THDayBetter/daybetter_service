"""Classify DayBetter cloud devices into Home Assistant platforms."""

from __future__ import annotations

from typing import Any

SENSOR_HINTS = (
    "温湿",
    "温度",
    "湿度",
    "thermo",
    "sensor",
    "hygrometer",
)
LIGHT_HINTS = (
    "灯",
    "球泡",
    "灯泡",
    "light",
    "bulb",
    "lamp",
)
SWITCH_HINTS = (
    "开关",
    "插座",
    "switch",
    "plug",
    "outlet",
)

# Local catalog covers models the cloud PID list may omit.
LOCAL_SENSOR_PIDS = {"P075", "P0FD"}
LOCAL_LIGHT_PIDS = {"P0C1", "P09C"}
LOCAL_SWITCH_PIDS = {"P0AC"}

MODEL_NAMES = {
    "P0C1": "WiFi Bulb",
    "P09C": "WiFi Bulb",
    "P0AC": "Smart Plug",
    "P0AB": "Smart Plug",
    "P0FD": "Temperature Humidity Sensor",
    "P075": "Temperature Humidity Sensor",
}

KIND_MODEL_FALLBACK = {
    "light": "Light",
    "switch": "Switch",
    "sensor": "Sensor",
}


def parse_pid_set(pids_data: dict[str, Any] | None, key: str) -> set[str]:
    """Parse a PID collection from the cloud payload."""
    if not isinstance(pids_data, dict):
        return set()
    raw = pids_data.get(key, "")
    if isinstance(raw, (list, tuple, set)):
        return {str(item).strip() for item in raw if str(item).strip()}
    return {part.strip() for part in str(raw or "").split(",") if part.strip()}


def _text_blob(device: dict[str, Any]) -> str:
    parts = [
        device.get("deviceClass"),
        device.get("deviceGroupName"),
        device.get("deviceAndroidName"),
        device.get("deviceSubclass"),
        device.get("deviceType"),
    ]
    return " ".join(str(part) for part in parts if part not in (None, "")).lower()


def _has_sensor_reading(device: dict[str, Any]) -> bool:
    for key in ("temp", "humi", "temperature", "humidity"):
        if device.get(key) not in (None, ""):
            return True
    return False


def device_pid(device: dict[str, Any]) -> str:
    """Return the DayBetter model PID."""
    return str(device.get("deviceMoldPid") or "").strip()


def classify_device(
    device: dict[str, Any],
    pids_data: dict[str, Any] | None = None,
) -> str | None:
    """Return sensor/light/switch, using PID catalog first and device traits second."""
    pid = device_pid(device)
    blob = _text_blob(device)
    features = device.get("deviceFeatures") or []
    if not isinstance(features, list):
        features = []

    sensor_pids = parse_pid_set(pids_data, "sensor") | LOCAL_SENSOR_PIDS
    switch_pids = parse_pid_set(pids_data, "switch") | LOCAL_SWITCH_PIDS
    light_pids = parse_pid_set(pids_data, "light") | LOCAL_LIGHT_PIDS

    if pid and pid in sensor_pids:
        return "sensor"
    if _has_sensor_reading(device) or any(hint in blob for hint in SENSOR_HINTS):
        return "sensor"
    if pid and pid in switch_pids:
        return "switch"
    if any(hint in blob for hint in SWITCH_HINTS):
        return "switch"
    if pid and pid in light_pids:
        return "light"
    if any(hint in blob for hint in LIGHT_HINTS):
        return "light"
    if any(feature in features for feature in (2, 3, 4)):
        return "light"
    if 1 in features:
        return "switch"
    return None


def device_identifier(device: dict[str, Any]) -> str:
    """Return a stable identifier for a DayBetter device."""
    for key in ("deviceId", "deviceName", "deviceGroupName"):
        value = device.get(key)
        if value not in (None, ""):
            return str(value)
    return "unknown"


def contains_cjk(value: str) -> bool:
    """Return True if the text contains Chinese characters."""
    return any("\u4e00" <= char <= "\u9fff" for char in value)


def device_display_name(device: dict[str, Any]) -> str:
    """Return an English-safe device name for Home Assistant."""
    for key in ("deviceGroupName", "deviceName"):
        value = str(device.get(key) or "").strip()
        if value and not contains_cjk(value):
            return value
    pid = device_pid(device)
    if pid:
        return f"DayBetter {pid}"
    return "DayBetter Device"


def device_model_name(device: dict[str, Any], kind: str | None = None) -> str:
    """Return an English model name. Cloud deviceClass is often localized."""
    pid = device_pid(device)
    if pid in MODEL_NAMES:
        return MODEL_NAMES[pid]
    if kind in KIND_MODEL_FALLBACK:
        return KIND_MODEL_FALLBACK[kind]
    return pid or "DayBetter Device"


def is_device_online(device: dict[str, Any] | None) -> bool:
    """Return True when the cloud reports the device as reachable."""
    if not device:
        return False
    if "online" not in device:
        return True
    value = device.get("online")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    return text not in {"", "false", "0", "offline", "off", "no", "none"}


def device_is_on(device: dict[str, Any] | None) -> bool:
    """Return True when the device power state is on."""
    if not device:
        return False
    if "on" in device and device.get("on") is not None:
        value = device.get("on")
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        return str(value).strip().lower() in {"1", "true", "on", "yes"}
    state = device.get("deviceState", 0)
    if isinstance(state, bool):
        return state
    if isinstance(state, (int, float)):
        return state == 1
    return str(state).strip().lower() in {"1", "true", "on"}
