"""Who releases what an ``Option`` or ``Result`` holds.

Every program matches, ignores, returns or replaces the contents, in loops and
on early returns, and has to release each of them exactly once.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from tests.integration.both_compilers import build_runtime, run_program
from tests.integration.test_scopes_and_closures import ALL_BACKENDS, _link

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"),
    reason="Linux Clang and sanitizers required",
)

PROGRAMS = {
    "match-in-a-loop": (
        """fn work(n: Int) -> Result<List<String>, String>:
    if n % 3 == 0: return Err("bad " + str(n))
    return Ok(["v" + str(n)])
fn main():
    let mut bad: Int = 0
    for i in 0..30:
        let r: Result<List<String>, String> = work(i)
        match r:
            Err(_) => { bad = bad + 1 }
            Ok(_) => {}
    print(bad)
""",
        """10
""",
    ),
    "match-the-same-option-twice": (
        """fn find(n: Int) -> Option<String>:
    if n % 2 == 0: return None
    return Some("s" + str(n))
fn main():
    let o: Option<String> = find(3)
    match o:
        Some(s) => print(s)
        None => print("none")
    match o:
        Some(s) => print(s + "!")
        None => print("none")
""",
        """s3
s3!
""",
    ),
    "question-mark-changes-the-ok-type": (
        """fn work(n: Int) -> Result<String, String>:
    if n == 0: return Err("zero" + str(n))
    return Ok("ok" + str(n))
fn both(n: Int) -> Result<Int, String>:
    let s: String = work(n)?
    return Ok(len(s))
fn main():
    for i in 0..3:
        match both(i):
            Ok(v) => print(v)
            Err(e) => print(e)
""",
        """zero0
3
3
""",
    ),
    "structs-with-lists": (
        """struct Item:
    name: String
    tags: List<String>
fn find(items: List<Item>, name: String) -> Option<Item>:
    for i in 0..len(items):
        if items[i].name == name: return Some(items[i])
    return None
fn parse(n: Int) -> Result<Item, String>:
    if n % 2 == 0: return Err("bad " + str(n))
    return Ok(new Item { name: "i" + str(n), tags: ["t" + str(n)] })
fn size(n: Int) -> Result<Int, String>:
    let it: Item = parse(n)?
    return Ok(len(it.tags) + len(it.name))
fn first(n: Int) -> Option<String>:
    let xs: List<Item> = [new Item { name: "q" + str(n), tags: [] }]
    let found: Item = find(xs, "q1")?
    return Some(found.name + "!")
fn show(r: Result<Item, String>) -> String:
    match r:
        Ok(it) => return it.name + it.tags[0]
        Err(e) => return e
fn main():
    for i in 0..4:
        match size(i):
            Ok(v) => print(v)
            Err(e) => print(e)
        match first(i):
            Some(s) => print(s)
            None => print("none")
        let r: Result<Item, String> = parse(i)
        print(show(r))
        print(show(r))
        match r:
            Ok(it) => print(it.tags[0])
            _ => print("ignored")
    let mut last: Result<String, String> = Err("none" + str(0))
    for i in 0..3:
        last = Ok("last" + str(i))
    match last:
        Ok(s) => print(s)
        Err(e) => print(e)
    let mut xs: List<Result<Int, String>> = []
    xs.push(Ok(1))
    xs.push(Err("no"))
    for i in 0..len(xs):
        match xs[i]:
            Ok(v) => print(v)
            Err(e) => print(e)
""",
        """bad 0
none
bad 0
bad 0
ignored
3
q1!
i1t1
i1t1
t1
bad 2
none
bad 2
bad 2
ignored
3
none
i3t3
i3t3
t3
last2
1
no
""",
    ),
    "maps-lists-and-nested-options": (
        """struct Item:
    name: String
    tags: List<String>
fn pick(o: Option<String>) -> String:
    match o:
        Some(s) => return s
        None => return "-"
fn twice(o: Option<String>) -> String:
    let mut out: String = ""
    match o:
        Some(s) => { out = s }
        None => { out = "-" }
    match o:
        Some(s) => { out = out + s }
        None => { out = out + "-" }
    return out
fn keep(o: Option<String>, store: List<String>) -> Int:
    match o:
        Some(s) => { store.push(s) }
        None => { store.push("none") }
    return len(store)
fn pairs(n: Int) -> Result<Map<String, Int>, List<String>>:
    if n > 1: return Err(["e" + str(n), "f"])
    let mut m: Map<String, Int> = #{}
    m["k" + str(n)] = n
    return Ok(m)
fn nest(n: Int) -> Result<Option<String>, String>:
    if n == 0: return Ok(None)
    if n == 1: return Err("one" + str(n))
    return Ok(Some("v" + str(n)))
fn early(n: Int) -> String:
    for i in 0..n:
        let n: String = str(i)
        let r: Result<String, String> = if i == 2 { Err("stop" + n) } else { Ok("go" + n) }
        match r:
            Ok(_) => { }
            Err(e) => { return e }
    return "end"
fn main():
    let o: Option<String> = Some("abc" + str(1))
    print(pick(o))
    print(twice(o))
    print(pick(Some("zz" + str(2))))
    print(pick(None))
    let mut store: List<String> = []
    print(keep(o, store))
    for i in 0..3:
        match pairs(i):
            Ok(m) => print(len(m))
            Err(l) => print(l[0])
        match nest(i):
            Ok(Some(s)) => print(s)
            Ok(None) => print("nothing")
            Err(e) => print(e)
    print(early(2))
    print(early(5))
""",
        """abc1
abc1abc1
zz2
-
1
1
nothing
1
one1
e2
v2
end
stop2
""",
    ),
    "if-and-match-choose-the-variant": (
        """fn f(n: Int) -> Option<String>:
    let r: Option<String> = match n:
        0 => None
        1 => Some("one" + str(n))
        _ => { if n > 5 { Some("big") } else { None } }
    return r
fn g(n: Int) -> Result<List<Int>, String>:
    return if n == 0 { Err("z") } else if n == 1 { Ok([]) } else { Ok([n]) }
fn main():
    for i in 0..8:
        match f(i):
            Some(s) => print(s)
            None => print("-")
    for i in 0..3:
        match g(i):
            Ok(l) => print(len(l))
            Err(e) => print(e)
""",
        """-
one1
-
-
-
-
big
big
z
0
1
""",
    ),
    "enums-as-errors": (
        """enum Bad:
    Missing(String)
    Range(Int, String)
    Empty
struct Conf:
    name: String
    size: Int
fn text(e: Bad) -> String:
    match e:
        Missing(s) => return "missing " + s
        Range(n, s) => return s + str(n)
        Empty => return "empty"
fn load(n: Int) -> Result<Conf, Bad>:
    if n == 0: return Err(Missing("k" + str(n)))
    if n == 1: return Err(Range(n, "r" + str(n)))
    if n == 2: return Err(Empty)
    return Ok(new Conf { name: "c" + str(n), size: n })
fn size(n: Int) -> Result<Int, Bad>:
    let c: Conf = load(n)?
    return Ok(c.size)
fn again(n: Int) -> Result<Int, Bad>:
    let r: Result<Int, Bad> = size(n)
    match r:
        Ok(v) => { return Ok(v + 1) }
        Err(e) => { return Err(e) }
fn same(n: Int) -> Result<Int, Bad>:
    let v: Int = size(n)?
    return Ok(v)
fn main():
    let mut kept: List<Bad> = []
    let mut last: String = ""
    for i in 0..4:
        match load(i):
            Ok(c) => print(c.name)
            Err(e) => print(text(e))
        match again(i):
            Ok(v) => print(v)
            Err(e) => { last = text(e) }
        match same(i):
            Ok(v) => print(v)
            Err(e) => { kept.push(e) }
        match size(i):
            Err(Missing(s)) => { last = s }
            Err(_) => print("other")
            Ok(v) => print(v)
    print(last)
    for i in 0..len(kept): print(text(kept[i]))
""",
        """missing k0
r11
other
empty
other
c3
4
3
3
empty
missing k0
r11
empty
""",
    ),
}

# A list does not release the enums in it yet, on either compiler.
LEAKS = {"enums-as-errors"}


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("payload-runtime"))


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize("case", PROGRAMS)
def test_contents_are_released_once(
    case: str, backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    source, expected = PROGRAMS[case]
    program = _link(backend, source, runtime, tmp_path)
    # The C backend does not release every value yet.
    run = run_program(program, leaks=backend != "c-O2" and case not in LEAKS)
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
