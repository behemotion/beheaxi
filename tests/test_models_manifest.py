"""Manifest args of a model verb: arg_entry on the generated signature, then corrected."""
import enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from beheaxi.models import classify, manifest_args, parameters


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


class Step(BaseModel):
    at: int


def args_of(model):
    specs = classify("verb", model)
    return {a["name"]: a for a in manifest_args(specs, parameters(specs))}


def test_every_row_of_the_mapping_table():
    class RunInput(BaseModel):
        target: str = Field(description="Model to run.\nSecond line is dropped.")
        mode: Mode
        steps: int = Field(default=10, ge=1, description="How   many steps.")
        scale: float | None = None
        out_dir: Path = Path("out")
        dry_run: bool = False
        level: Literal["low", "high"] = "low"
        tag: list[str] = Field(default_factory=list)
        seed: tuple[int, ...] = (1, 2)
        label: set[str] = {"b", "a"}
        param: dict[str, float] = Field(default_factory=dict, description="Override.")
        plan: list[Step] = []

    specs = classify("verb", RunInput)
    assert manifest_args(specs, parameters(specs)) == [
        {"name": "target", "type": "string", "required": True,
         "description": "Model to run."},
        {"name": "mode", "type": "string", "required": True, "enum": ["fast", "slow"]},
        {"name": "--steps", "type": "integer", "required": False,
         "description": "How many steps.", "default": 10},
        {"name": "--scale", "type": "number", "required": False},
        {"name": "--out-dir", "type": "string", "required": False, "default": "out"},
        {"name": "--dry-run", "type": "boolean", "required": False, "default": False},
        {"name": "--level", "type": "string", "required": False,
         "enum": ["low", "high"], "default": "low"},
        {"name": "--tag", "type": "array", "required": False},
        {"name": "--seed", "type": "array", "required": False, "default": [1, 2]},
        {"name": "--label", "type": "array", "required": False, "default": ["a", "b"]},
        {"name": "--param", "type": "object", "required": False, "description": "Override."},
    ]


def test_input_json_and_json_only_fields_are_not_args():
    class M(BaseModel):
        name: str
        plan: list[Step]

    assert list(args_of(M)) == ["name"]


def test_an_enum_default_is_one_of_the_enum_values():
    class M(BaseModel):
        mode: Mode = Mode.SLOW

    assert args_of(M)["--mode"] == {
        "name": "--mode", "type": "string", "required": False,
        "enum": ["fast", "slow"], "default": "slow",
    }


def test_a_default_outside_the_enum_is_omitted():
    class M(BaseModel):
        level: Literal["low", "high"] = "medium"  # pydantic does not validate defaults

    assert "default" not in args_of(M)["--level"]


def test_defaults_the_manifest_cannot_carry_are_omitted():
    class M(BaseModel):
        ratio: float = float("inf")
        pairs: dict[str, str] = {"a": "b"}
        made: list[str] = Field(default_factory=lambda: ["x"])
        maybe: int | None = None

    args = args_of(M)
    assert all("default" not in args[name] for name in ("--ratio", "--pairs", "--made",
                                                        "--maybe"))


def test_a_true_bool_default_is_carried():
    class M(BaseModel):
        cache: bool = True

    assert args_of(M)["--cache"]["default"] is True


def test_arg_keys_keep_the_manifest_order():
    class M(BaseModel):
        level: Literal["low", "high"] = Field(default="low", description="How hard.")

    (entry,) = args_of(M).values()
    assert list(entry) == ["name", "type", "required", "enum", "description", "default"]
