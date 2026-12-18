# beheaxi 0.3.0 — the manifest for agents (spec A of three)

**Date:** 2026-12-18
**Status:** Approved by owner, 2026-12-18
**Source:** behesid handoff `docs/handoffs/from-behesid/MANIFEST-DESCRIPTIONS-MODEL-VERBS-AND-CLI-HELPERS.md`
(items AXI-03, AXI-07a; the schema half of AXI-04/AXI-05)

## Intent and why

`describe --json` is the contract agents, beherouter's `beheaxi-cli` plugin and beheview's form
builder read. Today it carries per argument only `name`, `type`, `required`, `enum`. An agent
or a gateway cannot learn what an argument means, its default, what a domain exit code says,
whether a verb runs long, which verb is the health probe, or the shape of a structured input or
output. behesid (32 verbs) therefore keeps a second, richer description of its verbs and runs its
MCP server on FastMCP directly. The goal is that the manifest carries what the code already
knows, so a gateway can build a faithful tool from the manifest alone.

The handoff is split into three specs (owner decision, 2026-12-18):

- **A (this spec):** manifest fields + declared exit codes (AXI-03, AXI-07a), **plus the whole
  0.3.0 schema**, including the parts spec B will produce.
- **B:** register a verb from a model, `--input-json` / `KEY=VALUE` object input (AXI-04, AXI-05).
- **C:** helpers: raw text output, custom error `type` under a reserved code, `--format`, stdin
  reader (AXI-06, AXI-07b, AXI-08a/b).
- AXI-08c (service profile) is a later, separate spec. AXI-01 (PyPI name) waits on the owner.

## Owner decisions

- **Version 0.3.0** (minor bump approved explicitly, 2026-12-18): the closed schema means new
  fields break old validators, and the version should say so.
- **The schema changes all land in 0.3.0**, so beherouter and beheview re-lock their validator
  once. B and C then ship runtime only, as 0.3.x patches.
- **Model verbs carry `input_schema`** (a full JSON Schema of the input object) in the manifest.
- **Verbs may carry `output_schema`** in 0.3.0.
- **Approach 1** (see Approaches): new keyword arguments on the existing decorators.
- **`description`/`default` are filled in automatically**, not behind a switch. Upgrading a tool
  to 0.3.0 therefore changes its manifest, so **beherouter (and beheview) upgrade first**.

## Goals

1. `manifest_schema.json` accepts every field listed under "Schema" below; it stays closed
   (`additionalProperties: false`) at every level except inside `input_schema`/`output_schema`.
2. A manifest produced by beheaxi 0.2.x validates unchanged against the new schema.
3. A tool that uses none of the new keywords **and** declares no `help=` and no optional
   defaults emits a byte-identical manifest to 0.2.3. Any other tool's manifest gains
   `description`/`default` on upgrade, automatically (owner decision, see Rollout order).
4. `describe.py` fills `description` and `default` from Typer metadata the code already has.
5. Tool authors declare `long`, `exit_codes`, `output_schema` and `health`; bad declarations fail
   at import (`ValueError`), like bad verb names today.
6. `beheaxi conformance` checks what JSON Schema alone cannot (below), without adding a check
   name: the count stays 7.

## Non-goals

- `command_from_model`, `--input-json`, `KEY=VALUE` parsing (spec B). This spec adds the
  `input_json`/`input_schema` fields and the `object` arg type to the schema and the internal
  `Verb` record, but no public API produces them yet.
- `emit_text`, `--format`, stdin helper, custom error `type` (spec C).
- Runtime enforcement of declared exit codes (a verb may still exit with an undeclared code ≥ 10).
- A conformance check that `--json` output validates against `output_schema` (a later patch).
- Making `description` mandatory (a later, separate decision; a failing check would turn every
  adopter red on upgrade).
- A pydantic dependency (decided in spec B).

## Anti-goals

- The manifest states something the code does not know (e.g. a guessed default). Omission is
  allowed; invention is not.
- Existing adopters (beherouter, behesid, behecheck) fail conformance merely by upgrading.
- A second public registration path (rejected Approach 2).

## Schema (the whole 0.3.0 contract)

All new fields are optional. "Omitted when unset" everywhere: the emitter writes a key only
when it has a value, so goal 3 holds for tools with no help and no defaults.

Top level:

| Field | Type | Meaning |
|---|---|---|
| `health` | string | Name of the verb that answers "can this tool serve". Must name a verb in `verbs`. |

Per verb:

| Field | Type | Meaning |
|---|---|---|
| `long` | boolean | The verb may run for many seconds; a caller should give it a time budget. |
| `exit_codes` | array of `{code, meaning}` (closed object) | The verb's domain exit codes. `code`: integer 10–255; `meaning`: non-empty string. Sorted by code, unique. |
| `input_json` | boolean | The verb accepts `--input-json TEXT\|-` carrying one JSON object (produced by spec B). |
| `input_schema` | object (any JSON Schema, draft 2020-12) | The input object's schema (spec B's model verbs). |
| `output_schema` | object (any JSON Schema, draft 2020-12) | The schema of the document the verb emits in `--json` mode. |

Per arg:

| Field | Type | Meaning |
|---|---|---|
| `type` | enum gains `"object"` | A repeatable `KEY=VALUE` option whose value is a string→string map (produced by spec B). beherouter's `args.PY_TYPES` already maps `object` → `dict`. |
| `description` | string | One line: what the argument means. |
| `default` | any JSON value | The default used when the option is not given. |

Inside `input_schema`/`output_schema` the manifest schema imposes only `"type": "object"` (the
value must be a JSON object). Their validity as JSON Schemas is checked by conformance (below)
and at registration, not by the manifest schema.

New keys are appended after the existing ones in each object (existing key order unchanged).

## Behaviour

### `description` (describe.py, `arg_entry`)

- From Typer's `help=` on `typer.Option`/`typer.Argument`, in both Annotated and old
  `= typer.Option(...)` style. Whitespace is collapsed; only the first line is kept (the
  manifest field is one line).
- Omitted when there is no `help` or it is empty after stripping.
- No docstring parsing.

### `default` (describe.py, `arg_entry`)

- Emitted only for optional args (`required: false`) that have a literal default.
- Omitted when the arg is required, when it uses `default_factory`, or when the default is
  `None` (a `None` default means "not given", and a form builder should show it empty).
- Conversion: `Enum` → its `.value` (as `str`, matching the `enum` list), `Path` → `str`,
  `tuple`/`list` → list of converted items, `set`/`frozenset` → list sorted by `repr` of the
  converted items (deterministic manifest). `bool`, `int`, `float`, `str` as they are.
- Any other default (a `datetime`, an object), or a converted value `json.dumps` rejects
  (`NaN`, `inf`): the field is **omitted**, not an error. Raising would break existing tools on
  upgrade (anti-goal 2); omitting does not misstate anything.

### `long`, `exit_codes`, `output_schema` (app.py, `command`)

`@app.command(*, pinned=False, mutating=False, name=None, long=False, exit_codes=None,
output_schema=None)`.

- `long: bool`. Emitted as `"long": true` only when true.
- `exit_codes: Mapping[int, str] | None`. `ValueError` at import when a key is not an `int`
  (a `bool` counts as not an int), is outside 10–255, or a meaning is not a non-empty string
  after `strip()`. Emitted sorted by code; omitted when `None` or empty.
- `output_schema`: a `Mapping`, or any object with a callable `model_json_schema()` (a pydantic
  model class, duck-typed: beheaxi does not import pydantic). At registration it is turned into
  a plain dict, must survive `json.dumps`, must be a JSON object, and must pass
  `jsonschema.Draft202012Validator.check_schema`; otherwise `ValueError` naming the verb.
  A deep copy is stored, so later mutation of the caller's dict does not change the manifest.
- Exiting with a declared code needs no new API: `raise typer.Exit(12)` after `app.emit(...)`
  already exits 12 (`main` returns Click's code). This spec adds a test pinning that, including
  that `--json` stdout then holds exactly one document.

### `health` (app.py, `BeheaxiApp.__init__`, `build_manifest`)

`BeheaxiApp(name, version, summary, *, health: str | None = None)`.

- Verbs are registered after the app exists, so the check is in two places:
  - when the named verb registers: `ValueError` unless it is `mutating=False` and has no
    required args (a probe must be callable with no input and change nothing);
  - in `build_manifest`: `ValueError` if no verb of that name was registered. `describe` then
    fails (exit 1, redacted internal error), which fails `describe_schema` conformance.
- The name is validated against the verb-name pattern at construction; `describe` is not
  accepted (it is not in the manifest).

### `input_json`, `input_schema`, `object` args

- `Verb` gains `input_json: bool = False` and `input_schema: dict | None = None`; `build_manifest`
  emits them when set. In 0.3.0 nothing public sets them; tests set them on a `Verb` directly
  and validate the resulting manifest. Spec B's `command_from_model` will fill them.
- `_type_of` does not produce `"object"` in 0.3.0 (a `dict` annotation still maps to `"string"`,
  the `_type_of` fallback, as today); spec B adds the producer.

### Conformance (`conformance/checks.py`, `describe_schema`)

Still one check named `describe_schema`; it fails with a detail naming the first problem when:

1. the manifest does not validate against `manifest_schema.json` (as today);
2. an `input_schema` or `output_schema` fails `Draft202012Validator.check_schema`;
3. `exit_codes` of a verb repeats a code;
4. `health` names a verb not in `verbs`, or names one with `mutating: true` or a required arg.

Not checked: `exit_codes` order (cosmetic; beheaxi sorts, others may not).

(3) and (4) are checks JSON Schema cannot express; conformance repeats the registration-time
checks because conformance is black-box and the manifest may come from a non-beheaxi tool.

## Approaches considered

1. **Keywords on the existing decorators (picked).** `command(long=, exit_codes=,
   output_schema=)`, `BeheaxiApp(health=)`; `arg_entry` reads `help`/default; the internal `Verb`
   grows matching fields. Existing tools change nothing; declarations stay next to the code;
   the public API grows by keywords only. Cost: `command()` reaches seven keywords.
2. **A public `VerbSpec` object** with `app.register(spec)` and the decorator as sugar. Fits
   table-driven tools like behesid's registry, but adds a second public registration path to
   document and test, and spec B's `command_from_model` covers the table case. Rejected.
3. **A free-form "extra metadata" dict merged into the manifest.** Lets the manifest drift from
   the code, the thing registration-time arg entries exist to prevent. Dropped.

## Calls made by the designer (not owner decisions; correct if wrong)

- New fields are omitted when unset (byte-identical manifests for unchanged tools).
- `description` from `help=` only (filled in automatically: owner decision), first line, no docstring parsing.
- `default` omitted for `None`, `default_factory`, and non-JSON values (rather than erroring).
- `exit_codes` declared per verb as a mapping, not tool-wide via `app.exit_code(...)`; no new
  `app.Exit` since `typer.Exit(n)` already works.
- `health` set on the constructor, validated when the verb registers and again at describe.
- `output_schema` accepts a dict or a duck-typed `model_json_schema()` provider; no pydantic import.
- No new conformance check name; extra checks folded into `describe_schema`.
- Spec location `docs/specs/` (user workflow), although earlier beheaxi specs live in
  `docs/superpowers/specs/`.

## Release and docs (in scope)

- `pyproject.toml` version `0.3.0`; `uv.lock` refreshed.
- `README.md`: an "Upgrading to 0.3.0" section: new optional fields, new keywords, that
  consumers validating manifests (beherouter, beheview) must upgrade **before** any tool emits the
  new fields — and since `description`/`default` appear automatically, that means before any
  tool upgrades to 0.3.0 — and that `<0.3` ranges must move to `<0.4`.
- Operator docs (untracked): `CONNECTIONS.md` manifest row, `AGENTS.md` Status (version,
  conformance note), `HARNESS-DIVERGENCES.md` entry #2 deleted (the manifest can now declare its
  health verb; beherouter adopting it is beherouter's gap). Then
  `bash ../scripts/snapshot-operator-docs.sh --commit` from the umbrella.
- Commit and release as `AGENTS.md` and `DEPLOY.md` describe (tag push → GitHub Release + PyPI).

## Rollout order (owner decision)

beherouter validates against the `manifest_schema.json` of the beheaxi it has installed, and
that schema is closed. A tool on 0.3.0 emits new fields, so a gateway still on an older
beheaxi would reject it. Order:

1. Release beheaxi 0.3.0 (this spec).
2. beherouter re-locks to `>=0.3.0,<0.4` and ships; beheview likewise.
3. Only then do tools (behesid, behecheck, …) move to `>=0.3.0,<0.4`.

The handoffs to behesid and behecheck say not to bump before step 2 is live.

## Follow-ups (out of scope, recorded for the plan's last step)

- Handoffs after the release: beherouter (re-lock to `>=0.3.0,<0.4`; read `health` instead of
  `registry.toml` `probe`; surface `description`/`default`/`input_schema`/`output_schema` in the
  MCP tools it builds), beheview (forms from the new fields), behesid and behecheck (move `<0.3`).
- Specs B and C.

## Verification

- Schema: a saved 0.2.3 manifest (the dogfood `beheaxi describe --json` and `tests/example_app.py`)
  validates against the new schema; a manifest using every new field validates; each closed
  object still rejects an unknown key; `exit_codes[].code` 9 and 256 are rejected.
- Byte-identical: `example_app`'s manifest (no help, no defaults) equals the 0.2.3 output
  exactly; the dogfood `beheaxi describe --json` gains `"default": false` on `--inherit-env`
  and still validates.
- `description`/`default`: tests for Annotated and old-style options, Enum/Path/tuple/set/None/
  `default_factory`/`datetime` defaults, multi-line help.
- Registration errors: each bad `exit_codes`, `output_schema`, `health` case raises `ValueError`.
- Exit codes: a verb that emits then `raise typer.Exit(12)` exits 12 with one JSON document on
  stdout, and the tool passes `beheaxi conformance`.
- Conformance: `describe_schema` fails for an invalid `input_schema`, a repeated exit code and a
  dangling `health` (fake tool fixtures), and passes for a manifest using every field.
- CI as in `AGENTS.md`: ruff, mypy strict, pytest, dogfood conformance, lowest-deps job
  (`jsonschema>=4.21` already ships `Draft202012Validator`), audit.

## Left to the builder

- Internal helper names and test file layout.
- Exact error message wording (must name the verb and the field).
- Whether `description` truncation also caps length (any cap must be documented in README).
