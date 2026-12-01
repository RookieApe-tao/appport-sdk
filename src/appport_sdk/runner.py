"""Argument validation, invocation and result wrapping.

Both exits (MCP and CLI) go through :func:`invoke` so a tool behaves
identically no matter how it is reached: arguments are validated against the
:class:`ToolDefinition`, user exceptions never escape, and every call returns
the shared envelope ``{"ok": true, "data": …}`` / ``{"ok": false, "error": …}``.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable, Mapping

from .definition import ToolDefinition
from .errors import (
    INTERNAL_ERROR,
    INVALID_ARGUMENT,
    MISSING_PARAMETER,
    TOOL_ERROR,
    UNKNOWN_PARAMETER,
    ToolError,
    failure,
    success,
)

_TRUE = {"true", "1", "yes", "y", "on"}
_FALSE = {"false", "0", "no", "n", "off"}


def _coerce(param_name: str, spec_type: str, value: Any) -> Any:
    """Coerce ``value`` to the declared spec type or raise ``ValueError``."""
    if value is None:
        return None
    if spec_type == "str":
        return value if isinstance(value, str) else str(value)
    if spec_type == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in _TRUE:
                return True
            if lowered in _FALSE:
                return False
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise ValueError(f"cannot read {value!r} as a bool")
    if spec_type == "int":
        if isinstance(value, bool):
            raise ValueError(f"cannot read {value!r} as an int")
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            return int(value.strip())
        raise ValueError(f"cannot read {value!r} as an int")
    if spec_type == "float":
        if isinstance(value, bool):
            raise ValueError(f"cannot read {value!r} as a float")
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            return float(value.strip())
        raise ValueError(f"cannot read {value!r} as a float")
    raise ValueError(f"unsupported parameter type {spec_type!r}")  # pragma: no cover


def validate_arguments(
    definition: ToolDefinition, arguments: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Normalize ``arguments``; return ``(kwargs, error_envelope_or_None)``."""
    declared = {p.name: p for p in definition.params}

    unknown = [key for key in arguments if key not in declared]
    if unknown:
        return {}, failure(
            UNKNOWN_PARAMETER,
            f"tool {definition.name!r} has no parameter(s): "
            + ", ".join(sorted(unknown)),
        )

    kwargs: dict[str, Any] = {}
    for name, param in declared.items():
        if name not in arguments or arguments[name] is None:
            if param.required:
                return {}, failure(
                    MISSING_PARAMETER,
                    f"tool {definition.name!r} requires parameter {name!r}",
                )
            kwargs[name] = param.default
            continue
        try:
            kwargs[name] = _coerce(name, param.type, arguments[name])
        except (TypeError, ValueError) as exc:
            return {}, failure(
                INVALID_ARGUMENT,
                f"parameter {name!r} of tool {definition.name!r} expects "
                f"{param.type}: {exc}",
            )
    return kwargs, None


def wrap_result(result: Any) -> dict[str, Any]:
    """Wrap a successful return value in the shared envelope."""
    return success(result)


def wrap_error(exc: BaseException) -> dict[str, Any]:
    """Convert any exception into the shared failure envelope."""
    if isinstance(exc, ToolError):
        return failure(exc.code or TOOL_ERROR, exc.message)
    return failure(INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")


async def invoke_async(
    definition: ToolDefinition,
    func: Callable[..., Any],
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """Call ``func`` (sync or async) with validated ``arguments``."""
    kwargs, error = validate_arguments(definition, arguments or {})
    if error is not None:
        return error
    try:
        result = func(**kwargs)
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # noqa: BLE001 - user code, must never escape
        return wrap_error(exc)
    return wrap_result(result)


def invoke(
    definition: ToolDefinition,
    func: Callable[..., Any],
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """Synchronous :func:`invoke_async` for callers outside an event loop."""
    kwargs, error = validate_arguments(definition, arguments or {})
    if error is not None:
        return error
    try:
        result = func(**kwargs)
        if inspect.isawaitable(result):
            import asyncio

            result = asyncio.run(_await(result))
    except Exception as exc:  # noqa: BLE001 - user code, must never escape
        return wrap_error(exc)
    return wrap_result(result)


async def _await(awaitable: Any) -> Any:
    return await awaitable


__all__ = ["invoke", "invoke_async", "validate_arguments", "wrap_error", "wrap_result"]
