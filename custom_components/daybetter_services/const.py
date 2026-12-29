"""Constants for the DayBetter integration."""

from __future__ import annotations

import hashlib
from datetime import timedelta

DOMAIN = "daybetter_services"
CONF_USER_CODE = "user_code"
CONF_TOKEN = "token"

# Cloud polling must stay at or above 5 minutes. A per-entry jitter keeps
# different Home Assistant instances from hitting the API on the same clock tick.
MIN_POLL_INTERVAL = timedelta(minutes=5)
POLL_JITTER_SECONDS = 119


def poll_interval_for_entry(entry_id: str) -> timedelta:
    """Return a stable poll interval of at least 5 minutes for this config entry."""
    digest = hashlib.sha256(entry_id.encode("utf-8")).hexdigest()
    jitter = int(digest[:8], 16) % (POLL_JITTER_SECONDS + 1)
    return MIN_POLL_INTERVAL + timedelta(seconds=jitter)
