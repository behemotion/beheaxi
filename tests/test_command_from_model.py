"""@app.command_from_model: registration, the manifest and a run through main()."""
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import BaseModel, ConfigDict, Field

from beheaxi.app import BeheaxiApp
from beheaxi.describe import build_manifest
from beheaxi.errors import ExitCode

SCHEMA = json.loads(Path("src/beheaxi/manifest_schema.json").read_text())


class Step(BaseModel):
    at: int


class RunInput(BaseModel):
    """Run a model."""

    target: str = Field(description="Model to run.")
    steps: int = 10
    param: dict[str, float] = {}
    plan: list[Step] = []


class Empty(BaseModel):
    verbose: bool = False


def make_app(**kwargs):
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.", **kwargs)

    @app.command_from_model(RunInput, pinned=True)
    def run(inp: RunInput) -> None:
        """Run it."""
        app.emit(inp.model_dump(mode="json"))

    return app


def verb(app, name="run"):
    return next(v for v in build_manifest(app)["verbs"] if v["name"] == name)


def test_the_manifest_entry_comes_from_the_model():
    manifest = build_manifest(make_app())
    jsonschema.validate(manifest, SCHEMA)
    assert verb(make_app()) == {
        "name": "run",
        "summary": "Run it.",
        "args": [
            {"name": "target", "type": "string", "required": True,
             "description": "Model to run."},
            {"name": "--steps", "type": "integer", "required": False, "default": 10},
            {"name": "--param", "type": "object", "required": False},
        ],
        "pinned": True,
        "mutating": False,
        "input_json": True,
        "input_schema": RunInput.model_json_schema(),
    }


def test_the_decorator_returns_the_handler_unchanged():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")

    def handler(inp):
        return "direct"

    assert app.command_from_model(Empty, name="probe")(handler) is handler
    assert handler(Empty()) == "direct"


def test_name_defaults_to_the_handler_name_with_hyphens():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")

    @app.command_from_model(Empty)
    def do_it(inp):
        pass

    @app.command_from_model(Empty, name="other")
    def ignored(inp):
        pass

    assert [v.name for v in app._verbs] == ["do-it", "other"]


def test_the_summary_falls_back_to_the_models_own_docstring():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")

    @app.command_from_model(RunInput)
    def run(inp):
        pass

    @app.command_from_model(Empty)
    def empty(inp):
        pass

    assert verb(app)["summary"] == "Run a model."
    assert verb(app, "empty")["summary"] == ""


def test_long_exit_codes_and_output_schema_work_as_in_command():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")

    @app.command_from_model(
        Empty, mutating=True, long=True, exit_codes={12: " diverged "}, output_schema=Step
    )
    def run(inp):
        pass

    entry = verb(app)
    assert entry["mutating"] is True and entry["long"] is True
    assert entry["exit_codes"] == [{"code": 12, "meaning": "diverged"}]
    assert entry["output_schema"] == Step.model_json_schema()
    assert list(entry) == [
        "name", "summary", "args", "pinned", "mutating", "long", "exit_codes",
        "input_json", "input_schema", "output_schema",
    ]


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"name": "Bad_Name"}, "invalid verb name"),
        ({"name": "describe"}, "reserved"),
        ({"name": "probe", "exit_codes": {3: "x"}}, "exit code 3"),
        ({"name": "probe", "output_schema": {"type": 5}},
         "output_schema is not a valid JSON Schema"),
    ],
)
def test_everything_command_refuses_is_refused(kwargs, match):
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")
    with pytest.raises(ValueError, match=match):
        app.command_from_model(Empty, **kwargs)(lambda inp: None)
    assert app._verbs == []


def test_a_duplicate_verb_name_is_refused_across_both_decorators():
    app = make_app()
    with pytest.raises(ValueError, match="already registered"):
        app.command_from_model(Empty, name="run")(lambda inp: None)
    with pytest.raises(ValueError, match="already registered"):
        app.command(name="run")(lambda: None)


def test_model_refusals_surface_at_registration_and_register_nothing():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")
    with pytest.raises(ValueError, match="verb 'probe'.*BaseModel"):
        app.command_from_model(dict, name="probe")(lambda inp: None)
    with pytest.raises(ValueError, match="verb 'probe': the handler must take exactly one"):
        app.command_from_model(Empty, name="probe")(lambda: None)
    assert app._verbs == []
    assert app.main(["probe"]) == ExitCode.USAGE  # nothing reached Typer either


def test_a_model_whose_schema_cannot_be_generated_is_refused_with_a_value_error():
    class Opaque:
        pass

    class Holder(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        thing: Opaque | None = None

    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.")
    with pytest.raises(ValueError, match="verb 'probe': input_schema could not be generated"):
        app.command_from_model(Holder, name="probe")(lambda inp: None)
    assert app._verbs == []


def test_a_model_verb_can_be_the_health_verb():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.", health="health")

    @app.command_from_model(Empty)
    def health(inp):
        app.emit({"ok": True})

    assert build_manifest(app)["health"] == "health"


def test_a_health_verb_must_not_be_mutating():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.", health="health")
    with pytest.raises(ValueError, match="health verb 'health' must not be mutating"):
        app.command_from_model(Empty, name="health", mutating=True)(lambda inp: None)


def test_a_health_verb_must_not_need_a_positional():
    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.", health="health")
    with pytest.raises(ValueError, match="health verb 'health' must take no required"):
        app.command_from_model(RunInput, name="health")(lambda inp: None)


def test_a_health_verb_must_not_need_a_json_only_field():
    class NeedsPlan(BaseModel):
        plan: list[Step]  # required, and no flag form: `args` alone would not show it

    app = BeheaxiApp(name="demo", version="0.0.1", summary="Demo tool.", health="health")
    with pytest.raises(ValueError, match="health verb 'health'.*requires plan"):
        app.command_from_model(NeedsPlan, name="health")(lambda inp: None)
    assert app._verbs == []


def test_flags_and_json_reach_the_handler_through_main(capsys):
    app = make_app()
    assert app.main(["run", "m1", "--steps", "3", "--param", "k=1.5", "--json"]) == 0
    by_flags = capsys.readouterr().out
    text = '{"target": "m1", "steps": 3, "param": {"k": 1.5}}'
    assert app.main(["run", "--input-json", text, "--json"]) == 0
    assert capsys.readouterr().out == by_flags
    assert json.loads(by_flags) == {
        "target": "m1", "steps": 3, "param": {"k": 1.5}, "plan": [],
    }


def test_invalid_input_is_a_usage_envelope_on_stderr(capsys):
    code = make_app().main(["run", "--input-json", '{"steps": "x"}', "--json"])
    captured = capsys.readouterr()
    assert code == ExitCode.USAGE and captured.out == ""
    error = json.loads(captured.err)["error"]
    assert list(error) == ["type", "title", "detail", "code"]
    assert error["type"] == "usage" and error["title"] == "invalid input"
    assert error["detail"].splitlines()[0] == "target: Field required"


def test_help_exits_zero_and_shows_the_summary(capsys):
    assert make_app().main(["run", "--help"]) == 0
    text = capsys.readouterr().out
    assert "Run it." in text and "--input-json" in text and "KEY=VALUE" in text


def test_a_click_usage_error_is_still_exit_2(capsys):
    assert make_app().main(["run", "m1", "--steps", "many", "--json"]) == ExitCode.USAGE
    assert json.loads(capsys.readouterr().err)["error"]["type"] == "usage"


def test_plain_and_model_verbs_share_one_app(capsys):
    app = make_app()

    @app.command()
    def greet(who: str):
        """Greet someone."""
        app.emit({"hello": who})

    assert app.main(["greet", "world", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"hello": "world"}
    assert "input_json" not in verb(app, "greet")
