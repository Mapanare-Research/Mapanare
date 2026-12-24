"""A module means the functions it imported, whatever else shares their names."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.both_compilers import (
    BACKENDS,
    Refused,
    build_runtime,
    compile_program,
    link_program,
    run_program,
)

# ai::llm reads the reply with the `decode` of encoding::json.
READS_REPLY = """
    match extract_text(fixture("REPLY"), "{\\"required\\": [\\"a\\"]}", "text"):
        Ok(text) => print(text)
        Err(e) => print(extract_error_message(e))
"""

OWN_DECODE = """
import ai::llm

fn decode(text: String) -> Int:
    return len(text)

fn main():
    print(str(decode("abc")))""" + READS_REPLY

OTHER_DECODE = """
import ai::llm
import encoding::FORMAT

fn main():
    match decode("DOCUMENT"):
        Ok(_) => print("decoded")
        Err(_) => print("refused")""" + READS_REPLY

YAML = OTHER_DECODE.replace("FORMAT", "yaml").replace("DOCUMENT", "a: 1\\nb: two\\n")
TOML = OTHER_DECODE.replace("FORMAT", "toml").replace("DOCUMENT", "a = 1\\n")


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("names-runtime"))


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("source", "first"),
    [(OWN_DECODE, "3"), (YAML, "decoded"), (TOML, "decoded")],
    ids=["own function", "yaml", "toml"],
)
def test_import_keeps_its_meaning(
    source: str, first: str, backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    reply = tmp_path / "reply.txt"
    reply.write_text('Here: {"a": 1}', encoding="utf-8")
    llvm = compile_program(backend, source.replace("REPLY", str(reply)), tmp_path)
    # The Python compiler does not free what the parsers allocate.
    run = run_program(link_program(llvm, runtime, tmp_path), leaks=backend == "native")
    assert (run.returncode, run.stdout) == (0, first + '\n{"a": 1}\n'), run.stderr


PICK = "pub fn pick() -> Int:\n    return {}\n"

# Each file means its own `pick`, or the one it imports. `x` and `y` import each
# other.
SMALL_MODULES = {
    "a": PICK.format(1),
    "b": PICK.format(2),
    "c": PICK.format(3),
    "uses_a": "import a\n\npub fn from_a() -> Int:\n    return pick()\n",
    "own": "import b\n\nfn pick() -> Int:\n    return 9\n\n"
    "pub fn from_own() -> Int:\n    return pick()\n",
    "x": "import y\n\n" + PICK.format(5) + "\npub fn from_y() -> Int:\n    return y_pick()\n",
    "y": "import x\n\nfn pick() -> Int:\n    return 6\n\n"
    "pub fn y_pick() -> Int:\n    return pick()\n",
}


def _small_program(folder: Path, imports: str, shown: str) -> str:
    for name, source in SMALL_MODULES.items():
        (folder / f"{name}.mn").write_text(source, encoding="utf-8")
    lines = [f"import {name}" for name in imports.split()]
    return "\n".join([*lines, "", "fn main():", *(f"    print({call})" for call in shown.split())])


@pytest.mark.parametrize(
    ("imports", "shown", "expected"),
    [
        ("uses_a own c", "from_a() from_own() pick()", "1\n9\n3\n"),
        ("uses_a x", "from_a() from_y() pick()", "1\n6\n5\n"),
        ("uses_a y", "from_a() y_pick()", "1\n6\n"),
    ],
    ids=["three modules", "circular", "circular from the other side"],
)
def test_small_modules(
    imports: str, shown: str, expected: str, runtime: list[Path], tmp_path: Path
) -> None:
    llvm = compile_program("native", _small_program(tmp_path, imports, shown), tmp_path)
    assert run_program(link_program(llvm, runtime, tmp_path)).stdout == expected


@pytest.mark.parametrize(
    ("imports", "complaint"),
    [
        ("uses_a b c", "'pick' is public both here and in .*/c.mn"),
        ("encoding::json encoding::yaml", "'decode' is public both here and in .*/json.mn"),
    ],
)
def test_ambiguous_import_is_refused(imports: str, complaint: str, tmp_path: Path) -> None:
    with pytest.raises(Refused, match=complaint):
        compile_program("native", _small_program(tmp_path, imports, "1"), tmp_path)
