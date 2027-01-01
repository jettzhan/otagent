"""Small shared utilities: timestamps, duration parsing."""

from __future__ import annotations

from datetime import datetime, timezone


def now_iso() -> str:
    """Current UTC time as ISO 8601 with millisecond precision."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def to_iso(value) -> str | None:
    """Convert a datetime to the canonical UTC timestamp string."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return str(value)


_DURATION_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0}


def parse_duration(text: str) -> float:
    """Parse `500ms`, `5s`, `2m` (or a bare number = seconds) into seconds."""
    text = str(text).strip()
    for suffix, scale in sorted(_DURATION_UNITS.items(), key=lambda kv: -len(kv[0])):
        if text.endswith(suffix):
            number = text[: -len(suffix)]
            try:
                value = float(number)
            except ValueError as exc:
                raise ValueError(f"invalid duration: {text!r}") from exc
            if value < 0:
                raise ValueError(f"invalid duration: {text!r}")
            return value * scale
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"invalid duration: {text!r}") from exc
    if value < 0:
        raise ValueError(f"invalid duration: {text!r}")
    return value
