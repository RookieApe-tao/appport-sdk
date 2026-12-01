"""Three tools defined once, exposed twice (CLI + MCP).

Run the whole demonstration (real CLI commands, then a real MCP stdio client):

    python examples/demo_tools.py

Run only one exit:

    python -m appport_sdk.cli --tools examples.demo_tools:TOOLS echo --text hi
    python -m appport_sdk.mcp_server --tools examples.demo_tools:TOOLS
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from appport_sdk import Returns, ToolRegistry, tool

# ---------------------------------------------------------------------------
# The definitions: this is the *only* place a tool is described.
# ---------------------------------------------------------------------------


@tool(
    description="Echo the given text back, optionally upper-cased and repeated.",
    returns=Returns(type="str", description="The (possibly transformed) text."),
    examples=[{"args": {"text": "hi"}, "result_hint": "hi"}],
)
def echo(text: str, loud: bool = False, times: int = 1) -> str:
    """Echo text.

    Args:
        text: Text to echo.
        loud: Upper-case the result.
        times: How many times to repeat the text.
    """
    result = text.upper() if loud else text
    return result * max(times, 0)


@tool(
    description="Add two numbers and return the sum.",
    returns=Returns(type="json", description="The numeric sum."),
    examples=[{"args": {"a": 1, "b": 2.5}, "result_hint": "3.5"}],
)
def add(a: float, b: float) -> float:
    """Add two numbers."""
    return a + b


@tool(
    description="Return the current local time, optionally in another UTC offset.",
    returns=Returns(type="json", description="ISO-8601 timestamp and the zone used."),
    examples=[{"args": {"zone": "UTC"}, "result_hint": "2026-12-01T00:00:00+00:00"}],
)
def now(zone: str = "local", utc_offset_hours: float = 0.0) -> dict[str, Any]:
    """Return the current time.

    Args:
        zone: Label for the reported time zone.
        utc_offset_hours: Offset from UTC, in hours.
    """
    moment = _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(
        hours=utc_offset_hours
    )
    return {
        "iso": moment.replace(tzinfo=None).isoformat(timespec="seconds"),
        "zone": zone,
        "utc_offset_hours": utc_offset_hours,
    }


#: The single collection both exits consume.
TOOLS = ToolRegistry([echo, add, now])


def _demo_definitions() -> list[dict[str, Any]]:
    return [definition.to_dict() for definition in TOOLS.definitions()]


# ---------------------------------------------------------------------------
# Demonstration: the same definitions drive a real CLI and a real MCP server.
# ---------------------------------------------------------------------------

#: CLI invocations exercised by the demo (they are also distinct code paths).
CLI_COMMANDS = [
    ["echo", "--text", "define once", "--loud"],
    ["echo", "--text", "ab", "--times", "3"],
    ["add", "--a", "1.5", "--b", "2"],
    ["now", "--zone", "UTC", "--utc-offset-hours", "8"],
    ["add", "--a", "oops", "--b", "2"],
]

_MCP_CALLS = [
    ("echo", {"text": "define once", "loud": True}),
    ("add", {"a": 1.5, "b": 2}),
    ("now", {"zone": "UTC", "utc_offset_hours": 8}),
]


def run_cli_demo() -> int:
    """Run the CLI exit through a real subprocess and print its output."""
    import subprocess
    import sys

    root = _project_root()
    print("=" * 72)
    print("CLI exit: python -m appport_sdk.cli --tools examples.demo_tools:TOOLS")
    print("=" * 72)
    for command in CLI_COMMANDS:
        argv = [
            sys.executable,
            "-m",
            "appport_sdk.cli",
            "--tools",
            "examples.demo_tools:TOOLS",
            *command,
        ]
        print(f"\nPS> appport-sdk --tools examples.demo_tools:TOOLS {' '.join(command)}")
        completed = subprocess.run(
            argv,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print(completed.stdout.rstrip() or completed.stderr.rstrip())
        print(f"[exit code: {completed.returncode}]")
    return 0


async def _run_mcp_demo() -> int:
    """Start the MCP exit as a real stdio subprocess and call it."""
    import os
    import sys

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    root = _project_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [os.path.join(root, "src"), root, env.get("PYTHONPATH", "")]
    ).strip(os.pathsep)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "appport_sdk.mcp_server", "--tools", "examples.demo_tools:TOOLS"],
        env=env,
        cwd=root,
    )

    print("\n" + "=" * 72)
    print("MCP exit: python -m appport_sdk.mcp_server --tools examples.demo_tools:TOOLS")
    print("=" * 72)
    async with stdio_client(params, errlog=open(os.devnull, "w")) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"\nconnected to {init.serverInfo.name} "
                  f"{init.serverInfo.version} (protocol {init.protocolVersion})")
            listing = await session.list_tools()
            print(f"\ntools/list -> {len(listing.tools)} tools")
            for item in listing.tools:
                schema = item.inputSchema
                required = schema.get("required", [])
                print(f"  - {item.name}: {item.description}")
                print(f"      params={list(schema.get('properties', {}))} required={required}")
            print("\ntools/call")
            for name, arguments in _MCP_CALLS:
                result = await session.call_tool(name, arguments)
                text = result.content[0].text if result.content else ""
                print(f"  PS> {name}({arguments}) -> isError={result.isError}")
                for line in text.splitlines():
                    print(f"      {line}")
    return 0


def run_mcp_demo() -> int:
    import asyncio

    return asyncio.run(_run_mcp_demo())


def _project_root() -> str:
    import pathlib

    return str(pathlib.Path(__file__).resolve().parent.parent)


def demo() -> int:
    """Show one definition producing two working exits."""
    print("AppPort SDK demo: one ToolDefinition, two exits\n")
    print("Definitions (the single source of truth):")
    for definition in TOOLS.definitions():
        params = ", ".join(
            f"{p.name}: {p.type}"
            + ("" if p.required else f" = {p.default!r}")
            for p in definition.params
        )
        print(f"  - {definition.name}({params}) -> {definition.returns.type}")
    run_cli_demo()
    run_mcp_demo()
    print("\nBoth exits above ran from the same TOOLS registry.")
    return 0


if __name__ == "__main__":
    raise SystemExit(demo())


__all__ = ["CLI_COMMANDS", "TOOLS", "add", "demo", "echo", "now", "run_cli_demo", "run_mcp_demo"]
