"""A hand-rolled (non-beheaxi) CLI whose single defect is chosen by FAKE_TOOL_MODE.

Each conformance test sets one mode and asserts that exactly the matching check fails,
proving every check catches its defect without tripping the others. Modes:
  ""               well-behaved: passes every check
  empty_manifest   `describe` prints {}
  hang             sleeps past any timeout
  colorful         colours its dashboard on a TTY even under --no-color   (Task 8)
  plain_error      usage errors are plain text, not a JSON envelope        (Task 8)
  rich_manifest    uses every 0.3.0 field: passes every check
  bad_input_schema    an input_schema that is not a valid JSON Schema: fails describe_schema
  dup_exit_code       a verb repeats an exit code: fails describe_schema
  dangling_health     health names a verb that does not exist: fails describe_schema
  mutating_health     health names a mutating verb: fails describe_schema
  required_arg_health health verb has a required arg: fails describe_schema
"""
import json
import os
import sys
import time

MODE = os.environ.get("FAKE_TOOL_MODE", "")
BASE = {"tool": "fake", "version": "0", "summary": "Fake tool.", "verbs": []}
PROBE = {"name": "probe", "summary": "Probe.", "args": [], "pinned": False, "mutating": False}
RICH = {
    **BASE,
    "verbs": [
        {
            **PROBE,
            "args": [{"name": "--pairs", "type": "object", "required": False,
                      "description": "Pairs.", "default": {}}],
            "long": True,
            "exit_codes": [{"code": 10, "meaning": "failed"}],
            "input_json": True,
            "input_schema": {"type": "object", "properties": {"a": {"type": "object"}}},
            "output_schema": {"type": "object"},
        }
    ],
    "health": "probe",
}
MANIFESTS = {
    "rich_manifest": RICH,
    "bad_input_schema": {**BASE, "verbs": [{**PROBE, "input_schema": {"type": 5}}]},
    "dup_exit_code": {**BASE, "verbs": [{**PROBE, "exit_codes": [
        {"code": 12, "meaning": "a"}, {"code": 12, "meaning": "b"}]}]},
    "dangling_health": {**BASE, "health": "nope"},
    "mutating_health": {**BASE, "verbs": [{**PROBE, "mutating": True}], "health": "probe"},
    "required_arg_health": {**BASE, "verbs": [{**PROBE, "args": [
        {"name": "target", "type": "string", "required": True}]}], "health": "probe"},
}
MANIFEST = MANIFESTS.get(MODE, BASE)


def main() -> int:
    if MODE == "hang":
        time.sleep(60)
    args = [a for a in sys.argv[1:] if a not in ("--json", "--no-color")]
    if args == ["describe"]:
        print("{}" if MODE == "empty_manifest" else json.dumps(MANIFEST))
        return 0
    if not args:
        colour = MODE == "colorful" and sys.stdout.isatty()
        print("\x1b[1mfake\x1b[0m" if colour else "fake")
        return 0
    if MODE == "plain_error":
        print("error: no such command", file=sys.stderr)
    else:
        envelope = {"error": {"type": "usage", "title": "No such command.", "code": 2}}
        print(json.dumps(envelope), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
