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
