"""Writes through list parameters (docs/SPEC.md section 4.5) on every backend.

A write to an element reaches the caller's list. A `let` copy made earlier
keeps the old elements. Growing, reassigning or setting a field of a parameter
changes only the callee's copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_c
from mapanare.mir_opt import MIROptLevel
from tests.integration.test_nested_container_ownership import (
    ROOT,
    WRITES_THROUGH_PARAMETERS,
    _check,
)

pytest_plugins = ["tests.integration.test_map_return_ownership"]

CASES = {
    # Int elements: the callee's own changes, copies and an aliased argument.
    "flat": (
        """
fn put(xs: List<Int>, i: Int, v: Int):
    xs[i] = v
fn grow(xs: List<Int>, n: Int) -> Int:
    for i in 0..n: xs.push(i)
    xs[0] = 77
    return len(xs)
fn keepold(xs: List<Int>) -> Int:
    let old = xs
    xs[0] = 100
    return old[0]
fn local(xs: List<Int>) -> Int:
    let mut ys = xs
    ys[0] = 55
    ys.push(5)
    return ys[0] + xs[0]
fn re(q: List<Int>) -> Int:
    let mut xs = q
    xs = [8, 9]
    xs[0] = 7
    return xs[0]
fn both(a: List<Int>, b: List<Int>) -> Int:
    a[0] = 31
    return b[0]
fn main():
    let mut a = [1, 2, 3]
    let k = a
    a[0] = 9
    a.push(4)
    print(str(a[0]) + " " + str(k[0]) + " " + str(len(a)))
    put(a, 1, 20)
    a.push(6)
    put(a, 2, 30)
    print(str(a[1]) + " " + str(a[2]) + " " + str(len(a)) + " " + str(k[1]))
    print(str(grow(a, 1)) + " " + str(grow(a, 40)) + " " + str(a[0]) + " " + str(len(a)))
    print(str(keepold(a)) + " " + str(a[0]))
    print(str(local(a)) + " " + str(a[0]) + " " + str(len(a)))
    print(str(re(a)) + " " + str(a[0]))
    print(str(both(a, a)) + " " + str(a[0]))
    let mut rows = [[1, 2], [3, 4]]
    let old = rows
    put(rows[1], 0, 40)
    print(str(rows[1][0]) + " " + str(old[1][0]))
    for i in 0..3:
        put(rows[0], 0, i)
        a.push(i)
        put(a, 0, a[0] + i)
    print(str(rows[0][0]) + " " + str(a[0]) + " " + str(len(a)))
""",
        """
9 1 4
20 30 5 2
6 45 9 5
9 100
155 100 5
7 100
100 31
40 3
2 34 8
""".lstrip(),
    ),
    # Writes that go through struct fields and elements of the parameter.
    "nested": (
        """
struct In:
    xs: List<String>
    ks: List<Int>
struct Out:
    a: In
    bs: List<In>
    tag: String
fn s(n: Int) -> String = "s" + str(n)
fn deep(o: Out, i: Int):
    o.a.xs[0] = s(i)
    o.bs[0].xs[0] = s(i + 1)
    o.bs[1].ks[0] = i
fn own(o: Out) -> Out:
    o.a.xs[0] = "own"
    o.a = new In { xs: ["n"], ks: [1] }
    return o
fn grow(o: Out) -> Int:
    o.bs[0].xs[0] = "through"
    o.bs.push(new In { xs: ["p"], ks: [] })
    return len(o.bs)
fn sub(i: In, k: Int):
    i.ks[0] = k
    i.xs[0] = "sub" + str(k)
fn rows(bs: List<In>):
    for b in bs:
        b.xs[0] = "loop"
    sub(bs[0], 5)
    let c = bs[1]
    sub(c, 6)
fn one(i: In) -> String = " " + i.xs[0] + str(i.ks[0])
fn show(l: String, o: Out):
    print(l + one(o.a) + one(o.bs[0]) + one(o.bs[1]) + " " + str(len(o.bs)) + o.tag)
fn make(n: Int) -> Out:
    let bs = [new In { xs: ["b0"], ks: [0] }, new In { xs: ["b1"], ks: [1] }]
    return new Out { a: new In { xs: [s(n)], ks: [n] }, bs: bs, tag: "t" }
fn main():
    for k in 0..2:
        let mut o = make(k)
        let keep = o
        deep(o, 7)
        show("deep", o)
        show("keep", keep)
        let p = own(o)
        show("own", p)
        show("after", o)
        print(str(grow(o)))
        show("grow", o)
        sub(o.a, 3)
        sub(o.bs[1], 4)
        show("sub", o)
        rows(o.bs)
        show("rows", o)
        show("keep", keep)
        let mut list = [make(1), make(2)]
        let old = list
        deep(list[1], 9)
        sub(list[0].a, 8)
        show("l0", list[0])
        show("l1", list[1])
        show("o1", old[1])
""",
        """
deep s70 s80 b17 2t
keep s00 b00 b11 2t
own n1 s80 b17 2t
after s70 s80 b17 2t
3
grow s70 s80 b17 2t
sub sub33 s80 sub44 2t
rows sub33 sub55 sub44 2t
keep s00 b00 b11 2t
l0 sub88 b00 b11 2t
l1 s92 s100 b19 2t
o1 s22 b00 b11 2t
deep s71 s80 b17 2t
keep s11 b00 b11 2t
own n1 s80 b17 2t
after s71 s80 b17 2t
3
grow s71 s80 b17 2t
sub sub33 s80 sub44 2t
rows sub33 sub55 sub44 2t
keep s11 b00 b11 2t
l0 sub88 b00 b11 2t
l1 s92 s100 b19 2t
o1 s22 b00 b11 2t
""".lstrip(),
    ),
    # `self` follows the same rule.
    "methods": (
        """
struct Grid:
    cells: List<List<Int>>
    w: Int
impl Grid:
    fn set(self, x: Int, y: Int, v: Int):
        self.cells[y][x] = v
    fn fill(self, v: Int):
        for y in 0..len(self.cells):
            for x in 0..self.w:
                self.set(x, y, v + x * y)
    fn row(self, y: Int) -> List<Int>:
        return self.cells[y]
    fn sum(self) -> Int:
        let mut t = 0
        for r in self.cells:
            for c in r: t = t + c
        return t
    fn widened(self) -> Grid:
        for y in 0..len(self.cells): self.cells[y].push(0)
        self.w = self.w + 1
        return self
struct World:
    grids: List<Grid>
    best: Grid
fn touch(w: World):
    w.grids[0].set(0, 0, 100)
    w.best.fill(3)
    w.grids[1].cells[0] = w.best.row(1)
fn main():
    let mut g = new Grid { cells: [[0, 0], [0, 0]], w: 2 }
    let before = g
    g.fill(1)
    print(str(g.sum()) + " " + str(before.sum()))
    let r = g.row(1)
    g.set(0, 1, 50)
    print(str(r[0]) + " " + str(g.row(1)[0]))
    let wide = g.widened()
    print(str(wide.w) + str(len(wide.cells[0])) + " " + str(g.w) + str(len(g.cells[0])))
    let mut w = new World { grids: [g, g], best: before }
    let old = w
    touch(w)
    print(str(w.grids[0].sum()) + " " + str(w.grids[1].sum()) + " " + str(w.best.sum()))
    print(str(old.grids[0].sum()) + " " + str(old.grids[1].sum()))
    print(str(old.best.sum()) + " " + str(g.sum()))
""",
        """
5 0
1 50
33 22
153 59 13
54 54
0 54
""".lstrip(),
    ),
    # Lists held in a loop when it returns, breaks or continues.
    "early-exit": (
        """
fn s(n: Int) -> String = "s" + str(n)
fn first_long(n: Int) -> List<String>:
    for i in 0..n:
        let row: List<String> = [s(i), s(i * 2)]
        if i == 3: return row
        if i == 1: continue
        let mut other = row
        other.push(s(i + 5))
        if len(other[2]) > 2: break
    return ["none"]
fn pick(n: Int) -> List<Int>:
    let mut best: List<Int> = []
    while len(best) < n:
        let next = best
        best = next + [len(best)]
        if len(best) == 7: return best
    return best
fn cond(n: Int) -> Int:
    let mut total = 0
    let mut held: List<String> = []
    for i in 0..n:
        if i % 2 == 0:
            held = [s(i)]
        else:
            let part = [s(i), s(i)]
            held = held + part
        for w in held:
            total = total + len(w)
        let words = "a b c".split(" ")
        total = total + len(words)
        if total > 1000: return total
    return total
fn nest(n: Int) -> Int:
    let mut all: List<List<String>> = []
    for i in 0..n:
        for j in 0..2:
            let r = [s(i), s(j)]
            if j == 1: all.push(r)
            all.push([s(j)])
        let last = all[len(all) - 1]
        all[0] = last
    return len(all)
fn main():
    for k in 0..6:
        let r = first_long(k)
        print(r[0] + str(len(r)))
    print(str(len(pick(3))) + str(len(pick(9))))
    print(str(cond(5)) + " " + str(nest(3)))
""",
        """
none1
none1
none1
none1
s32
s32
37
33 9
""".lstrip(),
    ),
    # A list that is the value of an `if` keeps its elements.
    "branch-value": (
        """
fn f() -> List<Int>:
    return [1, 2]
fn main():
    let mut d = [3]
    if d[0] == 3:
        let v = f()
    let k = if d[0] == 3 { f() } else { d }
    let j = if d[0] == 4 { f() } else { d }
    d[0] = 9
    print(str(k[0]) + str(j[0]) + str(d[0]))
""",
        """
139
""".lstrip(),
    ),
    # A list literal that no variable holds, built again on every pass.
    "loop-literal": (
        """
fn s(n: Int) -> String = "s" + str(n)
fn main():
    for i in 0..3:
        let a: List<String> = [s(i), s(i + 1)]
        print(a[0] + str(len(a)))
        print(str(len([s(i), "x"])))
        print(str(len([i, 2])))
""",
        """
s02
2
2
s12
2
2
s22
2
2
""".lstrip(),
    ),
}


# Two arguments of one call that are parts of the same variable.
TWO_PARTS = """struct Pair { a: List<Int>, b: List<Int> }
struct Row { cells: List<Int>, more: List<Int> }
struct Box { pair: Pair, rows: List<Row> }
fn set(xs: List<Int>, ys: List<Int>):
    xs[0] = xs[0] + 30
    ys[0] = ys[0] + 40
fn both(p: Pair, xs: List<Int>):
    p.a[0] = p.a[0] + 1
    xs[0] = xs[0] + 5
fn do_it(xs: List<Int>, __in_xs: List<Int>):
    let mut own = xs
    own.push(1)
    xs.push(9)
    __in_xs[0] = 100
fn once(log: List<Int>, n: Int) -> Int:
    log[0] = log[0] * 10 + n
    return n
fn main():
    let mut p = new Pair { a: [1], b: [2] }
    let kept = p
    set(p.a, p.b)
    print("${p.a[0]} ${p.b[0]} ${kept.a[0]} ${kept.b[0]}")
    let mut grid = [[1, 2], [3, 4], [5, 6]]
    set(grid[0], grid[2])
    print("${grid[0][0]} ${grid[1][0]} ${grid[2][0]}")
    for i in 0..3:
        for j in 0..3:
            let mut g = [[1], [2], [3]]
            let old = g
            set(g[i], g[j])
            print("${g[0][0]} ${g[1][0]} ${g[2][0]} ${old[0][0]} ${old[1][0]} ${old[2][0]}")
    let rows = [new Row { cells: [1], more: [2] }, new Row { cells: [3], more: [4] }]
    let mut box = new Box { pair: p, rows: rows }
    let k = 1
    for i in 0..2:
        set(box.rows[i].cells, box.rows[k].more)
        set(box.rows[k].cells, box.rows[i].cells)
    set(box.pair.b, box.rows[0].more)
    both(box.pair, box.pair.b)
    both(box.pair, box.rows[1].more)
    let r = box.rows
    print("${r[0].cells[0]} ${r[0].more[0]} ${r[1].cells[0]} ${r[1].more[0]}")
    print("${box.pair.a[0]} ${box.pair.b[0]} ${p.a[0]} ${p.b[0]}")
    let mut mine = [1]
    let mut given = [2]
    do_it(mine, given)
    print("${len(mine)} ${given[0]}")
    let log = [0]
    set(grid[once(log, 1)], grid[once(log, 2)])
    print("${log[0]} ${grid[1][0]} ${grid[2][0]}")
"""


def _two_parts() -> str:
    lines = ["31 42 1 2", "31 3 45"]
    for i in range(3):
        for j in range(3):
            g = [1, 2, 3]
            if i != j:
                g[j] += 40
            g[i] += 30
            lines.append(" ".join(map(str, [*g, 1, 2, 3])))
    cells, more = [1, 3], [2, 4]
    for i in range(2):
        cells[i] += 30
        more[1] += 40
        cells[1] += 30
        if i != 1:
            cells[i] += 40
    pair = [31, 42 + 30]
    more[0] += 40
    pair[0] += 2
    more[1] += 5
    lines.append(f"{cells[0]} {more[0]} {cells[1]} {more[1]}")
    lines.append(f"{pair[0]} {pair[1]} 31 42")
    lines += ["1 100", "12 33 85"]
    return "\n".join(lines) + "\n"


CASES["two-parts"] = (TWO_PARTS, _two_parts())

LEVELS = [MIROptLevel.O0, MIROptLevel.O2]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize(
    "backend, mir_opt",
    [("native", MIROptLevel.O2), *(("bootstrap", level) for level in LEVELS)],
)
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_list_parameters(
    case: str,
    backend: str,
    mir_opt: MIROptLevel,
    opt: str,
    instrumented_core: Path,
    tmp_path: Path,
) -> None:
    if sys.platform != "linux" or not shutil.which("clang"):
        pytest.skip("requires Linux/WSL and clang")
    source, expected = CASES[case]
    _check(source, expected, backend, opt, instrumented_core, tmp_path, mir_opt)


# Maps with struct, enum or list values, options and results never free the
# lists they hold, so nothing else may free one while they are alive.
CONTAINER_TYPES = """
enum E:
    A(List<String>)
    N(Int)
struct Box:
    items: List<String>
    name: String
fn s(n: Int) -> String = "s" + str(n)
fn make(n: Int) -> List<String>:
    return [s(n), s(n + 1)]
fn box(n: Int) -> Box:
    return new Box { items: make(n), name: s(n) }
fn some(n: Int) -> Option<List<String>>:
    let b = box(n)
    return Some(b.items)
fn ok(n: Int) -> Result<List<String>, String>:
    let b = box(n)
    return Ok(b.items)
fn enumerated(n: Int) -> E:
    let xs = make(n)
    return A(xs)
fn lists() -> String:
    let mut m: Map<String, List<String>> = #{}
    for i in 0..3:
        let b = box(i)
        m[b.name] = b.items
    for i in 3..6: m[s(i)] = make(i)
    for i in 6..9:
        let xs = make(i)
        m[s(i)] = xs
    return m["s1"][1] + m["s4"][1] + m["s7"][1]
fn second(o: Option<List<String>>) -> String:
    match o:
        Some(xs) => return xs[1]
        None => return "none"
fn options() -> String:
    let mut got: Option<List<String>> = Some(make(0))
    let mut text = ""
    for i in 1..5:
        let xs = make(i)
        if i < 3: got = Some(xs)
        text = text + second(got)
    let b = box(6)
    let done: Result<List<String>, String> = Ok(b.items)
    match done:
        Ok(xs) => return text + xs[1]
        Err(e) => return e
""".lstrip()

# The function that builds these containers is done with them when it returns.
INNER_CONTAINERS = CONTAINER_TYPES + """
fn main():
    for i in 0..2:
        print(lists())
        print(options())
"""

# These leave the function that builds them, which leaks what they hold.
RETURNED_CONTAINERS = CONTAINER_TYPES + """
fn enums() -> Int:
    let mut m: Map<String, E> = #{}
    for i in 0..3:
        let b = box(i)
        m[b.name] = N(i)
    match m["s1"]:
        A(xs) => return len(xs)
        N(n) => return n
fn main():
    print(str(enums()))
    let a = some(1)
    let b = ok(4)
    let c = enumerated(7)
    print(lists())
    match a:
        Some(xs) => print(xs[1])
        None => print("none")
    match b:
        Ok(xs) => print(xs[1])
        Err(e) => print(e)
    match c:
        A(xs) => print(xs[1])
        N(n) => print(str(n))
"""

# An `Option` or `Result` that a function got from somewhere else still belongs
# to that place, whatever a match on the result does.
BORROWED_STRUCTS = """
struct P:
    items: List<String>
    name: String
struct H:
    last: Option<P>
    n: Int
fn s(n: Int) -> String = "s" + str(n)
fn mk(n: Int) -> P = new P { items: [s(n), s(n + 1)], name: s(n) }
fn get(h: H) -> Option<P>:
    return h.last
fn wrap(p: P) -> Option<P>:
    return Some(p)
fn first(ps: List<P>) -> Option<P>:
    if len(ps) > 0: return Some(ps[0])
    return none
fn okay(p: P) -> Result<P, String>:
    let q = p
    return Ok(q)
fn show(o: Option<P>) -> String:
    match o:
        Some(p) => return p.items[1] + p.name
        _ => return "none"
fn keep(o: Option<P>) -> Option<P>:
    return o
fn local() -> String:
    let p = mk(20)
    let o = Some(p)
    let mut t = ""
    match o:
        Some(q) => t = q.items[0]
        _ => t = "none"
    return t + p.items[1] + p.name
fn main():
    let h = new H { last: Some(mk(1)), n: 1 }
    for i in 0..3:
        match get(h):
            Some(p) => print(p.items[1] + p.name)
            _ => print("none")
    print(show(h.last))
    let a = mk(5)
    for i in 0..2:
        match wrap(a):
            Some(p) => print(p.items[1] + p.name)
            _ => print("none")
        match okay(a):
            Ok(p) => print(p.items[0] + p.name)
            Err(e) => print(e)
    print(a.items[1] + a.name)
    let ps = [mk(7), mk(8)]
    for i in 0..2:
        match first(ps):
            Some(p) => print(p.items[1] + p.name)
            _ => print("none")
    print(ps[0].items[1] + ps[0].name)
    match keep(h.last):
        Some(p) => print(p.items[1] + p.name)
        _ => print("none")
    print(show(h.last))
    print(local())
"""

# A variable that is set in two places does not stand for either source. Lists
# of enums never free their elements.
TWO_SOURCES = """
enum Op:
    Num(Int)
    Name(String)
struct Place:
    code: List<Op>
    at: Int
fn text(o: Op) -> String:
    match o:
        Num(n) => return str(n)
        Name(s) => return s
fn grow(code: List<Op>, n: Int) -> Place:
    let mut c: List<Op> = code
    c.push(Op::Num(n))
    return new Place { code: c, at: n }
fn build(names: List<String>) -> String:
    let mut out = ""
    for b in 0..3:
        let mut code: List<Op> = []
        for i in 0..len(names):
            if i == 2:
                let place: Place = grow(code, i)
                code = place.code
            else:
                code.push(Op::Name(names[i]))
        for i in 0..len(code): out = out + text(code[i])
        out = out + "."
    return out
fn main():
    print(build(["a" + str(1), "b" + str(2), "c" + str(3), "d" + str(4)]))
"""

# A match only reads the struct in an `Option` or `Result`. One that a function
# returned is released only if a single match takes the struct out of it.
MATCHED_STRUCTS = """
struct P:
    items: List<String>
    name: String
struct H:
    last: Option<P>
    n: Int
fn s(n: Int) -> String = "s" + str(n)
fn mk(n: Int) -> P = new P { items: [s(n), s(n + 1)], name: s(n) }
fn find(n: Int) -> Option<P>:
    if n < 0: return none
    return Some(mk(n))
fn tryit(n: Int) -> Result<P, String>:
    if n < 0: return Err("bad")
    return Ok(mk(n))
fn peek(h: H) -> String:
    match h.last:
        Some(p) => return p.items[1]
        _ => return "none"
fn twice() -> String:
    let o = find(5)
    let mut t = ""
    match o:
        Some(p) => t = t + p.items[0]
        _ => t = t + "none"
    match o:
        Some(p) => t = t + p.items[1]
        _ => t = t + "none"
    return t
fn again() -> String:
    let o = find(8)
    let mut t = ""
    for i in 0..3:
        match o:
            Some(p) => t = t + p.name
            _ => t = t + "none"
    return t
fn each() -> String:
    let mut t = ""
    for i in 0..3:
        match find(i):
            Some(p) => t = t + p.items[1]
            _ => t = t + "none"
        match tryit(i - 1):
            Ok(p) => t = t + p.name
            Err(e) => t = t + e
    return t
fn main():
    let h = new H { last: Some(mk(1)), n: 1 }
    print(peek(h) + peek(h) + peek(h))
    print(twice())
    print(again())
    print(each())
"""


@pytest.mark.parametrize(
    "source, expected, detect_leaks",
    [
        (INNER_CONTAINERS, "s2s5s8\ns2s3s3s3s7\n" * 2, True),
        (RETURNED_CONTAINERS, "1\ns2s5s8\ns2\ns5\ns8\n", False),
        (MATCHED_STRUCTS, "s2s2s2\ns5s6\ns8s8s8\ns1bads2s0s3s1\n", False),
        (
            BORROWED_STRUCTS,
            "s2s1\n" * 4
            + "s6s5\ns5s5\n" * 2
            + "s6s5\n"
            + "s8s7\n" * 3
            + "s2s1\n" * 2
            + "s20s21s20\n",
            False,
        ),
        (TWO_SOURCES, "a1b22d4." * 3 + "\n", False),
    ],
    ids=["inner", "returned", "matched", "borrowed", "two-sources"],
)
@pytest.mark.parametrize("mir_opt", LEVELS)
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_containers_keep_their_lists(
    source: str,
    expected: str,
    detect_leaks: bool,
    mir_opt: MIROptLevel,
    opt: str,
    instrumented_core: Path,
    tmp_path: Path,
) -> None:
    if sys.platform != "linux" or not shutil.which("clang"):
        pytest.skip("requires Linux/WSL and clang")
    _check(source, expected, "bootstrap", opt, instrumented_core, tmp_path, mir_opt, detect_leaks)


# An enum from another module holds its payload like one from the same module,
# and a match on it keeps its default arm.
IMPORTED_ENUM = """
pub struct Leaf { name: String, tags: List<String> }
pub enum Node { Num(Int), Word(String), Tagged(Leaf, Int), Empty }
pub fn tagged(name: String, n: Int) -> Node:
    return Node::Tagged(new Leaf { name: name + str(n), tags: [name, str(n)] }, n)
pub fn text(node: Node) -> String:
    match node:
        Num(n) => return str(n)
        Word(w) => return w
        Tagged(leaf, n) => return leaf.name + leaf.tags[1] + str(n)
        _ => return "empty"
""".lstrip()

IMPORTS_ENUM = """
import nodes
struct Holder:
    nodes: List<Node>
    count: Int
fn add(h: Holder, node: Node) -> Holder:
    let mut nodes: List<Node> = h.nodes
    nodes.push(node)
    return new Holder { nodes: nodes, count: h.count + 1 }
fn same(node: Node) -> Node:
    match node:
        Num(n) => return Node::Num(n + 1)
        _ => return node
fn fill(n: Int) -> Holder:
    let mut h = new Holder { nodes: [], count: 0 }
    for i in 0..n:
        h = add(h, tagged("t", i))
        h = add(h, same(Node::Word("w" + str(i))))
        h = add(h, same(Node::Num(i)))
    return h
fn main():
    let h = fill(3)
    let mut out = str(h.count)
    for i in 0..len(h.nodes): out = out + " " + text(h.nodes[i])
    print(out + " " + text(same(Node::Empty)))
"""


@pytest.mark.parametrize("mir_opt", LEVELS)
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_imported_enums_keep_their_payloads(
    mir_opt: MIROptLevel, opt: str, instrumented_core: Path, tmp_path: Path
) -> None:
    if sys.platform != "linux" or not shutil.which("clang"):
        pytest.skip("requires Linux/WSL and clang")
    (tmp_path / "nodes.mn").write_text(IMPORTED_ENUM)
    expected = "9 t000 w0 1 t111 w1 2 t222 w2 3 empty\n"
    _check(IMPORTS_ENUM, expected, "bootstrap", opt, instrumented_core, tmp_path, mir_opt, False)


# The C backend has no list concatenation, which "early-exit" uses.
C_CASES = {name: case for name, case in CASES.items() if name != "early-exit"}
C_CASES["strings"] = WRITES_THROUGH_PARAMETERS


@pytest.mark.parametrize("case", C_CASES)
@pytest.mark.parametrize("mir_opt", LEVELS)
def test_list_parameters_in_c(
    case: str, mir_opt: MIROptLevel, instrumented_core: Path, tmp_path: Path
) -> None:
    clang = shutil.which("clang")
    if sys.platform != "linux" or not clang:
        pytest.skip("requires Linux/WSL and clang")
    source, expected = C_CASES[case]
    path = tmp_path / "lists.c"
    path.write_text(_compile_to_c(source, str(tmp_path / "lists.mn"), opt_level=mir_opt))
    exe = tmp_path / "lists"
    linked = subprocess.run(
        [
            clang,
            "-O1",
            "-g",
            "-w",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            f"-I{ROOT / 'runtime/native'}",
            str(path),
            str(instrumented_core),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert linked.returncode == 0, linked.stderr
    # Generated C never frees strings, so it cannot run under LeakSanitizer.
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1"}
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30, env=env)
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
