"""MCP exit: expose the same tool definitions over the Model Context Protocol.

The server is built with the official ``mcp`` package (v2 low-level ``Server``
with explicit request handlers) over stdio. Every tool advertises the exact
schema from its :class:`ToolDefinition` and every call returns the shared JSON
envelope, so the MCP and CLI exits can never drift apart.

Run it directly against a tool collection::

    $env:APPPORT_TOOLS = "examples.demo_tools:TOOLS"
    python -m appport_sdk.mcp_server

or programmatically::

    from appport_sdk import serve_mcp
    serve_mcp(TOOLS)
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import __version__
from .decorators import definition_of
from .definition import ToolDefinition
from .errors import (
    INTERNAL_ERROR,
    TOOL_ERROR,
    UNKNOWN_TOOL,
    ToolError,
    failure,
)
from .runner import invoke_async

DEFAULT_SERVER_NAME = "appport-sdk"

#: Environment variable holding ``module:attribute`` for ``python -m`` runs.
TOOLS_ENV_VAR = "APPPORT_TOOLS"


def _as_definition(func: Any) -> ToolDefinition:
    if isinstance(func, ToolDefinition):
        return func
    return definition_of(func)


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _resolve_tools(
    tools: Iterable[Any],
) -> list[tuple[ToolDefinition, Callable[..., Any]]]:
    """Pair each definition with its implementation, preserving order."""
    resolved: list[tuple[ToolDefinition, Callable[..., Any]]] = []
    seen: set[str] = set()
    for item in tools:
        if isinstance(item, (dict, ToolDefinition)):
            name = (
                item.get("name")
                if isinstance(item, dict)
                else item.name
            )
            raise ValueError(
                f"tool {name!r} was given as a definition only; "
                "MCP needs an implementation to call"
            )
        definition = _as_definition(item)
        if definition.name in seen:
            raise ValueError(f"tool {definition.name!r} was registered twice")
        seen.add(definition.name)
        resolved.append((definition, item))
    return resolved


def build_mcp_server(
    tools: Iterable[Any],
    *,
    name: str = DEFAULT_SERVER_NAME,
    version: str = __version__,
    instructions: str | None = None,
) -> Any:
    """Create (but do not run) the low-level MCP server for ``tools``.

    ``tools`` may hold decorated functions or any callables carrying a
    ``.definition``; raw ``ToolDefinition`` dicts are rejected because MCP
    needs something to call (use :func:`appport_sdk.definition.definitions_from`
    to inspect definitions on their own).
    """
    import mcp.types as types
    from mcp.server.lowlevel import Server

    resolved = _resolve_tools(tools)
    schemas = {
        definition.name: definition.to_json_schema() for definition, _ in resolved
    }
    implementations = {
        definition.name: (definition, func) for definition, func in resolved
    }

    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=definition.name,
                    description=definition.description,
                    inputSchema=schemas[definition.name],
                )
                for definition, _ in resolved
            ]
        )

    async def on_call_tool(
        ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        entry = implementations.get(params.name)
        if entry is None:
            payload = failure(
                UNKNOWN_TOOL,
                f"unknown tool {params.name!r}; available: "
                + ", ".join(implementations),
            )
        else:
            payload = await _call_safely(entry[0], entry[1], params.arguments)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_json_dumps(payload))],
            isError=not payload.get("ok", False),
        )

    return Server(
        name,
        version=version,
        instructions=instructions,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
        # Documented v2 hook: lets transports that validate parameters before
        # dispatch (streamable HTTP ``Mcp-Param``) use the same schema.
        get_tool_input_schema=lambda tool_name: schemas.get(tool_name),
    )


async def _call_safely(
    definition: ToolDefinition,
    func: Callable[..., Any],
    arguments: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Run one tool, guaranteeing the envelope even if the shim itself breaks."""
    try:
        return await invoke_async(definition, func, arguments or {})
    except Exception as exc:  # noqa: BLE001 - must never surface as a protocol error
        if isinstance(exc, ToolError):
            return failure(exc.code or TOOL_ERROR, exc.message)
        return failure(INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")


async def _serve(tools: Iterable[Any], *, name: str, instructions: str | None) -> None:
    from mcp.server.stdio import stdio_server

    server = build_mcp_server(tools, name=name, instructions=instructions)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream, server.create_initialization_options()
        )


def serve_mcp(
    tools: Iterable[Any],
    *,
    name: str = DEFAULT_SERVER_NAME,
    instructions: str | None = None,
) -> None:
    """Serve ``tools`` over MCP stdio (blocking)."""
    import anyio

    anyio.run(
        lambda: _serve(tools, name=name, instructions=instructions)
    )


def load_tools(spec: str) -> Sequence[Any]:
    """Resolve ``"package.module:attribute"`` to a tool collection."""
    if ":" not in spec:
        raise SystemExit(
            f"{TOOLS_ENV_VAR} must look like 'module.path:TOOLS', got {spec!r}"
        )
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    try:
        target = getattr(module, attr)
    except AttributeError as exc:
        raise SystemExit(f"{module_name} has no attribute {attr!r}") from exc
    if isinstance(target, dict) and "name" in target:
        return [target]
    try:
        return list(target)
    except TypeError as exc:  # pragma: no cover - defensive
        raise SystemExit(f"{spec!r} is not a tool collection") from exc


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="appport-sdk-mcp",
        description="Serve AppPort tools over the Model Context Protocol (stdio).",
    )
    parser.add_argument(
        "tools_positional",
        nargs="?",
        metavar="tools",
        help=f"module:attribute holding the tools (defaults to ${TOOLS_ENV_VAR})",
    )
    parser.add_argument(
        "-t",
        "--tools",
        dest="tools",
        default=None,
        metavar="MODULE:ATTR",
        help="module:attribute holding the tools (same value as the positional form)",
    )
    parser.add_argument("--name", default=DEFAULT_SERVER_NAME, help="MCP server name")
    parser.add_argument(
        "--instructions", default=None, help="Optional instructions for clients"
    )
    args = parser.parse_args(argv)

    spec = args.tools or args.tools_positional or os.environ.get(TOOLS_ENV_VAR)
    if not spec:
        parser.error(
            f"no tools given: pass 'module:attribute' or set {TOOLS_ENV_VAR}"
        )

    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())

    serve_mcp(load_tools(spec), name=args.name, instructions=args.instructions)
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
