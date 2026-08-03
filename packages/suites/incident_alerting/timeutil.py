from datetime import UTC, datetime, timedelta


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def shift(value: datetime, **kwargs: int) -> datetime:
    return value + timedelta(**kwargs)


def local_hour(value: str, utc_offset_minutes: int) -> int:
    """Return local hour using seed-owned offset data, never host tzdata."""
    return (parse(value) + timedelta(minutes=utc_offset_minutes)).hour
