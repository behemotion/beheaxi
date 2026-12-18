"""The 0.3.0 manifest contract: new optional fields, every object still closed."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest

SCHEMA = json.loads(Path("src/beheaxi/manifest_schema.json").read_text())
FIXTURES = Path("tests/fixtures")

FULL = {
    "tool": "full",
    "version": "1",
    "summary": "Uses every field.",
    "verbs": [
        {
            "name": "probe",
            "summary": "Probe.",
            "args": [
                {
                    "name": "--pairs",
                    "type": "object",
                    "required": False,
                    "description": "Label to snapshot pairs.",
                    "default": {},
                },
                {"name": "--mode", "type": "string", "required": False,
                 "enum": ["a", "b"], "default": "a"},
            ],
            "pinned": True,
            "mutating": False,
            "long": True,
            "exit_codes": [{"code": 10, "meaning": "checks failed"},
                           {"code": 255, "meaning": "top"}],
            "input_json": True,
            "input_schema": {"type": "object", "properties": {"a": {"type": "object"}}},
            "output_schema": {"type": "object"},
        }
    ],
    "health": "probe",
}


@pytest.mark.parametrize("name", ["manifest-0.2.3-example.json", "manifest-0.2.3-beheaxi.json"])
def test_0_2_3_manifests_still_validate(name):
    jsonschema.validate(json.loads((FIXTURES / name).read_text()), SCHEMA)


def test_a_manifest_using_every_new_field_validates():
    jsonschema.validate(FULL, SCHEMA)


@pytest.mark.parametrize(
    "path", [(), ("verbs", 0), ("verbs", 0, "args", 0), ("verbs", 0, "exit_codes", 0)]
)
def test_every_object_stays_closed(path):
    manifest = copy.deepcopy(FULL)
    target = manifest
    for key in path:
        target = target[key]
    target["surprise"] = 1
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


@pytest.mark.parametrize("code", [9, 256, "12", True, 10.5])
def test_exit_codes_outside_the_domain_range_are_rejected(code):
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["exit_codes"] = [{"code": code, "meaning": "x"}]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


def test_an_empty_meaning_is_rejected():
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["exit_codes"] = [{"code": 12, "meaning": ""}]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


@pytest.mark.parametrize("field", ["input_schema", "output_schema"])
def test_embedded_schemas_must_be_objects(field):
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0][field] = "not a schema"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest, SCHEMA)


def test_embedded_schemas_are_open_inside():
    manifest = copy.deepcopy(FULL)
    manifest["verbs"][0]["input_schema"] = {"type": "object", "x-anything": [1, {"y": 2}]}
    jsonschema.validate(manifest, SCHEMA)


def test_exit_code_bounds_match_the_library_constants():
    from beheaxi.declarations import MAX_EXIT_CODE
    from beheaxi.errors import DOMAIN_EXIT_FLOOR

    code = SCHEMA["properties"]["verbs"]["items"]["properties"]["exit_codes"]["items"][
        "properties"]["code"]
    assert code["minimum"] == DOMAIN_EXIT_FLOOR
    assert code["maximum"] == MAX_EXIT_CODE
