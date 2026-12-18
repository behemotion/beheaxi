"""The function Typer calls for a model verb: flags or JSON -> validated model -> handler."""
import enum
import io
import json
from typing import Literal

import pytest
from pydantic import BaseModel, Field

from beheaxi import models
from beheaxi.errors import ExitCode, UsageError
from beheaxi.models import classify, make_callback, parameters


class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


class Step(BaseModel):
    at: int


class RunInput(BaseModel):
    target: str
    mode: Mode = Mode.FAST
    steps: int = Field(default=10, ge=1)
    dry_run: bool = False
    level: Literal["low", "high"] = "low"
    tag: list[str] = Field(default_factory=lambda: ["default-tag"])
    label: set[str] = set()
    param: dict[str, float] = {}
    plan: list[Step] = []


def run(model=RunInput, **given):
    """Call the callback the way Typer does: every parameter present, None when not given."""
    specs = classify("run", model)
    params = parameters(specs)
    seen = []
    callback = make_callback(model, specs, params, seen.append)
    callback(**{**{p.name: None for p in params}, **given})
    return seen[0]


def usage(**given):
    with pytest.raises(UsageError) as caught:
        run(**given)
    assert caught.value.code == ExitCode.USAGE
    return caught.value


class FakeStdin(io.TextIOWrapper):
    """A stdin with a real .buffer; `tty` makes it claim to be a terminal."""

    def __init__(self, data: bytes, tty: bool = False):
        super().__init__(io.BytesIO(data), encoding="utf-8")
        self._tty = tty

    def isatty(self):
        return self._tty


def test_the_callback_carries_the_generated_signature():
    import inspect

    specs = classify("run", RunInput)
    params = parameters(specs)

    def handler(inp):
        """Run it."""

    callback = make_callback(RunInput, specs, params, handler)
    assert list(inspect.signature(callback).parameters) == [p.name for p in params]
    assert callback.__annotations__ == {p.name: p.annotation for p in params}
    assert callback.__name__ == "handler" and callback.__doc__ == "Run it."


def test_flag_mode_validates_only_what_was_given():
    inp = run(target="m1")
    assert inp == RunInput(target="m1")
    assert inp.tag == ["default-tag"]  # default_factory applied, not overwritten by None
    assert inp.model_fields_set == {"target"}


def test_flag_values_are_converted_by_the_model():
    level = next(s for s in classify("run", RunInput) if s.name == "level").cli_type
    inp = run(
        target="m1", mode=Mode.SLOW, steps=3, dry_run=False, level=level("high"),
        tag=("a", "b"), label=["x", "x"], param=[" k = 1.5 ", "j=2"],
    )
    assert inp == RunInput(
        target="m1", mode=Mode.SLOW, steps=3, dry_run=False, level="high",
        tag=["a", "b"], label={"x"}, param={"k": 1.5, "j": 2.0},
    )
    assert "dry_run" in inp.model_fields_set  # an explicit --no-dry-run counts as given


def test_an_empty_repeatable_option_counts_as_not_given():
    assert run(target="m1", tag=[], param=()).tag == ["default-tag"]


def test_a_value_may_contain_equals_signs():
    class M(BaseModel):
        env: dict[str, str] = {}

    assert run(M, env=["URL=a=b"]).env == {"URL": "a=b"}


@pytest.mark.parametrize(
    ("items", "detail"),
    [(["novalue"], "no '='"), (["=1"], "empty key"), ([" =1"], "empty key")],
)
def test_a_malformed_key_value_names_the_option(items, detail):
    error = usage(target="m1", param=items)
    assert error.title == "--param takes KEY=VALUE" and detail in error.detail


def test_a_key_given_twice_is_refused():
    error = usage(target="m1", param=["k=1", "k =2"])
    assert error.title == "--param was given the same key twice"
    assert "'k'" in error.detail


def test_json_mode_gives_the_same_instance_as_flags():
    by_flags = run(target="m1", steps=3, tag=["a"], param=["k=1.5"])
    by_json = run(input_json='{"target": "m1", "steps": 3, "tag": ["a"], "param": {"k": 1.5}}')
    assert by_json == by_flags
    assert by_json.model_fields_set == by_flags.model_fields_set


def test_json_reaches_fields_that_have_no_flag():
    inp = run(input_json='{"target": "m1", "plan": [{"at": 1}]}')
    assert inp.plan == [Step(at=1)]


@pytest.mark.parametrize(
    "given",
    [{"target": "m1"}, {"steps": 3}, {"dry_run": False}, {"tag": ["a"]}, {"param": ["k=1"]}],
)
def test_json_with_any_field_parameter_is_refused(given):
    error = usage(input_json='{"target": "m1"}', **given)
    assert error.title == "--input-json cannot be combined with field options or arguments"
    assert next(iter(given)) in error.detail


def test_malformed_json_is_a_usage_error_that_does_not_echo_the_text():
    error = usage(input_json='{"target": "s3cret-value"')
    assert error.title == "--input-json is not valid JSON"
    assert "line 1" in error.detail and "s3cret" not in error.detail


@pytest.mark.parametrize(
    ("text", "kind"),
    [("[1]", "array"), ('"x"', "string"), ("3", "number"), ("true", "boolean"),
     ("null", "null")],
)
def test_json_that_is_not_an_object_is_refused(text, kind):
    error = usage(input_json=text)
    assert error.title == "--input-json must be a JSON object"
    assert error.detail == f"got a JSON {kind}"


def test_json_nested_too_deeply_is_a_usage_error():
    assert usage(input_json="[" * 200_000).title in (
        "--input-json is nested too deeply",
        "--input-json is not valid JSON",  # a parser that does not recurse reports EOF
    )


def test_a_number_too_large_to_parse_is_a_usage_error():
    error = usage(input_json='{"target": ' + "1" * 5000 + "}")
    assert error.title == "--input-json is not valid JSON"
    assert error.detail == "a number is too large to read"


def test_stdin_carries_the_json(monkeypatch):
    monkeypatch.setattr("sys.stdin", FakeStdin(b'{"target": "m\xc3\xa9"}'))
    assert run(input_json="-").target == "mé"


def test_a_terminal_on_stdin_is_refused(monkeypatch):
    monkeypatch.setattr("sys.stdin", FakeStdin(b"", tty=True))
    assert "stdin is a terminal" in usage(input_json="-").title


def test_a_missing_stdin_is_refused(monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    assert usage(input_json="-").title == "--input-json - cannot read stdin"


def test_a_closed_stdin_is_refused(monkeypatch):
    closed = FakeStdin(b"{}")
    closed.close()
    monkeypatch.setattr("sys.stdin", closed)
    assert usage(input_json="-").title == "--input-json - cannot read stdin"


def test_a_text_only_stdin_carries_the_json(monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO('{"target": "m1"}'))  # no .buffer
    assert run(input_json="-").target == "m1"


def test_a_utf8_bom_on_stdin_is_tolerated(monkeypatch):
    monkeypatch.setattr("sys.stdin", FakeStdin(b'\xef\xbb\xbf{"target": "m1"}'))
    assert run(input_json="-").target == "m1"


def test_oversize_stdin_is_refused(monkeypatch):
    monkeypatch.setattr(models, "MAX_STDIN_BYTES", 8)
    monkeypatch.setattr("sys.stdin", FakeStdin(b'{"target": "m1"}'))
    assert usage(input_json="-").title == "--input-json - input is too large"


def test_stdin_at_exactly_the_cap_is_accepted(monkeypatch):
    data = b'{"target": "m1"}'
    monkeypatch.setattr(models, "MAX_STDIN_BYTES", len(data))
    monkeypatch.setattr("sys.stdin", FakeStdin(data))
    assert run(input_json="-").target == "m1"


def test_the_cap_is_16_mib():
    assert models.MAX_STDIN_BYTES == 16 * 1024 * 1024


def test_stdin_that_is_not_utf8_is_refused(monkeypatch):
    monkeypatch.setattr("sys.stdin", FakeStdin(b'{"target": "\xff"}'))
    assert usage(input_json="-").title == "--input-json - input is not valid UTF-8"


def test_a_validation_error_names_field_paths_and_echoes_no_values():
    error = usage(input_json=json.dumps(
        {"target": "m1", "steps": "s3cret-steps", "plan": [{"at": "s3cret-at"}]}
    ))
    assert error.title == "invalid input"
    lines = error.detail.splitlines()
    assert lines[0].startswith("steps: ")
    assert lines[1].startswith("plan.0.at: ")
    assert "s3cret" not in error.detail and "pydantic.dev" not in error.detail


def test_a_key_in_the_field_path_cannot_break_the_line_format():
    error = usage(input_json=json.dumps(
        {"target": "m1", "param": {"a\nb": "x", "k" * 500: "x"}}
    ))
    lines = error.detail.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("param.'a\\nb': ")
    assert lines[1].startswith("param." + "k" * 64 + "…: ")


def test_a_constraint_from_the_model_is_enforced_in_flag_mode():
    assert usage(target="m1", steps=0).detail.startswith("steps: ")


def test_a_missing_required_field_is_named():
    assert usage(steps=3).detail == "target: Field required"


def test_validation_detail_is_capped_at_ten_lines():
    class Many(BaseModel):
        items: list[int] = []

    with pytest.raises(UsageError) as caught:
        run(Many, input_json=json.dumps({"items": ["x"] * 13}))
    lines = caught.value.detail.splitlines()
    assert len(lines) == 11
    assert lines[9].startswith("items.9: ") and lines[10] == "… and 3 more"


def test_exactly_ten_errors_have_no_more_line():
    class Many(BaseModel):
        items: list[int] = []

    with pytest.raises(UsageError) as caught:
        run(Many, input_json=json.dumps({"items": ["x"] * 10}))
    assert len(caught.value.detail.splitlines()) == 10


def test_a_validation_error_raised_by_the_handler_is_not_a_usage_error():
    from pydantic import ValidationError

    specs = classify("run", RunInput)
    params = parameters(specs)

    def handler(inp):
        Step.model_validate({"at": "x"})

    callback = make_callback(RunInput, specs, params, handler)
    with pytest.raises(ValidationError):
        callback(**{**{p.name: None for p in params}, "target": "m1"})
