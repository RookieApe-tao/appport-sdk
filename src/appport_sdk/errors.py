"""Error codes and exception types used across the AppPort SDK.

The wire format for a failed tool call is always::

    {"ok": false, "error": {"code": "<CODE>", "message": "<human readable>"}}

User functions may raise :class:`ToolError` to control both code and message;
anything else raised by user code is mapped to ``INTERNAL_ERROR``.
"""

from __future__ import annotations

from typing import Any

#: A required parameter was missing from the call.
MISSING_PARAMETER = "MISSING_PARAMETER"
#: A parameter was supplied with a value that does not match its declared type.
INVALID_ARGUMENT = "INVALID_ARGUMENT"
#: The call supplied a parameter the tool does not declare.
UNKNOWN_PARAMETER = "UNKNOWN_PARAMETER"
#: An MCP ``tools/call`` named a tool that is not registered on the server.
UNKNOWN_TOOL = "UNKNOWN_TOOL"
#: The user function raised :class:`ToolError`.
TOOL_ERROR = "TOOL_ERROR"
#: The user function raised an unexpected exception.
INTERNAL_ERROR = "INTERNAL_ERROR"


class ToolError(Exception):
    """Raised by a tool implementation to report a controlled failure.

    >>> from appport_sdk import ToolError
    >>> def divide(a: int, b: int) -> float:
    ...     if b == 0:
    ...         raise ToolError("DIVISION_BY_ZERO", "b must not be zero")
    ...     return a / b
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def to_error_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.code}: {self.message}"


def success(data: Any) -> dict[str, Any]:
    """Build the success envelope."""
    return {"ok": True, "data": data}


def failure(code: str, message: str) -> dict[str, Any]:
    """Build the failure envelope."""
    return {"ok": False, "error": {"code": code, "message": str(message)}}


__all__ = [
    "INTERNAL_ERROR",
    "INVALID_ARGUMENT",
    "MISSING_PARAMETER",
    "TOOL_ERROR",
    "UNKNOWN_PARAMETER",
    "UNKNOWN_TOOL",
    "ToolError",
    "failure",
    "success",
]
