"""Names that a program shares with an imported module or with generated code."""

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

A = """pub fn pick() -> Int:
    return 1
pub fn left() -> Int:
    return pick() * 10
fn hidden() -> Int:
    return 5
"""
B = """pub fn pick() -> Int:
    return 2
pub fn other() -> Int:
    return 2
pub fn right() -> Int:
    return pick() * 10
"""


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("names_runtime"))


def _output(backend: str, source: str, runtime: list[Path], folder: Path) -> str:
    program = compile_program(backend, source, folder)
    run = run_program(link_program(program, runtime, folder), leaks=False)
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


def _modules(folder: Path) -> None:
    (folder / "a.mn").write_text(A)
    (folder / "b.mn").write_text(B)
    (folder / "c.mn").write_text("import a\n")


IMPORTS = {
    "selected": ("import a {pick}\nimport b {other}\n", "pick() * 10 + other()", "12"),
    "other-order": ("import b {other}\nimport a {pick}\n", "pick() * 10 + other()", "12"),
    "second-module": ("import a {left}\nimport b {pick}\n", "pick() * 100 + left()", "210"),
    "qualified": ("import a {pick}\nimport b {other}\n", "b::pick() * 10 + pick()", "21"),
    "own-function": (
        "import a {left}\nimport b {right}\nfn pick() -> Int:\n    return 7\n",
        "pick() * 1000 + left() * 10 + right()",
        "7120",
    ),
}


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("case", IMPORTS)
def test_selected_imports(case: str, backend: str, runtime: list[Path], tmp_path: Path) -> None:
    _modules(tmp_path)
    imports, value, expected = IMPORTS[case]
    source = f"{imports}\nfn main():\n    print({value})\n"
    assert _output(backend, source, runtime, tmp_path) == expected + "\n"


REFUSED = {
    "ambiguous": ("import a {pick}\nimport b {pick}\n", "pick()", "pick"),
    "ambiguous-modules": ("import a\nimport b\n", "pick()", "pick"),
    "unlisted": ("import a {left}\n", "pick()", "pick"),
    "unknown-module": ("import a {left}\n", "other::pick()", "other"),
    "missing": ("import a {nothing}\n", "1", "nothing"),
    "private": ("import a {hidden}\n", "hidden()", "hidden"),
    "private-in-module": ("import a\n", "hidden()", "hidden"),
    "imported-by-a-module": ("import c\n", "pick()", "pick"),
}


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("case", REFUSED)
def test_refused_imports(case: str, backend: str, tmp_path: Path) -> None:
    _modules(tmp_path)
    imports, value, name = REFUSED[case]
    with pytest.raises(Refused) as refused:
        compile_program(backend, f"{imports}\nfn main():\n    print({value})\n", tmp_path)
    assert name in str(refused.value)


READERS = """import encoding::json

struct Row { hours: Int }
struct Mixed { row: Row, rows: List<Row>, by: Map<String, Row> }

fn json_read__Row(value: JsonValue) -> Row:
    return new Row { hours: 99 }
fn from_json__Row(given: String, schema: String) -> Result<Row, JsonError>:
    return Ok(new Row { hours: 98 })
fn json_number_value(value: JsonValue) -> Float:
    return 97.0
fn json_check_value(value: JsonValue, schema: String) -> Int:
    return 96

fn main():
    match from_json::<Row>("{\\"hours\\":2}"):
        Ok(row) => print(row.hours)
        Err(e) => print(e.message)
    let rows: String = "\\"rows\\":[{\\"hours\\":4}],\\"by\\":{\\"a\\":{\\"hours\\":5}}"
    match from_json::<Mixed>("{\\"row\\":{\\"hours\\":3}," + rows + "}"):
        Ok(m) => print(m.row.hours * 100 + m.rows[0].hours * 10 + m.by["a"].hours)
        Err(e) => print(e.message)
    print(json_read__Row(Null()).hours)
    match from_json__Row("", ""):
        Ok(row) => print(row.hours)
        Err(e) => print(e.message)
    print(int(json_number_value(Null())))
    print(json_check_value(Null(), ""))
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_functions_named_like_json_readers(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    assert _output(backend, READERS, runtime, tmp_path) == "2\n345\n99\n98\n97\n96\n"


LEN = """fn len(x: Int) -> Int:
    return x + 100

fn main():
    let xs: List<Int> = [1, 2, 3]
    let mut total: Int = 0
    for x in xs: total = total + x
    let m: Map<String, Int> = #{"a": 1, "b": 2}
    for k in m: total = total + 10
    print(total)
    print(len(5))
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_loops_do_not_call_a_function_named_len(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    assert _output(backend, LEN, runtime, tmp_path) == "26\n105\n"


BUILTIN_NAMES = """import counts {len, sum}
import totals

fn str(x: Int) -> String:
    return "mine"

fn twice(x: Int) -> Int:
    return x * 2

fn main():
    let n = 4
    print("${n}")
    print(str(5))
    print(sum([1, 2]) + len(1))
    print(totals::join(3))
    print(5 |> twice)
    print(5 |> len)
    print(join(4))
"""

COUNTS = """pub fn len(x: Int) -> Int:
    return x + 100

pub fn sum(xs: List<Int>) -> Int:
    let mut total = 0
    for x in xs: total = total + x
    return total + len(1)
"""

TOTALS = """pub fn join(x: Int) -> Int:
    return x + 7
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_functions_named_like_builtins(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    (tmp_path / "counts.mn").write_text(COUNTS, encoding="utf-8")
    (tmp_path / "totals.mn").write_text(TOTALS, encoding="utf-8")
    expected = "4\nmine\n205\n10\n10\n105\n11\n"
    assert _output(backend, BUILTIN_NAMES, runtime, tmp_path) == expected


SAME_NAME = """import numbers {pick}
import words {show}

fn main():
    print(pick())
    print(show())
    print(words::pick())
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_modules_of_the_same_name(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    for folder, value in (("first", 1), ("second", 2)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "utils.mn").write_text(
            f"fn part() -> Int:\n    return {value}\n\n"
            f"pub fn {folder}_part() -> Int:\n    return part()\n"
        )
    source = """\
import first::utils { first_part }
import second::utils { second_part }

fn main():
    print(first_part())
    print(second_part())
"""
    assert _output(backend, source, runtime, tmp_path) == "1\n2\n"


@pytest.mark.parametrize("backend", BACKENDS)
def test_the_import_decides_which_function_and_type(
    backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    (tmp_path / "numbers.mn").write_text("pub fn pick() -> Int:\n    return 1\n")
    (tmp_path / "words.mn").write_text(
        'pub fn pick() -> String:\n    return "text"\n\n'
        "pub fn show() -> String:\n    return pick()\n"
    )
    assert _output(backend, SAME_NAME, runtime, tmp_path) == "1\ntext\ntext\n"
