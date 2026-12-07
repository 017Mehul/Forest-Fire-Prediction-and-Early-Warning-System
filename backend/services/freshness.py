"""Validate timestamps at the provider boundary before scoring or showing observations."""
from datetime import datetime, timedelta, timezone
import re

UTC = timezone.utc
WEATHER_MAX_AGE = timedelta(hours=2)
FIRMS_MAX_AGE = timedelta(hours=24)
FUTURE_TOLERANCE = timedelta(minutes=10)


def utc_now() -> datetime:
    return datetime.now(UTC)


def is_fresh(timestamp: datetime, *, now: datetime, max_age: timedelta) -> bool:
    return -FUTURE_TOLERANCE <= now - timestamp <= max_age


def parse_weather_utc(value: str) -> datetime:
    # The weather request fixes timezone to GMT. A naive timestamp therefore means UTC.
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        if "T" not in value:
            raise ValueError("Weather timestamps must include a clock time")
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def parse_firms_utc(day: str, hhmm: str) -> datetime:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"\d{1,4}", hhmm):
        raise ValueError("Invalid FIRMS acquisition timestamp")
    return datetime.strptime(day + hhmm.zfill(4), "%Y-%m-%d%H%M").replace(tzinfo=UTC)
