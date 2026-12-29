"""Schedule removals from feature flag configuration lists."""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

logger = logging.getLogger(__name__)

SCHEDULE_KEY = "scheduledRemovals"
LOCAL_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
)


@dataclass(frozen=True)
class ScheduledRemoval:
    """Values to remove from a configuration list at an absolute instant."""

    config_key: str
    values: list[int | str]
    effective_at: datetime


def _parse_local_instant(local_datetime: Any, time_zone: Any) -> datetime:
    if not isinstance(local_datetime, str) or not LOCAL_DATETIME.fullmatch(
        local_datetime
    ):
        raise ValueError(
            "Enter localDateTime as YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS."
        )
    if not isinstance(time_zone, str) or not time_zone:
        raise ValueError(
            "Enter an IANA time zone in timeZone, such as America/New_York."
        )

    try:
        zone = ZoneInfo(time_zone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("Enter a valid IANA time zone in timeZone.") from error

    local_time = datetime.fromisoformat(local_datetime).replace(tzinfo=zone)
    if local_time.utcoffset() != local_time.replace(fold=1).utcoffset():
        raise ValueError("Choose a localDateTime that occurs exactly once in timeZone.")
    return local_time.astimezone(UTC)


def _parse_removal(entry: Any) -> ScheduledRemoval:
    if not isinstance(entry, dict):
        raise ValueError("Enter an object for each scheduled removal.")

    config_key = entry.get("configKey")
    if not isinstance(config_key, str) or not config_key or config_key == SCHEDULE_KEY:
        raise ValueError("Enter the name of a configuration list in configKey.")

    values = entry.get("values")
    if not isinstance(values, list) or not values:
        raise ValueError("Enter a nonempty list in values.")
    if any(type(value) not in (str, int) for value in values):
        raise ValueError("Enter only integers or strings in values.")

    effective_at = _parse_local_instant(
        entry.get("localDateTime"), entry.get("timeZone")
    )
    return ScheduledRemoval(config_key, values, effective_at)


def parse_scheduled_removals(config: Any) -> list[ScheduledRemoval]:
    """Validate schedule entries and resolve their local times to UTC."""
    if not isinstance(config, dict) or SCHEDULE_KEY not in config:
        return []

    entries = config[SCHEDULE_KEY]
    if not isinstance(entries, list):
        raise ValueError(f"Enter a list in {SCHEDULE_KEY}.")

    removals = []
    for index, entry in enumerate(entries, start=1):
        try:
            removal = _parse_removal(entry)
            if not isinstance(config.get(removal.config_key), list):
                raise ValueError("configKey must name a list in this configuration.")
            removals.append(removal)
        except (OverflowError, ValueError) as error:
            raise ValueError(f"{SCHEDULE_KEY} entry {index}. {error}") from error
    return removals


def evaluate_feature_config(config: Any) -> Any:
    """Apply due removals and expose the UTC instants of pending removals."""
    try:
        removals = parse_scheduled_removals(config)
    except ValueError as error:
        logger.warning("Invalid feature flag schedule: %s", error)
        return {}

    if not removals:
        return config

    now = timezone.now()
    pending_removals = []
    effective_config = {**config, SCHEDULE_KEY: pending_removals}
    for removal in removals:
        if now < removal.effective_at:
            pending_removals.append(
                {
                    "configKey": removal.config_key,
                    "values": removal.values,
                    "effectiveAt": removal.effective_at.isoformat(),
                }
            )
        else:
            effective_config[removal.config_key] = [
                value
                for value in effective_config[removal.config_key]
                if value not in removal.values
            ]
    return effective_config
