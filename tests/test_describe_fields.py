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
        when: dt.datetime = dt.datetime(2026, 1, 1),  # noqa: DTZ001 - unrepresentable on purpose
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


class Lvl(enum.IntEnum):
    LOW = 1
    HIGH = 2


def test_hidden_or_env_driven_defaults_are_omitted():
    app = BeheaxiApp(name="x", version="0", summary="x")

    @app.command()
    def run(
        hidden: Annotated[int, typer.Option(show_default=False)] = 1,
        custom: Annotated[int, typer.Option(show_default="computed")] = 2,
        env: Annotated[int, typer.Option(envvar="X_ENV")] = 3,
        old: int = typer.Option(4, "--old", show_default=False),
        plain: int = 5,
    ) -> None:
        """Run."""

    args = args_of(app, "run")
    for name in ("--hidden", "--custom", "--env", "--old"):
        assert "default" not in args[name], name
    assert args["--plain"]["default"] == 5


def test_enum_defaults_must_be_one_of_the_enum_values():
    app = BeheaxiApp(name="x", version="0", summary="x")

    @app.command()
    def run(
        raw: Lvl = 1,  # type: ignore[assignment]
        member: Lvl = Lvl.HIGH,
        strraw: Mode = "slow",  # type: ignore[assignment]
        bad: Lvl = 9,  # type: ignore[assignment]
    ) -> None:
        """Run."""

    args = args_of(app, "run")
    assert args["--raw"]["enum"] == ["1", "2"]
    assert args["--raw"]["default"] == "1"
    assert args["--member"]["default"] == "2"
    assert args["--strraw"]["default"] == "slow"
    assert "default" not in args["--bad"]
