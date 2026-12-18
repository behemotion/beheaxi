# beheaxi 0.3.0 manifest (spec A) Implementation Plan

> **For agentic workers:** use skill `executing-plans` (subagent mode recommended, or inline mode) to implement this plan task by task — or, when continuing in a fresh session, first use `handoff` with target `self` to write a resume document, then resume with `act` on it. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the `describe --json` manifest to the 0.3.0 contract (per-arg `description`/`default`, per-verb `long`/`exit_codes`/`input_json`/`input_schema`/`output_schema`, per-tool `health`, arg type `object`) and release it as beheaxi 0.3.0.

**Architecture:** The closed JSON Schema grows optional fields. `describe.arg_entry` fills `description`/`default` from Typer metadata it already parses; `@app.command` and `BeheaxiApp(...)` gain keywords whose values are checked at registration by a new `declarations.py` and stored on the internal `Verb`; `build_manifest` writes each new key only when set. Conformance's `describe_schema` adds the checks JSON Schema cannot express.

**Tech Stack:** Python ≥ 3.12, Typer, jsonschema (`Draft202012Validator`), pytest, uv, ruff, mypy strict.

**Spec:** `docs/specs/2026-12-18-manifest-0-3-schema.md` — executors read both.

## Global Constraints

- Version `0.3.0` (owner-approved minor bump, 2026-12-18). No other version changes.
- All new manifest fields are optional; the schema stays `additionalProperties: false` at every level except inside `input_schema`/`output_schema`.
- New keys are appended after the existing ones in each object; existing key order unchanged.
- Omitted when unset: the emitter writes a new key only when it has a value.
- `exit_codes[].code`: integer 10–255; `meaning`: non-empty string. Sorted by code, unique.
- `default` emitted only for optional args with a literal default; omitted for required args, `default_factory`, `None`, and values JSON cannot carry (no error).
- `description` from Typer `help=` only, first line, whitespace collapsed; no docstring parsing.
- beheaxi does not import pydantic; `output_schema` accepts a `Mapping` or an object with callable `model_json_schema()`.
- Conformance check count stays 7; new checks live inside `describe_schema`.
- Codes 0–9 belong to the framework (`DOMAIN_EXIT_FLOOR = 10` from `errors.py`, never redefined).
- Dependency floors unchanged (`typer>=0.16.0`, `rich>=13.7`, `jsonschema>=4.21`); the lowest-deps CI job must stay green.
- Commits only through `omp -p "/skill:land-clean"` (AGENTS.md "Committing & deploying"); no hand-run `git commit`/`git push`. Tasks end in a checkpoint, not a commit.
- Do not touch the `chore/suite-pins-2026-12-14` branch or `suite` constraint blocks.

## Review Focus

- A tool that upgrades without changing code (`tests/example_app.py`): its manifest must stay byte-identical — Task 2 pins it against a fixture captured from 0.2.3.
- An `Enum` default must equal one of the values in the arg's `enum` list (a form builder preselects it) — Task 2 asserts `default in enum`.
- A caller mutating the dict it passed as `output_schema` after registration must not change the manifest — Task 3 test.
- `exit_codes={True: "x"}` (a `bool` is an `int` in Python) must be refused — Task 3 test.
- `describe` with a dangling `health` must fail as a JSON error envelope on stderr with exit 1, not a traceback — Task 4 test.

---

## File structure

| File | Responsibility |
|---|---|
| `src/beheaxi/manifest_schema.json` (modify) | The closed 0.3.0 contract |
| `src/beheaxi/describe.py` (modify) | Arg `description`/`default`; `verb_entry`; `build_manifest` incl. `health` |
| `src/beheaxi/declarations.py` (create) | Registration-time checks: `exit_codes()`, `json_schema()`, `health_name()` |
| `src/beheaxi/app.py` (modify) | `Verb` fields; `command(long=, exit_codes=, output_schema=)`; `BeheaxiApp(health=)` |
| `src/beheaxi/conformance/checks.py` (modify) | `describe_schema` extra checks |
| `src/beheaxi/cli.py` (modify) | Dogfood: declare exit code 10 |
| `tests/fixtures/manifest-0.2.3-example.json`, `tests/fixtures/manifest-0.2.3-beheaxi.json` (create) | 0.2.3 manifests, captured before any change |
| `tests/test_manifest_schema.py` (create) | Schema acceptance/rejection |
| `tests/test_describe_fields.py` (create) | `description`/`default` |
| `tests/test_declarations.py` (create) | `long`/`exit_codes`/`output_schema`/`health` |
| `tests/fake_tool.py`, `tests/test_conformance.py` (modify) | New fake modes + tests |
| `tests/test_describe_types.py`, `tests/test_cli.py` (modify) | Existing exact-dict assertions gain `default` |
| `pyproject.toml`, `uv.lock`, `README.md` (modify) | Release 0.3.0 |
| `AGENTS.md`, `CONNECTIONS.md`, `HARNESS-DIVERGENCES.md` (modify, untracked operator docs) | Status, manifest row, delete divergence #2 |

---

### Task 1: The 0.3.0 schema

**Files:**
- Create: `tests/fixtures/manifest-0.2.3-example.json`, `tests/fixtures/manifest-0.2.3-beheaxi.json`
- Modify: `src/beheaxi/manifest_schema.json`
- Test: `tests/test_manifest_schema.py`

**Interfaces:**
- Consumes: nothing.
- Produces: the schema file (consumed by `conformance/checks.py` `SCHEMA` and by tests); the two fixtures (Task 2 uses `manifest-0.2.3-example.json` byte for byte).

- [ ] **Step 1: Capture the 0.2.3 manifests before touching any code**

```bash
mkdir -p tests/fixtures
uv run python tests/example_app.py describe --json > tests/fixtures/manifest-0.2.3-example.json
uv run beheaxi describe --json > tests/fixtures/manifest-0.2.3-beheaxi.json
cat tests/fixtures/manifest-0.2.3-example.json
```
Expected: one JSON document with `"tool": "demo"`, verbs `greet` and `boom`, no `default`/`description` keys.

- [ ] **Step 2: Write the failing tests**

`tests/test_manifest_schema.py`:

```python
"""The 0.3.0 manifest contract: new optional fields, every object still closed."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest

SCHEMA = json.loads(Path("src/beheaxi/manifest_schema.json").read_text())
FIXTURES = Path("tests/fixtures")

FULL = {
    "tool": "full",
    "version": "1",
    "summary": "Uses every field.",
    "verbs": [
        {
            "name": "probe",
            "summary": "Probe.",
            "args": [
                {
                    "name": "--pairs",
                    "type": "object",
                    "required": False,
                    "description": "Label to snapshot pairs.",
                    "default": {},
                },
                {"name": "--mode", "type": "string", "required": False,
                 "enum": ["a", "b"], "default": "a"},
            ],
            "pinned": True,
            "mutating": False,
            "long": True,
            "exit_codes": [{"code": 10, "meaning": "checks failed"},
                           {"code": 255, "meaning": "top"}],
            "input_json": True,
            "input_schema": {"type": "object", "properties": {"a": {"type": "object"}}},
            "output_schema": {"type": "object"},
        }
    ],
    "health": "probe",
}


@pytest.mark.parametrize("name", ["manifest-0.2.3-example.json", "manifest-0.2.3-beheaxi.json"])
def test_0_2_3_manifests_still_validate(name):
    jsonschema.validate(json.loads((FIXTURES / name).read_text()), SCHEMA)


def test_a_manifest_using_every_new_field_validates():
    jsonschema.validate(FULL, SCHEMA)


@pytest.mark.parametrize(
    "path", [(), ("verbs", 0), ("verbs", 0, "args", 0), ("verbs", 0, "exit_codes", 0)]
)
def test_every_object_stays_closed(path):
    manifest = copy.deepcopy(FULL)
    target = manifest
    for key in path:
        target = target[key]
    target["surprise"] = 1
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


@pytest.mark.parametrize("code", [9, 256, "12", True, 10.5])
def test_exit_codes_outside_the_domain_range_are_rejected(code):
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["exit_codes"] = [{"code": code, "meaning": "x"}]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


def test_an_empty_meaning_is_rejected():
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["exit_codes"] = [{"code": 12, "meaning": ""}]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


@pytest.mark.parametrize("field", ["input_schema", "output_schema"])
def test_embedded_schemas_must_be_objects(field):
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0][field] = "not a schema"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


def test_embedded_schemas_are_open_inside():
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["input_schema"] = {"type": "object", "x-anything": [1, {"y": 2}]}
    jsonschema.validate(manifest, SCHEMA)
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/test_manifest_schema.py -q`
Expected: the two `0_2_3` tests and `test_embedded_schemas_must_be_objects` pass; `test_a_manifest_using_every_new_field_validates` and `test_embedded_schemas_are_open_inside` FAIL with `Additional properties are not allowed`.

- [ ] **Step 4: Write the schema**

Replace `src/beheaxi/manifest_schema.json` with:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["tool", "version", "summary", "verbs"],
  "additionalProperties": false,
  "properties": {
    "tool": {"type": "string"},
    "version": {"type": "string"},
    "summary": {"type": "string"},
    "verbs": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["name", "summary", "args", "pinned", "mutating"],
        "additionalProperties": false,
        "properties": {
          "name": {"type": "string"},
          "summary": {"type": "string"},
          "pinned": {"type": "boolean"},
          "mutating": {"type": "boolean"},
          "args": {
            "type": "array",
            "items": {
              "type": "object",
              "required": ["name", "type", "required"],
              "additionalProperties": false,
              "properties": {
                "name": {"type": "string"},
                "type": {"enum": ["string", "integer", "number", "boolean", "array", "object"]},
                "required": {"type": "boolean"},
                "enum": {"type": "array", "items": {"type": "string"}},
                "description": {"type": "string"},
                "default": {}
              }
            }
          },
          "long": {"type": "boolean"},
          "exit_codes": {
            "type": "array",
            "items": {
              "type": "object",
              "required": ["code", "meaning"],
              "additionalProperties": false,
              "properties": {
                "code": {"type": "integer", "minimum": 10, "maximum": 255},
                "meaning": {"type": "string", "minLength": 1}
              }
            }
          },
          "input_json": {"type": "boolean"},
          "input_schema": {"type": "object"},
          "output_schema": {"type": "object"}
        }
      }
    },
    "health": {"type": "string"}
  }
}
```

Note: `10.5` fails `"type": "integer"`; `True` fails it too (jsonschema excludes `bool` from integer).

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/test_manifest_schema.py tests/test_describe.py tests/test_conformance.py -q`
Expected: all PASS.

- [ ] **Step 6: Checkpoint** — no commit (Global Constraints). `git status` shows the schema, the new test file and `tests/fixtures/`.

---

### Task 2: `description` and `default` on args

**Files:**
- Modify: `src/beheaxi/describe.py` (`arg_entry`, new `json_default`, `NO_DEFAULT`, `_description`)
- Modify: `tests/test_describe_types.py:65-73,137,158`, `tests/test_cli.py:34`
- Test: `tests/test_describe_fields.py`

**Interfaces:**
- Consumes: `tests/fixtures/manifest-0.2.3-example.json` (Task 1).
- Produces: `beheaxi.describe.NO_DEFAULT: object` (sentinel); `beheaxi.describe.json_default(value: Any) -> Any` (returns the JSON form or `NO_DEFAULT`). Arg entries may now hold `"description": str` and `"default": Any`, appended after `enum`.

- [ ] **Step 1: Write the failing tests**

`tests/test_describe_fields.py`:

```python
"""Per-arg description (from help=) and default (literal defaults only)."""
from __future__ import annotations

import datetime as dt
import enum
import json
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import pytest
import typer

from beheaxi.app import BeheaxiApp
from beheaxi.describe import NO_DEFAULT, build_manifest, json_default


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


def args_of(app: BeheaxiApp, verb: str) -> dict[str, dict]:
    v = next(v for v in build_manifest(app)["verbs"] if v["name"] == verb)
    return {a["name"]: a for a in v["args"]}


def test_help_becomes_a_one_line_description():
    app = BeheaxiApp(name="x", version="0", summary="x")

    @app.command()
    def run(
        target: Annotated[str, typer.Argument(help="What   to run.")],
        top: Annotated[int, typer.Option("--limit", help="How many\nrows at most.")] = 5,
        old: int = typer.Option(3, "--old", help="  Old style.  "),
        bare: int = 1,
        blank: Annotated[int, typer.Option(help="   ")] = 2,
    ) -> None:
        """Run."""

    args = args_of(app, "run")
    assert args["target"]["description"] == "What to run."
    assert args["--limit"]["description"] == "How many"
    assert args["--old"]["description"] == "Old style."
    assert "description" not in args["--bare"]
    assert "description" not in args["--blank"]


def test_optional_args_carry_their_literal_default():
    app = BeheaxiApp(name="x", version="0", summary="x")

    @app.command()
    def run(
        count: int,
        made: Annotated[int, typer.Option(default_factory=lambda: 7)],
        n: int = 5,
        flag: bool = False,
        where: Path = Path("data"),
        mode: Mode = Mode.SLOW,
        maybe: int | None = None,
        when: dt.datetime = dt.datetime(2026, 1, 1),  # noqa: B008 - unrepresentable on purpose
        limit: Annotated[int, typer.Option("--limit")] = 3,
        old: int = typer.Option(4, "--old"),
    ) -> None:
        """Run."""

    args = args_of(app, "run")
    assert "default" not in args["count"]
    assert "default" not in args["--made"]
    assert args["--n"]["default"] == 5
    assert args["--flag"]["default"] is False
    assert args["--where"]["default"] == "data"
    assert args["--mode"]["default"] == "slow"
    assert args["--mode"]["default"] in args["--mode"]["enum"]
    assert "default" not in args["--maybe"]
    assert "default" not in args["--when"]
    assert args["--limit"]["default"] == 3
    assert args["--old"]["default"] == 4
    assert list(args["--mode"]) == ["name", "type", "required", "enum", "default"]


@pytest.mark.parametrize(
    "value, expected",
    [
        (5, 5),
        (0.5, 0.5),
        (False, False),
        ("x", "x"),
        (Path("data"), "data"),
        (Mode.SLOW, "slow"),
        (("a", Path("b")), ["a", "b"]),
        ([1, 2], [1, 2]),
        ({"b", "a"}, ["a", "b"]),
        (frozenset({2, 1}), [1, 2]),
    ],
)
def test_json_default_conversions(value, expected):
    assert json_default(value) == expected


@pytest.mark.parametrize(
    "value",
    [dt.date(2026, 1, 1), float("nan"), float("inf"), object(), [dt.date(2026, 1, 1)], {"k": 1}],
)
def test_unrepresentable_defaults_are_omitted(value):
    assert json_default(value) is NO_DEFAULT


def test_unchanged_tool_manifest_is_byte_identical_to_0_2_3():
    out = subprocess.run(
        [sys.executable, "tests/example_app.py", "describe", "--json"],
        capture_output=True, check=True,
    ).stdout
    assert out == Path("tests/fixtures/manifest-0.2.3-example.json").read_bytes()


def test_dogfood_manifest_gains_the_inherit_env_default():
    out = subprocess.run(
        [sys.executable, "-m", "beheaxi.cli", "describe", "--json"],
        capture_output=True, check=True,
    ).stdout
    verb = json.loads(out)["verbs"][0]
    assert {"name": "--inherit-env", "type": "boolean", "required": False,
            "default": False} in verb["args"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_describe_fields.py -q`
Expected: collection ERROR `ImportError: cannot import name 'NO_DEFAULT' from 'beheaxi.describe'`.

- [ ] **Step 3: Implement in `src/beheaxi/describe.py`**

Add `import math` to the imports. Below `_ARRAYS = (...)` add:

```python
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
```

In `arg_entry`, replace the tail

```python
    entry: dict[str, Any] = {"name": name, "type": typ, "required": required}
    if enum is not None:
        entry["enum"] = enum
    return entry
```

with

```python
    entry: dict[str, Any] = {"name": name, "type": typ, "required": required}
    if enum is not None:
        entry["enum"] = enum
    description = _description(info)
    if description is not None:
        entry["description"] = description
    has_factory = getattr(info, "default_factory", None) is not None
    if not required and not has_factory and default is not None:
        value = json_default(default)
        if value is not NO_DEFAULT:
            entry["default"] = value
    return entry
```

- [ ] **Step 4: Update the existing exact-dict assertions**

`tests/test_describe_types.py`:

```python
    assert args["--color"] == {
        "name": "--color", "type": "string", "required": False, "enum": ["red", "blue"],
        "default": "red",
    }
```
```python
    assert args["--limit"] == {
        "name": "--limit", "type": "integer", "required": False, "default": 5
    }
    assert args["--old"] == {"name": "--old", "type": "integer", "required": False, "default": 3}
```
In `test_short_only_options_are_named_by_their_declaration`:
```python
        assert verb["args"] == [
            {"name": "-n", "type": "integer", "required": False, "default": 5}
        ]
```
In `test_context_parameters_are_not_manifest_args`:
```python
    assert verbs["with-click-ctx"] == [
        {"name": "--n", "type": "integer", "required": False, "default": 1}
    ]
```
`tests/test_cli.py:34`:
```python
    assert {"name": "--inherit-env", "type": "boolean", "required": False,
            "default": False} in verb["args"]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all PASS, ruff and mypy clean.

- [ ] **Step 6: Checkpoint** — no commit.

---

### Task 3: `long`, `exit_codes`, `output_schema` on verbs

**Files:**
- Create: `src/beheaxi/declarations.py`
- Modify: `src/beheaxi/app.py` (`Verb`, `command`), `src/beheaxi/describe.py` (`verb_entry`, `build_manifest`)
- Test: `tests/test_declarations.py`

**Interfaces:**
- Consumes: `DOMAIN_EXIT_FLOOR` from `beheaxi.errors`.
- Produces:
  - `beheaxi.declarations.MAX_EXIT_CODE = 255`
  - `beheaxi.declarations.exit_codes(verb: str, declared: Mapping[int, str] | None) -> dict[int, str]` (sorted, meanings stripped; `ValueError` on bad input)
  - `beheaxi.declarations.json_schema(verb: str, field: str, value: Any) -> dict[str, Any] | None` (a deep, JSON-round-tripped copy; `ValueError` on bad input)
  - `Verb` fields: `long: bool = False`, `exit_codes: dict[int, str]`, `input_json: bool = False`, `input_schema: dict[str, Any] | None = None`, `output_schema: dict[str, Any] | None = None`
  - `BeheaxiApp.command(*, pinned=False, mutating=False, name=None, long=False, exit_codes=None, output_schema=None)`
  - `beheaxi.describe.verb_entry(v: Verb) -> dict[str, Any]`

- [ ] **Step 1: Write the failing tests**

`tests/test_declarations.py`:

```python
"""Verb declarations beyond the signature: long, exit_codes, output_schema (and health, Task 4)."""
import json

import pytest
import typer

from beheaxi.app import BeheaxiApp, Verb
from beheaxi.describe import build_manifest, verb_entry


def new_app(**kw) -> BeheaxiApp:
    return BeheaxiApp(name="x", version="0", summary="x", **kw)


def verb_of(app: BeheaxiApp, name: str) -> dict:
    return next(v for v in build_manifest(app)["verbs"] if v["name"] == name)


class FakeModel:
    """Duck-types a pydantic model class: beheaxi never imports pydantic."""

    @classmethod
    def model_json_schema(cls) -> dict:
        return {"type": "object", "properties": {"ok": {"type": "boolean"}}}


def test_undeclared_verbs_carry_no_new_keys():
    app = new_app()

    @app.command()
    def plain() -> None:
        """Plain."""

    assert list(verb_of(app, "plain")) == ["name", "summary", "args", "pinned", "mutating"]


def test_long_exit_codes_and_output_schema_reach_the_manifest():
    app = new_app()

    @app.command(long=True, exit_codes={13: " stale ", 12: "budget exhausted"},
                 output_schema=FakeModel)
    def run() -> None:
        """Run."""

    v = verb_of(app, "run")
    assert v["long"] is True
    assert v["exit_codes"] == [{"code": 12, "meaning": "budget exhausted"},
                               {"code": 13, "meaning": "stale"}]
    assert v["output_schema"] == FakeModel.model_json_schema()
    assert list(v)[5:] == ["long", "exit_codes", "output_schema"]


def test_a_dict_output_schema_is_copied_at_registration():
    app = new_app()
    schema = {"type": "object"}

    @app.command(output_schema=schema)
    def run() -> None:
        """Run."""

    schema["type"] = "array"
    assert verb_of(app, "run")["output_schema"] == {"type": "object"}


@pytest.mark.parametrize(
    "codes, match",
    [
        ({9: "x"}, "exit code 9"),
        ({256: "x"}, "exit code 256"),
        ({True: "x"}, "exit code True"),
        ({"12": "x"}, "exit code '12'"),
        ({12: ""}, "non-empty meaning"),
        ({12: "   "}, "non-empty meaning"),
        ({12: 5}, "non-empty meaning"),
        ([12], "mapping"),
    ],
)
def test_bad_exit_codes_fail_at_registration(codes, match):
    app = new_app()

    def run() -> None:
        """Run."""

    with pytest.raises(ValueError, match=match):
        app.command(exit_codes=codes)(run)


@pytest.mark.parametrize(
    "schema, match",
    [
        ("text", "must be a JSON object"),
        ({"type": 5}, "not a valid JSON Schema"),
        ({"type": "object", "const": float("nan")}, "not JSON-serialisable"),
        ({"type": "object", "default": object()}, "not JSON-serialisable"),
    ],
)
def test_bad_output_schemas_fail_at_registration(schema, match):
    app = new_app()

    def run() -> None:
        """Run."""

    with pytest.raises(ValueError, match=match):
        app.command(output_schema=schema)(run)


def test_input_fields_are_emitted_when_set_on_the_verb():
    v = Verb("run", "Run.", [], False, False, input_json=True,
             input_schema={"type": "object"})
    entry = verb_entry(v)
    assert entry["input_json"] is True and entry["input_schema"] == {"type": "object"}


def test_emit_then_a_declared_exit_code(capsys):
    app = new_app()

    @app.command(exit_codes={12: "budget exhausted"})
    def run() -> None:
        """Run."""
        app.emit({"partial": True})
        raise typer.Exit(12)

    assert app.main(["run", "--json"]) == 12
    out = capsys.readouterr().out
    assert json.loads(out) == {"partial": True}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_declarations.py -q`
Expected: collection ERROR `ImportError: cannot import name 'verb_entry' from 'beheaxi.describe'`.

- [ ] **Step 3: Create `src/beheaxi/declarations.py`**

```python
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
        raise ValueError(f"verb {verb!r}: exit_codes must be a mapping of code -> meaning")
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

    Duck-typed on purpose: beheaxi does not depend on pydantic.
    """
    if value is None:
        return None
    producer = getattr(value, "model_json_schema", None)
    raw = producer() if callable(producer) else value
    if not isinstance(raw, Mapping):
        raise ValueError(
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
```

- [ ] **Step 4: Extend `Verb` and `command` in `src/beheaxi/app.py`**

Imports: change `from dataclasses import dataclass` to `from dataclasses import dataclass, field`; change `from collections.abc import Callable` to `from collections.abc import Callable, Mapping`; add `from . import declarations` next to `from . import output`.

Replace the `Verb` dataclass:

```python
@dataclass
class Verb:
    name: str
    summary: str
    args: list[dict[str, Any]]
    pinned: bool
    mutating: bool
    long: bool = False
    exit_codes: dict[int, str] = field(default_factory=dict)
    input_json: bool = False  # set by spec B's model verbs
    input_schema: dict[str, Any] | None = None  # set by spec B's model verbs
    output_schema: dict[str, Any] | None = None
```

Replace `command`'s signature and the registration lines:

```python
    def command(
        self,
        *,
        pinned: bool = False,
        mutating: bool = False,
        name: str | None = None,
        long: bool = False,
        exit_codes: Mapping[int, str] | None = None,
        output_schema: Any = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
            verb_name = name or fn.__name__.replace("_", "-")
            self._check_verb_name(verb_name)
            summary = (inspect.getdoc(fn) or "").split("\n")[0]
            entries = arg_entries(fn)  # raises ValueError for unexpressible shapes (B3a)
            codes = declarations.exit_codes(verb_name, exit_codes)
            out_schema = declarations.json_schema(verb_name, "output_schema", output_schema)
            self._verbs.append(
                Verb(
                    verb_name, summary, entries, pinned, mutating,
                    long=long, exit_codes=codes, output_schema=out_schema,
                )
            )
```
(the `invoke` wrapper and `self._typer.command(...)` lines below stay as they are).

- [ ] **Step 5: Emit the fields in `src/beheaxi/describe.py`**

Add `import copy`. Change the `TYPE_CHECKING` import to `from .app import BeheaxiApp, Verb`. Replace `build_manifest` with:

```python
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
    return {"tool": app.name, "version": app.version, "summary": app.summary, "verbs": verbs}
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all PASS, clean.

- [ ] **Step 7: Checkpoint** — no commit.

---

### Task 4: `health` on the tool

**Files:**
- Modify: `src/beheaxi/declarations.py` (add `health_name`), `src/beheaxi/app.py` (`__init__`, `command`), `src/beheaxi/describe.py` (`build_manifest`)
- Test: `tests/test_declarations.py` (append)

**Interfaces:**
- Consumes: `declarations` module (Task 3); `_VERB_NAME`, `RESERVED_VERBS` in `app.py`.
- Produces: `BeheaxiApp(name, version, summary, *, health: str | None = None)`; attribute `BeheaxiApp.health: str | None`; `beheaxi.declarations.check_health_verb(verb: str, mutating: bool, args: list[dict[str, Any]]) -> None`; manifest top-level `"health"` after `"verbs"`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_declarations.py`)

```python
def test_health_names_a_registered_probe():
    app = new_app(health="doctor")

    @app.command()
    def doctor(verbose: bool = False) -> None:
        """Can this tool serve."""

    m = build_manifest(app)
    assert m["health"] == "doctor" and list(m)[-1] == "health"


def test_no_health_means_no_key():
    assert "health" not in build_manifest(new_app())


@pytest.mark.parametrize("name", ["describe", "Bad_Name", ""])
def test_a_bad_health_name_fails_at_construction(name):
    with pytest.raises(ValueError, match="health"):
        new_app(health=name)


def test_a_mutating_health_verb_fails_at_registration():
    app = new_app(health="doctor")

    def doctor() -> None:
        """Probe."""

    with pytest.raises(ValueError, match="must not be mutating"):
        app.command(mutating=True)(doctor)


def test_a_health_verb_with_required_args_fails_at_registration():
    app = new_app(health="doctor")

    def doctor(target: str) -> None:
        """Probe."""

    with pytest.raises(ValueError, match="no required args"):
        app.command()(doctor)


def test_a_dangling_health_fails_describe_as_an_error_envelope(capsys):
    app = new_app(health="doctor")
    assert app.main(["describe", "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["type"] == "internal"
```

Before writing Step 3, run `uv run python -c "from beheaxi.errors import AxiError; print(AxiError('x').type_)"` and use the printed value in the last assertion if it is not `internal`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_declarations.py -q -k health`
Expected: FAIL with `TypeError: BeheaxiApp.__init__() got an unexpected keyword argument 'health'`.

- [ ] **Step 3: Implement**

Append to `src/beheaxi/declarations.py`:

```python
def check_health_verb(verb: str, mutating: bool, args: list[dict[str, Any]]) -> None:
    """A health probe must be callable with no input and change nothing."""
    if mutating:
        raise ValueError(f"health verb {verb!r} must not be mutating")
    if any(a["required"] for a in args):
        raise ValueError(f"health verb {verb!r} must take no required args")
```

In `src/beheaxi/app.py`, change `__init__`'s signature and add the check as its first lines:

```python
    def __init__(
        self, name: str, version: str, summary: str, *, health: str | None = None
    ) -> None:
        if health is not None and (
            health in RESERVED_VERBS or not _VERB_NAME.fullmatch(health)
        ):
            raise ValueError(
                f"invalid health verb {health!r}: name a registered verb "
                "(lowercase words joined by single hyphens, not 'describe')"
            )
        self.health = health
```

In `command`'s `deco`, right after `entries = arg_entries(fn)`:

```python
            if verb_name == self.health:
                declarations.check_health_verb(verb_name, mutating, entries)
```

In `src/beheaxi/describe.py`, replace `build_manifest`'s body:

```python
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all PASS, clean.

- [ ] **Step 5: Checkpoint** — no commit.

---

### Task 5: Conformance checks what the schema cannot

**Files:**
- Modify: `src/beheaxi/conformance/checks.py` (`describe_schema`, new `_manifest_problem`)
- Modify: `tests/fake_tool.py` (new modes)
- Test: `tests/test_conformance.py` (append)

**Interfaces:**
- Consumes: the 0.3.0 schema (Task 1).
- Produces: `beheaxi.conformance.checks._manifest_problem(manifest: dict[str, Any]) -> str | None`; fake modes `rich_manifest`, `bad_input_schema`, `dup_exit_code`, `dangling_health`, `mutating_health`, `required_arg_health`.

- [ ] **Step 1: Add the fake modes**

In `tests/fake_tool.py`, add the modes to the docstring list (`rich_manifest  uses every 0.3.0 field: passes every check`, and one line each for the five broken ones, "fails describe_schema"), then replace `MANIFEST = {...}` with:

```python
BASE = {"tool": "fake", "version": "0", "summary": "Fake tool.", "verbs": []}
PROBE = {"name": "probe", "summary": "Probe.", "args": [], "pinned": False, "mutating": False}
RICH = {
    **BASE,
    "verbs": [
        {
            **PROBE,
            "args": [{"name": "--pairs", "type": "object", "required": False,
                      "description": "Pairs.", "default": {}}],
            "long": True,
            "exit_codes": [{"code": 10, "meaning": "failed"}],
            "input_json": True,
            "input_schema": {"type": "object", "properties": {"a": {"type": "object"}}},
            "output_schema": {"type": "object"},
        }
    ],
    "health": "probe",
}
MANIFESTS = {
    "rich_manifest": RICH,
    "bad_input_schema": {**BASE, "verbs": [{**PROBE, "input_schema": {"type": 5}}]},
    "dup_exit_code": {**BASE, "verbs": [{**PROBE, "exit_codes": [
        {"code": 12, "meaning": "a"}, {"code": 12, "meaning": "b"}]}]},
    "dangling_health": {**BASE, "health": "nope"},
    "mutating_health": {**BASE, "verbs": [{**PROBE, "mutating": True}], "health": "probe"},
    "required_arg_health": {**BASE, "verbs": [{**PROBE, "args": [
        {"name": "target", "type": "string", "required": True}]}], "health": "probe"},
}
MANIFEST = MANIFESTS.get(MODE, BASE)
```

- [ ] **Step 2: Write the failing tests** (append to `tests/test_conformance.py`)

```python
def test_a_manifest_using_every_new_field_passes(monkeypatch):
    report = run_fake(monkeypatch, "rich_manifest")
    assert report.ok, report.failures


@pytest.mark.parametrize(
    "mode, detail",
    [
        ("bad_input_schema", "input_schema"),
        ("dup_exit_code", "repeated exit code 12"),
        ("dangling_health", "not in verbs"),
        ("mutating_health", "mutating"),
        ("required_arg_health", "required args"),
    ],
)
def test_what_the_schema_cannot_express_fails_describe_schema(monkeypatch, mode, detail):
    report = run_fake(monkeypatch, mode)
    assert failed(report) == {"describe_schema"}
    check = next(c for c in report.checks if c.name == "describe_schema")
    assert detail in check.detail
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/test_conformance.py -q -k "new_field or cannot_express"`
Expected: `rich_manifest` PASSES (schema from Task 1); the five parametrized cases FAIL (`assert set() == {'describe_schema'}`).

- [ ] **Step 4: Implement in `src/beheaxi/conformance/checks.py`**

Above `describe_schema` add:

```python
def _manifest_problem(manifest: dict[str, Any]) -> str | None:
    """What JSON Schema cannot say about a schema-valid manifest, or None.

    Repeats beheaxi's registration-time checks: conformance is black-box and the manifest
    may come from a tool not built on beheaxi.
    """
    verbs: list[dict[str, Any]] = manifest["verbs"]
    for verb in verbs:
        for field in ("input_schema", "output_schema"):
            if field in verb:
                try:
                    jsonschema.Draft202012Validator.check_schema(verb[field])
                except jsonschema.SchemaError as e:
                    name = verb["name"]
                    return f"verb {name!r}: {field} is not a valid JSON Schema: {e.message}"
        codes = [e["code"] for e in verb.get("exit_codes", [])]
        repeated = sorted({c for c in codes if codes.count(c) > 1})
        if repeated:
            return f"verb {verb['name']!r}: repeated exit code {repeated[0]}"
    if "health" in manifest:
        probe = next((v for v in verbs if v["name"] == manifest["health"]), None)
        if probe is None:
            return f"health verb {manifest['health']!r} is not in verbs"
        if probe["mutating"]:
            return f"health verb {probe['name']!r} is mutating"
        if any(a["required"] for a in probe["args"]):
            return f"health verb {probe['name']!r} has required args"
    return None
```

Replace `describe_schema` with:

```python
def describe_schema(tool: Runner) -> CheckResult:
    code, out, _ = tool.run(["describe", "--json"])
    if code != 0:
        return CheckResult("describe_schema", False, f"exit {code}")
    try:
        manifest = json.loads(out)
        jsonschema.validate(manifest, SCHEMA)
    except Exception as e:  # noqa: BLE001
        return CheckResult("describe_schema", False, str(e)[:200])
    problem = _manifest_problem(manifest)
    if problem is not None:
        return CheckResult("describe_schema", False, problem[:200])
    return CheckResult("describe_schema", True)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all PASS, clean.

- [ ] **Step 6: Checkpoint** — no commit.

---

### Task 6: Dogfood, release 0.3.0, docs

**Files:**
- Modify: `src/beheaxi/cli.py`, `pyproject.toml:3`, `uv.lock`, `README.md`
- Modify (untracked operator docs): `AGENTS.md`, `CONNECTIONS.md`, `HARNESS-DIVERGENCES.md`
- Test: `tests/test_cli.py` (append)

**Interfaces:**
- Consumes: `command(exit_codes=)` (Task 3).
- Produces: beheaxi's own manifest declares exit code 10; package version `0.3.0`.

- [ ] **Step 1: Write the failing test** (append to `tests/test_cli.py`)

```python
def test_the_dogfood_manifest_declares_its_domain_exit_code():
    verb = next(v for v in build_manifest(app)["verbs"] if v["name"] == "conformance")
    assert verb["exit_codes"] == [
        {"code": 10, "meaning": "the target failed one or more conformance checks"}
    ]
```
(If `tests/test_cli.py` does not already import `app` from `beheaxi.cli`, add `from beheaxi.cli import app`.)

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run pytest tests/test_cli.py -q`
Expected: FAIL with `KeyError: 'exit_codes'`.

- [ ] **Step 3: Declare it in `src/beheaxi/cli.py`**

```python
@app.command(
    pinned=True,
    mutating=False,
    exit_codes={EXIT_NONCONFORMANT: "the target failed one or more conformance checks"},
)
```

- [ ] **Step 4: Bump the version and re-lock**

`pyproject.toml`: `version = "0.3.0"`. Then:

```bash
uv lock
uv sync
uv run beheaxi describe --json | python3 -c "import json,sys; print(json.load(sys.stdin)['version'])"
```
Expected: `0.3.0`.

- [ ] **Step 5: README upgrade notes**

In `README.md`, update the three install snippets from `0.2.3` to `0.3.0` (`beheaxi>=0.3.0`, `@v0.3.0`, the wheel URL `v0.3.0/beheaxi-0.3.0-py3-none-any.whl`), and insert before `### Upgrading to 0.2.0`:

```markdown
### Upgrading to 0.3.0

0.3.0 extends the `describe --json` manifest (spec: `docs/specs/2026-12-18-manifest-0-3-schema.md`).
Every new field is optional and the schema stays closed, so a 0.2.x manifest still validates —
but an **older validator rejects a 0.3.0 manifest**.

- **Upgrade validators first.** Anything that validates manifests against
  `manifest_schema.json` (beherouter's `beheaxi-cli` plugin, beheview's adapter) must run
  beheaxi 0.3.0 **before any tool upgrades**: tools gain `description`/`default` automatically.
- **Args gain `description`** (first line of Typer `help=`) **and `default`** (literal defaults
  of optional args; omitted for `None`, `default_factory` and values JSON cannot carry).
- **New keywords:** `@app.command(long=True, exit_codes={12: "budget exhausted"},
  output_schema=Model_or_dict)` and `BeheaxiApp(..., health="doctor")`. Bad declarations raise
  `ValueError` at import. Exit with a declared code via `raise typer.Exit(12)` after `emit`.
- **New schema fields reserved for model verbs:** `input_json`, `input_schema`, and the arg type
  `object`; nothing in 0.3.0 emits them yet.
- **Conformance** still runs 7 checks; `describe_schema` also rejects invalid embedded
  schemas, repeated exit codes, and a `health` verb that is missing, mutating or needs args.
- **Move version ranges** from `<0.3` to `<0.4`.
```

- [ ] **Step 6: Operator docs** (untracked; then back them up)

- `AGENTS.md` Status: first bullet → "Version 0.3.0 (`pyproject.toml`): manifest 0.3.0 (spec `docs/specs/2026-12-18-manifest-0-3-schema.md`). Latest pushed tag: `v0.2.3`." Conformance bullet: append "; `describe_schema` also checks embedded schemas, unique exit codes and the `health` verb".
- `CONNECTIONS.md` manifest-schema row: append "0.3.0 adds optional `description`/`default` (args), `long`/`exit_codes`/`input_json`/`input_schema`/`output_schema` (verbs), `health` (tool), arg type `object`; consumers must upgrade before tools".
- `HARNESS-DIVERGENCES.md`: delete row #2; in the header line add "#2 (manifest health declaration) closed 2026-12-18 by 0.3.0".
- Run from the umbrella: `bash ../scripts/snapshot-operator-docs.sh --commit`.

- [ ] **Step 7: Full CI locally**

```bash
uv sync
uv run ruff check .
uv run mypy
uv run pytest -q
uv run beheaxi conformance "beheaxi" --json
rm -rf .venv-min && uv venv --python 3.12 .venv-min
uv pip install --python .venv-min --resolution lowest-direct -e . "pytest>=8"
.venv-min/bin/python -m pytest -q
.venv-min/bin/beheaxi conformance ".venv-min/bin/beheaxi" --json
uv export --no-hashes --no-emit-project --format requirements-txt -o requirements-audit.txt
uvx pip-audit==2.10.1 --strict --disable-pip --no-deps -r requirements-audit.txt
rm -f requirements-audit.txt && rm -rf .venv-min
```
Expected: every command exits 0; both conformance runs report `"ok": true` with 7 checks.

- [ ] **Step 8: Land** — `omp -p "/skill:land-clean"` from the repo root. Releasing (tag `v0.3.0` → GitHub Release + PyPI) is the separate `deploy` step and needs the owner's go-ahead.

---

### Task 7: Follow-up handoffs (after the release is live)

**Files:** handoff documents in the consumers' `docs/handoffs/from-beheaxi/` (written via the `handoff` skill).

- [ ] **Step 1:** `handoff beherouter` — re-lock to `beheaxi>=0.3.0,<0.4` and ship first; read the manifest `health` instead of `registry.toml` `probe`; carry `description`/`default`/`input_schema`/`output_schema`/`exit_codes`/`long` into the MCP tools it builds (`args.PY_TYPES` already maps `object`).
- [ ] **Step 2:** `handoff beheview` — re-lock to `>=0.3.0,<0.4`; build forms from `description`/`default`/`enum`.
- [ ] **Step 3:** `handoff behesid` and `handoff behecheck` — move to `>=0.3.0,<0.4` **only after beherouter and beheview run 0.3.0**; behesid declares `exit_codes`, `long`, `health`, `output_schema`. Reply to behesid's handoff: AXI-03 and AXI-07a done in 0.3.0; AXI-04/05 in spec B; AXI-06/07b/08a-b in spec C; AXI-08c later.
