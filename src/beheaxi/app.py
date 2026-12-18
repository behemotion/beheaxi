"""BeheaxiApp — the one object that auto-wires the AXI standard."""
from __future__ import annotations

import functools
import importlib
import inspect
import os
import re
import sys
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import typer
from pydantic import BaseModel

from . import declarations, models, output
from .context import AxiContext, extract_global_flags
from .describe import arg_entries, build_manifest
from .errors import AxiError, ExitCode, UsageError

DEBUG_ENV = "BEHEAXI_DEBUG"

RESERVED_VERBS = frozenset({"describe"})
# Lowercase words joined by single hyphens. No underscores: beherouter flattens verb names
# to `<tool>_<verb>` MCP tools, so `read_multi` and a group `read multi` would collide.
_VERB_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def _click_classes(name: str) -> tuple[type[BaseException], ...]:
    """Every importable variant of Click's exception class `name`, in this environment.

    Click is a standalone package in older Typer and vendored under
    `typer._click` in >=0.26 — but BOTH can be importable at once, because a
    consumer's other dependencies may pull standalone `click` in alongside a
    vendoring Typer (FastMCP does exactly this). Importing only the first one
    that resolves is therefore not enough: if we catch the standalone class
    while Typer raises the vendored one, usage errors escape the handler and
    exit 1 (internal) instead of 2 (usage), silently breaking the exit-code
    contract and the `usage_exit_2` conformance check. Catch every variant.

    Typer >= 0.27 also moved `Exit` and `Abort` out of `_click` into `typer.exceptions`.
    """
    found: list[type[BaseException]] = []
    for module in ("typer.exceptions", "typer._click.exceptions", "click.exceptions"):
        try:
            mod = importlib.import_module(module)
        except ModuleNotFoundError:  # pragma: no cover - depends on packaging
            continue
        exc = getattr(mod, name, None)
        if isinstance(exc, type) and issubclass(exc, BaseException) and exc not in found:
            found.append(exc)
    return tuple(found)


def _click_exception_types() -> tuple[type[BaseException], ...]:
    return _click_classes("ClickException")


_CLICK_EXCEPTIONS = _click_exception_types()
# Click converts Ctrl-C/EOF inside a verb (and a declined confirm(abort=True)) into Abort,
# which is a RuntimeError, not a ClickException.
_CLICK_ABORTS = _click_classes("Abort")
# Exit (`typer.Exit(n)`) is a RuntimeError too. Click turns it into a return code while it
# runs a verb, but no Click runs on the dashboard path, so a status() hook's Exit lands here.
_CLICK_EXITS = _click_classes("Exit")


def _internal_error(exc: BaseException) -> AxiError:
    """An uncaught exception -> a redacted `internal` error.

    Exception text from DB drivers and HTTP clients routinely embeds DSNs, credentialed URLs
    and tokens, and stderr is captured into agent transcripts and gateway logs. So only the
    exception CLASS is shown, unless BEHEAXI_DEBUG is set: then the full traceback.
    """
    if os.environ.get(DEBUG_ENV):
        detail = "".join(traceback.format_exception(exc)).rstrip()
    else:
        detail = f"{type(exc).__name__} (set {DEBUG_ENV}=1 for the traceback)"
    return AxiError("Internal error", detail=detail)


@dataclass
class Verb:
    name: str
    summary: str
    args: list[dict[str, Any]]
    pinned: bool
    mutating: bool
    long: bool = False
    exit_codes: dict[int, str] = field(default_factory=dict)
    input_json: bool = False  # True for verbs registered from a model
    input_schema: dict[str, Any] | None = None  # the model's JSON Schema, same verbs
    output_schema: dict[str, Any] | None = None


class BeheaxiApp:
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
        self.name = name
        self.version = version
        self.summary = summary
        self.ctx = AxiContext()
        self._verbs: list[Verb] = []
        self._status_fn: Callable[[], Any] | None = None
        self._emitted = False
        self._in_run = False  # True only while main() is dispatching
        self._typer = typer.Typer(
            add_completion=False, no_args_is_help=False, rich_markup_mode=None
        )
        # Force multi-command (group) mode even with a single registered command —
        # otherwise Typer/Click collapses to single-command mode and the verb name is
        # not parsed as a subcommand. A no-op callback is the standard Typer idiom.
        @self._typer.callback()
        def _root() -> None:  # pragma: no cover - structural
            pass

        # Auto-register the `describe` command so it always exists. It is framework
        # plumbing: intentionally NOT added to self._verbs, so it is excluded from the
        # manifest and the dashboard verb menu.
        @self._typer.command(name="describe")
        def _describe_cmd() -> None:
            """Emit the registration manifest (describe --json is the contract surface)."""
            self.emit(build_manifest(self))

    # --- registration -------------------------------------------------------
    def command(
        self,
        *,
        pinned: bool = False,
        mutating: bool = False,
        name: str | None = None,
        long: bool = False,
        exit_codes: Mapping[int, str] | None = None,
        output_schema: Any = None,
    ) ->  Callable[[Callable[..., Any]], Callable[..., Any]]:
        def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
            verb_name = name or fn.__name__.replace("_", "-")
            self._check_verb_name(verb_name)
            summary = (inspect.getdoc(fn) or "").split("\n")[0]
            entries = arg_entries(fn)  # raises ValueError for unexpressible shapes (B3a)
            self._register(
                fn, verb_name, summary, entries,
                pinned=pinned, mutating=mutating, long=long,
                exit_codes=exit_codes, output_schema=output_schema,
            )
            return fn

        return deco

    def command_from_model(
        self,
        model: type[BaseModel],
        *,
        name: str | None = None,
        pinned: bool = False,
        mutating: bool = False,
        long: bool = False,
        exit_codes: Mapping[int, str] | None = None,
        output_schema: Any = None,
    ) -> Callable[[Callable[[Any], Any]], Callable[[Any], Any]]:
        """Register a verb whose options, manifest args and input schema come from `model`.

        The handler takes one validated `model` instance and emits its own output. The verb
        also accepts the whole input as one JSON object: `--input-json TEXT`, or `-` for stdin.
        """

        def deco(fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
            verb_name = name or fn.__name__.replace("_", "-")
            self._check_verb_name(verb_name)
            built = models.build(verb_name, model, fn)
            if verb_name == self.health and built.required_fields:
                raise ValueError(
                    f"health verb {verb_name!r} must take no required input, but its model "
                    f"requires {', '.join(built.required_fields)}"
                )
            self._register(
                built.callback, verb_name, built.summary, built.args,
                pinned=pinned, mutating=mutating, long=long,
                exit_codes=exit_codes, output_schema=output_schema,
                input_json=True, input_schema=built.input_schema,
            )
            return fn

        return deco

    def _register(
        self,
        fn: Callable[..., Any],
        verb_name: str,
        summary: str,
        entries: list[dict[str, Any]],
        *,
        pinned: bool,
        mutating: bool,
        long: bool,
        exit_codes: Mapping[int, str] | None,
        output_schema: Any,
        input_json: bool = False,
        input_schema: dict[str, Any] | None = None,
    ) -> None:
        """Check a verb's declarations, record it for the manifest and hand `fn` to Typer.

        Shared by `command()` and `command_from_model()`, so both kinds of verb get the same
        health, exit-code and schema rules and the same Click wiring.
        """
        if verb_name == self.health:
            declarations.check_health_verb(verb_name, mutating, entries)
        codes = declarations.exit_codes(verb_name, exit_codes)
        out_schema = declarations.json_schema(verb_name, "output_schema", output_schema)
        self._verbs.append(
            Verb(
                verb_name, summary, entries, pinned, mutating,
                long=long, exit_codes=codes, input_json=input_json,
                input_schema=input_schema, output_schema=out_schema,
            )
        )

        @functools.wraps(fn)
        def invoke(*args: Any, **kwargs: Any) -> None:
            # Discard the verb's return value: under standalone_mode=False Click hands it
            # back to main(), which must only ever see Exit codes there.
            fn(*args, **kwargs)

        self._typer.command(name=verb_name)(invoke)

    def _check_verb_name(self, verb_name: str) -> None:
        """Registration-time guard: a bad name is a programmer error, raised at import."""
        if not _VERB_NAME.fullmatch(verb_name):
            raise ValueError(
                f"invalid verb name {verb_name!r}: use lowercase words joined by single "
                "hyphens, e.g. 'registry-lint'"
            )
        if verb_name in RESERVED_VERBS:
            raise ValueError(f"verb name {verb_name!r} is reserved by beheaxi")
        if any(v.name == verb_name for v in self._verbs):
            raise ValueError(f"verb {verb_name!r} is already registered")

    def status(self) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
            self._status_fn = fn
            return fn

        return deco

    # --- output helper (read by command bodies) -----------------------------
    def emit(self, data: Any) -> None:
        """Command output. In --json mode exactly one document may reach stdout per run.

        The guard is per `main()` run; it does not apply to direct calls of verb functions
        (e.g. in tests), where there is no run.

        Emitting and then raising stays legal (stdout = the result, stderr = the error):
        beherouter's `health --deep` reports which backend died exactly that way.
        """
        if self.ctx.json and self._in_run:
            if self._emitted:
                raise AxiError(
                    "emit() called more than once in --json mode",
                    detail="--json allows exactly one JSON document on stdout; "
                    "collect results and emit them once.",
                )
            self._emitted = True
        output.emit(data, self.ctx)

    # --- entrypoint ---------------------------------------------------------
    def main(self, argv: list[str] | None = None) -> int:
        raw = list(sys.argv[1:]) if argv is None else list(argv)
        self.ctx, rest = extract_global_flags(raw)
        self._emitted = False
        self._in_run = True
        try:
            if not rest:
                return self._run_dashboard()
            rv = self._typer(args=rest, standalone_mode=False)
            # Verbs run through a None-returning wrapper (`command`), so an int here can only
            # be Click handing back an Exit's code: `raise typer.Exit(3)` must exit 3.
            if isinstance(rv, int) and not isinstance(rv, bool):
                return rv
            return int(ExitCode.OK)
        except AxiError as e:
            output.render_error(e, self.ctx)
            return int(e.code)
        except _CLICK_EXCEPTIONS as e:  # usage errors: Click RE-RAISES these under
            # `format_message` is Click's API on every ClickException variant, but the
            # tuple above is built at runtime so mypy only knows these are BaseException.
            message = e.format_message()  # type: ignore[attr-defined]
            err = UsageError(message)  # standalone_mode=False (not as SystemExit)
            output.render_error(err, self.ctx)
            return int(err.code)  # USAGE == 2
        except _CLICK_ABORTS:
            aborted = AxiError("Aborted")
            output.render_error(aborted, self.ctx)
            return int(aborted.code)
        except _CLICK_EXITS as e:
            return int(e.exit_code)  # type: ignore[attr-defined]
        except SystemExit as e:  # --help / ctx.exit() / sys.exit() inside a verb
            return self._system_exit_code(e)
        except Exception as e:  # noqa: BLE001 - truly uncaught -> redacted internal (1)
            output.render_error(_internal_error(e), self.ctx)
            return int(ExitCode.INTERNAL)
        finally:
            self._in_run = False
            self._emitted = False

    def _system_exit_code(self, e: SystemExit) -> int:
        """Mirror the interpreter: None -> 0, an int -> itself, anything else is printed and
        exits 1 — `sys.exit("fatal")` must never report success."""
        if e.code is None:
            return int(ExitCode.OK)
        if isinstance(e.code, int):
            return int(e.code)
        if isinstance(e.code, str):
            failure = AxiError(e.code)  # author-written message
        elif isinstance(e.code, BaseException):
            failure = _internal_error(e.code)
        else:
            failure = AxiError(
                "Internal error", detail=f"{type(e.code).__name__} passed to sys.exit"
            )
        output.render_error(failure, self.ctx)
        return int(failure.code)

    def _run_dashboard(self) -> int:
        from . import dashboard

        dashboard.render(self, self.ctx)
        return int(ExitCode.OK)
