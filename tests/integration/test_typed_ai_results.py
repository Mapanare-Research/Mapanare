"""A typed AI result is checked against its struct, on both compilers.

The reply comes from a local file through the ``fixture`` provider, so nothing
is sent anywhere. Every rejected reply is the good one with one change.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.integration.both_compilers import (
    BACKENDS,
    ROOT,
    Refused,
    build_runtime,
    compile_program,
    link_program,
    run_program,
)

REPLY = (ROOT / "tests/integration/fixtures/plan_reply.txt").read_text(encoding="utf-8")

# The reply goes through the ask adapter, which checks it. The object alone
# then goes to the two decoders, which have to check it for themselves.
PROGRAM = """import ai::ask
import encoding::json

extern "C" fn __mn_env_get(name: String) -> String

struct Person { name: String, hours: Int }
struct Step { title: String, hours: Int }
struct Plan { goal: String, owner: Person, steps: List<Step>, risk: Float, notes: Option<String> }

fn show(plan: Plan):
    print(plan.goal + " / " + plan.owner.name + " " + str(plan.owner.hours))
    for i in 0..len(plan.steps): print(plan.steps[i].title + " " + str(plan.steps[i].hours))
    match plan.notes:
        Some(text) => print(str(plan.risk) + " " + text)
        None => print(str(plan.risk) + " no notes")

fn main():
    match ask_with_schema("Plan the release", __struct_meta::<Plan>()):
        Ok(reply) =>:
            match from_json::<Plan>(reply):
                Ok(plan) => show(plan)
                Err(e) => print("reply: " + e.message)
        Err(e) => print("ask: " + ask_error_message(e))
    let text: String = __mn_env_get("OBJECT")
    if text == "": return
    match from_json::<Plan>(text):
        Ok(plan) => show(plan)
        Err(e) => print("from_json: " + e.message)
    match decode(text):
        Ok(value) =>:
            match decode_to::<Plan>(value):
                Ok(plan) => show(plan)
                Err(e) => print("decode_to: " + e.message)
        Err(e) => print("decode: " + e.message)
"""

DECODED = 'Ship the release {v2} / Ada 6\nWrite the notes 2\nTag "v2" 1\n0.25 no notes\n'

# What to change in the good reply, and the complaint.
WRONG_SHAPE = [
    ('"hours": 6', '"hours": "six"', "owner.hours: expected integer, got string"),
    ('"hours": 6', '"hours": 6.5', "owner.hours: expected integer, got number"),
    ('"hours": 1', '"hours": true', "steps[1].hours: expected integer, got boolean"),
    ('"risk": 0.25', '"risk": "low"', "risk: expected number, got string"),
    ('"notes": null', '"notes": 7', "notes: expected string, got integer"),
    ('"Ada"', "null", "owner.name: expected string, got null"),
    ('{"name": "Ada", "hours": 6}', '"Ada"', "owner: expected object, got string"),
    ('"steps": [', '"steps": 3, "old": [', "steps: expected array, got integer"),
    (', "hours": 6', "", "owner: missing field 'hours'"),
    ('"title": "Write the notes", ', "", "steps[0]: missing field 'title'"),
    ('"owner"', '"owners"', "missing field 'owner'"),
]

MALFORMED = {
    REPLY.replace("0.25,", "0.25"): ("line 9, column 3: Expected comma or closing brace in object"),
    REPLY.split('"risk"')[0]: "the JSON object in the reply is not closed",
    "I cannot help with that.": "the reply has no JSON object",
    '[{"goal": "x"}]': "the reply is a JSON array, not an object",
}


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("typed-ai-runtime"))


@pytest.fixture(scope="module", params=BACKENDS)
def ask(
    request: pytest.FixtureRequest, runtime: list[Path], tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str, str], str]:
    """Runs PROGRAM on a reply and, if given, on a bare JSON object."""
    folder = tmp_path_factory.mktemp(request.param)
    exe = link_program(compile_program(request.param, PROGRAM, folder), runtime, folder)
    fixture = folder / "reply.txt"
    env = {"MAPANARE_AI_PROVIDER": "fixture", "MAPANARE_AI_FIXTURE": str(fixture)}

    def run(reply: str, text: str) -> str:
        fixture.write_text(reply, encoding="utf-8")
        # What the JSON parser allocates is not freed by the Python compiler.
        leaks = request.param == "native"
        done = run_program(exe, leaks=leaks, env={**env, "OBJECT": text})
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    return run


def _object(reply: str) -> str:
    return reply.split("```json\n")[1].split("```")[0]


def test_reply_decodes_into_the_struct(ask: Callable[[str, str], str]) -> None:
    assert ask(REPLY, _object(REPLY)) == DECODED * 3


def test_reply_of_the_wrong_shape_is_rejected(ask: Callable[[str, str], str]) -> None:
    for old, new, complaint in WRONG_SHAPE:
        reply = REPLY.replace(old, new, 1)
        assert reply != REPLY and json.loads(_object(reply))
        assert ask(reply, _object(reply)) == (
            f"ask: Schema mismatch: {complaint}\nfrom_json: {complaint}\ndecode_to: {complaint}\n"
        )


def test_malformed_reply_is_rejected(ask: Callable[[str, str], str]) -> None:
    for reply, complaint in MALFORMED.items():
        assert ask(reply, "") == (
            f"ask: Malformed response: Failed after 2 retries: Parse error: {complaint}\n"
        )
    cut_short = _object(REPLY).split('"risk"')[0]
    unread = "from_json: Unterminated object\ndecode: Unterminated object\n"
    assert ask(REPLY, cut_short) == DECODED + unread


SCHEMA = """import encoding::json

enum Mood { Calm, Tired(String), Range(Int, Float) }
struct Leaf { size: Float, open: Bool }
struct Tree {
    leaves: List<Leaf>, by_name: Map<String, Leaf>, grid: List<List<Int>>,
    best: Option<Leaf>, holes: List<Option<Int>>, mood: Mood, extra: JsonValue,
}

fn main():
    print(__struct_meta::<Tree>())
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_schema_describes_every_member(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    leaf = {
        "type": "object",
        "properties": {"size": {"type": "number"}, "open": {"type": "boolean"}},
        "required": ["size", "open"],
    }
    integer = {"type": "integer"}

    def variant(name: str, form: object) -> dict[str, object]:
        return {
            "type": "object",
            "properties": {name: form},
            "required": [name],
            "additionalProperties": False,
        }

    pair = {"type": "array", "prefixItems": [integer, {"type": "number"}]}
    exe = link_program(compile_program(backend, SCHEMA, tmp_path), runtime, tmp_path)
    assert json.loads(run_program(exe).stdout) == {
        "type": "object",
        "properties": {
            "leaves": {"type": "array", "items": leaf},
            "by_name": {"type": "object", "additionalProperties": leaf},
            "grid": {"type": "array", "items": {"type": "array", "items": integer}},
            "best": {"anyOf": [leaf, {"type": "null"}]},
            "holes": {"type": "array", "items": {"anyOf": [integer, {"type": "null"}]}},
            "mood": {
                "anyOf": [
                    {"enum": ["Calm"]},
                    variant("Tired", {"type": "string"}),
                    variant("Range", pair),
                ]
            },
            "extra": {},
        },
        "required": ["leaves", "by_name", "grid", "holes", "mood", "extra"],
    }


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("definition", "complaint"),
    [
        ("struct Bad { next: List<Bad> }", "'Bad' contains itself"),
        ("struct Bad { by: Map<Int, String> }", "Map<K, V> requires K = String"),
        ("struct Bad { act: fn(Int) -> Int }", "has no JSON form"),
        ("enum Bad { A, B }", "a struct"),
    ],
    ids=["recursive", "map with Int keys", "function member", "not a struct"],
)
def test_type_without_a_schema_is_refused(
    definition: str, complaint: str, backend: str, tmp_path: Path
) -> None:
    call = 'let made: Result<Bad, JsonError> = from_json::<Bad>("{}")'
    source = f"import encoding::json\n\n{definition}\n\nfn main():\n    {call}\n"
    with pytest.raises(Refused) as refused:
        compile_program(backend, source, tmp_path)
    assert complaint in str(refused.value)
