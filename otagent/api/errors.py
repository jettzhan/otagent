"""Protocol API layer errors. Adapters translate native errors into these."""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.retryable = retryable
        self.details = details or {}


class UnsupportedCapability(ApiError):
    def __init__(self, message: str, hint: str | None = None, details: dict[str, Any] | None = None):
        super().__init__("UNSUPPORTED", message, hint=hint, retryable=False, details=details)
