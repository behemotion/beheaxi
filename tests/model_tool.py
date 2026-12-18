"""A tool registered only through command_from_model, run as a subprocess by tests.

Not collected by pytest (filename is not test_*). `RunInput` has one field for every row of
the spec's mapping table.
"""
import enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from beheaxi.app import BeheaxiApp
from beheaxi.dashboard import Status

app = BeheaxiApp(name="modeltool", version="0.0.1", summary="Model-verb test tool.")


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


class Step(BaseModel):
    at: int
    note: str = ""


class RunInput(BaseModel):
    """Run a model."""

    target: str = Field(description="Model to run.\nSecond line is dropped.")
    mode: Mode
    steps: int = Field(default=10, ge=1, description="How   many steps.")
    scale: float | None = None
    out_dir: Path = Path("out")
    dry_run: bool = False
    level: Literal["low", "high"] = "low"
    tag: list[str] = Field(default_factory=list)
    seed: tuple[int, ...] = (1, 2)
    label: set[str] = set()
    param: dict[str, float] = Field(default_factory=dict, description="Parameter override.")
    plan: list[Step] = []
    extra: dict[str, list[int]] = {}
    either: int | str = 0
    weight: Literal[1, 2] = 1


class PlanInput(BaseModel):
    name: str
    steps: list[Step]


@app.command_from_model(RunInput, pinned=True)
def run(inp: RunInput) -> None:
    app.emit(inp.model_dump(mode="json"))


@app.command_from_model(PlanInput, name="plan-apply", mutating=True)
def plan_apply(inp: PlanInput) -> None:
    """Apply a plan (its steps are reachable only through --input-json)."""
    app.emit(inp.model_dump(mode="json"))


@app.command_from_model(RunInput, name="self-check")
def self_check(inp: RunInput) -> None:
    """Raise a ValidationError from inside the handler."""
    Step.model_validate({"at": "not a number"})


@app.status()
def status() -> Status:
    return Status(state={"ready": True}, suggest=["modeltool run <target> <mode>"])


if __name__ == "__main__":
    raise SystemExit(app.main())
