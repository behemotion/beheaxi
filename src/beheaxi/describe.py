"""Introspect verb signatures into describe --json manifest entries.

Arg entries are computed once, at registration (`BeheaxiApp.command`), so a signature the
manifest cannot express truthfully fails at import time instead of shipping a manifest that
lies to beherouter.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import math
import types
import typing
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args, get_origin

from typer.models import ArgumentInfo, ParameterInfo

if TYPE_CHECKING:
    from .app import BeheaxiApp, Verb

_SCALARS: dict[Any, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    Path: "string",
}
_ARRAYS = (list, tuple, set, frozenset)

NO_DEFAULT = object()  # json_default's "the manifest cannot carry this default truthfully"


def json_default(value: Any) -> Any:
    """The manifest form of a literal default, or NO_DEFAULT.

    Omitting a default is honest; guessing one is not, and raising would break existing tools
    on upgrade. Enum -> its value as str (matches the arg's `enum` list), Path -> str,
    sequences -> lists, sets -> lists sorted by repr (deterministic manifests).
    """
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return NO_DEFAULT
    if isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, list | tuple | set | frozenset):
        items = [json_default(v) for v in value]
        if any(i is NO_DEFAULT for i in items):
            return NO_DEFAULT
        return sorted(items, key=repr) if isinstance(value, set | frozenset) else items
    return NO_DEFAULT


def _description(info: ParameterInfo | None) -> str | None:
    """First line of Typer's help=, whitespace collapsed; None when there is none."""
    text = getattr(info, "help", None)
    if not isinstance(text, str) or not text.strip():
        return None
    return " ".join(text.strip().splitlines()[0].split())


def _context_classes() -> tuple[type, ...]:
    """Every importable Click `Context` base (vendored in Typer >= 0.26, and/or standalone).

    Typer injects a parameter annotated with one of these; it is not a CLI argument.
    `typer.Context` subclasses the vendored one, so issubclass() covers it too.
    """
    found: list[type] = []
    for module in ("typer._click.core", "click.core"):
        try:
            cls = getattr(importlib.import_module(module), "Context", None)
        except ModuleNotFoundError:  # pragma: no cover - depends on packaging
            continue
        if isinstance(cls, type) and cls not in found:
            found.append(cls)
    return tuple(found)


_CONTEXTS = _context_classes()


def _is_context(hint: Any) -> bool:
    annotation, _ = _unwrap(hint)
    return isinstance(annotation, type) and issubclass(annotation, _CONTEXTS)


def _unwrap(annotation: Any) -> tuple[Any, ParameterInfo | None]:
    """Strip Annotated[...] (keeping typer Argument/Option metadata) and Optional[...]."""
    info: ParameterInfo | None = None
    if get_origin(annotation) is typing.Annotated:
        base, *meta = get_args(annotation)
        info = next((m for m in meta if isinstance(m, ParameterInfo)), None)
        annotation = base
    if get_origin(annotation) in (typing.Union, types.UnionType):
        members = [a for a in get_args(annotation) if a is not type(None)]
        if len(members) == 1:
            annotation = members[0]
    return annotation, info


def _type_of(annotation: Any) -> tuple[str, list[str] | None]:
    if annotation in _ARRAYS or get_origin(annotation) in _ARRAYS:
        return "array", None
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return "string", [str(e.value) for e in annotation]
    return _SCALARS.get(annotation, "string"), None


def _option_name(param_name: str, decls: tuple[str, ...]) -> str:
    """The first `--long` declaration (`--force/--no-force` -> `--force`). With only short
    declarations (`-n`), the first one verbatim, since Typer registers no `--param-name`
    then. Typer's default `--param-name` only when nothing is declared."""
    names = [d.split("/")[0].strip() for d in decls]
    for first in names:
        if first.startswith("--"):
            return first
    if names:
        return names[0]
    return f"--{param_name.replace('_', '-')}"


def arg_entry(
    param: inspect.Parameter, hint: Any, *, optional_positional: bool = False
) -> dict[str, Any]:
    """One manifest arg entry. Raises ValueError for shapes the manifest cannot express.

    `optional_positional` is internal to model verbs (`models.py`): their positionals are
    optional to Click so that `--input-json` alone parses, and the caller then corrects
    `required`. Plain verbs never pass it.
    """
    annotation, info = _unwrap(hint)
    default: Any = param.default
    decls: tuple[str, ...] = ()
    if isinstance(default, ParameterInfo):  # old style: `x: int = typer.Option(5, "--x")`
        info, default = default, default.default
        decls = tuple(getattr(info, "param_decls", None) or ())
    elif info is not None:
        decls = tuple(getattr(info, "param_decls", None) or ())
        # Annotated style: Typer reads a str first argument as a declaration, so
        # Annotated[int, typer.Option("--limit", "-n")] stores "--limit" as `default`.
        if isinstance(info.default, str):
            decls = (info.default, *decls)
    required = default is inspect.Parameter.empty or default is ...
    if getattr(info, "default_factory", None) is not None:  # Option(default_factory=...)
        required = False
    positional = isinstance(info, ArgumentInfo) or (info is None and required)
    if positional != required and not (optional_positional and positional):
        shape = "a required option" if required else "an optional positional argument"
        raise ValueError(
            f"parameter {param.name!r} is {shape}: the describe manifest marks required args "
            "as positional and optional args as --flags (beherouter builds argv that way), "
            "so make it a plain positional with no default, or an option with a default"
        )
    name = param.name if positional else _option_name(param.name, decls)
    typ, enum = _type_of(annotation)
    entry: dict[str, Any] = {"name": name, "type": typ, "required": required}
    if enum is not None:
        entry["enum"] = enum
    description = _description(info)
    if description is not None:
        entry["description"] = description
    has_factory = getattr(info, "default_factory", None) is not None
    # A default hidden from --help (show_default=False or custom text) or overridable from
    # the environment is not reliably "the value used when the arg is not given": omit it.
    shown = getattr(info, "show_default", True) is True and not getattr(info, "envvar", None)
    if not required and not has_factory and default is not None and shown:
        value = json_default(default)
        if enum is not None and value is not NO_DEFAULT:
            value = str(value)  # a raw value (IntEnum default `1`) must match the enum list
            if value not in enum:
                value = NO_DEFAULT
        if value is not NO_DEFAULT:
            entry["default"] = value
    return entry


def arg_entries(fn: Callable[..., Any]) -> list[dict[str, Any]]:
    """Manifest arg entries for a verb function, in signature order.

    A `ctx: typer.Context` parameter is injected by Typer, not passed on the command line,
    so it is not an arg.
    """
    try:
        # Resolves string annotations: under `from __future__ import annotations` (used
        # across the harness) every annotation is a str that _type_of cannot map.
        hints = typing.get_type_hints(fn, include_extras=True)
    except Exception as e:  # NameError/TypeError from unresolvable refs: re-raised
        raise ValueError(
            f"cannot resolve the annotations of verb function {fn.__name__!r}: {e}. "
            "Define referenced types before the verb."
        ) from e
    return [
        arg_entry(p, hints.get(p.name, p.annotation))
        for p in inspect.signature(fn).parameters.values()
        if p.name != "self" and not _is_context(hints.get(p.name, p.annotation))
    ]


def verb_entry(v: Verb) -> dict[str, Any]:
    """One manifest verb; 0.3.0 keys appear only when set, after the 0.2 keys."""
    entry: dict[str, Any] = {
        "name": v.name,
        "summary": v.summary,
        "args": v.args,
        "pinned": v.pinned,
        "mutating": v.mutating,
    }
    if v.long:
        entry["long"] = True
    if v.exit_codes:
        entry["exit_codes"] = [
            {"code": code, "meaning": meaning} for code, meaning in sorted(v.exit_codes.items())
        ]
    if v.input_json:
        entry["input_json"] = True
    if v.input_schema is not None:
        entry["input_schema"] = copy.deepcopy(v.input_schema)
    if v.output_schema is not None:
        entry["output_schema"] = copy.deepcopy(v.output_schema)
    return entry


def build_manifest(app: BeheaxiApp) -> dict[str, Any]:
    verbs = [verb_entry(v) for v in app._verbs]
    manifest: dict[str, Any] = {
        "tool": app.name, "version": app.version, "summary": app.summary, "verbs": verbs
    }
    if app.health is not None:
        if not any(v.name == app.health for v in app._verbs):
            raise ValueError(f"health verb {app.health!r} is not a registered verb")
        manifest["health"] = app.health
    return manifest
