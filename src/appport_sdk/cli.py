"""CLI exit: expose the same tool definitions as a Typer command group.

Each tool becomes one subcommand; parameters are mapped from the
:class:`ToolDefinition` (``--name`` form, Python type, required/optional,
booleans as flags). Output is a single JSON document on stdout::

    PS> appport-sdk --tools examples.demo_tools:TOOLS echo --text hello
    {
      "ok": true,
      "data": "hello"
    }

A tool that fails still prints JSON, but exits with status 1 so scripts can
branch on it. Invalid command-line syntax (missing required option, bad type)
is handled by Click and exits with status 2.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
from typing import Any, Callable, Iterable, Optional, Sequence

import typer

from .decorators import definition_of, python_type_for
from .definition import ToolDefinition, definitions_from
from .runner import invoke

APP_NAME = "appport-sdk"
#: Exit code when the tool itself returned ``{"ok": false, ...}``.
EXIT_TOOL_ERROR = 1
#: Exit code for usage problems detected before a tool ran.
EXIT_USAGE = 2

#: Environment variable holding ``module:attribute`` for console-script runs.
TOOLS_ENV_VAR = "APPPORT_TOOLS"


def _option_for(param: Any) -> Any:
    """Map one spec param to a ``typer.Option`` default."""
    option = param.option_string()
    if param.type == "bool":
        pair = option + "/--no-" + param.name.replace("_", "-")
        if param.required:
            return typer.Option(..., pair, help=param.description)
        # ``None`` means "not given", so the ToolDefinition default (True or
        # False) is applied by the runner instead of a guessed CLI default.
        return typer.Option(None, pair, help=param.description)
    if param.required:
        return typer.Option(..., option, help=param.description)
    return typer.Option(param.default, option, help=param.description)


def _annotation_for(param: Any) -> Any:
    """CLI annotation; optional booleans must be ``bool | None`` for Typer."""
    py_type = python_type_for(param.type)
    if param.type == "bool" and not param.required:
        return Optional[bool]
    return py_type


def dumps(payload: dict[str, Any]) -> str:
    """Serialize an envelope for the CLI (stable, UTF-8 friendly)."""
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _make_command(definition: ToolDefinition, func: Callable[..., Any]) -> Any:
    """Build the Click callback for one tool."""

    def command(**kwargs: Any) -> None:
        result = invoke(definition, func, kwargs)
        typer.echo(dumps(result))
        if not result.get("ok", False):
            raise typer.Exit(code=EXIT_TOOL_ERROR)

    command.__name__ = f"cmd_{definition.name}"
    command.__doc__ = definition.description
    command.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [
            inspect.Parameter(
                param.name,
                inspect.Parameter.KEYWORD_ONLY,
                default=_option_for(param),
                annotation=_annotation_for(param),
            )
            for param in definition.params
        ]
    )
    return command


def build_cli(
    tools: Iterable[Any],
    *,
    name: str = APP_NAME,
    version: str | None = None,
) -> typer.Typer:
    """Create (but do not run) the Typer app for ``tools``."""
    from . import __version__ as package_version

    app = typer.Typer(
        name=name,
        help="Call AppPort tools from the command line. Output is JSON.",
        add_completion=False,
        invoke_without_command=True,
        pretty_exceptions_short=True,
    )

    @app.callback()
    def _root(
        ctx: typer.Context,
        version_flag: bool = typer.Option(
            False, "--version", help="Show the CLI version and exit.", is_eager=True
        ),
    ) -> None:
        """AppPort SDK command line: one subcommand per tool."""
        if version_flag:
            typer.echo(version or package_version)
            raise typer.Exit()
        if ctx.invoked_subcommand is None:
            typer.echo(ctx.get_help())
            raise typer.Exit()

    for item in tools:
        if isinstance(item, (dict, ToolDefinition)):
            definition = definitions_from([item])[0]
            raise ValueError(
                f"tool {definition.name!r} was given as a definition only; "
                "the CLI needs an implementation to call"
            )
        definition = definition_of(item)
        app.command(
            name=definition.name,
            help=definition.description,
            short_help=definition.description.splitlines()[0][:60],
        )(_make_command(definition, item))
    return app


def serve_cli(tools: Iterable[Any], *, name: str = APP_NAME) -> None:
    """Serve ``tools`` as CLI subcommands (blocking)."""
    build_cli(tools, name=name)()


def load_tools(spec: str) -> Sequence[Any]:
    """Resolve ``"package.module:attribute"`` to a tool collection."""
    import importlib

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


def split_tools_option(argv: Sequence[str]) -> tuple[str | None, list[str]]:
    """Pull a leading ``--tools module:attr`` out of ``argv``."""
    remaining: list[str] = []
    spec: str | None = None
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--tools":
            if index + 1 >= len(argv):
                raise SystemExit("--tools needs a 'module:attribute' value")
            spec = argv[index + 1]
            index += 2
            continue
        if item.startswith("--tools="):
            spec = item.split("=", 1)[1]
            index += 1
            continue
        remaining.append(item)
        index += 1
    return spec, remaining


def main(argv: Sequence[str] | None = None) -> int:
    """Console-script entry point (``appport-sdk``)."""
    args = list(sys.argv[1:] if argv is None else argv)
    spec, args = split_tools_option(args)
    spec = spec or os.environ.get(TOOLS_ENV_VAR)
    if not spec:
        typer.echo(
            "appport-sdk: no tools given.\n\n"
            "Pass --tools module:attribute (or set APPPORT_TOOLS), for example:\n"
            "  appport-sdk --tools examples.demo_tools:TOOLS echo --text hi",
            err=True,
        )
        return EXIT_USAGE
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    # Pass the argument list as a single value: ``app(*args)`` would hand
    # Click extra positionals and it would reinterpret the first flag as a
    # command name.
    build_cli(load_tools(spec))(args)
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
