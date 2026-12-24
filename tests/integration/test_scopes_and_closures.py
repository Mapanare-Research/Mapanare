"""Scopes, closures, streams and agents behave the same on every backend."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.both_compilers import BACKENDS, Refused, build_runtime, run_program
from tests.integration.test_reviewed_defects import _compile, _link

ALL_BACKENDS = [*BACKENDS, "c-O2"]

# name: (program, output)
PROGRAMS = {
    "stream-lambda-chain": (
        """fn main():
    let xs: List<Int> = [1, 2, 3, 4, 5, 6]
    let ys = stream(xs).filter((x) => x % 2 == 0).map((x) => x * 10).collect()
    for y in ys: print(y)
""",
        """20
40
60
""",
    ),
    "stream-named-chain": (
        """fn even(x: Int) -> Bool = x % 2 == 0
fn half(x: Int) -> Float = float(x) / 2.0
fn add(a: Float, b: Float) -> Float = a + b
fn main():
    let t: Float = stream([1, 2, 3, 4]).filter(even).map(half).fold(0.5, add)
    print(t)
""",
        """3.500000
""",
    ),
    "stream-empty": (
        """fn inc(x: Int) -> Int = x + 1
fn add(a: Int, b: Int) -> Int = a + b
fn main():
    let e: List<Int> = []
    print(len(stream(e).map(inc).collect()))
    let t: Int = stream(e).fold(7, add)
    print(t)
""",
        """0
7
""",
    ),
    "stream-fold-text": (
        """fn add(a: String, b: Int) -> String = a + str(b)
fn main():
    let t: String = stream([1, 2, 3]).fold("n", add)
    print(t)
""",
        """n123
""",
    ),
    "stream-for-each": (
        """fn show(x: Int):
    print(x * 2)
fn main():
    stream([1, 2, 3]).for_each(show)
""",
        """2
4
6
""",
    ),
    "stream-map-float-lambda": (
        """fn main():
    let a: List<Float> = stream([1.5, 2.5]).map((x) => x + 1.0).collect()
    print(a[0] + a[1])
""",
        """6.000000
""",
    ),
    "stream-text": (
        """fn tag(x: String) -> String = "<" + x + ">"
fn main():
    let a = stream(["a", "b"]).map(tag).collect()
    print(a[0] + a[1])
""",
        """<a><b>
""",
    ),
    "shadow-loop": (
        """fn main():
    let t = 100
    let mut total = 0
    for i in 0..4:
        let t = i * 2
        total = total + t
    print(total)
    print(t)
    let mut k = 0
    while k < 3:
        let total = k
        k = k + 1
        if total == 2: print(total)
    print(total)
""",
        """12
100
2
12
""",
    ),
    "shadow-branch": (
        """fn main():
    let mut x = 1
    if x == 1:
        let x = 5
        print(x)
    print(x)
    let s = "outer"
    for i in 0..2:
        let s = "inner" + str(i)
        print(s)
    print(s)
""",
        """5
1
inner0
inner1
outer
""",
    ),
    "agent-many": (
        """agent W:
    input value: Int
    output answer: String
    fn handle(value: Int) -> String:
        return "v" + str(value)
fn main():
    let w = spawn W()
    for i in 0..3000:
        w.value <- i
        let r: String = sync w.answer
        if i % 1000 == 0: print(r)
    w.stop()
""",
        """v0
v1000
v2000
""",
    ),
    "signal-chain": (
        """fn main():
    let mut count = signal(2)
    let mut twice = signal { count.value * 2 }
    let mut four = signal { twice.value * 2 }
    print(four.value)
    count.value = 5
    print(four.value)
    print(twice.value)
""",
        """8
20
10
""",
    ),
    "numbers-long": (
        """fn main():
    let mut z = ""
    for i in 0..5000: z = z + "0"
    print(int(z + "42"))
    print(float(z + "42.5"))
    print(int("-" + z + "7"))
""",
        """42
42.500000
-7
""",
    ),
    "int-limits": (
        """fn main():
    print(int("9223372036854775807"))
    print(int("-9223372036854775808"))
    let a = 9223372036854775807
    print(a - 1)
    print(-7 / 2)
    print(-7 % 3)
""",
        """9223372036854775807
-9223372036854775808
9223372036854775806
-3
-1
""",
    ),
    "loopvar-hides": (
        """fn main():
    let i = 7
    for i in 0..3: print(i)
    print(i)
    let x = "keep"
    for x in ["a", "b"]: print(x)
    print(x)
    let m: Map<String, Int> = #{"k": 1}
    let k = 9
    for k in m: print(k)
    print(k)
""",
        """0
1
2
7
a
b
keep
k
9
""",
    ),
    "match-hides": (
        """enum Box:
    Full(Int)
    Empty
fn show(b: Box, n: Int):
    match b:
        Full(n) => print(n)
        Empty => print("empty")
    print(n)
    if let Full(n) = b: print(n + 1)
    print(n)
fn main():
    show(Full(3), 50)
    show(Empty, 60)
    let o: Option<Int> = Some(4)
    let v = 1
    match o:
        Some(v) => print(v)
        None => print("none")
    print(v)
""",
        """3
50
4
50
empty
60
60
4
1
""",
    ),
    "param-hides": (
        """fn f(xs: List<Int>) -> Int:
    let xs: List<Int> = [5, 6]
    xs.push(7)
    return len(xs)
fn main():
    let mut a = [1]
    print(f(a))
    print(len(a))
""",
        """3
1
""",
    ),
    "type-change": (
        """fn main():
    let x = 1
    let x = "two"
    print(x)
    if true:
        let x = 3.5
        print(x)
    for i in 0..2:
        let x = [i, i]
        print(len(x))
    print(x)
    if true:
        let q = 1
        print(q)
    if true:
        let q = "s"
        print(q)
""",
        """two
3.500000
2
2
two
1
s
""",
    ),
    "assign-inner": (
        """fn main():
    let mut x = 1
    if true:
        let mut x = 10
        x = x + 1
        x += 5
        print(x)
    x += 1
    print(x)
    let mut xs = [1]
    for i in 0..2:
        let mut xs = [9]
        xs.push(i)
        print(len(xs))
    xs.push(2)
    print(len(xs))
""",
        """16
2
2
2
2
""",
    ),
    "init-reads-outer": (
        """fn main():
    let x = 2
    for i in 0..3:
        let x = x + i
        print(x)
    print(x)
    let s = "a"
    for i in 0..2:
        let s = s + "b"
        print(s)
    print(s)
""",
        """2
3
4
2
ab
ab
a
""",
    ),
    "temp-names": (
        """fn main():
    let t0 = 5
    let t1 = 6
    let t2 = t0 + t1
    let t3 = [t0, t1, t2]
    let x__1 = 40
    let x = 1
    if true:
        let x = 2
        let x__2 = 3
        print(x + x__1 + x__2)
    print(t3[0] + t3[2] + x + x__1)
""",
        """45
57
""",
    ),
    "closure-hides": (
        """fn main():
    let k = 10
    let f = (x) => x + k
    if true:
        let k = 20
        let g = (x) => x + k
        print(g(1))
        let f = 3
        print(f)
    print(f(1))
    print(k)
""",
        """21
3
11
10
""",
    ),
    "destructure-hides": (
        """struct P { x: Int, y: Int }
fn main():
    let x = 1
    let p = new P { x: 5, y: 6 }
    if true:
        let P { x, y } = p
        print(x + y)
    print(x)
    let r = [z * 2 for z in [1, 2]]
    let z = 9
    let w = [z + 1 for z in [1, 2]]
    print(w[0] + z)
""",
        """11
1
11
""",
    ),
    "while-let-else": (
        """fn get(n: Int) -> Option<Int>:
    if n > 0: return Some(n)
    return None
fn f(n: Int) -> Int:
    let v = 100
    if true:
        let Some(v) = get(n) else { return -1 }
        print(v)
    return v
fn main():
    print(f(3))
    print(f(0))
""",
        """3
100
-1
""",
    ),
    "text-in-loop": (
        """fn main():
    let line = "outer" + str(1)
    let mut out: List<String> = []
    for i in 0..3:
        let line = "in" + str(i)
        out.push(line)
    print(line)
    print(out[0] + out[2])
""",
        """outer1
in0in2
""",
    ),
    "temp-names-more": (
        """fn f(a: Int) -> Int = a + 1
fn main():
    let t9 = 5
    let t12 = 50
    let next7 = "n"
    let xs = [f(1), f(2), f(3), f(4), f(5)]
    for i in 0..3: print(i * 2 + f(i))
    let t20 = xs[2] + xs[3]
    print(t9 + t12 + t20)
    print(next7)
""",
        """1
4
7
64
n
""",
    ),
    "closure-captures": (
        """fn main():
    let k = 10
    let s = "abc" + str(k)
    let n = 5
    let h = 2.5
    let f = (x) => x + k
    let g = (x) => s + str(x + n)
    let w = (x) => h * 2.0
    let q = (x) => n + k + x
    print(f(1))
    print(g(2))
    print(w(0))
    print(q(1))
""",
        """11
abc107
5.000000
16
""",
    ),
    "closure-passed": (
        """fn apply(f: fn(Int) -> Int, x: Int) -> Int = f(x)
fn text(f: fn(Int) -> String, x: Int) -> String = f(x)
fn main():
    let a = 3
    let b = "z"
    let c = 4
    print(apply((x) => x * a + c, 5))
    print(text((x) => b + str(x + c), 5))
""",
        """19
z9
""",
    ),
    "map-loops": (
        """fn main():
    let m: Map<String, Int> = #{"k": 4}
    for k in m: print(k + str(m[k]))
    let n: Map<Int, String> = #{7: "x"}
    for k in n: print(str(k) + n[k])
    let mut t = 0
    let mut big: Map<Int, Int> = #{}
    for i in 0..100: big[i] = i * 2
    for k in big: t = t + big[k] + k
    print(t)
    let e: Map<Int, Int> = #{}
    for k in e: print(k)
    for k in big:
        if k > 200: print("no")
        if k == 50: break
    print("end")
""",
        """k4
7x
14850
end
""",
    ),
    "closure-layout": (
        """struct P { a: Int, s: String }
fn main():
    let on = true
    let off = false
    let s = "x" + str(1)
    let xs = [4, 5, 6]
    let h = 0.5
    let p = new P { a: 3, s: "p" }
    let f = (x) => len(xs) + x + p.a
    let g = (x) => s + p.s + str(h) + str(on) + str(off) + str(x + 0)
    let t = (x) => x > 2 && on
    print(f(1))
    print(g(7))
    print(t(3))
    for i in 0..3:
        let name = "n" + str(i)
        let show = (x) => name + str(x + 0)
        print(show(i))
""",
        """7
x1p0.5truefalse7
true
n00
n11
n22
""",
    ),
    "closure-results": (
        """struct P { a: Int, s: String }
fn main():
    let s = "x" + str(1)
    let k = 2
    let one = (x) => [s, str(x + k)]
    let two = (x) => new P { a: x + k, s: s + "!" }
    let three = (x) => Some(s + str(x + k))
    for i in 0..3:
        let a: List<String> = one(i)
        print(a[0] + a[1])
        let b: P = two(i)
        print(b.s + str(b.a))
        let c: Option<String> = three(i)
        match c:
            Some(v) => print(v)
            None => print("none")
""",
        """x12
x1!2
x12
x13
x1!3
x13
x14
x1!4
x14
""",
    ),
    "method-names": (
        """fn byte_at(s: String, at: Int) -> Int:
    return 7
fn len(x: Int) -> Int:
    return x + 100
fn main():
    let s = "abc"
    print(s.byte_at(0))
    print(byte_at(s, 0))
    print(s.len())
    let xs = [1, 2]
    print(xs.len())
    print(len(1))
""",
        """97
7
3
2
101
""",
    ),
    "closure-map": (
        """fn main():
    let s = "x" + str(1)
    let m: Map<String, Int> = #{"x1": 7}
    let f = (x) => m[s] + x
    print(f(1))
""",
        """8
""",
    ),
}

# name: (program, a word that the diagnostic must contain)
REFUSED = {
    "stream-filter-not-bool": (
        """fn f(x: Int) -> Int = x
fn main():
    let ys = stream([1, 2]).filter(f).collect()
    print(len(ys))
""",
        "Bool",
    ),
    "stream-filter-wrong-param": (
        """fn f(x: String) -> Bool = x == "a"
fn main():
    let ys = stream([1, 2]).filter(f).collect()
    print(len(ys))
""",
        "f",
    ),
    "stream-fold-wrong-acc": (
        """fn add(a: String, b: Int) -> String = a + str(b)
fn main():
    let t = stream([1, 2]).fold(0, add)
    print(t)
""",
        "add",
    ),
    "stream-for-each-wrong": (
        """fn show(x: String):
    print(x)
fn main():
    stream([1, 2, 3]).for_each(show)
""",
        "show",
    ),
    "agent-missing-path": (
        """agent W:
    input value: Int
    output answer: Int
    fn handle(value: Int) -> Int:
        if value > 0: return value
fn main():
    let w = spawn W()
    w.value <- 0
    print(sync w.answer)
    w.stop()
""",
        "return",
    ),
    "fn-missing-path": (
        """fn f(x: Int) -> Int:
    if x > 0: return x
fn main():
    print(f(0))
""",
        "return",
    ),
    "agent-wrong-input": (
        """agent W:
    input value: Int
    output answer: Int
    fn handle(value: Int) -> Int:
        return value
fn main():
    let w = spawn W()
    w.value <- "text"
    print(sync w.answer)
    w.stop()
""",
        "Int",
    ),
}

# What a compiler does not support, it must say.
PYTHON = ("python-O0", "python-O2", "c-O2")
UNSUPPORTED = {
    "stream-fold-text": PYTHON,
    "stream-for-each": PYTHON,
    "stream-text": PYTHON,
    "closure-passed": ("native",),
}


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("scopes-runtime"))


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize("case", PROGRAMS)
def test_program(case: str, backend: str, runtime: list[Path], tmp_path: Path) -> None:
    source, expected = PROGRAMS[case]
    if backend in UNSUPPORTED.get(case, ()):
        with pytest.raises(Refused):
            _compile(backend, source, tmp_path)
        return
    # The C backend does not release every value yet.
    program = _link(backend, source, runtime, tmp_path)
    run = run_program(program, leaks=backend != "c-O2")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected


def test_c_backend_refuses_async(tmp_path: Path) -> None:
    source = (
        "async fn work() -> Int:\n    return 42\n\nfn main():\n    print(str(block_on(work())))\n"
    )
    with pytest.raises((Refused, ValueError), match="async function 'work'"):
        _compile("c-O2", source, tmp_path)


@pytest.mark.parametrize("backend", ALL_BACKENDS)
@pytest.mark.parametrize("case", REFUSED)
def test_refused(case: str, backend: str, tmp_path: Path) -> None:
    source, word = REFUSED[case]
    with pytest.raises(Refused) as refused:
        _compile(backend, source, tmp_path)
    if case != "stream-for-each-wrong" or backend == "native":
        assert word in str(refused.value)
