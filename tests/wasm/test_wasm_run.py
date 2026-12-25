"""Runs programs through the WebAssembly backend and compares what they print.

Needs node and the playground's npm packages (``npm ci`` in ``playground/``).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from mapanare.emit_wasm import WasmEmitter, WasmOptions
from mapanare.lower import lower
from mapanare.mir_opt import MIROptLevel, optimize_module
from mapanare.parser import parse
from mapanare.semantic import check_or_raise

ROOT = Path(__file__).resolve().parent.parent.parent
GOLDEN_DIR = ROOT / "tests" / "golden"
EXPECTED_DIR = ROOT / "tests" / "integration" / "expected"
RUNNER = Path(__file__).with_name("run_wat.mjs")

LEVELS = [MIROptLevel.O0, MIROptLevel.O2]

# Golden programs that use something this backend does not have.
UNSUPPORTED = {
    "09_string_methods": "'contains'",
    "104_for_continue": "Map",
    "18_method_chain": "'to_upper'",
    "36_crypto": "'sha256'",
    "37_regex": "'regex_match'",
    "49_tensor_literal": "Tensor",
    "50_tensor_indexing": "Tensor",
    "51_tensor_broadcast": "Tensor",
    "52_tensor_slicing": "Tensor",
    "53_linear_regression": "Tensor",
    "55_async_basic": "await",
    "56_async_await": "await",
    "57_real_await": "await",
    "58_async_file_io": "await",
    "59_async_fanout": "await",
    "62_list_output": "'join'",
    "71_map_comp": "Map",
    "76_string_interp_method": "'to_upper'",
    "96_tensor_reshape": "Tensor",
    "97_tensor_view_aliasing": "Tensor",
    "98_tensor_stepped_slice": "Tensor",
    "99_tensor_reshape_aliased": "Tensor",
}

GOLDEN = sorted(path.stem for path in EXPECTED_DIR.glob("*.expected"))
SUPPORTED = [name for name in GOLDEN if name not in UNSUPPORTED]

needs_node = pytest.mark.skipif(
    shutil.which("node") is None or not (ROOT / "playground/node_modules/wabt").is_dir(),
    reason="needs node, and `npm ci` in playground/",
)


class Result(NamedTuple):
    output: str
    error: str | None


def _emit(source: str, level: MIROptLevel) -> str:
    program = parse(source, filename="<test>")
    check_or_raise(program, filename="<test>")
    module, _ = optimize_module(lower(program), level)
    return WasmEmitter(WasmOptions(max_memory_pages=4096)).emit(module)


def _run(programs: dict[str, str]) -> dict[str, Result]:
    done = subprocess.run(
        ["node", str(RUNNER)],
        input=json.dumps(programs),
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=True,
    )
    return {name: Result(**result) for name, result in json.loads(done.stdout).items()}


def _golden(name: str) -> str:
    return (GOLDEN_DIR / f"{name}.mn").read_text(encoding="utf-8")


@pytest.fixture(scope="module", params=LEVELS, ids=lambda level: level.name)
def golden_results(request: pytest.FixtureRequest) -> dict[str, Result]:
    return _run({name: _emit(_golden(name), request.param) for name in SUPPORTED})


@needs_node
@pytest.mark.parametrize("name", SUPPORTED)
def test_golden_program(golden_results: dict[str, Result], name: str) -> None:
    expected = (EXPECTED_DIR / f"{name}.expected").read_text(encoding="utf-8")
    result = golden_results[name]
    assert result.error is None
    assert result.output.strip() == expected.strip()


@pytest.mark.parametrize("name", sorted(UNSUPPORTED))
def test_unsupported_golden_program_is_refused(name: str) -> None:
    """The error names what is missing, instead of emitting a broken module."""
    with pytest.raises(ValueError, match="not supported by the WebAssembly backend") as error:
        _emit(_golden(name), MIROptLevel.O0)
    assert UNSUPPORTED[name] in str(error.value)


# Things that no golden program covers. The native compiler prints the same,
# except for the results of `|>`, whose type it does not know.
PROGRAMS = {
    "lists are values": (
        """
fn set_first(xs: List<Int>, v: Int) { xs[0] = v }
fn grow(xs: List<Int>) -> List<Int> {
    let mut ys = xs
    ys.push(100)
    return ys
}
fn main() {
    let mut a = [1, 2]
    set_first(a, 9)
    let mut b = a
    set_first(b, 5)
    print("${a[0]} ${b[0]}")
    let g = grow(a)
    print("${len(a)} ${len(g)} ${g[2]}")
    let mut n: List<List<Int>> = [[1], [2]]
    let m = n
    n[1][0] = 77
    print("${n[1][0]} ${m[1][0]}")
}
""",
        "9 5\n2 3 100\n77 2\n",
    ),
    "structs are values": (
        """
struct Counter { n: Int, log: List<String> }
struct Box { c: Counter, on: Bool }
fn main() {
    let mut b = new Box { c: new Counter { n: 3, log: ["a"] }, on: true }
    let old = b
    b.c.n = 50
    b.c.log.push("x")
    b.on = false
    print("${old.c.n} ${len(old.c.log)} ${old.on}")
    print("${b.c.n} ${len(b.c.log)} ${b.on}")
}
""",
        "3 1 true\n50 2 false\n",
    ),
    "floats": (
        """
fn main() {
    for x in [0.1, 2.5, 1000000.0, 0.00001234, 0.0078125] {
        print(x)
        print(str(x))
    }
}
""",
        "0.100000\n0.1\n2.500000\n2.5\n1000000.000000\n1e+06\n"
        "0.000012\n1.234e-05\n0.007812\n0.0078125\n",
    ),
    "nested loops": (
        """
fn main() {
    let mut i = 0
    let mut s = ""
    while true {
        i = i + 1
        if i == 3 { continue }
        if i > 5 { break }
        for j in 0..=2 {
            if j == 1 && i % 2 == 0 { break }
            s = s + "${i}${j} "
        }
    }
    print(s)
}
""",
        "10 11 12 20 40 50 51 52 \n",
    ),
    "pipes and closures": (
        """
fn make_adder(n: Int) -> fn(Int) -> Int { return (x) => x + n }
fn apply(f: fn(Int) -> Int, x: Int) -> Int { return f(x) }
fn shout(s: String) -> String { return s + "!" }
fn half(x: Float) -> Float { return x / 2.0 }
fn is_big(x: Int) -> Bool { return x > 10 }
fn main() {
    print(apply(make_adder(5), 1))
    print("hi" |> shout |> shout)
    print(5.0 |> half)
    print(20 |> is_big)
}
""",
        "6\nhi!!\n2.500000\ntrue\n",
    ),
    "a lot of memory": (
        """
fn main() {
    let mut big: List<Int> = []
    for i in 0..200000 { big.push(i) }
    let mut sum = 0
    for v in big { sum = sum + v }
    print(sum)
}
""",
        "19999900000\n",
    ),
}


@needs_node
@pytest.mark.parametrize("level", LEVELS, ids=lambda level: level.name)
def test_programs(level: MIROptLevel) -> None:
    results = _run({name: _emit(source, level) for name, (source, _) in PROGRAMS.items()})
    assert results == {name: Result(output, None) for name, (_, output) in PROGRAMS.items()}


@needs_node
def test_a_failing_program_says_why_after_its_output() -> None:
    bodies = {
        "index": "let xs = [1]\n    let i = 5\n    print(xs[i])",
        "division": "let zero = 0\n    print(1 / zero)",
    }
    programs = {
        name: _emit(f'fn main() {{\n    print("before")\n    {body}\n}}\n', MIROptLevel.O0)
        for name, body in bodies.items()
    }
    for result in _run(programs).values():
        assert result.output == "before\n"
        assert result.error
