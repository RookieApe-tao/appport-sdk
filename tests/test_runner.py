"""Tests for the shared invoke() path: validation, coercion, wrapping."""

from __future__ import annotations

import pytest

from appport_sdk import (
    INTERNAL_ERROR,
    INVALID_ARGUMENT,
    MISSING_PARAMETER,
    UNKNOWN_PARAMETER,
    Param,
    Returns,
    ToolDefinition,
    ToolError,
    invoke,
    validate_arguments,
)


def definition() -> ToolDefinition:
    return ToolDefinition(
        name="sample",
        description="Sample tool.",
        params=(
            Param(name="text", type="str", description="Text."),
            Param(name="count", type="int", required=False, default=1),
            Param(name="ratio", type="float", required=False, default=0.5),
            Param(name="loud", type="bool", required=False, default=False),
        ),
        returns=Returns(type="json", description="Result."),
    )


def func(text: str, count: int = 1, ratio: float = 0.5, loud: bool = False):
    return {"text": text.upper() if loud else text, "count": count, "ratio": ratio}


def test_success_envelope() -> None:
    result = invoke(definition(), func, {"text": "hi"})
    assert result == {
        "ok": True,
        "data": {"text": "hi", "count": 1, "ratio": 0.5},
    }


def test_missing_required_parameter() -> None:
    result = invoke(definition(), func, {})
    assert result["ok"] is False
    assert result["error"]["code"] == MISSING_PARAMETER
    assert "text" in result["error"]["message"]


def test_unknown_parameter() -> None:
    result = invoke(definition(), func, {"text": "hi", "nope": 1})
    assert result["ok"] is False
    assert result["error"]["code"] == UNKNOWN_PARAMETER
    assert "nope" in result["error"]["message"]


@pytest.mark.parametrize(
    ("arguments", "check"),
    [
        ({"text": "hi", "count": "3"}, lambda data: data["count"] == 3),
        ({"text": "hi", "count": 3.0}, lambda data: data["count"] == 3),
        ({"text": "hi", "ratio": "2"}, lambda data: data["ratio"] == 2.0),
        ({"text": "hi", "ratio": 2}, lambda data: data["ratio"] == 2.0),
        ({"text": "hi", "loud": "true"}, lambda data: data["text"] == "HI"),
        ({"text": "hi", "loud": "0"}, lambda data: data["text"] == "hi"),
        ({"text": "hi", "loud": 1}, lambda data: data["text"] == "HI"),
        ({"text": 123}, lambda data: data["text"] == "123"),
    ],
)
def test_argument_coercion(arguments: dict, check) -> None:
    result = invoke(definition(), func, arguments)
    assert result["ok"] is True, result
    assert check(result["data"])


@pytest.mark.parametrize(
    "arguments",
    [
        {"text": "hi", "count": "many"},
        {"text": "hi", "ratio": "fast"},
        {"text": "hi", "loud": "maybe"},
    ],
)
def test_bad_values_report_invalid_argument(arguments: dict) -> None:
    result = invoke(definition(), func, arguments)
    assert result["ok"] is False
    assert result["error"]["code"] == INVALID_ARGUMENT


def test_user_exception_is_wrapped_not_raised() -> None:
    def boom(text: str, count: int = 1, ratio: float = 0.5, loud: bool = False):
        raise RuntimeError("kaboom")

    result = invoke(definition(), boom, {"text": "hi"})
    assert result == {
        "ok": False,
        "error": {"code": INTERNAL_ERROR, "message": "RuntimeError: kaboom"},
    }


def test_tool_error_carries_code_and_message() -> None:
    def guarded(text: str, count: int = 1, ratio: float = 0.5, loud: bool = False):
        raise ToolError("NOPE", "not allowed")

    result = invoke(definition(), guarded, {"text": "hi"})
    assert result["ok"] is False
    assert result["error"] == {"code": "NOPE", "message": "not allowed"}


def test_validate_arguments_returns_defaults_for_omitted() -> None:
    kwargs, error = validate_arguments(definition(), {"text": "hi"})
    assert error is None
    assert kwargs == {"text": "hi", "count": 1, "ratio": 0.5, "loud": False}


def test_none_means_use_the_default() -> None:
    kwargs, error = validate_arguments(definition(), {"text": "hi", "count": None})
    assert error is None
    assert kwargs["count"] == 1
