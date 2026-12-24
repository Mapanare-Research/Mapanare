"""Which parameters name the caller's storage, and which ones callers keep owning."""

import pytest

from mapanare.borrow import borrowed_parameters, stays_inside
from mapanare.lower import lower
from mapanare.mir import Call, IndexGet, MapInit, MIRModule, WrapSome
from mapanare.mir_opt import MIROptLevel, optimize_module
from mapanare.param_writes import BY_REF, settle_parameter_writes
from mapanare.parser import parse

TYPES = "struct Box:\n    items: List<Int>\n    rows: List<List<Int>>\n    n: Int\n"


def _settled(source: str) -> MIRModule:
    module = lower(parse(TYPES + source))
    settle_parameter_writes(module)
    return module


def _by_ref(module: MIRModule, name: str) -> list[bool]:
    fn = next(fn for fn in module.functions if fn.name == name)
    return [BY_REF in param.attrs for param in fn.params]


@pytest.mark.parametrize(
    "source,expected",
    [
        ("fn f(xs: List<Int>, i: Int):\n    xs[i] = 1\n", [True, False]),
        ("fn f(xs: List<Int>) -> Int:\n    return xs[0]\n", [False]),
        # Growing or reassigning the parameter makes it the function's own copy.
        ("fn f(xs: List<Int>):\n    xs[0] = 1\n    xs.push(2)\n", [False]),
        ("fn f(xs: List<Int>):\n    xs[0] = 1\n    xs = [2]\n", [False]),
        ("fn f(b: Box):\n    b.items[0] = 1\n", [True]),
        ("fn f(b: Box):\n    b.items[0] = 1\n    b.n = 2\n", [False]),
        ("fn f(b: Box):\n    b.items.push(1)\n", [False]),
        # A change to an element of a list is an element write as well.
        ("fn f(b: Box):\n    b.rows[0].push(1)\n", [True]),
        ("fn f(xs: List<Int>):\n    let ys = xs\n    ys[0] = 1\n", [False]),
        # The rule follows calls, in any order and through cycles.
        ("fn f(b: Box):\n    g(b.items)\nfn g(xs: List<Int>):\n    xs[0] = 1\n", [True]),
        (
            "fn f(xs: List<Int>, n: Int):\n    if n > 0: g(xs, n)\n"
            "fn g(xs: List<Int>, n: Int):\n    xs[0] = n\n    f(xs, n - 1)\n",
            [True, False],
        ),
    ],
)
def test_written_parameters(source: str, expected: list[bool]) -> None:
    assert _by_ref(_settled(source), "f") == expected


def test_settling_twice_changes_nothing() -> None:
    module = _settled("fn put(xs: List<Int>):\n    xs[0] = 1\nfn f(b: Box):\n    put(b.items)\n")
    before = str([fn.blocks for fn in module.functions])
    settle_parameter_writes(module)
    assert str([fn.blocks for fn in module.functions]) == before


def test_the_optimizer_keeps_a_copy_apart_from_a_written_list() -> None:
    module = _settled(
        "fn put(xs: List<Int>):\n    xs[0] = 1\n"
        "fn main():\n    let mut a = [0]\n    let old = a\n    put(a)\n    print(old[0])\n"
    )
    optimize_module(module, MIROptLevel.O2)
    main = next(fn for fn in module.functions if fn.name == "main")
    code = [inst for block in main.blocks for inst in block.instructions]
    call = next(inst for inst in code if isinstance(inst, Call) and inst.fn_name == "put")
    read = next(inst for inst in code if isinstance(inst, IndexGet))
    assert list(call.writes) == [0]
    assert call.args[0].name != read.obj.name


@pytest.mark.parametrize(
    "source,expected",
    [
        ("fn f(b: Box) -> Int:\n    return b.items[0]\n", {0}),
        ("fn f(b: Box) -> List<Int>:\n    return b.items\n", {0}),
        ("fn f(b: Box) -> Box:\n    b.n = 1\n    return b\n", {0}),
        # A map keeps a list without a reference of its own.
        ("fn f(xs: List<Int>) -> Map<Int, List<Int>>:\n    return #{1: xs}\n", set()),
        (
            "fn f(xs: List<Int>):\n    let m = g(xs)\n"
            "fn g(xs: List<Int>) -> Map<Int, List<Int>>:\n    return #{1: xs}\n",
            set(),
        ),
    ],
)
def test_borrowed_parameters(source: str, expected: set[int]) -> None:
    module = _settled(source)
    assert borrowed_parameters(module.functions, module.structs)["f"] == expected


@pytest.mark.parametrize(
    "source,expected",
    [
        ("fn f(xs: List<Int>):\n    let m = #{1: xs}\n    print(str(len(m[1])))\n", True),
        ("fn f(xs: List<Int>):\n    let o = Some(xs)\n    read(o)\n", True),
        ("fn f(xs: List<Int>) -> Map<Int, List<Int>>:\n    return #{1: xs}\n", False),
        ("fn f(xs: List<Int>) -> Option<List<Int>>:\n    return Some(xs)\n", False),
        ("fn f(xs: List<Int>):\n    let o = Some(xs)\n    give(o)\n", False),
        # The map may also be the caller's.
        (
            "fn f(xs: List<Int>, p: Map<Int, List<Int>>):\n"
            "    let mut m = #{1: xs}\n"
            "    if len(xs) > 2: m = p\n"
            "    m[2] = xs\n",
            False,
        ),
    ],
)
def test_stays_inside(source: str, expected: bool) -> None:
    helpers = """
fn read(o: Option<List<Int>>) -> Int:
    match o:
        Some(xs) => return xs[0]
        None => return 0
fn give(o: Option<List<Int>>) -> Option<List<Int>>:
    return o
"""
    module = _settled(helpers + source)
    borrowed = borrowed_parameters(module.functions, module.structs)
    fn = next(fn for fn in module.functions if fn.name == "f")
    made = {
        inst.dest.name
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, (MapInit, WrapSome))
    }
    assert made
    # A map is stored into through its variable, which can be any of these.
    names = made | ({"%m"} if "m[2]" in source else set())
    inside = [stays_inside(fn, name, borrowed, module.structs) for name in names]
    assert all(inside) == expected
