"""Tests for the MCP exit, driven by an in-process client session."""

from __future__ import annotations

import json

import anyio
import pytest

from appport_sdk import ToolError, ToolRegistry, tool
from appport_sdk.mcp_server import build_mcp_server

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402


def build_registry() -> ToolRegistry:
    @tool(description="Echo text back.")
    def echo(text: str, loud: bool = False, times: int = 1) -> str:
        """Echo."""
        return (text.upper() if loud else text) * times

    @tool(description="Add two numbers.")
    def add(a: float, b: float) -> float:
        """Add."""
        return a + b

    @tool(description="Return a structured payload.")
    def stats(label: str, count: int = 3) -> dict:
        """Stats."""
        return {"label": label, "count": count}

    @tool(description="Report a controlled failure.")
    def fail(reason: str = "because") -> str:
        """Fail."""
        raise ToolError("NOPE", reason)

    @tool(description="Crash on purpose.")
    def crash() -> str:
        """Crash."""
        raise ValueError("boom")

    @tool(description="Take no arguments.")
    def ping() -> str:
        """Pong."""
        return "pong"

    return ToolRegistry([echo, add, stats, fail, crash, ping])


def call(name: str, arguments: dict | None = None):
    """List tools and call one, returning ``(tools, result)``."""
    server = build_mcp_server(build_registry())

    async def body():
        async with Client(server, raise_exceptions=False) as client:
            listed = await client.list_tools()
            result = await client.call_tool(name, arguments or {})
            return listed, result

    return anyio.run(body)


def is_error(result) -> bool:
    """``isError`` in the protocol, ``is_error`` on the pydantic model."""
    marker = getattr(result, "is_error", None)
    if marker is None:  # pragma: no cover - older field name
        marker = result.isError
    return marker


def payload(result) -> dict:
    text = "".join(
        block.text for block in result.content if getattr(block, "text", None)
    )
    return json.loads(text)


def schema_of(tool_name: str) -> dict:
    listed, _ = call("ping")
    by_name = {item.name: item for item in listed.tools}
    return by_name[tool_name].input_schema


def test_all_tools_are_listed_with_shared_schema() -> None:
    listed, _ = call("ping")
    names = [item.name for item in listed.tools]
    assert names == ["echo", "add", "stats", "fail", "crash", "ping"]

    by_name = {item.name: item for item in listed.tools}
    assert by_name["echo"].description == "Echo text back."
    assert by_name["echo"].input_schema == {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": ""},
            "loud": {"type": "boolean", "description": "", "default": False},
            "times": {"type": "integer", "description": "", "default": 1},
        },
        "required": ["text"],
        "additionalProperties": False,
    }
    assert by_name["ping"].input_schema == {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


def test_advertised_schema_equals_definition() -> None:
    """The wire schema must be *exactly* ToolDefinition.to_json_schema()."""
    registry = build_registry()
    for item in registry.tools:
        assert schema_of(item.definition.name) == item.definition.to_json_schema()


def test_call_with_arguments_returns_envelope() -> None:
    _, result = call("echo", {"text": "hi", "loud": True, "times": 2})
    assert is_error(result) is False
    assert payload(result) == {"ok": True, "data": "HIHI"}


def test_defaults_are_applied_over_mcp() -> None:
    _, result = call("echo", {"text": "hi"})
    assert payload(result) == {"ok": True, "data": "hi"}


def test_structured_return_is_wrapped() -> None:
    _, result = call("stats", {"label": "x"})
    assert payload(result) == {"ok": True, "data": {"label": "x", "count": 3}}


def test_no_argument_tool() -> None:
    _, result = call("ping")
    assert payload(result) == {"ok": True, "data": "pong"}


def test_missing_parameter_becomes_failure_envelope() -> None:
    _, result = call("echo", {})
    assert is_error(result) is True
    assert payload(result)["ok"] is False
    assert payload(result)["error"]["code"] == "MISSING_PARAMETER"


def test_type_is_coerced_not_rejected() -> None:
    _, result = call("add", {"a": "1.5", "b": 2})
    assert payload(result) == {"ok": True, "data": 3.5}


def test_bad_value_is_reported_not_raised() -> None:
    _, result = call("add", {"a": "nope", "b": 2})
    assert payload(result)["ok"] is False
    assert payload(result)["error"]["code"] == "INVALID_ARGUMENT"


def test_unknown_parameter_is_reported() -> None:
    _, result = call("echo", {"text": "hi", "extra": 1})
    assert payload(result)["ok"] is False
    assert payload(result)["error"]["code"] == "UNKNOWN_PARAMETER"


def test_tool_error_keeps_iserror_true_and_envelope() -> None:
    """v2 no longer converts handler exceptions to isError; we do it ourselves."""
    _, result = call("fail", {"reason": "because"})
    assert is_error(result) is True
    assert payload(result) == {
        "ok": False,
        "error": {"code": "NOPE", "message": "because"},
    }


def test_unexpected_exception_is_wrapped() -> None:
    _, result = call("crash")
    assert is_error(result) is True
    body = payload(result)
    assert body["ok"] is False
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "ValueError: boom" in body["error"]["message"]


def test_unknown_tool_is_reported_not_raised() -> None:
    _, result = call("nope")
    assert is_error(result) is True
    assert payload(result)["error"]["code"] == "UNKNOWN_TOOL"


def test_definition_only_tools_are_rejected() -> None:
    from appport_sdk import ToolDefinition

    with pytest.raises(ValueError, match="definition only"):
        build_mcp_server([ToolDefinition(name="ghost", description="No impl.")])


def test_duplicate_tool_names_are_rejected() -> None:
    registry = build_registry()
    echo = registry.get("echo")
    with pytest.raises(ValueError, match="registered twice"):
        build_mcp_server([echo, echo])
