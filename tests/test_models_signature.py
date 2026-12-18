"""The generated Typer signature: what Click parses for a model verb."""
import enum
import inspect
from pathlib import Path
from typing import Literal

import pytest
import typer
from pydantic import BaseModel, Field

from beheaxi.models import INPUT_JSON, classify, parameters


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


class Step(BaseModel):
    at: int


class RunInput(BaseModel):
    target: str = Field(description="Model to run.")
    mode: Mode
    steps: int = Field(default=10, description="How many steps.")
    out_dir: Path = Path("out")
    dry_run: bool = False
    level: Literal["low", "high"] = "low"
    tag: list[str] = []
    param: dict[str, float] = {}
    plan: list[Step] = []


PARAMS = parameters(classify("run", RunInput))


def parse(argv):
    """Run argv through a real Typer command carrying the generated signature."""
    seen = {}

    def callback(**values):
        seen.update(values)

    callback.__signature__ = inspect.Signature(PARAMS)
    callback.__annotations__ = {p.name: p.annotation for p in PARAMS}
    cli = typer.Typer(add_completion=False, rich_markup_mode=None)
    cli.callback()(lambda: None)
    cli.command(name="run")(callback)
    cli(args=["run", *argv], standalone_mode=False)
    return seen


def test_one_parameter_per_flaggable_field_then_input_json():
    assert [p.name for p in PARAMS] == [
        "target", "mode", "steps", "out_dir", "dry_run", "level", "tag", "param", INPUT_JSON,
    ]
    assert all(p.default is None for p in PARAMS)
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in PARAMS)


def test_nothing_given_parses_with_every_value_absent():
    seen = parse([])
    assert seen.pop("tag") in (None, [], ())  # Typer versions differ for repeatable options
    assert seen.pop("param") in (None, [], ())
    assert seen == dict.fromkeys(
        ["target", "mode", "steps", "out_dir", "dry_run", "level", INPUT_JSON]
    )


def test_given_values_arrive_typed():
    seen = parse([
        "m1", "slow", "--steps", "3", "--out-dir", "o", "--no-dry-run", "--level", "high",
        "--tag", "a", "--tag", "b", "--param", "k=1", "--param", "j=2",
    ])
    assert seen["target"] == "m1"
    assert seen["mode"] is Mode.SLOW
    assert seen["steps"] == 3
    assert seen["out_dir"] == Path("o")
    assert seen["dry_run"] is False
    assert seen["level"].value == "high"
    assert list(seen["tag"]) == ["a", "b"]
    assert list(seen["param"]) == ["k=1", "j=2"]
    assert seen[INPUT_JSON] is None


def test_input_json_alone_parses_without_the_positionals():
    seen = parse(["--input-json", '{"target": "m1"}'])
    assert seen[INPUT_JSON] == '{"target": "m1"}'
    assert seen["target"] is None and seen["mode"] is None


def test_a_bad_choice_is_a_click_usage_error():
    with pytest.raises(Exception) as caught:  # Click's class moves with Typer
        parse(["m1", "medium"])
    assert "medium" in str(caught.value.format_message())


def test_help_shows_descriptions_and_model_defaults(capsys):
    parse(["--help"])  # under standalone_mode=False Click prints the help and returns
    text = capsys.readouterr().out
    assert "How many steps." in text  # Typer 0.16 prints no help for positionals
    assert "--input-json" in text
    assert "KEY=VALUE" in text
    assert "--dry-run / --no-dry-run" in text
    for shown in ("default: (10)", "default: (low)", "default: (out)", "default: (false)"):
        assert shown in text
