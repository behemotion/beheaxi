"""Verbs registered from a pydantic model (`BeheaxiApp.command_from_model`).

One model is the single source for a verb's CLI options, its manifest args and its
`input_schema`. The steps, in the order registration runs them:

  classify()       each model field -> a FieldSpec (positional, option, ... or JSON-only)
  parameters()     the FieldSpecs -> one Typer parameter each, plus `--input-json`
  manifest_args()  the same parameters -> manifest arg entries, corrected from the model
  make_callback()  the function Typer calls: flags or JSON -> validated model -> handler
"""
from __future__ import annotations

import enum
import inspect
import json
import sys
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin

import typer
from pydantic import BaseModel, RootModel, ValidationError
from pydantic.fields import FieldInfo

from . import declarations
from .describe import NO_DEFAULT, arg_entry, json_default
from .errors import UsageError

SCALARS: tuple[type, ...] = (str, int, float, Path)
# `--json`/`--quiet`/`--no-color` are stripped from argv before Click parses
# (context.extract_global_flags) and `--help` is Click's, so a field with one of these
# names could never be given. `input_json` is the generated `--input-json` parameter.
RESERVED_FIELDS = frozenset({"input_json", "json", "quiet", "no_color", "help"})
INPUT_JSON = "input_json"
MAX_STDIN_BYTES = 16 * 1024 * 1024
MAX_ERROR_LINES = 10
MAX_LOC_PART = 64

Kind = Literal["scalar", "bool", "choice", "list", "pairs", "json_only"]


@dataclass(frozen=True)
class FieldSpec:
    """How one model field reaches the command line."""

    name: str  # the model field name; also the Typer parameter name
    kind: Kind
    positional: bool  # True: a positional argument. False: an option, or JSON-only.
    cli_type: Any  # the type handed to Typer; None for a JSON-only field
    info: FieldInfo

    @property
    def option(self) -> str:
        return f"--{self.name.replace('_', '-')}"

    @property
    def flags(self) -> tuple[str, ...]:
        """Every `--flag` this field puts on the command line (none for a positional)."""
        if self.positional or self.kind == "json_only":
            return ()
        if self.kind == "bool":
            return (self.option, f"--no-{self.name.replace('_', '-')}")
        return (self.option,)


@dataclass(frozen=True)
class ModelVerb:
    """What `BeheaxiApp.command_from_model` needs to register a verb."""

    callback: Callable[..., None]
    summary: str
    args: list[dict[str, Any]]
    input_schema: dict[str, Any]
    required_fields: tuple[str, ...]


# --- classification ---------------------------------------------------------------------
def _strip_none(annotation: Any) -> Any:
    """`X | None` -> `X`; every other annotation unchanged."""
    if get_origin(annotation) in (typing.Union, types.UnionType):
        members = [a for a in get_args(annotation) if a is not type(None)]
        if len(members) == 1:
            return members[0]
    return annotation


def _choice_type(name: str, annotation: Any) -> type[enum.Enum] | None:
    """The Enum Typer gets for a `str`-valued Enum or Literal; None for anything else.

    A Literal becomes a generated `str` Enum, because Typer 0.16 (the declared floor) has
    no Literal support.
    """
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        members = list(annotation)
        if members and all(isinstance(m.value, str) for m in members):
            return annotation
        return None
    if get_origin(annotation) is Literal:
        values = get_args(annotation)
        if values and all(isinstance(v, str) for v in values):
            generated: type[enum.Enum] = enum.Enum(  # type: ignore[misc]
                f"{name}_choice", {f"v{i}": v for i, v in enumerate(values)}, type=str
            )
            return generated
    return None


def _cli_shape(name: str, annotation: Any, required: bool) -> tuple[Kind, Any] | None:
    """(kind, type for Typer) for a field with a flag form; None for a JSON-only field."""
    if annotation in SCALARS:
        return "scalar", annotation
    if annotation is bool:
        return None if required else ("bool", bool)
    choice = _choice_type(name, annotation)
    if choice is not None:
        return "choice", choice
    if required:  # a required collection has no flag form
        return None
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (list, set) and len(args) == 1 and args[0] in SCALARS:
        return "list", list[args[0]]  # type: ignore[valid-type]
    if origin is tuple and len(args) == 2 and args[1] is ... and args[0] in SCALARS:
        return "list", list[args[0]]  # type: ignore[valid-type]
    if origin is dict and len(args) == 2 and args[0] is str and args[1] in SCALARS:
        return "pairs", list[str]
    return None


def classify(verb: str, model: Any) -> list[FieldSpec]:
    """One FieldSpec per model field, in declaration order.

    Raises ValueError (naming the verb and the field) for a model the CLI, the JSON input
    and the manifest could not all describe the same way.
    """
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        raise ValueError(  # noqa: TRY004 - the registration contract is ValueError
            f"verb {verb!r}: command_from_model needs a pydantic BaseModel subclass, "
            f"got {model!r}"
        )
    if issubclass(model, RootModel):
        raise ValueError(  # noqa: TRY004 - the registration contract is ValueError
            f"verb {verb!r}: model {model.__name__!r} is a RootModel. --input-json takes a "
            "JSON object whose keys are the model's fields, so a root model has no input "
            "the command line could accept"
        )
    if model.model_config.get("strict"):
        raise ValueError(
            f"verb {verb!r}: model {model.__name__!r} is strict. Flag values are text, so a "
            "strict model would accept an input as JSON and refuse the same input as flags"
        )
    specs: list[FieldSpec] = []
    taken: dict[str, str] = {}
    for name, info in model.model_fields.items():
        where = f"verb {verb!r}: field {name!r}"
        for alias in (info.alias, info.validation_alias):
            if alias is not None and alias != name:
                raise ValueError(
                    f"{where} has an alias. The option name, the JSON key and the manifest "
                    "must all be the field name, so aliases are not supported"
                )
        if any(getattr(m, "strict", None) is True for m in info.metadata):
            raise ValueError(
                f"{where} is strict. Flag values are text, so a strict field would accept "
                "an input as JSON and refuse the same input as flags"
            )
        annotation = _strip_none(info.annotation)
        if name in RESERVED_FIELDS or (name == "color" and annotation is bool):
            raise ValueError(
                f"{where} cannot be given on the command line: beheaxi owns --input-json, "
                "--json, --quiet and --no-color, and --help is Click's. Rename the field"
            )
        required = info.is_required()
        shape = _cli_shape(name, annotation, required)
        if shape is None:
            spec = FieldSpec(name, "json_only", False, None, info)
        else:
            kind, cli_type = shape
            spec = FieldSpec(name, kind, required, cli_type, info)
        for flag in spec.flags:
            if flag in taken:
                raise ValueError(
                    f"{where} and field {taken[flag]!r} would both produce the option {flag}"
                )
            taken[flag] = name
        specs.append(spec)
    return specs


def check_handler(verb: str, handler: Callable[..., Any]) -> None:
    """The handler is called as `handler(instance)`: exactly one positional parameter."""
    params = list(inspect.signature(handler).parameters.values())
    positional = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    if len(params) != 1 or params[0].kind not in positional:
        raise ValueError(
            f"verb {verb!r}: the handler must take exactly one positional parameter "
            f"(the validated model instance), got {len(params)} parameter(s)"
        )


def summary_of(handler: Callable[..., Any], model: type[BaseModel]) -> str:
    """First line of the handler's docstring, else of the model's OWN docstring.

    Not `inspect.getdoc(model)`: that would inherit a base model's docstring.
    """
    own = model.__dict__.get("__doc__")
    doc = inspect.getdoc(handler) or (inspect.cleandoc(own) if isinstance(own, str) else "")
    return doc.split("\n")[0]


# --- generated signature ----------------------------------------------------------------
def _model_default(spec: FieldSpec) -> Any:
    """The manifest form of the field's literal default, or NO_DEFAULT (spec A's rules)."""
    info = spec.info
    if info.is_required() or info.default_factory is not None or info.default is None:
        return NO_DEFAULT
    return json_default(info.default)


def _help_default(spec: FieldSpec) -> str | bool:
    """Typer's show_default: the model default as text, or False to show none.

    Click's own default is always None (see parameters()), so the text has to be supplied.
    """
    value = _model_default(spec)
    if value is NO_DEFAULT:
        return False
    return value if isinstance(value, str) else json.dumps(value)


def parameters(specs: list[FieldSpec]) -> list[inspect.Parameter]:
    """One Typer parameter per field with a flag form, then `--input-json`.

    Every parameter has Click default None, so the callback can tell "given" from "not
    given". That makes positionals optional to Click, which lets `verb --input-json '{}'`
    parse; manifest_args() restores `required: true`.
    """
    params: list[inspect.Parameter] = []
    for spec in specs:
        if spec.kind == "json_only":
            continue
        marker: Any
        if spec.positional:
            marker = typer.Argument(help=spec.info.description, show_default=False)
        elif spec.kind == "bool":
            marker = typer.Option(
                "/".join(spec.flags), help=spec.info.description,
                show_default=_help_default(spec),
            )
        elif spec.kind == "pairs":
            marker = typer.Option(
                spec.option, help=spec.info.description, metavar="KEY=VALUE",
                show_default=False,
            )
        else:
            marker = typer.Option(
                spec.option, help=spec.info.description, show_default=_help_default(spec)
            )
        params.append(_parameter(spec.name, spec.cli_type, marker))
    params.append(
        _parameter(
            INPUT_JSON,
            str,
            typer.Option(
                "--input-json",
                help="The whole input as one JSON object, or '-' to read it from stdin. "
                "Cannot be combined with the other options or arguments.",
                show_default=False,
            ),
        )
    )
    return params


def _parameter(name: str, cli_type: Any, marker: Any) -> inspect.Parameter:
    return inspect.Parameter(
        name,
        inspect.Parameter.KEYWORD_ONLY,
        default=None,
        annotation=Annotated[cli_type | None, marker],
    )


# --- manifest ---------------------------------------------------------------------------
def manifest_args(
    specs: list[FieldSpec], params: list[inspect.Parameter]
) -> list[dict[str, Any]]:
    """Manifest arg entries for a model verb: `describe.arg_entry` on each generated
    parameter (the code plain verbs use), then corrected from the model in this one place.

    `--input-json` is not an arg: the manifest says `input_json: true` instead.
    """
    by_name = {p.name: p for p in params}
    entries: list[dict[str, Any]] = []
    for spec in specs:
        if spec.kind == "json_only":
            continue
        param = by_name[spec.name]
        entry = arg_entry(param, param.annotation, optional_positional=True)
        if spec.positional:
            entry["required"] = True  # optional only to Click
        if spec.kind == "pairs":
            entry["type"] = "object"  # Click sees repeated text; the manifest sees the dict
        entry.pop("default", None)
        default = _model_default(spec)
        if "enum" in entry and default is not NO_DEFAULT:
            default = str(default)
            if default not in entry["enum"]:
                default = NO_DEFAULT
        if default is not NO_DEFAULT:
            entry["default"] = default
        entries.append(entry)
    return entries


# --- run time ---------------------------------------------------------------------------
def _given(spec: FieldSpec, value: Any) -> bool:
    """Was this parameter on the command line? Click hands back None, or an empty
    list/tuple for a repeatable option, when it was not."""
    if spec.kind in ("list", "pairs"):
        return bool(value)
    return value is not None


def _pairs(option: str, items: list[str]) -> dict[str, str]:
    """`KEY=VALUE` texts -> a dict. Values stay text: the model converts them."""
    out: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep:
            raise UsageError(f"{option} takes KEY=VALUE", detail="a value has no '='")
        if not key:
            raise UsageError(f"{option} takes KEY=VALUE", detail="a value has an empty key")
        if key in out:
            raise UsageError(
                f"{option} was given the same key twice", detail=f"key {key!r} is repeated"
            )
        out[key] = value.strip()
    return out


def _flag_value(spec: FieldSpec, value: Any) -> Any:
    if spec.kind == "choice":
        return value.value  # the generated Enum of a Literal is not the model's type
    if spec.kind == "list":
        return list(value)
    if spec.kind == "pairs":
        return _pairs(spec.option, list(value))
    return value


def _read_stdin() -> str:
    stream = sys.stdin
    unreadable = UsageError(
        "--input-json - cannot read stdin", detail="stdin is closed or cannot be read"
    )
    if stream is None:
        raise unreadable
    try:
        if stream.isatty():
            raise UsageError(
                "--input-json - reads the JSON from stdin, but stdin is a terminal",
                detail="pipe the JSON in, or pass it as the option's value",
            )
        # A text-only stream (io.StringIO in an in-process test) has no .buffer.
        raw = getattr(stream, "buffer", stream).read(MAX_STDIN_BYTES + 1)
    except (ValueError, OSError):  # a closed or broken stream
        raise unreadable from None
    if len(raw) > MAX_STDIN_BYTES:
        raise UsageError(
            "--input-json - input is too large",
            detail=f"stdin carried more than {MAX_STDIN_BYTES} bytes (16 MiB)",
        )
    if isinstance(raw, str):
        return raw
    try:
        return bytes(raw).decode("utf-8-sig")  # tolerate the BOM some shells prepend
    except UnicodeDecodeError:
        raise UsageError("--input-json - input is not valid UTF-8") from None


def _json_object(text: str) -> dict[str, Any]:
    if text == "-":
        text = _read_stdin()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(
            "--input-json is not valid JSON",
            detail=f"{e.msg} (line {e.lineno}, column {e.colno})",
        ) from None
    except RecursionError:
        raise UsageError("--input-json is nested too deeply") from None
    except ValueError:  # e.g. CPython's limit on the digits of one integer literal
        raise UsageError(
            "--input-json is not valid JSON", detail="a number is too large to read"
        ) from None
    if not isinstance(data, dict):
        raise UsageError(
            "--input-json must be a JSON object", detail=f"got a JSON {_json_kind(data)}"
        )
    return data


def _json_kind(data: Any) -> str:
    if data is None:
        return "null"
    if isinstance(data, bool):
        return "boolean"
    if isinstance(data, int | float):
        return "number"
    return "string" if isinstance(data, str) else "array"


def _loc_part(part: object) -> str:
    """One step of an error's field path. A dict key is the caller's text: keep it short
    and on one line, so it cannot break the one-line-per-error format or its cap."""
    text = str(part)
    if len(text) > MAX_LOC_PART:
        text = text[:MAX_LOC_PART] + "…"
    return text if text.isprintable() else repr(text)


def _validation_detail(error: ValidationError) -> str:
    """One line per failing field: `<path>: <message>`. Input values are never echoed."""
    found = error.errors(include_url=False, include_context=False, include_input=False)
    lines = [
        f"{'.'.join(_loc_part(part) for part in e['loc']) or '(input)'}: {e['msg']}"
        for e in found
    ]
    if len(lines) > MAX_ERROR_LINES:
        extra = len(lines) - MAX_ERROR_LINES
        lines = [*lines[:MAX_ERROR_LINES], f"… and {extra} more"]
    return "\n".join(lines)


def make_callback(
    model: type[BaseModel],
    specs: list[FieldSpec],
    params: list[inspect.Parameter],
    handler: Callable[[Any], Any],
) -> Callable[..., None]:
    """The function Typer calls for a model verb. It carries the generated signature."""
    flagged = [s for s in specs if s.kind != "json_only"]

    def callback(**values: Any) -> None:
        text = values.get(INPUT_JSON)
        given = {s.name: values[s.name] for s in flagged if _given(s, values.get(s.name))}
        if text is not None:
            if given:
                raise UsageError(
                    "--input-json cannot be combined with field options or arguments",
                    detail=f"also given: {', '.join(given)}",
                )
            data = _json_object(text)
        else:
            data = {s.name: _flag_value(s, given[s.name]) for s in flagged if s.name in given}
        try:
            instance = model.model_validate(data)
        except ValidationError as e:
            # Only INPUT validation is the caller's fault. A ValidationError raised by the
            # handler below is not caught here and stays an internal error (exit 1).
            raise UsageError("invalid input", detail=_validation_detail(e)) from None
        handler(instance)

    callback.__name__ = getattr(handler, "__name__", "callback")
    callback.__doc__ = inspect.getdoc(handler) or summary_of(handler, model) or None
    # Typer and describe.arg_entry both read the signature; Typer 0.16 also reads
    # __annotations__ through typing.get_type_hints.
    callback.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    callback.__annotations__ = {p.name: p.annotation for p in params}
    return callback


def build(verb: str, model: Any, handler: Callable[[Any], Any]) -> ModelVerb:
    """Everything registration needs, with every refusal raised as ValueError."""
    specs = classify(verb, model)
    check_handler(verb, handler)
    params = parameters(specs)
    schema = declarations.json_schema(verb, "input_schema", model)
    assert schema is not None  # json_schema returns None only for a None value
    return ModelVerb(
        callback=make_callback(model, specs, params, handler),
        summary=summary_of(handler, model),
        args=manifest_args(specs, params),
        input_schema=schema,
        required_fields=tuple(s.name for s in specs if s.info.is_required()),
    )
