"""tests/model_tool.py end to end, as a subprocess: the surface beherouter uses."""
import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from beheaxi.conformance.runner import run_conformance

TOOL = [sys.executable, "tests/model_tool.py"]
SCHEMA = json.loads(Path("src/beheaxi/manifest_schema.json").read_text())

FLAGS = [
    "m1", "slow", "--steps", "3", "--scale", "0.5", "--out-dir", "o", "--dry-run",
    "--level", "high", "--tag", "a", "--tag", "b", "--seed", "7", "--label", "x",
    "--param", "rate=1.5", "--param", "cap=2",
]
OBJECT = {
    "target": "m1", "mode": "slow", "steps": 3, "scale": 0.5, "out_dir": "o",
    "dry_run": True, "level": "high", "tag": ["a", "b"], "seed": [7], "label": ["x"],
    "param": {"rate": 1.5, "cap": 2},
}
RESULT = {
    **OBJECT, "param": {"rate": 1.5, "cap": 2.0}, "plan": [], "extra": {}, "either": 0,
    "weight": 1,
}


def tool(*args, stdin=None):
    """(exit code, stdout, stderr). stdin=None gives the child an empty, non-TTY stdin."""
    done = subprocess.run(
        [*TOOL, *args], input=b"" if stdin is None else stdin, capture_output=True,
        timeout=30, check=False,
    )
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def usage_error(*args, stdin=None):
    """Assert exit 2, an empty stdout and one usage envelope on stderr; return the error."""
    code, out, err = tool(*args, "--json", stdin=stdin)
    assert (code, out) == (2, ""), err
    error = json.loads(err)["error"]
    assert error["type"] == "usage" and error["code"] == 2
    return error


def manifest():
    code, out, _ = tool("describe", "--json")
    assert code == 0
    return json.loads(out)


def test_the_manifest_validates_and_matches_the_mapping_table():
    found = manifest()
    jsonschema.validate(found, SCHEMA)
    run = found["verbs"][0]
    assert run["name"] == "run" and run["summary"] == "Run a model."
    assert run["args"] == [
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
        {"name": "--label", "type": "array", "required": False, "default": []},
        {"name": "--param", "type": "object", "required": False,
         "description": "Parameter override."},
    ]


def test_input_json_and_input_schema_come_from_the_model():
    sys.path.insert(0, "tests")
    try:
        from model_tool import PlanInput, RunInput
    finally:
        sys.path.remove("tests")
    run, plan_apply, _ = manifest()["verbs"]
    assert run["input_json"] is True and plan_apply["input_json"] is True
    assert run["input_schema"] == RunInput.model_json_schema()
    assert plan_apply["input_schema"] == PlanInput.model_json_schema()
    assert set(RunInput.model_json_schema()["properties"]) > {"plan", "extra", "either"}


def test_the_tool_passes_conformance():
    report = run_conformance(TOOL)
    assert report.ok, report.failures
    assert len(report.checks) == 7


def test_flags_json_text_and_stdin_give_the_same_output():
    text = json.dumps(OBJECT)
    by_flags = tool("run", *FLAGS, "--json")
    by_text = tool("run", "--input-json", text, "--json")
    by_stdin = tool("run", "--input-json", "-", "--json", stdin=text.encode())
    assert by_flags[0] == 0, by_flags[2]
    assert by_flags == by_text == by_stdin
    assert json.loads(by_flags[1]) == RESULT


def test_defaults_apply_when_only_the_positionals_are_given():
    code, out, _ = tool("run", "m1", "fast", "--json")
    assert code == 0
    assert json.loads(out) == {
        "target": "m1", "mode": "fast", "steps": 10, "scale": None, "out_dir": "out",
        "dry_run": False, "level": "low", "tag": [], "seed": [1, 2], "label": [],
        "param": {}, "plan": [], "extra": {}, "either": 0, "weight": 1,
    }


def test_json_reaches_the_fields_that_have_no_flag():
    text = json.dumps({"target": "m1", "mode": "fast", "plan": [{"at": 1}],
                       "extra": {"a": [1]}, "either": "x", "weight": 2})
    code, out, _ = tool("run", "--input-json", text, "--json")
    found = json.loads(out)
    assert code == 0
    assert found["plan"] == [{"at": 1, "note": ""}] and found["extra"] == {"a": [1]}
    assert found["either"] == "x" and found["weight"] == 2


def test_help_lists_the_generated_options():
    code, out, _ = tool("run", "--help")
    assert code == 0
    for text in ("--steps", "--dry-run", "--no-dry-run", "--param", "KEY=VALUE",
                 "--input-json", "Parameter override."):  # no positional help on Typer 0.16
        assert text in out


def test_an_invalid_value_names_the_field_path():
    error = usage_error("run", "m1", "fast", "--steps", "0")
    assert error["title"] == "invalid input"
    assert error["detail"].startswith("steps: ")


def test_an_invalid_nested_value_names_the_whole_path_and_echoes_nothing():
    text = json.dumps({"target": "m1", "mode": "fast", "plan": [{"at": "s3cret"}]})
    error = usage_error("run", "--input-json", text)
    assert error["detail"].startswith("plan.0.at: ") and "s3cret" not in error["detail"]


def test_json_plus_a_flag_is_refused():
    error = usage_error("run", "--input-json", json.dumps(OBJECT), "--steps", "3")
    assert error["title"] == "--input-json cannot be combined with field options or arguments"


def test_json_plus_a_positional_is_refused():
    error = usage_error("run", "m1", "--input-json", json.dumps(OBJECT))
    assert "cannot be combined" in error["title"]


def test_json_that_is_not_an_object_is_refused():
    assert usage_error("run", "--input-json", "[1, 2]")["title"] == (
        "--input-json must be a JSON object"
    )


def test_malformed_json_is_refused():
    assert usage_error("run", "--input-json", "{nope")["title"] == (
        "--input-json is not valid JSON"
    )


def test_oversize_stdin_is_refused():
    big = b'{"target": "' + b"a" * (16 * 1024 * 1024) + b'"}'
    assert usage_error("run", "--input-json", "-", stdin=big)["title"] == (
        "--input-json - input is too large"
    )


def test_stdin_that_is_not_utf8_is_refused():
    assert usage_error("run", "--input-json", "-", stdin=b'{"target": "\xff"}')["title"] == (
        "--input-json - input is not valid UTF-8"
    )


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a pseudo-terminal")
def test_a_terminal_on_stdin_is_refused():
    parent, child = os.openpty()
    try:
        done = subprocess.run(
            [*TOOL, "run", "--input-json", "-", "--json"], stdin=child,
            capture_output=True, timeout=30, check=False,
        )
    finally:
        os.close(parent)
        os.close(child)
    assert done.returncode == 2 and done.stdout == b""
    assert "stdin is a terminal" in json.loads(done.stderr)["error"]["title"]


def test_a_key_without_equals_is_refused():
    error = usage_error("run", "m1", "fast", "--param", "rate")
    assert error["title"] == "--param takes KEY=VALUE"


def test_a_duplicate_key_is_refused():
    error = usage_error("run", "m1", "fast", "--param", "rate=1", "--param", "rate=2")
    assert error["title"] == "--param was given the same key twice"


def test_a_required_field_without_a_flag_works_through_json_only():
    error = usage_error("plan-apply", "p1")
    assert error["detail"] == "steps: Field required"
    text = json.dumps({"name": "p1", "steps": [{"at": 1}]})
    code, out, _ = tool("plan-apply", "--input-json", text, "--json")
    assert code == 0
    assert json.loads(out) == {"name": "p1", "steps": [{"at": 1, "note": ""}]}


def test_a_validation_error_inside_the_handler_is_internal():
    code, out, err = tool("self-check", "m1", "fast", "--json")
    assert (code, out) == (1, "")
    error = json.loads(err)["error"]
    assert error["type"] == "internal" and "ValidationError" in error["detail"]


def test_a_usage_error_without_json_mode_is_still_exit_2_with_nothing_on_stdout():
    code, out, err = tool("run", "m1", "fast", "--steps", "0")
    assert (code, out) == (2, "") and "invalid input" in err
