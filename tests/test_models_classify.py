"""How a model field reaches the command line, and what registration refuses."""
import enum
from pathlib import Path
from typing import Annotated, Literal

import pytest
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, RootModel, StrictInt

from beheaxi.models import check_handler, classify, summary_of


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Step(BaseModel):
    at: int


def shape(annotation, *default):
    """(kind, positional) of a one-field model; pass a default to make the field optional."""
    namespace = {"__annotations__": {"x": annotation}}
    if default:
        namespace["x"] = default[0]
    model = type("M", (BaseModel,), namespace)
    (spec,) = classify("verb", model)
    return spec.kind, spec.positional


@pytest.mark.parametrize("annotation", [str, int, float, Path, int | None])
def test_a_required_scalar_is_a_positional(annotation):
    assert shape(annotation) == ("scalar", True)


@pytest.mark.parametrize(
    ("annotation", "default"),
    [(str, "a"), (int, 1), (float, 1.5), (Path, Path(".")), (int | None, None)],
)
def test_an_optional_scalar_is_an_option(annotation, default):
    assert shape(annotation, default) == ("scalar", False)


def test_an_optional_bool_is_a_flag_pair():
    (spec,) = classify("verb", type("M", (BaseModel,), {
        "__annotations__": {"dry_run": bool}, "dry_run": False}))
    assert (spec.kind, spec.positional) == ("bool", False)
    assert spec.flags == ("--dry-run", "--no-dry-run")


@pytest.mark.parametrize("annotation", [Mode, Literal["low", "high"]])
def test_a_str_choice_is_positional_when_required_and_an_option_otherwise(annotation):
    assert shape(annotation) == ("choice", True)
    assert shape(annotation | None, None) == ("choice", False)


def test_a_literal_reaches_typer_as_a_generated_str_enum():
    model = type("M", (BaseModel,), {"__annotations__": {"x": Literal["low", "high-er"]}})
    (spec,) = classify("verb", model)
    assert issubclass(spec.cli_type, enum.Enum)
    assert [member.value for member in spec.cli_type] == ["low", "high-er"]


@pytest.mark.parametrize(
    ("annotation", "cli_type"),
    [(list[str], list[str]), (tuple[int, ...], list[int]), (set[Path], list[Path])],
)
def test_an_optional_collection_of_scalars_is_a_repeatable_option(annotation, cli_type):
    model = type("M", (BaseModel,), {"__annotations__": {"x": annotation}, "x": annotation()})
    (spec,) = classify("verb", model)
    assert (spec.kind, spec.positional, spec.cli_type) == ("list", False, cli_type)


def test_an_optional_dict_of_scalars_is_a_key_value_option():
    model = type("M", (BaseModel,), {"__annotations__": {"x": dict[str, float]}, "x": {}})
    (spec,) = classify("verb", model)
    assert (spec.kind, spec.positional, spec.cli_type) == ("pairs", False, list[str])


@pytest.mark.parametrize(
    ("annotation", "default"),
    [
        (Step, ()),  # a nested model
        (list[Step], ([],)),
        (dict[str, list[int]], ({},)),
        (dict[int, str], ({},)),
        (int | str, (0,)),  # a union other than X | None
        (Level, ()),  # a non-str Enum
        (Literal[1, 2], (1,)),
        (Literal["a", 1], ("a",)),
        (bool, ()),  # a required bool
        (list[str], ()),  # a required collection
        (dict[str, str], ()),
        (list[bool], ([],)),
        (tuple[int, int], ((1, 2),)),
        (frozenset[str], (frozenset(),)),
    ],
)
def test_everything_else_is_json_only(annotation, default):
    kind, positional = shape(annotation, *default)
    assert (kind, positional) == ("json_only", False)


def test_fields_keep_declaration_order():
    class M(BaseModel):
        b: str
        a: int = 1
        c: Step

    assert [s.name for s in classify("verb", M)] == ["b", "a", "c"]


def test_a_class_that_is_not_a_model_is_refused():
    with pytest.raises(ValueError, match="verb 'verb'.*BaseModel"):
        classify("verb", dict)
    with pytest.raises(ValueError, match="BaseModel"):
        classify("verb", Step(at=1))  # an instance, not the class


def test_a_root_model_is_refused():
    with pytest.raises(ValueError, match="verb 'verb': model 'Numbers' is a RootModel"):
        classify("verb", RootModel[list[int]].__class__("Numbers", (RootModel[list[int]],), {}))


@pytest.mark.parametrize(
    "field",
    [
        Field(alias="other"),
        Field(validation_alias="other"),
        Field(validation_alias=AliasChoices("x", "other")),
    ],
)
def test_an_alias_is_refused(field):
    model = type("M", (BaseModel,), {"__annotations__": {"x": str}, "x": field})
    with pytest.raises(ValueError, match="verb 'verb': field 'x' has an alias"):
        classify("verb", model)


def test_an_alias_generator_is_refused():
    class M(BaseModel):
        model_config = ConfigDict(alias_generator=str.upper)
        some_field: str

    with pytest.raises(ValueError, match="field 'some_field' has an alias"):
        classify("verb", M)


def test_an_alias_equal_to_the_field_name_is_allowed():
    class M(BaseModel):
        x: str = Field(alias="x")

    assert [s.name for s in classify("verb", M)] == ["x"]


@pytest.mark.filterwarnings("ignore:Field name .json. in .M. shadows:UserWarning")
@pytest.mark.parametrize("name", ["input_json", "json", "quiet", "no_color", "help"])
def test_a_field_named_like_a_global_flag_is_refused(name):
    model = type("M", (BaseModel,), {"__annotations__": {name: str}})
    with pytest.raises(ValueError, match=f"verb 'verb': field '{name}' cannot be given"):
        classify("verb", model)


def test_a_bool_field_named_color_is_refused_but_a_str_one_is_not():
    refused = type("M", (BaseModel,), {"__annotations__": {"color": bool}, "color": True})
    with pytest.raises(ValueError, match="field 'color' cannot be given"):
        classify("verb", refused)
    allowed = type("M", (BaseModel,), {"__annotations__": {"color": str}})
    assert classify("verb", allowed)[0].kind == "scalar"


def test_a_strict_model_is_refused():
    class M(BaseModel):
        model_config = ConfigDict(strict=True)
        x: int

    with pytest.raises(ValueError, match="verb 'verb': model 'M' is strict"):
        classify("verb", M)


@pytest.mark.parametrize("annotation", [Annotated[int, Field(strict=True)], StrictInt])
def test_a_strict_field_is_refused(annotation):
    model = type("M", (BaseModel,), {"__annotations__": {"x": annotation}})
    with pytest.raises(ValueError, match="verb 'verb': field 'x' is strict"):
        classify("verb", model)


def test_two_fields_producing_the_same_option_are_refused():
    class M(BaseModel):
        cache: bool = True  # --cache/--no-cache
        no_cache: str = ""  # --no-cache

    with pytest.raises(ValueError, match="field 'no_cache' and field 'cache'.*--no-cache"):
        classify("verb", M)


def test_the_handler_must_take_exactly_one_positional_parameter():
    check_handler("verb", lambda inp: None)
    for bad in (lambda: None, lambda a, b: None, lambda *, inp: None, lambda *args: None):
        with pytest.raises(ValueError, match="verb 'verb': the handler must take exactly one"):
            check_handler("verb", bad)


def test_the_summary_is_the_handler_docstring_first_line():
    def handler(inp):
        """Run it.

        More text.
        """

    class M(BaseModel):
        """The model's docstring."""

    assert summary_of(handler, M) == "Run it."


def test_the_summary_falls_back_to_the_models_own_docstring_only():
    def handler(inp):
        pass

    class Base(BaseModel):
        """Base docstring.

        More text.
        """

    class Child(Base):
        pass

    assert summary_of(handler, Base) == "Base docstring."
    assert summary_of(handler, Child) == ""  # not inherited
