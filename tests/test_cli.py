"""Tests for the Typer CLI exit, driven through CliRunner."""

from __future__ import annotations

import json
import re

import pytest
from typer.testing import CliRunner

from appport_sdk import Returns, ToolError, ToolRegistry, tool
from appport_sdk.cli import build_cli, main, split_tools_option

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

#: Deterministic help width. Rich renders nothing of the option table when the
#: terminal is very narrow (``COLUMNS=40`` drops ``--text`` entirely), so pin it.
HELP_ENV = {"COLUMNS": "120"}


def plain(text: str) -> str:
    """Strip ANSI escapes from CLI output.

    Typer turns rich's terminal mode on whenever ``GITHUB_ACTIONS``,
    ``FORCE_COLOR`` or ``PY_COLORS`` is set (see ``typer/rich_utils.py``'s
    ``FORCE_TERMINAL``), which is true on every GitHub Actions runner. Rich then
    styles the option name in pieces -- ``ESC[1m-ESC[0mESC[1m-textESC[0m`` -- so
    the literal string ``--text`` never appears in the raw output.
    """
    return _ANSI.sub("", text)


def invoke_help(cli, argv):
    """Invoke ``argv`` with a pinned width and return the result."""
    return runner.invoke(cli, argv, env=dict(HELP_ENV))


def build_registry() -> ToolRegistry:
    @tool(description="Echo text back.")
    def echo(text: str, loud: bool = False, times: int = 1) -> str:
        """Echo."""
        return (text.upper() if loud else text) * times

    @tool(description="Add two numbers.")
    def add(a: float, b: float) -> float:
        """Add."""
        return a + b

    @tool(description="Always raises a ToolError.")
    def fail(code: str = "NOPE") -> str:
        """Fail."""
        raise ToolError(code, "intentional failure")

    @tool(description="Crash with a plain exception.")
    def crash() -> str:
        """Crash."""
        raise ValueError("not a ToolError")

    @tool(returns=Returns(type="json", description="A dict."))
    def describe(label: str, verbose: bool = True) -> dict:
        """Describe."""
        return {"label": label, "verbose": verbose}

    return ToolRegistry([echo, add, fail, crash, describe])


@pytest.fixture()
def cli():
    return build_cli(build_registry())


runner = CliRunner()


def invoke_json(cli, argv):
    result = runner.invoke(cli, argv)
    payload = json.loads(result.output)
    return result, payload


def test_help_lists_every_tool(cli) -> None:
    result = invoke_help(cli, ["--help"])
    assert result.exit_code == 0
    text = plain(result.output)
    for name in ("echo", "add", "fail", "crash", "describe"):
        assert name in text


def test_version_flag(cli) -> None:
    result = runner.invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == "0.1.0"


def test_no_args_prints_help(cli) -> None:
    result = invoke_help(cli, [])
    assert result.exit_code == 0
    assert "Usage" in plain(result.output)


def test_subcommand_help_shows_mapped_options(cli) -> None:
    result = invoke_help(cli, ["echo", "--help"])
    assert result.exit_code == 0
    text = plain(result.output)
    assert "--text" in text
    assert "--loud" in text
    assert "--times" in text


def test_help_survives_forced_color() -> None:
    """Regression: CI sets ``GITHUB_ACTIONS=true``, which forces rich styling.

    Rich splits the flag name across escape sequences, so a bare
    ``"--text" in result.output`` assertion fails on every GitHub Actions job.
    """
    app = build_cli(build_registry())
    result = runner.invoke(
        app, ["echo", "--help"], env={**HELP_ENV, "GITHUB_ACTIONS": "true"}
    )
    assert result.exit_code == 0
    assert "--text" in plain(result.output)


def test_plain_strips_styled_flag_names() -> None:
    assert plain("\x1b[1m-\x1b[0m\x1b[1m-text\x1b[0m") == "--text"


def test_string_and_int_options(cli) -> None:
    result, payload = invoke_json(cli, ["echo", "--text", "hi", "--times", "2"])
    assert result.exit_code == 0
    assert payload == {"ok": True, "data": "hihi"}


def test_bool_flag_true(cli) -> None:
    _, payload = invoke_json(cli, ["echo", "--text", "hi", "--loud"])
    assert payload["data"] == "HI"


def test_bool_flag_explicit_false(cli) -> None:
    _, payload = invoke_json(cli, ["echo", "--text", "hi", "--loud", "--no-loud"])
    assert payload["data"] == "hi"


def test_bool_default_from_definition(cli) -> None:
    """``describe`` declares verbose=True; omitting the flag keeps True."""
    _, payload = invoke_json(cli, ["describe", "--label", "x"])
    assert payload["data"] == {"label": "x", "verbose": True}

    _, payload = invoke_json(cli, ["describe", "--label", "x", "--no-verbose"])
    assert payload["data"] == {"label": "x", "verbose": False}


def test_float_options(cli) -> None:
    _, payload = invoke_json(cli, ["add", "--a", "1.5", "--b", "2.25"])
    assert payload == {"ok": True, "data": 3.75}


def test_snake_case_param_becomes_kebab_flag(cli) -> None:
    @tool()
    def many(max_results: int) -> int:
        """Many."""
        return max_results

    app = build_cli(ToolRegistry([many]))
    _, payload = invoke_json(app, ["many", "--max-results", "7"])
    assert payload == {"ok": True, "data": 7}


def test_tool_error_exits_1_and_prints_envelope(cli) -> None:
    result, payload = invoke_json(cli, ["fail", "--code", "CUSTOM"])
    assert result.exit_code == 1
    assert payload == {
        "ok": False,
        "error": {"code": "CUSTOM", "message": "intentional failure"},
    }


def test_plain_exception_exits_1_and_prints_envelope(cli) -> None:
    result, payload = invoke_json(cli, ["crash"])
    assert result.exit_code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INTERNAL_ERROR"
    assert "ValueError" in payload["error"]["message"]


def test_missing_required_option_exits_2(cli) -> None:
    result = runner.invoke(cli, ["echo"])
    assert result.exit_code == 2


def test_wrong_type_exits_2(cli) -> None:
    result = runner.invoke(cli, ["echo", "--text", "hi", "--times", "many"])
    assert result.exit_code == 2


def test_required_bool_still_accepts_both_flags(cli) -> None:
    @tool()
    def need(flag: bool) -> str:
        """Need."""
        return "on" if flag else "off"

    app = build_cli(ToolRegistry([need]))
    assert runner.invoke(app, ["need"]).exit_code == 2
    _, payload = invoke_json(app, ["need", "--flag"])
    assert payload == {"ok": True, "data": "on"}
    _, payload = invoke_json(app, ["need", "--no-flag"])
    assert payload == {"ok": True, "data": "off"}


def test_output_is_pure_json(cli) -> None:
    result = runner.invoke(cli, ["add", "--a", "1", "--b", "2"])
    assert json.loads(result.output) == {"ok": True, "data": 3.0}


def test_definition_only_tools_are_rejected() -> None:
    from appport_sdk import ToolDefinition

    definition = ToolDefinition(name="ghost", description="No implementation.")
    with pytest.raises(ValueError, match="definition only"):
        build_cli([definition])


def test_split_tools_option() -> None:
    assert split_tools_option(["--tools", "a.b:TOOLS", "echo", "--text", "x"]) == (
        "a.b:TOOLS",
        ["echo", "--text", "x"],
    )
    assert split_tools_option(["--tools=a.b:TOOLS", "echo"]) == (
        "a.b:TOOLS",
        ["echo"],
    )
    assert split_tools_option(["echo"]) == (None, ["echo"])


def test_main_without_tools_returns_usage_error(capsys) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert "no tools given" in captured.err


def test_main_runs_a_demo_tool() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--tools", "examples.demo_tools:TOOLS", "add", "--a", "1", "--b", "2"])
    # typer's standalone mode raises SystemExit(0) on success.
    assert excinfo.value.code in (0, None)
