# beheaxi

The shared CLI / AXI framework for the [BEHEMOTION](https://github.com/behemotion) harness. Every tool's CLI is built on
beheaxi, so the AXI standard is enforced **by construction** rather than re-implemented per tool:
standard global flags (`--json` / `--quiet` / `--no-color`), a no-arg live dashboard, token-efficient
machine output, a structured problem+json error envelope with categorized exit codes, a
`describe --json` registration manifest generated from the command tree, and a black-box conformance
runner.

beheaxi is a **build-time library**, not a deployed service: no port, no database.
[`DEPLOY.md`](DEPLOY.md) is its release runbook. Tools depend on it by version range from
[PyPI](https://pypi.org/project/beheaxi/) (`beheaxi>=0.3.1,<0.4`); git tags and release wheels
also work.

Built on it: [beherouter](https://github.com/behemotion/beherouter) (the MCP gateway, which
also mounts any beheaxi CLI as a tool surface), [behemath](https://github.com/behemotion/behemath)
(exact math), and the suite's behesid, behecheck, behecore and beheview.

See `docs/superpowers/specs/2026-06-21-beheaxi-design.md` for the design and
`docs/superpowers/plans/2026-06-21-beheaxi.md` for the implementation plan. Later changes are
specified in `docs/superpowers/specs/2026-10-07-beheaxi-hardening-design.md` and `docs/specs/`.

## Using beheaxi

A tool's CLI is a `BeheaxiApp`; the standard is wired in at construction.

```python
from importlib.metadata import version

from beheaxi import BeheaxiApp, Status

app = BeheaxiApp(name="behelib", version=version("behelib"),
                 summary="Knowledge layer — agentic + graph RAG.")

@app.command(pinned=True, mutating=False)
def search(query: str, shelf: str = None):
    """Ranked semantic+graph search over indexed knowledge."""
    app.emit(results)            # JSON in --json mode, Rich otherwise

@app.status()                    # feeds the no-arg dashboard
def status() -> Status:
    return Status(state={"shelves": 3, "indexed_docs": 1240},
                  suggest=["behelib search <query>", "behelib fill <box>"])

def main() -> None:
    raise SystemExit(app.main())
```

You get for free: `--json` / `--quiet` / `--no-color` (any argv position), a `describe --json`
registration manifest, a problem+json error envelope with categorized exit codes, and a no-arg
dashboard. Verify compliance with `beheaxi conformance "<your-tool>"`.

## Depending on beheaxi

PyPI (`pip install beheaxi`) is the primary channel; 0.3.1 is the first version
there. 0.2.3 and 0.3.0 exist only as git tags and GitHub Releases. A git tag or
the wheel from a tag's GitHub Release works too.

**Version floor: 0.1.1.** v0.1.0 catches only one of the two importable
`ClickException` classes, so wherever standalone `click` is installed alongside
Typer's vendored copy (FastMCP causes exactly that), usage errors exit 1 instead
of 2 — and the consumer fails its own `usage_exit_2` conformance check.

```toml
# pyproject.toml — from PyPI
dependencies = ["beheaxi>=0.3.1,<0.4"]
```

```toml
# pyproject.toml — or pinned to the git tag
dependencies = ["beheaxi @ git+https://github.com/behemotion/beheaxi@v0.3.1"]
```

Or install the release wheel directly:

```
pip install "beheaxi @ https://github.com/behemotion/beheaxi/releases/download/v0.3.1/beheaxi-0.3.1-py3-none-any.whl"
```

v0.1.2 is the first release carrying `LICENSE` and `NOTICE`, which Apache 2.0
§4(d) requires to reach downstream consumers; the exit-code fix above landed in
v0.1.1, so the floor still holds.

### Upgrading to 0.3.1

0.3.1 adds verbs registered from a pydantic model (spec: `docs/specs/2026-12-18-model-verbs.md`).
The manifest schema is the 0.3.0 one, and plain `@app.command` verbs and their manifests are
unchanged, so nothing has to change on upgrade.

- **New dependency: `pydantic>=2.8,<3`.** It is a regular dependency, not an extra.
- **`@app.command_from_model(Model, ...)`** registers a verb whose options, manifest `args`,
  `input_json` and `input_schema` all come from `Model`. The handler takes one validated
  instance and emits its own output. `name`, `pinned`, `mutating`, `long`, `exit_codes` and
  `output_schema` work as in `@app.command`.

  ```python
  class RunInput(BaseModel):
      target: str = Field(description="Model to run.")
      steps: int = 10
      param: dict[str, float] = {}

  @app.command_from_model(RunInput, pinned=True)
  def run(inp: RunInput) -> None:
      """Run the model."""
      app.emit(do_run(inp).model_dump(mode="json"))
  ```

  ```
  tool run m1 --steps 3 --param rate=1.5
  tool run --input-json '{"target": "m1", "steps": 3, "param": {"rate": 1.5}}'
  echo '{"target": "m1"}' | tool run --input-json -
  ```

- **How a field reaches the command line** ("scalar" is `str`, `int`, `float`, `Path`;
  `X | None` counts as `X`):

  | Field | CLI form | Manifest arg |
  |---|---|---|
  | required scalar | positional | `required: true` |
  | optional scalar | `--field-name VALUE` | `default` when it has a literal one |
  | optional `bool` | `--x/--no-x` | `boolean` |
  | `Enum` with `str` values, or `Literal` of `str`s | choice option or positional | `enum` |
  | optional `list` / `tuple[X, ...]` / `set` of scalars | repeatable `--item a --item b` | `array` |
  | optional `dict[str, scalar]` | repeatable `--field-name KEY=VALUE` | `object` |
  | anything else (nested models, other unions, a required `bool` or collection, ...) | no flag: `--input-json` only | not in `args`; in `input_schema` |

- **JSON or flags, never both.** `--input-json` takes the whole input as one JSON object, or `-`
  to read it from stdin (UTF-8, at most 16 MiB, not a terminal). Combining it with any field
  option or positional is a usage error.
- **Invalid input exits 2** with the usual error envelope. The detail has one
  `<field path>: <message>` line per failure (at most 10) and never echoes the input. A
  `ValidationError` raised inside the handler is an internal error (exit 1).
- **`--help` shows the positionals in brackets** (`[target]`), because Click must let them be
  absent when `--input-json` is given. They are still required in flag mode, and the manifest
  says `required: true`.
- **Unknown JSON keys follow the model's config.** With pydantic's default (`extra="ignore"`) a
  misspelt key in `--input-json` is dropped silently, while a misspelt flag is a usage error.
  Set `model_config = ConfigDict(extra="forbid")` to refuse unknown keys.
- **Refused at import (`ValueError`):** a class that is not a pydantic `BaseModel`, or a
  `RootModel`; a model whose JSON Schema cannot be generated; field
  aliases; strict models or fields; fields named `input_json`, `json`, `quiet`, `no_color` or
  `help`, or a `bool` field named `color`; two fields that would produce the same option; a
  handler that does not take exactly one positional parameter; a `health` verb whose model has a
  required field.
- **Gateways:** 0.3.1 is the first release that emits `input_json`, `input_schema` and the arg
  type `object`. A validator already on 0.3.0 accepts them.

### Upgrading to 0.3.0

0.3.0 extends the `describe --json` manifest (spec: `docs/specs/2026-12-18-manifest-0-3-schema.md`).
Every new field is optional and the schema stays closed, so a 0.2.x manifest still validates —
but an **older validator rejects a 0.3.0 manifest**.

- **Upgrade validators first.** Anything that validates manifests against
  `manifest_schema.json` (e.g. beherouter's `beheaxi-cli` plugin) must run
  beheaxi 0.3.0 **before any tool upgrades**: tools gain `description`/`default` automatically.
- **Args gain `description`** (first line of Typer `help=`) **and `default`** (literal defaults
  of optional args; omitted for `None`, `default_factory` and values JSON cannot carry, and for options with `show_default=False`/custom text or an `envvar`).
- **New keywords:** `@app.command(long=True, exit_codes={12: "budget exhausted"},
  output_schema=Model_or_dict)` and `BeheaxiApp(..., health="doctor")`. Bad declarations raise
  `ValueError` at import. Exit with a declared code via `raise typer.Exit(12)` after `emit`.
- **New schema fields reserved for model verbs:** `input_json`, `input_schema`, and the arg type
  `object`; nothing in 0.3.0 emits them yet.
- **Conformance** still runs 7 checks; `describe_schema` also rejects invalid embedded
  schemas, repeated exit codes, and a `health` verb that is missing, mutating or needs args.
- **Move version ranges** from `<0.3` to `<0.4`.

### Upgrading to 0.2.0

0.2.0 is a hardening release (spec: `docs/superpowers/specs/2026-10-07-beheaxi-hardening-design.md`).
Things you may notice:

- **Registration is stricter.** `@app.command` raises `ValueError` at import for invalid,
  duplicate or reserved (`describe`) verb names, unresolvable annotations, required options
  and optional positionals — the manifest marks required ⇔ positional, and beherouter builds
  argv from that.
- **The manifest reports real types** (`integer`, `boolean`, `array`, enums) even under
  `from __future__ import annotations`, and uses custom `--option` names.
- **Human output is literal.** Rich markup in emitted strings, error titles and dashboard
  state is no longer interpreted, and terminal control characters are stripped.
- **One JSON document per `--json` run.** A second `app.emit()` is an error; emitting a result
  and then raising an `AxiError` is still fine.
- **Internal errors are redacted.** An uncaught exception reports only its class name; set
  `BEHEAXI_DEBUG=1` to get the traceback in `detail`.
- **Exit codes are honoured.** `typer.Exit(n)` exits `n`; `sys.exit("msg")` exits 1.
- **`beheaxi conformance`** runs 7 checks (adds `json_error_envelope`, and `no_color` now
  probes a real TTY), exits **10** when checks fail, and strips credential-named env vars from
  the target (`--inherit-env` opts out).
- **Domain exit codes** start at `beheaxi.DOMAIN_EXIT_FLOOR` (10); 0–9 belong to beheaxi.
- **typer ≥ 0.16.0 is required.** The old `typer>=0.12` floor was false (0.12.x with current
  click breaks every boolean flag), and 0.13–0.15 mis-parse custom option declarations; CI now
  tests the declared floors.

### 0.2.1

A patch release; no contract changes.

- **typer 0.27 support.** typer 0.27 moved `Exit`/`Abort` into `typer.exceptions`; 0.2.0 missed
  them there, so `typer.Abort` reported "Internal error" instead of "Aborted".
- **`typer.Exit(n)` in a `status()` hook** exits `n` instead of 1.
- **`ctx: typer.Context`** is no longer listed as a manifest arg, and
  `typer.Option(default_factory=...)` counts as optional rather than a rejected required option.
- **Human `emit()`** strips control and bidi characters from every rendered value, including a
  custom `__repr__` inside a container.
- **`beheaxi conformance`** also strips `*PASSPHRASE*`, `*COOKIE*`, `*SESSION*`, `*DSN*` and
  database/broker URL variables (`DATABASE_URL`, `REDIS_URL`, `MONGODB_URI`, …; a plain `*_URL`
  is kept). It no longer hangs on a target that closes the pty but keeps running, and reports
  non-UTF-8 output instead of crashing the check.


### 0.2.2

A packaging release; no library or contract changes.

- **Every version tag now ships a GitHub Release** with the sdist and wheel,
  built, version-checked and smoke-tested by CI (`.github/workflows/release.yml`;
  procedure in `DEPLOY.md`). Consumers can keep pinning the git tag, or install
  the wheel from the release URL (§ Depending on beheaxi).
- The published `.gitignore` no longer names agent-tool paths (2026-10-15).

### 0.2.3

A distribution release; no library or contract changes.

- **PyPI publishing is wired in.** Every version tag still produces a GitHub
  Release with the sdist and wheel; CI also publishes both to PyPI via trusted
  publishing — no tokens anywhere (`DEPLOY.md` has the procedure and the
  rollback/yank semantics). The 0.2.3 upload itself failed (no trusted publisher
  was registered yet), so 0.2.3 is not on PyPI.

For byte-for-byte reproducible builds rely on your `uv.lock`: it records the file hash of a
PyPI install and the resolved commit SHA of a git dependency (tags are mutable).

⚠️ **Do not ship a `[tool.uv.sources]` override.** A local co-dev override —

```toml
[tool.uv.sources]
beheaxi = { path = "../beheaxi", editable = true }
```

— makes `git clone && uv sync` fail for anyone without a sibling `../beheaxi`
checkout, including your own CI. And it is **two** edits to undo, not one:
`uv.lock` records the path independently as `source = { editable = "../beheaxi" }`,
so removing it from `pyproject.toml` alone leaves a clean clone still broken.
Keep such an override out of the committed tree entirely.

## Attribution

beheaxi is licensed under the Apache License 2.0 — see [`LICENSE`](LICENSE).

Apache 2.0 §4(d) requires the attribution notices in [`NOTICE`](NOTICE) to be
reproduced in any redistribution or derivative work, including wherever your
product displays third-party notices.

We additionally **request** — this is a request, not a licence term — that
products built on beheaxi credit **Behemotion — https://behemotion.com** and
**Aleksandr Mezin** in their user-facing credits or terms of service.
