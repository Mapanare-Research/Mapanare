"""Defects found while reviewing the merged branches, on every compiler."""

from __future__ import annotations

from pathlib import Path

import pytest

from mapanare.cli import _compile_to_c
from mapanare.mir_opt import MIROptLevel
from mapanare.semantic import SemanticErrors
from tests.integration.both_compilers import (
    BACKENDS,
    Refused,
    build_runtime,
    compile_program,
    link_program,
    run_program,
)

ALL_BACKENDS = [*BACKENDS, "c-O2"]


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("reviewed-runtime"))


def _compile(backend: str, source: str, folder: Path) -> str:
    if backend != "c-O2":
        return compile_program(backend, source, folder)
    try:
        return _compile_to_c(source, str(folder / "program.mn"), opt_level=MIROptLevel.O2)
    except SemanticErrors as refused:
        raise Refused("\n".join(error.message for error in refused.errors)) from refused
    except (RuntimeError, ValueError) as refused:
        raise Refused(str(refused)) from refused


def _link(backend: str, source: str, runtime: list[Path], folder: Path) -> Path:
    language = "c" if backend.startswith("c-") else "llvm"
    return link_program(_compile(backend, source, folder), runtime, folder, language=language)


AGENT = """agent Worker:
    input value: {takes}
    output reply: {gives}
    fn handle(x: {param}){result}:
        {body}

fn main():
    let w = spawn Worker()
    w.value <- {sent}
    print(sync w.reply)
"""


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize(
    ("shape", "complaint"),
    [
        (
            {"takes": "Int", "gives": "Int", "param": "Int", "result": "", "body": "print(x)"},
            "returns nothing, but output 'reply' is Int",
        ),
        (
            {"takes": "Int", "gives": "Bool", "param": "Int", "result": " -> Int"},
            "returns Int, but output 'reply' is Bool",
        ),
        (
            {"takes": "Int", "gives": "Float", "param": "Float", "result": " -> Float"},
            "takes Float, but input 'value' is Int",
        ),
    ],
    ids=["no reply", "wrong reply", "wrong message"],
)
def test_handler_that_does_not_fit_its_channels(
    shape: dict[str, str], complaint: str, backend: str, tmp_path: Path
) -> None:
    source = AGENT.format(**{"body": "return x", "sent": "1", **shape})
    with pytest.raises(Refused) as refused:
        _compile(backend, source, tmp_path)
    assert complaint in str(refused.value)


STREAM = """fn as_float(x: Float) -> Float:
    return x

fn positive(x: Float) -> Bool:
    return x > 0.0

fn add(total: Int, x: Float) -> Int:
    return total

fn main():
    let xs = [1, 2, 3]
    print(len(stream(xs).{call}.collect()))
"""


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize(
    ("call", "complaint"),
    [
        ("map(as_float)", "Stream map callback 'as_float' takes Float but the stream yields Int"),
        ("filter(positive)", "Stream filter callback 'positive' takes Float but"),
        ("fold(0, add)", "Stream fold callback 'add' takes Float but the stream yields Int"),
    ],
    ids=["map", "filter", "fold"],
)
def test_stream_callback_with_the_wrong_parameter(
    call: str, complaint: str, backend: str, tmp_path: Path
) -> None:
    source = STREAM.format(call=call)
    if call.startswith("fold"):
        source = source.replace("len(", "(").replace(".collect()", "")
    with pytest.raises(Refused) as refused:
        _compile(backend, source, tmp_path)
    assert complaint in str(refused.value)


COMPUTED = """fn main():
    let mut count = signal(1)
    let mut twice = signal {{ count.value * 2 }}
{writes}
"""


# mnc only accepts `.value` of a computed signal, so it refuses any alias of one.
NO_ALIAS = "the computed signal 'twice' can only be read through 'twice.value'"


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize(
    "writes",
    [
        "    let mut alias = twice\n    alias.value = 9",
        "    let mut alias = twice\n    let mut again = alias\n    again.value = 9",
        "    let mut alias = count\n    alias = twice\n    alias.value = 9",
    ],
    ids=["alias", "alias of an alias", "assigned alias"],
)
def test_write_to_an_alias_of_a_computed_signal(writes: str, backend: str, tmp_path: Path) -> None:
    with pytest.raises(Refused) as refused:
        _compile(backend, COMPUTED.format(writes=writes), tmp_path)
    assert (NO_ALIAS if backend == "native" else "is a computed signal") in str(refused.value)


@pytest.mark.parametrize("backend", ALL_BACKENDS)
def test_alias_of_a_plain_signal_can_be_written(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    writes = """    let mut alias = twice
    alias = count
    alias.value = 9
    print(twice.value)"""
    source = COMPUTED.format(writes=writes)
    if backend == "native":
        with pytest.raises(Refused) as refused:
            _compile(backend, source, tmp_path)
        assert NO_ALIAS in str(refused.value)
        source = source.replace("alias = twice", "alias = signal(0)")
    done = run_program(_link(backend, source, runtime, tmp_path), leaks=False)
    assert (done.returncode, done.stdout) == (0, "18\n"), done.stderr


@pytest.mark.parametrize("backend", ALL_BACKENDS)
def test_write_that_reaches_a_computed_signal_at_run_time(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    source = (
        "fn set(target: Signal<Int>):\n    let mut held = target\n    held.value = 9\n\n"
        + COMPUTED.format(writes="    set(count)\n    print(twice.value)\n    set(twice)")
    )
    if backend == "native":
        with pytest.raises(Refused) as refused:
            _compile(backend, source, tmp_path)
        assert NO_ALIAS in str(refused.value)
        return
    done = run_program(_link(backend, source, runtime, tmp_path), leaks=False)
    assert (done.returncode, done.stdout) == (1, "18\n")
    assert done.stderr == "mapanare: cannot assign to a computed signal\n"


NUMBERS = """import encoding::json

fn show(text: String):
    match decode(text):
        Ok(value) =>:
            match value:
                Int(n) => print("Int " + str(n))
                Float(f) => print("Float " + str(f) + " " + str(f < 0.0))
                _ => print("other")
        Err(e) => print(e.message)

fn main():
    show("-9223372036854775808")
    show("-9223372036854775808.0")
    show("-9223372036854775809")
    show("9223372036854775808")
    show("-9223372036854775808e0")
    show("-0.5")
    show("0.1")
    show("123456789012345678901234567890.5e-20")
    show("5e-324")
    show("1e-999999999999")
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_json_number_keeps_its_sign_and_size(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    done = run_program(_link(backend, NUMBERS, runtime, tmp_path), leaks=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "Int -9223372036854775808",
        "Float -9.22337e+18 true",
        "Float -9.22337e+18 true",
        "Float 9.22337e+18 false",
        "Float -9.22337e+18 true",
        "Float -0.5 true",
        "Float 0.1 false",
        "Float 1.23457e+09 false",
        "Float 4.94066e-324 false",
        "Float 0 false",
    ]


LONG_NUMBERS = """fn main():
    let mut zeros = ""
    for i in 0..3000:
        zeros = zeros + "0"
    print(int(zeros + "42"))
    print(int("-" + zeros + "7"))
    print(str(float(zeros + "2.5")))
    print(str(float("0." + zeros + "1e3001")))
    print(str(float("1" + zeros + "e-3000")))
    print(int("0x1F"))
    print(int("0b101"))
    print(int("0o17"))
"""


@pytest.mark.parametrize("backend", ALL_BACKENDS)
def test_every_digit_of_a_long_number_is_read(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    done = run_program(_link(backend, LONG_NUMBERS, runtime, tmp_path), leaks=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["42", "-7", "2.5", "1", "1", "31", "5", "15"]


EXTRACT = """import ai::llm

fn main():
    match validate_json_shape({reply}, "{{}}"):
        Ok(text) => print(text)
        Err(e) => print(extract_error_message(e))
"""
IN_ARRAY = "Parse error: the reply is a JSON array, not an object"


@pytest.mark.parametrize("backend", ["python-O2", "native"])
def test_object_inside_an_array_is_not_the_reply(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    found = '{"a":1}'
    replies = {
        f"[0, {found}]": IN_ARRAY,
        f'["x]", -1.5e3, true, null, {found}]': IN_ARRAY,
        f"[[1], {found}]": IN_ARRAY,
        f"[{found}]": IN_ARRAY,
        f"[1, 2] {found}": found,
        f"See [note: {found}]": found,
        f"It's [draft] {found}": found,
    }
    calls = "\n".join(f"    show({_literal(reply)})" for reply in replies)
    source = EXTRACT.format(reply="reply").replace("fn main()", "fn show(reply: String)")
    source += f"\nfn main():\n{calls}\n"
    done = run_program(_link(backend, source, runtime, tmp_path), leaks=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == list(replies.values())


def _literal(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
