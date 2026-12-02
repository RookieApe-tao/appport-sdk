"""AppPort SDK — define a tool once, expose it as an MCP server *and* a CLI.

>>> from appport_sdk import tool, ToolRegistry
>>> @tool(description="Say hello.")
... def echo(text: str) -> str:
...     '''Echo the text back.'''
...     return text
>>> echo.definition.name
'echo'

The same :class:`~appport_sdk.definition.ToolDefinition` drives
:func:`serve_mcp` (official ``mcp`` package, stdio) and :func:`serve_cli`
(Typer subcommands), so the two exits can never drift apart.
"""

from __future__ import annotations

from .decorators import (
    ToolRegistry,
    build_definition,
    definition_of,
    is_tool,
    tool,
)
from .definition import (
    PARAM_TYPES,
    RETURN_TYPES,
    DefinitionError,
    Example,
    Param,
    Returns,
    ToolDefinition,
    definitions_from,
)
from .errors import (
    INTERNAL_ERROR,
    INVALID_ARGUMENT,
    MISSING_PARAMETER,
    TOOL_ERROR,
    UNKNOWN_PARAMETER,
    UNKNOWN_TOOL,
    ToolError,
    failure,
    success,
)
from .runner import invoke, invoke_async, validate_arguments

__version__ = "0.1.0"

__all__ = [
    "INTERNAL_ERROR",
    "INVALID_ARGUMENT",
    "MISSING_PARAMETER",
    "PARAM_TYPES",
    "RETURN_TYPES",
    "TOOL_ERROR",
    "UNKNOWN_PARAMETER",
    "UNKNOWN_TOOL",
    "DefinitionError",
    "Example",
    "Param",
    "Returns",
    "ToolDefinition",
    "ToolError",
    "ToolRegistry",
    "__version__",
    "build_definition",
    "definition_of",
    "definitions_from",
    "failure",
    "invoke",
    "invoke_async",
    "is_tool",
    "success",
    "tool",
    "validate_arguments",
]


def __getattr__(name: str):
    """Lazily import the exits so ``mcp``/``typer`` stay optional at import time."""
    if name == "serve_mcp":
        from .mcp_server import serve_mcp

        return serve_mcp
    if name == "build_mcp_server":
        from .mcp_server import build_mcp_server

        return build_mcp_server
    if name == "serve_cli":
        from .cli import serve_cli

        return serve_cli
    if name == "build_cli":
        from .cli import build_cli

        return build_cli
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
