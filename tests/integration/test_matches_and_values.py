"""Matches, options, results and owned values behave the same on every backend."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.both_compilers import BACKENDS, build_runtime, run_program
from tests.integration.test_reviewed_defects import _link

ALL_BACKENDS = [*BACKENDS, "c-O2"]

# name: (program, output)
PROGRAMS = {
    "let-else-owner": (
        """struct Row { name: String, tags: List<String> }
fn find(n: Int) -> Option<Row>:
    if n % 2 == 0:
        let row = new Row { name: "r" + str(n), tags: ["t" + str(n), "u"] }
        return Some(row)
    return None
fn use_row(n: Int) -> String:
    let Some(row) = find(n) else { return "none" }
    return row.name + row.tags[0]
fn main():
    for i in 0..4: print(use_row(i))
""",
        """r0t0
none
r2t2
none
""",
    ),
    "many-owners": (
        """fn make(n: Int) -> List<String>:
    let mut xs: List<String> = []
    for i in 0..n: xs.push("s" + str(i))
    return xs
fn main():
    let sizes: List<Int> = [1023, 1024, 1025, 2049]
    for n in sizes:
        let xs = make(n)
        let mut ys = xs
        ys[n - 1] = "last"
        print(xs[n - 1] + ys[n - 1] + str(len(ys)))
""",
        """s1022last1023
s1023last1024
s1024last1025
s2048last2049
""",
    ),
    "list-in-struct-pushed": (
        """struct Bag { items: List<String>, count: Int }
fn add(b: Bag, s: String) -> Bag:
    let mut c = b
    c.items.push(s + "!")
    c.count = c.count + 1
    return c
fn main():
    let a = new Bag { items: ["x" + str(0)], count: 1 }
    let b = add(a, "y" + str(1))
    let c = add(b, "z" + str(2))
    print(str(len(a.items)) + str(len(b.items)) + str(len(c.items)))
    for s in c.items: print(s)
""",
        """123
x0
y1!
z2!
""",
    ),
    "wide-record": (
        """struct W:
    a: List<Int>
    b: List<Int>
    c: String
    d: List<String>
    e: Map<Int, Int>
    f: String
    g: List<Int>
    h: Int
fn make(n: Int) -> W:
    let c = "c" + str(n)
    let d = ["d" + str(n)]
    return new W { a: [n], b: [n, n], c: c, d: d, e: #{n: n}, f: "f" + str(n), g: [], h: n }
fn main():
    let mut last = make(0)
    for i in 0..20:
        let w = make(i)
        if i % 7 == 3: last = w
    print(last.c + last.d[0] + last.f + str(last.h) + str(last.e[17]))
    let copy = last
    last.a.push(9)
    print(str(len(copy.a)) + str(len(last.a)))
""",
        """c17d17f171717
12
""",
    ),
    "arithmetic-mix": (
        """fn main():
    let a = 7
    let b = -2
    print(a / b)
    print(a % b)
    print(1.0 / 4.0)
    print(-0.0)
    let mut n = 1
    for i in 0..62: n = n * 2
    print(n)
    print(1 < 2 && 2 < 3 || false)
""",
        """-3
1
0.250000
-0.000000
4611686018427387904
true
""",
    ),
    "map-literal-list": (
        """fn main():
    let mut m: Map<String, List<String>> = #{}
    m["a"] = ["v" + str(1)]
    print(m["a"][0])
""",
        """v1
""",
    ),
    "map-list-replaced": (
        """fn main():
    let mut m: Map<String, List<String>> = #{}
    m["a"] = ["v" + str(1)]
    m["a"] = ["w" + str(1)]
    print(m["a"][0])
""",
        """w1
""",
    ),
    "map-list-int": (
        """fn main():
    let mut m: Map<String, List<Int>> = #{}
    m["a"] = [1]
    m["a"] = [2]
    print(m["a"][0])
""",
        """2
""",
    ),
    "opt-field-once": (
        """struct N { next: Option<String>, id: Int }
fn main():
    let n = new N { next: Some("a" + str(1)), id: 1 }
    match n.next:
        Some(s) => print(s)
        None => print("none")
""",
        """a1
""",
    ),
    "res-list-rewrap": (
        """fn step(n: Int) -> Result<List<String>, String>:
    if n == 0: return Err("zero" + str(n))
    return Ok(["ok" + str(n), "b"])
fn again(n: Int) -> Result<List<String>, String>:
    match step(n):
        Ok(v) => return Ok(v)
        Err(e) => return Err(e)
fn main():
    for i in 0..2:
        match again(i):
            Ok(v) => print(v[0])
            Err(e) => print(e)
""",
        """zero0
ok1
""",
    ),
    "match-local-types": (
        """struct P { x: Int, name: String }
fn pick(o: Option<Int>) -> String:
    let n = match o:
        Some(v) => v + 1
        None => 0
    return "n" + str(n)
fn text(o: Option<Int>) -> Int:
    let s = match o:
        Some(v) => "some" + str(v)
        None => "none"
    return len(s)
fn point(o: Option<Int>) -> Float:
    let p = match o:
        Some(v) => new P { x: v, name: "p" + str(v) }
        None => new P { x: 0, name: "zero" }
    print(p.name)
    return 0.5
fn wrap(n: Int) -> Option<String>:
    let inner: Option<Int> = match n:
        0 => None
        _ => Some(n * 2)
    match inner:
        Some(v) => return Some("w" + str(v))
        None => return None
fn main():
    print(pick(Some(4)))
    print(pick(None))
    print(text(Some(12)))
    print(text(None))
    print(point(Some(3)))
    print(point(None))
    for i in 0..2:
        match wrap(i):
            Some(s) => print(s)
            None => print("no")
""",
        """n5
n0
6
4
p3
0.500000
zero
0.500000
no
w2
""",
    ),
    "if-local-types": (
        """struct P { x: Int, name: String }
fn pick(b: Bool) -> String:
    let n = if b { 4 } else { 5 }
    return "n" + str(n)
fn point(b: Bool) -> Float:
    let p = if b { new P { x: 1, name: "one" } } else { new P { x: 2, name: "two" } }
    print(p.name + str(p.x))
    return 1.5
fn main():
    print(pick(true))
    print(pick(false))
    print(point(true))
    print(point(false))
""",
        """n4
n5
one1
1.500000
two2
1.500000
""",
    ),
    "negative-zero": (
        """fn neg(x: Float) -> Float:
    return -x
fn main():
    print(-0.0)
    print(neg(0.0))
    print(0.0 - 0.0)
    let z = 0.0
    print(-z)
""",
        """-0.000000
-0.000000
0.000000
-0.000000
""",
    ),
    "match-text": (
        """fn f(s: String) -> Int:
    match s:
        "a" => return 1
        "bc" => return 2
        _ => return 0
fn main():
    print(f("a"))
    print(f("b" + "c"))
    print(f("zz"))
    print(f(""))
""",
        """1
2
0
0
""",
    ),
    "match-ints": (
        """fn f(n: Int) -> String:
    match n:
        0 => return "zero"
        -1 => return "minus"
        7 => return "seven"
        _ => return "other"
fn main():
    print(f(0))
    print(f(-1))
    print(f(7))
    print(f(8))
""",
        """zero
minus
seven
other
""",
    ),
    "match-bool": (
        """fn f(b: Bool) -> String:
    match b:
        true => return "yes"
        false => return "no"
fn main():
    print(f(true))
    print(f(1 > 2))
""",
        """yes
no
""",
    ),
    "match-guard-binding": (
        """fn f(n: Int) -> Int:
    match n:
        0 => return 100
        x if x > 10 => return x * 2
        x => return x
fn main():
    print(f(0))
    print(f(11))
    print(f(3))
""",
        """100
22
3
""",
    ),
    "match-text-value": (
        """fn main():
    let kinds = ["add", "sub", "nop"]
    for k in kinds:
        let n = match k:
            "add" => 1
            "sub" => -1
            _ => 0
        print(k + str(n))
""",
        """add1
sub-1
nop0
""",
    ),
    "match-float": (
        """fn f(x: Float) -> Int:
    match x:
        0.5 => return 1
        2.0 => return 2
        _ => return 0
fn main():
    print(f(0.5))
    print(f(2.0))
    print(f(0.7))
""",
        """1
2
0
""",
    ),
    "match-nested-literal": (
        """fn f(o: Option<Int>) -> String:
    match o:
        Some(0) => return "zero"
        Some(n) => return "n" + str(n)
        None => return "none"
fn main():
    print(f(Some(0)))
    print(f(Some(3)))
    print(f(None))
""",
        """zero
n3
none
""",
    ),
    "wrap-places": (
        """struct P { x: Int, name: String }
struct H { a: Option<String>, b: Option<P>, c: Option<Float> }
fn count(o: Option<String>) -> Int:
    match o:
        Some(s) => return len(s)
        None => return -1
fn show(h: H) -> String:
    let a = match h.a:
        Some(s) => s
        None => "-"
    let c = match h.c:
        Some(f) => str(f)
        None => "-"
    return a + "," + c
fn main():
    print(count(None))
    print(count(Some("abc")))
    let mut h = new H { a: None, b: None, c: None }
    print(show(h))
    h.c = Some(2.5)
    h.b = Some(new P { x: 1, name: "n" })
    match h.b:
        Some(p) => print(p.name)
        None => print("nothing")
    h.b = None
    match h.b:
        Some(p) => print(p.name)
        None => print("nothing")
    print(show(h))
    let mut o: Option<Float> = None
    o = Some(0.25)
    match o:
        Some(f) => print(f)
        None => print("none")
    o = None
    match o:
        Some(f) => print(f)
        None => print("none")
""",
        """-1
3
-,-
n
nothing
-,2.5
0.250000
none
""",
    ),
    "result-local": (
        """fn risky(n: Int) -> Result<Float, String>:
    if n == 0: return Err("zero")
    return Ok(1.5)
fn main():
    let mut r: Result<Float, String> = Ok(0.5)
    match r:
        Ok(f) => print(f)
        Err(e) => print(e)
    r = Err("bad")
    match r:
        Ok(f) => print(f)
        Err(e) => print(e)
    r = risky(1)
    match r:
        Ok(f) => print(f)
        Err(e) => print(e)
""",
        """0.500000
bad
1.500000
""",
    ),
    "list-of-options": (
        """fn main():
    let xs: List<Option<Int>> = [Some(1), None, Some(3)]
    let mut t = 0
    for x in xs:
        match x:
            Some(n) => t = t + n
            None => t = t + 100
    print(t)
""",
        """104
""",
    ),
    "result-argument": (
        """struct R { last: Result<Float, String>, n: Int }
fn show(r: Result<Float, String>) -> String:
    match r:
        Ok(f) => return str(f)
        Err(e) => return e
fn other(n: Int) -> Result<Int, Int>:
    let r: Result<Float, String> = Err("inner")
    print(show(r))
    return Err(n)
fn main():
    print(show(Ok(2.5)))
    print(show(Err("wrong")))
    let mut h = new R { last: Err("start"), n: 1 }
    print(show(h.last))
    h.last = Ok(4.5)
    print(show(h.last))
    match other(3):
        Ok(n) => print(n)
        Err(n) => print(n + 1)
""",
        """2.5
wrong
start
4.5
inner
4
""",
    ),
}


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("values-runtime"))


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize("case", PROGRAMS)
def test_program(case: str, backend: str, runtime: list[Path], tmp_path: Path) -> None:
    source, expected = PROGRAMS[case]
    # The C backend does not release every value yet.
    program = _link(backend, source, runtime, tmp_path)
    run = run_program(program, leaks=backend != "c-O2")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected


NAMES = (
    "find split pop write read time exit index remove double register static trim length".split()
)


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize("name", NAMES)
def test_function_name(name: str, backend: str, runtime: list[Path], tmp_path: Path) -> None:
    """A program may use the names of runtime, C library and C language functions."""
    source = f"fn {name}(a: Int) -> Int:\n    return a + 1\n\nfn main():\n    print({name}(4))\n"
    run = run_program(_link(backend, source, runtime, tmp_path), leaks=backend != "c-O2")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == "5\n"
