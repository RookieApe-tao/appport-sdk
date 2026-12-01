"""Tests for the @tool decorator, signature introspection and the registry."""

from __future__ import annotations

from typing import Optional

import pytest

from appport_sdk import (
    DefinitionError,
    Returns,
    ToolDefinition,
    ToolRegistry,
    build_definition,
    definition_of,
    is_tool,
    tool,
)


def test_decorator_returns_the_original_callable() -> None:
    @tool()
    def greet(name: str) -> str:
        """Greet someone.

        More detail that is not part of the short description.
        """
        return f"hi {name}"

    assert greet("ali") == "hi ali"  # still a normal function
    assert is_tool(greet)
    assert isinstance(greet.definition, ToolDefinition)


def test_description_defaults_to_first_docstring_paragraph() -> None:
    @tool()
    def documented(a: int) -> int:
        """One line summary.

        Longer explanation that should not be used.
        """
        return a

    assert documented.definition.description == "One line summary."


def test_explicit_description_wins() -> None:
    @tool(description="From the decorator.")
    def documented(a: int) -> int:
        """From the docstring."""
        return a

    assert documented.definition.description == "From the decorator."


def test_bare_decorator_and_keyword_decorator_are_equivalent() -> None:
    @tool
    def bare(x: str) -> str:
        """Bare."""
        return x

    @tool()
    def keyword(x: str) -> str:
        """Keyword."""
        return x

    assert bare.definition.params == keyword.definition.params
    assert bare.definition.name == "bare"


def test_name_override() -> None:
    @tool(name="renamed")
    def original(x: str) -> str:
        """Renamed tool."""
        return x

    assert original.definition.name == "renamed"


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [(str, "str"), (int, "int"), (float, "float"), (bool, "bool")],
)
def test_type_mapping(annotation, expected) -> None:
    def fn(value: annotation):  # type: ignore[valid-type]
        return value

    fn.__annotations__["value"] = annotation
    assert build_definition(fn).params[0].type == expected


def test_optional_annotation_unwraps_to_base_type() -> None:
    def fn(value: Optional[int] = None) -> int:
        return value or 0

    definition = build_definition(fn)
    assert definition.params[0].type == "int"
    assert definition.params[0].required is False
    assert definition.params[0].default is None


def test_default_value_marks_parameter_optional() -> None:
    @tool()
    def with_defaults(a: str, b: int = 3, c: bool = True) -> str:
        """Defaults."""
        return a

    params = {p.name: p for p in with_defaults.definition.params}
    assert params["a"].required is True
    assert params["a"].default is None
    assert params["b"].required is False
    assert params["b"].default == 3
    assert params["c"].required is False
    assert params["c"].default is True


def test_return_annotation_maps_to_str_or_json() -> None:
    def as_text(x: str) -> str:
        return x

    def as_json(x: str) -> dict:
        return {"x": x}

    def unannotated(x: str):
        return x

    assert build_definition(as_text).returns.type == "str"
    assert build_definition(as_json).returns.type == "json"
    assert build_definition(unannotated).returns.type == "json"


def test_returns_can_be_declared_explicitly() -> None:
    @tool(returns=Returns(type="str", description="Uppercased text."))
    def upper(text: str) -> dict:
        """Upper."""
        return {"text": text.upper()}

    assert upper.definition.returns.type == "str"
    assert upper.definition.returns.description == "Uppercased text."


def test_docstring_args_become_param_descriptions() -> None:
    @tool()
    def described(query: str, limit: int = 2) -> str:
        """Search.

        Args:
            query: What to search for.
            limit: How many results.
        """
        return query

    params = {p.name: p for p in described.definition.params}
    assert params["query"].description == "What to search for."
    assert params["limit"].description == "How many results."


def test_examples_are_kept() -> None:
    @tool(examples=[{"args": {"a": 1}, "result_hint": "2"}])
    def doubled(a: int) -> int:
        """Double."""
        return a * 2

    assert doubled.definition.examples[0].args == {"a": 1}
    assert doubled.definition.to_dict()["examples"] == [
        {"args": {"a": 1}, "result_hint": "2"}
    ]


def test_missing_annotation_is_rejected() -> None:
    def broken(a) -> str:
        return str(a)

    with pytest.raises(DefinitionError, match="missing annotation"):
        build_definition(broken)


def test_unsupported_annotation_is_rejected() -> None:
    def broken(a: list[str]) -> str:
        return ""

    with pytest.raises(DefinitionError, match="unsupported annotation"):
        build_definition(broken)


def test_varargs_are_rejected() -> None:
    def broken(*args: str) -> str:
        return ""

    with pytest.raises(DefinitionError, match=r"\*args"):
        build_definition(broken)


def test_registry_collects_tools_in_order() -> None:
    @tool()
    def first(a: str) -> str:
        """First."""
        return a

    @tool()
    def second(b: int) -> int:
        """Second."""
        return b

    registry = ToolRegistry([first, second])
    assert [d.name for d in registry.definitions()] == ["first", "second"]
    assert registry.get("second") is second
    assert len(registry) == 2
    assert "first" in registry
    assert registry["first"] is first


def test_registry_rejects_duplicates() -> None:
    @tool(name="same")
    def one(a: str) -> str:
        """One."""
        return a

    @tool(name="same")
    def two(a: str) -> str:
        """Two."""
        return a

    registry = ToolRegistry([one])
    with pytest.raises(DefinitionError, match="duplicate"):
        registry.add(two)


def test_registry_accepts_undecorated_functions() -> None:
    def plain(x: str) -> str:
        """Plain."""
        return x

    registry = ToolRegistry([plain])
    assert registry.definitions()[0].name == "plain"
    assert definition_of(plain).description == "Plain."


def test_definition_of_does_not_mutate_the_function() -> None:
    def plain(x: str) -> str:
        """Plain."""
        return x

    definition_of(plain)
    assert not hasattr(plain, "definition")
