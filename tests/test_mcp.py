"""Tests for the MCP exit, driven by an in-process client session."""

from __future__ import annotations

import anyio
import pytest

from appport_sdk import ToolError, ToolRegistry, tool
from appport_sdk.mcp_server import build_mcp_server

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402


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
        """Ping."""
        return "pong"

    return ToolRegistry([echo, add, stats, fail, crash, ping])


def run(coro_factory):
    """Run an async test body on a fresh event loop."""

    async def wrapper():
        return await coro_factory()

    return anyio.run(wrapper)


def call(name: str, arguments: dict | None = None):
    """List tools and call one, returning ``(tools, result)``."""
    server = build_mcp_server(build_registry())

    async def body():
        async with create_connected_server_and_client_session(
            server, raise_exceptions=False
        ) as session:
            listed = await session.list_tools()
            result = await session.call_tool(name, arguments or {})
            return listed, result

    return run(body)


def payload(result) -> dict:
    import json

    text = "".join(
        block.text for block in result.content if getattr(block, "text", None)
    )
    return json.loads(text)


def test_all_tools_are_listed_with_shared_schema() -> None:
    def body():
        return call("ping")

    listed, _ = body()
    names = [tool_.name for tool_ in listed.tools]
    assert names == ["echo", "add", "stats", "fail", "crash", "ping"]

    by_name = {tool_.name: tool_ for tool_ in listed.tools}
    echo = by_name["echo"]
    assert echo.description == "Echo text back."
    assert echo.inputSchema == {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": ""},
            "loud": {"type": "boolean", "description": "", "default": False},
            "times": {"type": "integer", "description": "", "default": 1},
        },
        "required": ["text"],
        "additionalProperties": False,
    }

    assert by_name["ping"].inputSchema == {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


def test_call_with_arguments_returns_envelope() -> None:
    _, result = call("echo", {"text": "hi", "loud": True, "times": 2})
    assert result.isError is False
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


def test_tool_error_is_wrapped() -> None:
    _, result = call("fail", {"reason": "because"})
    assert result.isError is False
    assert payload(result) == {
        "ok": False,
        "error": {"code": "NOPE", "message": "because"},
    }


def test_unexpected_exception_is_wrapped() -> None:
    _, result = call("crash")
    assert result.isError is False
    body = payload(result)
    assert body["ok"] is False
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "ValueError: boom" in body["error"]["message"]


def test_definition_only_tools_are_rejected() -> None:
    from appport_sdk import ToolDefinition

    with pytest.raises(ValueError, match="definition only"):
        build_mcp_server([ToolDefinition(name="ghost", description="No impl.")])
