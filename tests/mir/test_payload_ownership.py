"""Which matches take the struct out of an `Option` or `Result`."""

import pytest

from mapanare.emit_llvm_text import _cycles
from mapanare.lower import lower
from mapanare.mir import BasicBlock, EnumPayload, MIRFunction, MIRType, Phi, Return, Value
from mapanare.mir_opt import MIROptLevel, optimize_module
from mapanare.parser import parse
from mapanare.payload_ownership import fresh_results, moved_payloads
from mapanare.types import TypeInfo, TypeKind

HELPERS = """
struct P:
    items: List<Int>
struct H:
    last: Option<P>
fn mk(n: Int) -> P = new P { items: [n] }
fn some(n: Int) -> Option<P>:
    if n < 0: return none
    return Some(mk(n))
fn ok(n: Int) -> Result<P, String>:
    if n < 0: return Err("bad")
    return Ok(mk(n))
fn through(n: Int) -> Option<P>:
    if n > 9: return through(n - 1)
    let o = some(n)
    return o
fn stored(h: H) -> Option<P>:
    return h.last
fn given(o: Option<P>) -> Option<P>:
    return o
fn kept(n: Int) -> Option<P>:
    let o = some(n)
    let h = new H { last: o }
    print(str(count(h.last)))
    return o
fn either(h: H, n: Int) -> Option<P>:
    if n > 0: return some(n)
    return stored(h)
fn count(o: Option<P>) -> Int:
    match o:
        Some(p) => return len(p.items)
        _ => return 0
"""

MAIN = """
fn main():
    let h = new H { last: some(1) }
    f(h)
    print(str(count(either(h, 1))) + str(count(through(1))) + str(count(given(kept(1)))))
    match ok(1):
        Ok(p) => print(str(len(p.items)))
        Err(e) => print(e)
"""

LEVELS = [MIROptLevel.O0, MIROptLevel.O2]


def _match(container: str, indent: int = 4) -> str:
    """A match that reads the struct in ``container``."""
    arms = ["    Some(p) => print(str(p.items[0]))", '    _ => print("none")']
    return "".join(" " * indent + line + "\n" for line in [f"match {container}:", *arms])


@pytest.mark.parametrize("level", LEVELS)
def test_fresh_results(level: MIROptLevel) -> None:
    source = HELPERS + "fn f(h: H):\n" + _match("h.last") + MAIN
    module, _ = optimize_module(lower(parse(source)), level)
    assert fresh_results(module.functions) == {"some", "ok", "through"}


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize(
    "body,expected",
    [
        (_match("some(1)"), [True]),
        ("    let o = some(1)\n" + _match("o"), [True]),
        # The struct belongs to something else, or to more than one match.
        (_match("stored(h)"), [False]),
        (_match("h.last"), [False]),
        ("    let o = some(1)\n" + _match("o") * 2, [False, False]),
        # In a loop, every pass needs a container of its own.
        ("    for i in 0..3:\n" + _match("some(i)", 8), [True]),
        ("    let o = some(1)\n    for i in 0..3:\n" + _match("o", 8), [False]),
    ],
)
def test_moved_payloads(body: str, expected: list[bool], level: MIROptLevel) -> None:
    source = HELPERS + "fn f(h: H):\n" + body + MAIN
    module, _ = optimize_module(lower(parse(source)), level)
    fn = next(fn for fn in module.functions if fn.name == "f")
    moved = moved_payloads(fn, _cycles(fn)[1], fresh_results(module.functions))
    payloads = [
        inst.dest.name
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, EnumPayload)
    ]
    assert [name in moved for name in payloads] == expected


def test_a_path_without_a_value_keeps_the_result_new() -> None:
    """Lowering returns zeros where a match can fall through."""
    option = MIRType(TypeInfo(TypeKind.OPTION, args=[TypeInfo(TypeKind.INT)]))
    merged = Value("%merged", option)
    phi = Phi(dest=merged, incoming=[("entry", Value("zeroinitializer", option))])
    block = BasicBlock(label="entry", instructions=[phi, Return(val=merged)])
    fn = MIRFunction(name="f", params=[], return_type=option, blocks=[block])
    assert fresh_results([fn]) == {"f"}
