"""Error taxonomy, exit codes and helpers."""

from __future__ import annotations

from typing import Any

ERROR_EXIT_CODES = {
    "INVALID_ARGUMENT": 2,
    "INPUT_ERROR": 2,
    "UNSUPPORTED": 2,
    "WRITE_NOT_ALLOWED": 3,
    "PARTIAL_FAILURE": 4,
    "CONNECTION_FAILED": 1,
    "AUTH_FAILED": 1,
    "TIMEOUT": 1,
    "PROTOCOL_ERROR": 1,
    "DEVICE_ERROR": 1,
    "NOT_FOUND": 1,
    "INTERNAL": 1,
}

DEFAULT_RETRYABLE = {
    "CONNECTION_FAILED": True,
    "TIMEOUT": True,
    "PROTOCOL_ERROR": True,
}


class OtagError(Exception):
    """Structured error that maps directly onto the JSON error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if code not in ERROR_EXIT_CODES:
            code = "INTERNAL"
        self.code = code
        self.message = message
        self.hint = hint
        if retryable is None:
            retryable = DEFAULT_RETRYABLE.get(code, False)
        self.retryable = bool(retryable)
        self.details = details if details is not None else {}

    @property
    def exit_code(self) -> int:
        return ERROR_EXIT_CODES.get(self.code, 1)

    def to_error_dict(self, include_hint: bool = True) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint if include_hint else None,
            "retryable": self.retryable,
            "details": self.details,
        }
