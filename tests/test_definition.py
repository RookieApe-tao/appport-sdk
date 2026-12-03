"""Tests for the ToolDefinition model and its serializations."""

from __future__ import annotations

import pytest
from jsonschema import Draft202012Validator

from appport_sdk import (
    DefinitionError,
    Example,
    Param,
    Returns,
    ToolDefinition,
)


def make_definition(**overrides) -> ToolDefinition:
    payload = {
        "name": "search_docs",
        "description": "Search the documentation.",
        "params": (
            Param(name="query", type="str", description="What to look for."),
            Param(
                name="limit",
                type="int",
                description="Max hits.",
                required=False,
                default=5,
            ),
            Param(
                name="fuzzy",
                type="bool",
                description="Allow typos.",
                required=False,
                default=False,
            ),
        ),
        "returns": Returns(type="json", description="A list of hits."),
    }
    payload.update(overrides)
    return ToolDefinition(**payload)


def test_to_dict_matches_shared_spec() -> None:
    data = make_definition().to_dict()
    assert set(data) == {"name", "description", "params", "returns"}
    assert data["params"][0] == {
        "name": "query",
        "type": "str",
        "description": "What to look for.",
        "required": True,
        "default": None,
    }
    assert data["params"][1]["required"] is False
    assert data["params"][1]["default"] == 5
    assert data["returns"] == {"type": "json", "description": "A list of hits."}


def test_examples_are_optional_and_round_trip() -> None:
    assert "examples" not in make_definition().to_dict()

    definition = make_definition(
        examples=(Example(args={"query": "mcp"}, result_hint="one hit"),)
    )
    data = definition.to_dict()
    assert data["examples"] == [
        {"args": {"query": "mcp"}, "result_hint": "one hit"}
    ]
    assert ToolDefinition.from_dict(data).to_dict() == data


def test_constructor_accepts_dict_examples() -> None:
    """Constructing with the wire-format dicts must work like from_dict()."""
    definition = ToolDefinition(
        name="t",
        description="x",
        params=[],
        examples=[{"args": {"a": 1}, "result_hint": "1"}],
    )
    assert isinstance(definition.examples[0], Example)
    assert definition.to_dict()["examples"] == [
        {"args": {"a": 1}, "result_hint": "1"}
    ]
    assert definition.example(0) == Example(args={"a": 1}, result_hint="1")


def test_constructor_rejects_bad_examples() -> None:
    with pytest.raises(DefinitionError):
        ToolDefinition(name="t", description="x", examples=["nope"])
    with pytest.raises(DefinitionError):
        ToolDefinition(name="t", description="x", examples=[{"args": [1, 2]}])


def test_to_json_schema_is_valid_and_matches_params() -> None:
    schema = make_definition().to_json_schema()
    Draft202012Validator.check_schema(schema)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["query"]
    assert schema["properties"]["query"] == {
        "type": "string",
        "description": "What to look for.",
    }
    assert schema["properties"]["limit"] == {
        "type": "integer",
        "description": "Max hits.",
        "default": 5,
    }
    assert schema["properties"]["fuzzy"]["type"] == "boolean"

    validator = Draft202012Validator(schema)
    assert not list(validator.iter_errors({"query": "x"}))
    assert list(validator.iter_errors({"query": 3}))
    assert list(validator.iter_errors({}))


def test_zero_param_schema_is_valid() -> None:
    schema = ToolDefinition(name="ping", description="Ping.").to_json_schema()
    Draft202012Validator.check_schema(schema)
    assert schema == {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


def test_type_mapping_covers_all_spec_types() -> None:
    schema = ToolDefinition(
        name="all_types",
        description="Every type.",
        params=(
            Param(name="s", type="str"),
            Param(name="i", type="int"),
            Param(name="f", type="float"),
            Param(name="b", type="bool"),
        ),
    ).to_json_schema()
    assert [p["type"] for p in schema["properties"].values()] == [
        "string",
        "integer",
        "number",
        "boolean",
    ]


def test_to_cli_args_maps_flags_types_and_requiredness() -> None:
    mapping = {entry["param"]: entry for entry in make_definition().to_cli_args()}

    assert mapping["query"]["flags"] == ["--query"]
    assert mapping["query"]["required"] is True
    assert mapping["query"]["is_bool"] is False
    assert mapping["limit"]["flags"] == ["--limit"]
    assert mapping["limit"]["required"] is False
    assert mapping["limit"]["default"] == 5
    assert mapping["fuzzy"]["flags"] == ["--fuzzy", "--no-fuzzy"]
    assert mapping["fuzzy"]["is_bool"] is True


def test_snake_case_to_kebab_flags() -> None:
    definition = ToolDefinition(
        name="long_names",
        description="d",
        params=(Param(name="max_results", type="int"),),
    )
    assert definition.to_cli_args()[0]["flags"] == ["--max-results"]


def test_validate_rejects_bad_input() -> None:
    with pytest.raises(DefinitionError):
        ToolDefinition(name="NotValid", description="d").validate()
    with pytest.raises(DefinitionError):
        ToolDefinition(name="ok", description="  ").validate()
    with pytest.raises(DefinitionError):
        Param(name="x", type="list").validate()
    with pytest.raises(DefinitionError):
        Returns(type="bytes").validate()
    with pytest.raises(DefinitionError):
        ToolDefinition(
            name="dup",
            description="d",
            params=(Param(name="a"), Param(name="a")),
        ).validate()
    with pytest.raises(DefinitionError):
        Param(name="bad-name").validate()


def test_default_must_match_declared_type() -> None:
    Param(name="n", type="int", required=False, default=3).validate()
    Param(name="s", type="str", required=False, default="x").validate()
    Param(name="b", type="bool", required=False, default=False).validate()
    Param(name="f", type="float", required=False, default=1).validate()
    with pytest.raises(DefinitionError):
        Param(name="n", type="int", required=False, default="3").validate()
    with pytest.raises(DefinitionError):
        Param(name="b", type="bool", required=False, default=1).validate()


def test_from_dict_accepts_bridge_shaped_dict() -> None:
    payload = {
        "name": "bridge_tool",
        "description": "Produced by appport-bridge.",
        "params": [
            {
                "name": "path",
                "type": "str",
                "description": "File",
                "required": True,
                "default": None,
            }
        ],
        "returns": {"type": "str", "description": "Contents"},
        "examples": [{"args": {"path": "a.txt"}, "result_hint": "hello"}],
    }
    definition = ToolDefinition.from_dict(payload)
    assert definition.name == "bridge_tool"
    assert definition.params[0].required is True
    assert definition.to_dict() == payload
