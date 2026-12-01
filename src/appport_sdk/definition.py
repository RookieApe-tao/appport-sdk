"""The shared ``ToolDefinition`` model (spec v0.1).

A tool definition is a plain ``dict`` on the wire so that it stays compatible
with the companion ``appport-bridge`` repository::

    {
      "name": "snake_case_unique_name",
      "description": "What the tool does, written for an LLM.",
      "params": [
        {"name": "text", "type": "str", "description": "...",
         "required": True, "default": None}
      ],
      "returns": {"type": "json", "description": "..."},
      "examples": [{"args": {"text": "hi"}, "result_hint": "..."}]
    }
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

PARAM_TYPES = ("str", "int", "float", "bool")
RETURN_TYPES = ("str", "json")

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")

_JSON_TYPES = {
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
}


class DefinitionError(ValueError):
    """Raised when a tool definition violates the shared spec."""


@dataclass(frozen=True)
class Param:
    """One declared tool parameter."""

    name: str
    type: str = "str"
    description: str = ""
    required: bool = True
    default: Any = None

    def validate(self) -> None:
        if not _NAME_RE.match(self.name):
            raise DefinitionError(
                f"invalid parameter name {self.name!r}: expected snake_case"
            )
        if self.type not in PARAM_TYPES:
            raise DefinitionError(
                f"invalid type {self.type!r} for parameter {self.name!r}: "
                f"expected one of {', '.join(PARAM_TYPES)}"
            )
        if not self.required and self.default is not None:
            # A default value on an optional parameter must already be of the
            # declared type, otherwise the two exits would disagree on it.
            # ``None`` is always allowed and simply means "no default".
            expected = {"str": str, "int": int, "float": (int, float), "bool": bool}[
                self.type
            ]
            is_bool_default = isinstance(self.default, bool)
            if self.type == "bool":
                ok = is_bool_default
            else:
                ok = isinstance(self.default, expected) and not is_bool_default
            if not ok:
                raise DefinitionError(
                    f"parameter {self.name!r}: default {self.default!r} is not "
                    f"a {self.type}"
                )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to the shared wire format (all five keys, always)."""
        return {
            "name": self.name,
            "type": self.type,
            "description": self.description,
            "required": self.required,
            "default": self.default,
        }

    def to_json_schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {
            "type": _JSON_TYPES[self.type],
            "description": self.description,
        }
        if not self.required:
            schema["default"] = self.default
        return schema

    def option_string(self) -> str:
        """``--long-option`` form of the parameter name."""
        return "--" + self.name.replace("_", "-")


@dataclass(frozen=True)
class Returns:
    """Declared return contract."""

    type: str = "json"
    description: str = ""

    def validate(self) -> None:
        if self.type not in RETURN_TYPES:
            raise DefinitionError(
                f"invalid return type {self.type!r}: expected one of "
                f"{', '.join(RETURN_TYPES)}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "description": self.description}

    def to_json_schema(self) -> dict[str, Any]:
        return dict(self.to_dict())


@dataclass(frozen=True)
class Example:
    """An optional usage example shown to the LLM."""

    args: dict[str, Any] = field(default_factory=dict)
    result_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"args": dict(self.args), "result_hint": self.result_hint}


def _coerce_example(raw: Any) -> Example:
    """Accept either an :class:`Example` or the dict shape from spec v0.1."""
    if isinstance(raw, Example):
        return raw
    if isinstance(raw, Mapping):
        args = raw.get("args") or {}
        if not isinstance(args, Mapping):
            raise DefinitionError(
                f"example 'args' must be an object, got {type(args).__name__}"
            )
        return Example(
            args=dict(args), result_hint=str(raw.get("result_hint") or "")
        )
    raise DefinitionError(
        f"examples must be Example instances or dicts, got {type(raw).__name__}"
    )


@dataclass(frozen=True)
class ToolDefinition:
    """Immutable description of a tool, shared by the MCP and CLI exits."""

    name: str
    description: str
    params: tuple[Param, ...] = ()
    returns: Returns = field(default_factory=Returns)
    examples: tuple[Example, ...] = ()

    # -- construction -----------------------------------------------------
    def __post_init__(self) -> None:
        object.__setattr__(self, "params", tuple(self.params))
        object.__setattr__(
            self, "examples", tuple(_coerce_example(raw) for raw in self.examples)
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ToolDefinition":
        """Build a definition from the shared dict format (ignores extras)."""
        try:
            name = data["name"]
            description = data.get("description", "")
        except KeyError as exc:  # pragma: no cover - defensive
            raise DefinitionError(f"missing required key {exc}") from exc

        params = []
        for raw in data.get("params", ()):
            params.append(
                Param(
                    name=raw["name"],
                    type=raw.get("type", "str"),
                    description=raw.get("description", ""),
                    required=bool(raw.get("required", True)),
                    default=raw.get("default"),
                )
            )
        returns_raw = data.get("returns") or {}
        definition = cls(
            name=name,
            description=description,
            params=tuple(params),
            returns=Returns(
                type=returns_raw.get("type", "json"),
                description=returns_raw.get("description", ""),
            ),
            examples=tuple(data.get("examples", ())),
        )
        definition.validate()
        return definition

    # -- validation -------------------------------------------------------
    def validate(self) -> None:
        if not _NAME_RE.match(self.name):
            raise DefinitionError(
                f"invalid tool name {self.name!r}: expected snake_case "
                "(lowercase letters, digits and underscores, starting with a letter)"
            )
        if not self.description.strip():
            raise DefinitionError(f"tool {self.name!r} needs a non-empty description")
        seen: set[str] = set()
        for param in self.params:
            param.validate()
            if param.name in seen:
                raise DefinitionError(
                    f"tool {self.name!r} declares parameter {param.name!r} twice"
                )
            seen.add(param.name)
        self.returns.validate()

    # -- serialization ----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """Serialize to the exact shared spec v0.1 dict."""
        data: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "params": [p.to_dict() for p in self.params],
            "returns": self.returns.to_dict(),
        }
        if self.examples:
            data["examples"] = [e.to_dict() for e in self.examples]
        return data

    def to_json_schema(self) -> dict[str, Any]:
        """A valid JSON Schema object describing the tool input (MCP inputSchema)."""
        return {
            "type": "object",
            "properties": {p.name: p.to_json_schema() for p in self.params},
            "required": [p.name for p in self.params if p.required],
            "additionalProperties": False,
        }

    def to_cli_args(self) -> list[dict[str, Any]]:
        """Declarative CLI argument mapping used by :mod:`appport_sdk.cli`.

        Each entry looks like::

            {"param": "force", "flags": ["--force"], "type": "bool",
             "required": False, "default": False, "is_bool": True,
             "help": "..."}
        """
        mapping: list[dict[str, Any]] = []
        for param in self.params:
            is_bool = param.type == "bool"
            flags = [param.option_string()]
            if is_bool:
                # Booleans render as a flag pair so the caller can also say
                # ``--no-<name>``; without it a False default is unchangeable.
                flags.append("--no-" + param.name.replace("_", "-"))
            mapping.append(
                {
                    "param": param.name,
                    "flags": flags,
                    "type": param.type,
                    "required": param.required,
                    "default": param.default,
                    "is_bool": is_bool,
                    "help": param.description,
                }
            )
        return mapping

    # -- helpers ----------------------------------------------------------
    @property
    def param_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.params)

    def example(self, index: int = 0) -> Example | None:
        if 0 <= index < len(self.examples):
            return self.examples[index]
        return None


def definitions_from(iterable: Sequence[Any]) -> list[ToolDefinition]:
    """Accept raw dicts or :class:`ToolDefinition` objects."""
    out: list[ToolDefinition] = []
    for item in iterable:
        if isinstance(item, ToolDefinition):
            out.append(item)
        elif isinstance(item, Mapping):
            out.append(ToolDefinition.from_dict(item))
        else:
            raise DefinitionError(
                f"cannot build a ToolDefinition from {type(item).__name__}"
            )
    return out


__all__ = [
    "PARAM_TYPES",
    "RETURN_TYPES",
    "DefinitionError",
    "Example",
    "Param",
    "Returns",
    "ToolDefinition",
    "definitions_from",
]
