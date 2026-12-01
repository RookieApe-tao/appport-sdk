"""``@tool`` decorator: turn a plain Python function into a described tool.

The decorated function is returned unchanged (so it stays callable and
importable), with a ``.definition`` attribute holding its
:class:`~appport_sdk.definition.ToolDefinition`.

>>> from appport_sdk import tool
>>> @tool()
... def add(a: int, b: int) -> int:
...     '''Add two integers.'''
...     return a + b
>>> add.definition.name
'add'
"""

from __future__ import annotations

import functools
import inspect
import types
import typing
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from .definition import (
    PARAM_TYPES,
    DefinitionError,
    Example,
    Param,
    Returns,
    ToolDefinition,
)

_PY_TO_SPEC = {
    str: "str",
    int: "int",
    float: "float",
    bool: "bool",
}

_SPEC_TO_PY = {value: key for key, value in _PY_TO_SPEC.items()}

#: Attribute set on decorated functions.
DEFINITION_ATTR = "__appport_tool__"


def python_type_for(spec_type: str) -> type:
    """Map a spec type (``"str"``…) back to the Python type."""
    try:
        return _SPEC_TO_PY[spec_type]
    except KeyError as exc:  # pragma: no cover - guarded by Param.validate
        raise DefinitionError(f"unknown spec type {spec_type!r}") from exc


def _first_paragraph(doc: str | None) -> str:
    """Return the first paragraph of a docstring, collapsed to one line."""
    if not doc:
        return ""
    lines: list[str] = []
    for line in inspect.cleandoc(doc).splitlines():
        stripped = line.strip()
        if not stripped:
            if lines:
                break
            continue
        lines.append(stripped)
    return " ".join(lines)


def _docstring_params(doc: str | None) -> dict[str, str]:
    """Parse an ``Args:``/``Arguments:`` block into ``{param: description}``."""
    if not doc:
        return {}
    found: dict[str, str] = {}
    in_args = False
    for raw in inspect.cleandoc(doc).splitlines():
        stripped = raw.strip()
        if not in_args:
            if stripped.rstrip(":").lower() in ("args", "arguments", "params"):
                in_args = True
            continue
        if not stripped:
            continue
        if not raw[:1].isspace():  # a new, un-indented section header
            in_args = False
            continue
        name, sep, description = stripped.partition(":")
        if not sep:
            continue
        name = name.strip().split(" ")[0].strip("`")
        if name:
            found[name] = description.strip()
    return found


def annotation_to_spec(annotation: Any) -> str | None:
    """Map a Python annotation to a spec type, or ``None`` if unsupported."""
    if annotation is inspect.Parameter.empty:
        return None
    if isinstance(annotation, str):
        # ``from __future__ import annotations`` leaves raw strings behind.
        text = annotation.strip()
        resolved = {
            "str": "str",
            "int": "int",
            "float": "float",
            "bool": "bool",
            "builtins.str": "str",
            "builtins.int": "int",
            "builtins.float": "float",
            "builtins.bool": "bool",
        }.get(text)
        if resolved is not None:
            return resolved
        # ``Optional[int]`` / ``int | None`` spelled as a string.
        bare = text.removeprefix("typing.")
        for spec_name in PARAM_TYPES:
            if bare in (f"Optional[{spec_name}]", f"{spec_name} | None",
                        f"None | {spec_name}"):
                return spec_name
        return None
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, getattr(types, "UnionType", None)):  # Optional[X]
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return annotation_to_spec(args[0])
        return None
    return _PY_TO_SPEC.get(annotation)


def _describe_returns(func: Callable[..., Any]) -> Returns:
    declared = getattr(func, "__appport_returns__", None)
    if isinstance(declared, Returns):
        return declared
    if isinstance(declared, Mapping):
        return Returns(
            type=str(declared.get("type", "json")),
            description=str(declared.get("description", "")),
        )
    try:
        annotation = inspect.signature(func).return_annotation
    except (TypeError, ValueError):  # pragma: no cover - builtins
        annotation = inspect.Signature.empty
    if annotation is inspect.Signature.empty:
        return Returns(type="json", description="")
    spec = annotation_to_spec(annotation)
    if spec == "str":
        return Returns(type="str", description="")
    return Returns(type="json", description="")


def build_definition(
    func: Callable[..., Any],
    *,
    description: str | None = None,
    name: str | None = None,
    examples: Sequence[Example | Mapping[str, Any]] | None = None,
    returns: Returns | Mapping[str, Any] | None = None,
) -> ToolDefinition:
    """Introspect ``func`` and build its :class:`ToolDefinition`."""
    if not callable(func):
        raise DefinitionError("@tool expects a callable")
    signature = inspect.signature(func)
    doc_params = _docstring_params(func.__doc__)
    params: list[Param] = []
    for parameter in signature.parameters.values():
        if parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            raise DefinitionError(
                f"{func.__name__}: *args/**kwargs are not supported by the shared "
                "ToolDefinition spec"
            )
        if parameter.kind is inspect.Parameter.POSITIONAL_ONLY:
            raise DefinitionError(
                f"{func.__name__}: positional-only parameters are not supported"
            )
        spec_type = annotation_to_spec(parameter.annotation)
        if spec_type is None:
            hint = (
                "missing annotation"
                if parameter.annotation is inspect.Parameter.empty
                else f"unsupported annotation {parameter.annotation!r}"
            )
            raise DefinitionError(
                f"{func.__name__}: parameter {parameter.name!r} has {hint}; "
                f"annotate it with one of {', '.join(PARAM_TYPES)}"
            )
        has_default = parameter.default is not inspect.Parameter.empty
        params.append(
            Param(
                name=parameter.name,
                type=spec_type,
                description=doc_params.get(parameter.name, ""),
                required=not has_default,
                default=parameter.default if has_default else None,
            )
        )

    if description is not None:
        effective_description = description.strip()
    else:
        effective_description = _first_paragraph(func.__doc__)

    if returns is not None:
        returns_obj = (
            returns
            if isinstance(returns, Returns)
            else Returns(
                type=str(returns.get("type", "json")),
                description=str(returns.get("description", "")),
            )
        )
    else:
        returns_obj = _describe_returns(func)

    example_objs = tuple(
        ex if isinstance(ex, Example) else Example(
            args=dict(ex.get("args", {})), result_hint=str(ex.get("result_hint", ""))
        )
        for ex in (examples or ())
    )

    definition = ToolDefinition(
        name=name or func.__name__,
        description=effective_description or func.__name__,
        params=tuple(params),
        returns=returns_obj,
        examples=example_objs,
    )
    definition.validate()
    return definition


def tool(
    _func: Callable[..., Any] | None = None,
    *,
    description: str | None = None,
    name: str | None = None,
    returns: Returns | Mapping[str, Any] | None = None,
    examples: Sequence[Example | Mapping[str, Any]] | None = None,
) -> Callable[..., Any]:
    """Declare a function as a tool.

    Usable bare (``@tool``) or with keywords (``@tool(description="…")``).
    """

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        definition = build_definition(
            func,
            description=description,
            name=name,
            returns=returns,
            examples=examples,
        )
        setattr(func, DEFINITION_ATTR, definition)
        setattr(func, "definition", definition)
        return func

    if _func is not None:
        if not callable(_func):
            raise TypeError("@tool expects a callable or keyword arguments")
        return decorate(_func)
    return decorate


def definition_of(func: Any) -> ToolDefinition:
    """Return the definition attached to ``func`` (or build one on the fly)."""
    existing = getattr(func, DEFINITION_ATTR, None)
    if isinstance(existing, ToolDefinition):
        return existing
    if isinstance(func, ToolDefinition):  # convenience for tests
        return func
    return build_definition(func)


def is_tool(func: Any) -> bool:
    return isinstance(getattr(func, DEFINITION_ATTR, None), ToolDefinition)


class ToolRegistry:
    """An ordered collection of tools, ready for either exit."""

    def __init__(self, tools: Iterable[Callable[..., Any]] = ()) -> None:
        self._tools: dict[str, Callable[..., Any]] = {}
        for item in tools:
            self.add(item)

    def add(self, func: Callable[..., Any]) -> Callable[..., Any]:
        definition = definition_of(func)
        if definition.name in self._tools:
            raise DefinitionError(f"duplicate tool name {definition.name!r}")
        self._tools[definition.name] = func
        return func

    #: Alias so ``@registry.register`` works as a decorator too.
    register = add

    def remove(self, name: str) -> None:
        del self._tools[name]

    def get(self, name: str) -> Callable[..., Any]:
        return self._tools[name]

    def definitions(self) -> list[ToolDefinition]:
        return [definition_of(func) for func in self._tools.values()]

    @property
    def tools(self) -> list[Callable[..., Any]]:
        return list(self._tools.values())

    def __iter__(self) -> Iterator[Callable[..., Any]]:
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __getitem__(self, name: str) -> Callable[..., Any]:
        return self._tools[name]

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"ToolRegistry({', '.join(self._tools)})"


__all__ = [
    "DEFINITION_ATTR",
    "ToolRegistry",
    "annotation_to_spec",
    "build_definition",
    "definition_of",
    "is_tool",
    "python_type_for",
    "tool",
]
