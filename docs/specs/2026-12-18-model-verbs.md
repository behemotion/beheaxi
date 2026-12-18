# beheaxi 0.3.1 — verbs from a model, `--input-json` and `KEY=VALUE` input (spec B of three)

**Date:** 2026-12-18
**Status:** Approved by owner, 2026-12-18
**Source:** behesid handoff `MANIFEST-DESCRIPTIONS-MODEL-VERBS-AND-CLI-HELPERS` (items AXI-04, AXI-05).
Spec A (`docs/specs/2026-12-18-manifest-0-3-schema.md`, released as 0.3.0) already added the
manifest fields this spec fills: `input_json`, `input_schema` and the arg type `object`.

## Intent and why

A tool whose verbs already have a typed input model (behesid: 32 verbs, each with a pydantic
`*Input` model) restates every model as a hand-written Typer signature. For behesid that is
about 700 lines of `cli.py`, plus a parity test that keeps the two in step. Its MCP server takes
the whole input as one JSON object, but its CLI can't. As a result:

- a gateway's `beheaxi-cli` adapter has to flatten structured input into argv;
- behesid's skill text has to teach two spellings of the same input.

The goal: a tool registers a verb **from its input model**. beheaxi derives the CLI options and the
manifest from the model, validates the input with the model, and hands the handler one validated
object. The same verb also accepts the whole input as one JSON object (`--input-json`), the object
an MCP tool takes. So the model is the single source for the CLI, the manifest and the gateway
view.

## Owner decisions (2026-12-18)

- **beheaxi depends on pydantic** (v2) as a regular dependency, not an optional extra and not
  duck-typed: every adopter will depend on pydantic one way or another. The API is typed
  (`type[BaseModel]`), and validation failures are real `pydantic.ValidationError`s.
- **Approach 1** (see Approaches): generate a function signature from the model and register it
  through the existing `command()` machinery.
- **JSON or flags, never both** (owner: "your call", designer's pick accepted). `--input-json`
  together with any field flag or positional is a usage error.
- Release as **0.3.1** (patch; the manifest schema is unchanged, this is runtime only).

## Goals

1. `@app.command_from_model(Model, ...)` registers a verb whose CLI options, manifest args,
   `input_json` and `input_schema` all come from `Model`.
2. The handler receives one validated `Model` instance.
3. An invalid input (flags or JSON) exits 2 (usage) with the JSON error envelope. The detail names
   each failing field path.
4. `--input-json TEXT` and `--input-json -` (stdin) carry the whole input object. Flag and JSON
   calls with the same values produce the same `Model` instance.
5. `dict[str, scalar]` fields are repeatable `KEY=VALUE` options, shown in the manifest as
   `type: object`.
6. A tool registered only through `command_from_model` passes `beheaxi conformance` (7 checks).
7. Plain `@app.command` verbs, and their manifests, are byte-for-byte unchanged.

## Non-goals

- `--input-json` or `object` args on plain `@app.command` verbs. Their args are already flat, and a
  second way to parse dicts would duplicate the model path.
- Auto-emitting a returned model. The handler calls `app.emit(...)` itself, exactly like a plain
  verb, so emit and exit-code rules stay identical.
- An MCP adapter in beheaxi (the handoff mentions it as a later possibility).
- Spec C's helpers (`emit_text`, `--format`, a public stdin helper, custom error `type`). This spec
  contains the stdin reading that `--input-json -` needs. Spec C will expose it publicly.
- Field aliases (see "Refused at registration").

## Anti-goals

- The manifest and the CLI disagree about an arg: name, required-ness, type, enum or default.
- A model verb behaves differently from a plain verb in anything a plain verb also does: `--help`,
  global flags, usage-error envelope, `emit` rules, exit codes.
- A validation error surfaces as exit 1 (internal) or as a traceback.
- Mixing JSON and flags silently picks one.

## API

```python
@app.command_from_model(
    RunInput,                      # a pydantic BaseModel subclass
    *,
    name=None,                     # default: handler name, "_" -> "-"
    pinned=False, mutating=False,
    long=False, exit_codes=None, output_schema=None,   # as command() in 0.3.0
)
def run(inp: RunInput) -> None:
    """Run the model."""           # summary: handler docstring's first line,
    app.emit(do_run(inp).model_dump(mode="json"))      # else the model's own __doc__ (not an inherited one)
```

- `name`, `pinned`, `mutating`, `long`, `exit_codes`, `output_schema` and the `health` interplay
  behave exactly as in `command()`, and use the same validation code.
- The handler must accept exactly one positional parameter. Anything else is a `ValueError` at
  registration. Its annotation is not checked.
- The decorator returns the handler unchanged (as `command()` does).

## How a model field reaches the command line

Field order is the model's declaration order. "Scalar" means `str`, `int`, `float`, `Path`.
`X | None` is treated as `X` for the CLI form.

| Field | CLI form | Manifest arg |
|---|---|---|
| required scalar (no default) | positional | `required: true` |
| optional scalar | `--field-name VALUE` | `default` per the rules below |
| optional `bool` | `--x/--no-x` | `boolean` |
| `Enum` with `str` values, or `Literal` of `str`s | choice option or positional (a `Literal` is given to Typer as a generated `str` Enum: Typer 0.16, the floor, does not support `Literal`) | `enum` (+ `default`) |
| optional `list[scalar]` / `tuple[scalar, ...]` / `set[scalar]` | repeatable `--item a --item b` | `array` |
| optional `dict[str, scalar]` | repeatable `--field-name KEY=VALUE` | `object` |
| anything else (nested model, `list[model]`, other dicts, unions other than `X \| None`, non-`str` `Enum`/`Literal`, a required `bool`, a required collection) | **no flag**: reachable only via `--input-json` | not in `args`; in `input_schema` |

- Option names are `--` + the field name with `_` → `-`. Positional names are the field name, as
  plain verbs' positionals are today.
- `description` comes from `Field(description=...)`, with the first line taken and whitespace
  collapsed (the same function as spec A).
- `default` is emitted under spec A's rules, applied to the model field's default:
  - only for optional fields with a literal default;
  - omitted for `default_factory`, for `None`, and for values `json_default` cannot carry;
  - an enum default must be one of the `enum` values.
- A required field with no flag form is allowed. The verb is then usable only through
  `--input-json`. A flag call fails validation, which names that field. A gateway sees
  `input_json: true` and the full `input_schema`.
- Validation constraints (`ge`, `max_length`, patterns, ...) are the model's job. They are enforced
  at validation, not by Click, and they appear in `input_schema`.

## Behaviour at run time

1. **Parsing.** Click parses the generated options. Every generated parameter has Click default
   `None`, so the wrapper can tell "given" from "not given". Positionals are optional *to Click*, so
   that `run --input-json '{...}'` parses. Their manifest entries still say `required: true` (see
   Manifest).
2. **Exclusivity.** If `--input-json` is given and any field parameter is not `None` → usage error
   (exit 2): "`--input-json` cannot be combined with field options or arguments".
3. **Flag mode.** The wrapper builds a dict from the given parameters only, so model defaults and
   `default_factory` apply to the rest:
   - lists stay lists;
   - each `KEY=VALUE` text is split on the first `=`, and the key and value are stripped. A missing
     `=`, an empty key, or a key given twice is a usage error naming the option. Values stay text;
     the model converts them (`dict[str, float]` gets `"1.5"` → `1.5`).
4. **JSON mode.** `--input-json` takes the text, or `-` for stdin:
   - stdin: a terminal is refused, input over 16 MiB is refused, and it must decode as UTF-8;
   - the text must parse as JSON and be a JSON object.

   Each failure is a usage error. The object is passed to validation as is.
5. **Validation.** `Model.model_validate(data)`. A `pydantic.ValidationError` becomes a `UsageError`
   (exit 2):
   - title: "invalid input";
   - detail: one line per error, `<loc joined by '.'>: <msg>`, with at most 10 lines and then
     "… and N more".
   - Input values are not echoed into the detail: only the location and pydantic's message (the
     same redaction posture as internal errors).
6. **Handler.** It is called with the validated instance. Anything it raises is handled exactly as
   for a plain verb. In particular, a `ValidationError` raised *inside* the handler is an internal
   error (exit 1), not a usage error: only input validation is the caller's fault.

## Manifest

- `args` are computed from the generated signature by the same per-parameter code as plain verbs
  (`describe.arg_entry`, through an internal switch that permits the optional-to-Click positionals,
  which `arg_entry` refuses for plain verbs), minus the `--input-json` parameter, then corrected in one
  place:
  - generated positionals → `required: true`;
  - `KEY=VALUE` options → `type: "object"`;
  - `default` and `description` taken from the model field (see the table).
- `input_json: true`.
- `input_schema`: `Model.model_json_schema()`, checked and copied by spec A's
  `declarations.json_schema`, so it must pass `Draft202012Validator.check_schema`.
- Every other verb key is as in spec A.

## Refused at registration (`ValueError`, naming the verb and the field)

- The model is not a `pydantic.BaseModel` subclass.
- A field has an alias (`alias`, `validation_alias`) that differs from its name. The CLI name, the
  JSON key and the manifest must match, and behesid's input models use none.
- A field is named `input_json`, `json`, `quiet`, `no_color` or `help`, or is a `bool` field named
  `color`. beheaxi strips the global flags `--json`/`--quiet`/`--no-color` from argv before Click
  parses, and `--help` is Click's, so such a field could never be given.
- The model, or any field, is strict (`ConfigDict(strict=True)` or `Field(strict=True)`). Flag values
  are text, and strict validation would reject them, so flags and JSON would no longer give the same
  instance (goal 4).
- Two fields would produce the same option name.
- The handler does not take exactly one positional parameter.
- Everything `command()` already refuses (verb name, `exit_codes`, `output_schema`, `health`).

## Dependency and release

- `pyproject.toml`: add `pydantic>=2.8,<3` (designer's floor, the one behesid already declares).
  The lowest-deps CI job must prove the floor. If 2.8 fails, raise the floor; never claim a false
  one (AGENTS.md invariant).
- The suite pins pydantic suite-wide (`suite/constraints.txt` has `pydantic==2.14.4`). beheaxi only
  declares a floor and does not bump the suite pin.
- Version `0.3.1`; `uv.lock` refreshed; README "Upgrading to 0.3.1": the new decorator, the field
  mapping table, JSON-or-flags, and the new pydantic dependency.
- Released via `DEPLOY.md` (tag → GitHub Release, and PyPI once the trusted publisher exists).

## Approaches considered

1. **Generate a signature, register through the `command()` machinery (picked).** `command()`'s
   body is split into a private registration step that takes precomputed manifest entries; plain
   verbs and model verbs both go through it. A wrapper function carries a
   generated `__signature__`, one Typer parameter per field with a flag form plus `--input-json`,
   and goes through the same registration as plain verbs. Click parsing, `--help`, the usage-error
   envelope and manifest args all come from code that is already conformance-tested.
   - Cost: positionals must be optional to Click, so the manifest needs one small, tested
     correction step.
2. **Build Click commands directly.** Full parsing control and no correction step. But it is a
   second parsing path with its own help and errors, and the manifest args would be computed
   separately from the CLI, so the drift registration-time entries exist to prevent comes back.
3. **JSON only.** The smallest option, and enough for gateways. But it fails behesid's main ask: a
   usable human CLI without hand-written signatures.

## Designer's calls (not owner decisions; correct if wrong)

- A decorator (`@app.command_from_model(Model)`), not `command_from_model(name, Model, handler)`.
  `name=` still covers table-driven registries such as behesid's.
- The handler emits its own output; returned values are discarded (as for plain verbs).
- Flags come from the model's Python field types (reusing beheaxi's type mapping), not from
  parsing its JSON Schema. Both views still come from one model.
- The type mapping table above, including which shapes are JSON-only (non-`str` `Enum`/`Literal`,
  required `bool`, required collections).
- The stdin limits for `--input-json -`: 16 MiB cap, terminal refused, UTF-8.
- Validation detail format and its 10-line cap; input values are not echoed.
- A `ValidationError` from inside the handler is internal (exit 1).
- Aliases are refused rather than supported.
- Strict models and fields are refused, and so are field names that collide with global flags or
  `--help` (builder check, 2026-12-18).
- `Literal` reaches Typer as a generated `str` Enum, keeping the `typer>=0.16.0` floor.
- The summary falls back to the model's own `__doc__` only, because `inspect.getdoc` would inherit
  a base model's docstring.
- Model verbs only; plain verbs gain nothing.
- The pydantic floor `>=2.8`.

## Left to the builder

- Module layout (suggested: `src/beheaxi/models.py` for the field mapping and the wrapper,
  keeping `app.py` thin).
- How `--help` shows a model default (e.g. Typer `show_default="<text>"`), as long as the manifest
  rules above hold.
- Exact error message wording (must name the verb/field/option).

## Verification

- A test tool with a model covering every row of the mapping table:
  - its `describe --json` validates against `manifest_schema.json`;
  - `args` match the table, including `required: true` positionals and the `object` arg;
  - `input_json: true`, and `input_schema` equals `Model.model_json_schema()`;
  - the tool passes `beheaxi conformance` (7 checks, `"ok": true`).
- The same values via flags, via `--input-json '<json>'` and via `--input-json -` on stdin give the
  same model instance (the handler emits `inp.model_dump(mode="json")` and the three outputs match).
- Usage errors (exit 2, JSON envelope on stderr, nothing on stdout) for:
  - an invalid value (detail names the field path);
  - JSON + a flag;
  - non-object JSON;
  - malformed JSON;
  - a terminal on stdin;
  - over-size stdin;
  - non-UTF-8 stdin;
  - `KEY` without `=`;
  - a duplicate key.
- A required field with no flag form: a flag call exits 2 naming it, and the JSON call succeeds.
- Registration `ValueError` for each case under "Refused at registration".
- `tests/fixtures/manifest-0.2.3-example.json` still matches byte for byte, and plain verbs are
  unchanged.
- CI as AGENTS.md: ruff, mypy strict, pytest, dogfood conformance, lowest-deps (with the pydantic
  floor), pip-audit.
