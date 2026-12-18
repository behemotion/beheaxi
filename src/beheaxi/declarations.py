"""Registration-time checks for what a verb declares beyond its signature (0.3.0 manifest).

Like bad verb names, a bad declaration is a programmer error and fails at import with
ValueError, so a manifest that lies never ships.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import jsonschema

from .errors import DOMAIN_EXIT_FLOOR

MAX_EXIT_CODE = 255


def exit_codes(verb: str, declared: Mapping[int, str] | None) -> dict[int, str]:
    """Validated domain exit codes, sorted by code, meanings stripped."""
    if declared is None:
        return {}
    if not isinstance(declared, Mapping):
        raise ValueError(  # noqa: TRY004 - the contract is ValueError
            f"verb {verb!r}: exit_codes must be a mapping of code -> meaning"
        )
    out: dict[int, str] = {}
    for code, meaning in declared.items():
        if (
            isinstance(code, bool)
            or not isinstance(code, int)
            or not DOMAIN_EXIT_FLOOR <= code <= MAX_EXIT_CODE
        ):
            raise ValueError(
                f"verb {verb!r}: exit code {code!r} is not an integer in "
                f"{DOMAIN_EXIT_FLOOR}-{MAX_EXIT_CODE} (0-9 belong to beheaxi)"
            )
        if not isinstance(meaning, str) or not meaning.strip():
            raise ValueError(f"verb {verb!r}: exit code {code} needs a non-empty meaning")
        out[code] = meaning.strip()
    return dict(sorted(out.items()))


def json_schema(verb: str, field: str, value: Any) -> dict[str, Any] | None:
    """A JSON Schema given as a dict or by a model's model_json_schema(), as a checked copy.

    Duck-typed: any object with a callable model_json_schema() works, not only pydantic's.
    """
    if value is None:
        return None
    producer = getattr(value, "model_json_schema", None)
    try:
        raw = producer() if callable(producer) else value
    except Exception as e:  # whatever the model raises, the registration contract is ValueError
        raise ValueError(
            f"verb {verb!r}: {field} could not be generated: {type(e).__name__}"
        ) from e
    if not isinstance(raw, Mapping):
        raise ValueError(  # noqa: TRY004 - the contract is ValueError
            f"verb {verb!r}: {field} must be a JSON object "
            "(a dict, or a model with model_json_schema())"
        )
    try:  # the round trip is also the deep copy
        schema: dict[str, Any] = json.loads(json.dumps(raw, allow_nan=False))
    except (TypeError, ValueError) as e:
        raise ValueError(f"verb {verb!r}: {field} is not JSON-serialisable: {e}") from e
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as e:
        raise ValueError(
            f"verb {verb!r}: {field} is not a valid JSON Schema (draft 2020-12): {e.message}"
        ) from e
    return schema


def check_health_verb(verb: str, mutating: bool, args: list[dict[str, Any]]) -> None:
    """A health probe must be callable with no input and change nothing."""
    if mutating:
        raise ValueError(f"health verb {verb!r} must not be mutating")
    if any(a["required"] for a in args):
        raise ValueError(f"health verb {verb!r} must take no required args")
