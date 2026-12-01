"""MCP exit: expose the same tool definitions over the Model Context Protocol.

The server is built with the official ``mcp`` package (FastMCP style) over
stdio. Every tool is registered with its :class:`ToolDefinition` name,
description and input schema, and every call returns the shared JSON envelope.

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
import inspect
import os
import sys
from typing import Any, Callable, Iterable, Sequence

from .decorators import definition_of
from .definition import ToolDefinition, definitions_from
from .runner import invoke_async

DEFAULT_SERVER_NAME = "appport-sdk"

#: Environment variable holding ``module:attribute`` for ``python -m`` runs.
TOOLS_ENV_VAR = "APPPORT_TOOLS"


def _as_definition(func: Any) -> ToolDefinition:
    if isinstance(func, ToolDefinition):
        return func
    return definition_of(func)


def _build_callback(
    definition: ToolDefinition, func: Callable[..., Any]
) -> Callable[..., Any]:
    """Build an ``**kwargs`` shim whose signature carries the tool's params.

    The shim is what FastMCP registers, so ``inspect.signature`` and the
    generated pydantic model line up with the shared definition. Keyword-only
    parameters accept anything and the real validation happens in
    :func:`appport_sdk.runner.invoke_async`, which keeps MCP's own pydantic
    errors from leaking outside the envelope.
    """

    async def callback(**kwargs: Any) -> Any:
        return await invoke_async(definition, func, kwargs)

    callback.__name__ = definition.name
    callback.__qualname__ = definition.name
    callback.__doc__ = definition.description
    callback.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [
            inspect.Parameter(
                param.name,
                inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=Any,
            )
            for param in definition.params
        ],
        return_annotation=dict,
    )
    return callback


def _argument_model(definition: ToolDefinition) -> Any:
    """Build a permissive pydantic model for FastMCP's argument validation.

    FastMCP validates incoming arguments with a pydantic model and silently
    drops unknown keys, which would hide client mistakes from the shared
    envelope. This model keeps every declared param optional and *forwards*
    undeclared keys, so :func:`appport_sdk.runner.invoke_async` decides what is
    missing, unknown or mistyped and always answers with ``{"ok": false, …}``.
    """
    from mcp.server.fastmcp.utilities.func_metadata import ArgModelBase
    from pydantic import ConfigDict, create_model

    class _LenientArguments(ArgModelBase):
        model_config = ConfigDict(arbitrary_types_allowed=True, extra="allow")

        def model_dump_one_level(self) -> dict[str, Any]:
            values = super().model_dump_one_level()
            values.update(self.model_extra or {})
            return values

    return create_model(
        f"{definition.name}Arguments",
        __base__=_LenientArguments,
        **{param.name: (Any, None) for param in definition.params},
    )


def build_mcp_server(
    tools: Iterable[Any], *, name: str = DEFAULT_SERVER_NAME, instructions: str | None = None
) -> Any:
    """Create (but do not run) the FastMCP server for ``tools``.

    ``tools`` may hold decorated functions, bare callables or raw
    ``ToolDefinition`` dicts; dicts are accepted for compatibility with
    definitions produced by ``appport-bridge``.
    """
    from mcp.server.fastmcp import FastMCP  # imported lazily: optional dependency

    server = FastMCP(name, instructions=instructions)
    for item in tools:
        if isinstance(item, (dict, ToolDefinition)):
            definition = definitions_from([item])[0]
            func: Callable[..., Any] | None = None
        else:
            definition = _as_definition(item)
            func = item
        if func is None:
            raise ValueError(
                f"tool {definition.name!r} was given as a definition only; "
                "MCP needs an implementation to call"
            )
        callback = _build_callback(definition, func)
        server.add_tool(
            callback,
            name=definition.name,
            description=definition.description,
            structured_output=False,
        )
        # FastMCP derives the input schema from the chained signature; replace
        # it with the shared definition so both exits advertise the exact same
        # contract, including defaults and additionalProperties: false.
        registered = server._tool_manager.get_tool(definition.name)
        registered.parameters = definition.to_json_schema()
        registered.fn_metadata.arg_model = _argument_model(definition)
    return server


def serve_mcp(
    tools: Iterable[Any], *, name: str = DEFAULT_SERVER_NAME, instructions: str | None = None
) -> None:
    """Serve ``tools`` over MCP stdio (blocking)."""
    server = build_mcp_server(tools, name=name, instructions=instructions)
    server.run(transport="stdio")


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
            "no tools given: pass 'module:attribute' or set "
            f"{TOOLS_ENV_VAR}"
        )

    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    if os.pathsep.join(sys.path).find(os.getcwd()) == -1:  # pragma: no cover
        sys.path.append(os.getcwd())

    serve_mcp(load_tools(spec), name=args.name, instructions=args.instructions)
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
