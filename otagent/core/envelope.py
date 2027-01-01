"""JSON envelope builders."""

from __future__ import annotations

import json
from typing import Any

from otagent import SCHEMA_VERSION, __version__
from otagent.core.errors import OtagError


def meta(command: str, duration_ms: int, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "version": __version__,
        "duration_ms": int(duration_ms),
    }
    if extra:
        out.update(extra)
    return out


def success(data: Any, command: str, duration_ms: int, meta_extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "meta": meta(command, duration_ms, meta_extra)}


def failure(
    error: OtagError,
    command: str,
    duration_ms: int,
    data: Any = None,
    meta_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "data": data,
        "error": error.to_error_dict(),
        "meta": meta(command, duration_ms, meta_extra),
    }


def dumps(envelope: dict[str, Any], pretty: bool = False) -> str:
    if pretty:
        return json.dumps(envelope, ensure_ascii=False, indent=2, allow_nan=False)
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sanitize_json(value: Any) -> Any:
    """Ensure JSON-serializable values (datetimes, bytes) and forbid NaN/Inf."""
    import datetime
    import math

    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, datetime.datetime):
        from otagent.core.util import to_iso

        return to_iso(value)
    if isinstance(value, dict):
        return {str(k): sanitize_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json(v) for v in value]
    return value
