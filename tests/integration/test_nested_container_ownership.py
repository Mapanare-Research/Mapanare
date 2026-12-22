"""Nested-container ownership: List<String> and List<List<Int>> programs.

Exercises copy-in push, aliasing (COW detach), pop transfer, clear/reuse,
concat, returns, and replacement under ASan/UBSan/LSan on both the Python
bootstrap emitter and the native compiler, linking an instrumented runtime
core in each case.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

pytest_plugins = ["tests.integration.test_map_return_ownership"]

ROOT = Path(__file__).resolve().parents[2]

CASES = {
    # A scalar list still owns its buffer. Both the returned field and the
    # other local need a release, including early exits and loop overwrites.
    "scalar-list-return": (
        """
struct Numbers:
    values: List<Int>
fn make(i: Int) -> Numbers:
    return new Numbers { values: [i] }
fn choose(i: Int) -> Numbers:
    let first: Numbers = make(i)
    if i == 0:
        return first
    let second: Numbers = make(i + 2)
    return second
fn main():
    let mut total: Int = 0
    for i in 0..100:
        let selected: Numbers = choose(i)
        total = total + selected.values[0]
    print(total)
""",
        "5148\n",
    ),
    "scalar-list-field-alias": (
        """
struct Numbers:
    values: List<Int>
fn append(buf: Numbers) -> Numbers:
    let mut saved: List<Int> = buf.values
    saved.push(12)
    buf.values = saved
    return buf
fn main():
    let start: List<Int> = [11]
    let original: Numbers = new Numbers { values: start }
    let updated: Numbers = append(original)
    print(len(start))
    print(len(original.values))
    print(updated.values[1])
""",
        "1\n1\n12\n",
    ),
    # A local copied from a field detaches on write. A borrowed parameter
    # writes through to its caller's buffer without taking the caller's share.
    "scalar-list-index-write": (
        """
struct Numbers:
    values: List<Int>
fn write(values: List<Int>, n: Int):
    values[0] = n
fn main():
    let mut values: List<Int> = [1]
    write(values, 2)
    print(values[0])
    let snapshot: Numbers = new Numbers { values: values }
    let mut saved: List<Int> = snapshot.values
    saved[0] = 3
    print(snapshot.values[0])
    print(saved[0])
    write(values, 4)
    print(values[0])
    print(snapshot.values[0])
    print(saved[0])
""",
        "2\n2\n3\n4\n4\n3\n",
    ),
    "scalar-list-loop-literal": (
        """
struct Numbers:
    values: List<Int>
fn main():
    let mut total: Int = 0
    for i in 0..100:
        let mut buf: Numbers = new Numbers { values: [i] }
        total = total + buf.values[0]
        buf.values = [i + 1]
        total = total + buf.values[0]
    print(total)
""",
        "10000\n",
    ),
    # Each record has two direct list fields and two nested fields. Keep
    # multiple records alive across a branch and use all four escaped lists.
    "scalar-list-wide-fields": (
        """
struct Pair:
    first: List<Int>
    second: List<Int>
struct Record:
    left: List<Int>
    pair: Pair
    right: List<Int>
fn make(n: Int) -> Record:
    let pair: Pair = new Pair { first: [n + 1], second: [n + 2] }
    return new Record { left: [n], pair: pair, right: [n + 3] }
fn choose(i: Int) -> Record:
    let a: Record = make(1)
    let b: Record = make(5)
    let c: Record = make(9)
    let d: Record = make(13)
    if i == 0:
        return a
    if i == 1:
        return b
    if i == 2:
        return c
    return d
fn main():
    for i in 0..4:
        let original: Record = choose(i)
        let mut item: Record = original
        item.left.push(99)
        print(len(original.left))
        print(item.left[1])
        print(item.left[0])
        print(item.pair.first[0])
        print(item.pair.second[0])
        print(item.right[0])
""",
        "".join(f"1\n99\n{i}\n{i + 1}\n{i + 2}\n{i + 3}\n" for i in (1, 5, 9, 13)),
    ),
    # A second list takes the parameter over the native by-reference limit.
    # Appending to either kind of parameter must preserve the caller's view.
    **{
        f"parameter-push-{mode}": (
            f"""
struct Buffer:
    lines: List<String>
    {field}

fn append(buf: Buffer, text: String) -> Buffer:
    buf.lines.push(text)
    return buf

fn main():
    let lines: List<String> = ["start"]
    let initial: Buffer = new Buffer {{ lines: lines{initializer} }}
    let one: Buffer = append(initial, "first")
    let two: Buffer = append(one, "second")
    print(len(initial.lines))
    print(one.lines[1])
    print(two.lines[2])
""",
            "1\nfirst\nsecond\n",
        )
        for mode, field, initializer in [
            ("value", "", ""),
            ("reference", "other: List<String>", ", other: lines"),
        ]
    },
    # Unlike a push through buf.lines, a push on a local copy must leave
    # the old field live until the explicit assignment replaces it.
    "parameter-push-writeback": (
        """
struct Buffer:
    lines: List<String>

fn append(buf: Buffer, text: String) -> Buffer:
    let mut viewed: List<String> = buf.lines
    viewed.push(text)
    buf.lines = viewed
    return buf

fn main():
    let lines: List<String> = ["start"]
    let initial: Buffer = new Buffer { lines: lines }
    let one: Buffer = append(initial, "first")
    let two: Buffer = append(one, "second")
    print(len(initial.lines))
    print(one.lines[1])
    print(two.lines[2])
""",
        "1\nfirst\nsecond\n",
    ),
    # A saved loop label must survive both field replacement and restoration
    # of the surrounding state, as in the native compiler's lower_for.
    "string-field-snapshot": (
        """
struct Record:
    name: String
fn name(n: Int) -> String:
    return "x" + str(n)
fn make(n: Int) -> Record:
    return new Record { name: name(n) }
fn main():
    let mut record: Record = make(0)
    let saved: String = name(1)
    let previous: String = record.name
    record.name = saved
    record = make(2)
    print(previous)
    print(saved)
    print(record.name)
""",
        "x0\nx1\nx2\n",
    ),
    # Same extract, mutate, replace, writeback sequence used by emit_instr.
    "block-writeback": (
        """
struct Block:
    label: String
    steps: List<String>

struct State:
    blocks: List<Block>

fn append_step(input: State, text: String) -> State:
    let mut updated: State = input
    let block: Block = input.blocks[0]
    let mut steps: List<String> = block.steps
    steps.push(text)
    let changed: Block = new Block { label: block.label, steps: steps }
    let mut blocks: List<Block> = updated.blocks
    blocks[0] = changed
    updated.blocks = blocks
    return updated

fn main():
    let steps: List<String> = []
    let first: Block = new Block { label: "entry", steps: steps }
    let mut items: List<Block> = []
    items.push(first)
    let initial: State = new State { blocks: items }
    let one: State = append_step(initial, "first")
    let two: State = append_step(one, "second")
    let a: Block = initial.blocks[0]
    let b: Block = one.blocks[0]
    let c: Block = two.blocks[0]
    print(len(a.steps))
    print(len(b.steps))
    print(len(c.steps))
""",
        "0\n1\n2\n",
    ),
    "string-loop": (
        """
fn score() -> Int:
    let mut items: List<String> = []
    for i in 0..100:
        items.push("item-" + str(i))
    let mut total: Int = 0
    for i in 0..100:
        total = total + len(items[i])
    return total
fn main():
    let mut total = 0
    for i in 0..1000:
        total = total + score()
    print(total)
""",
        "690000\n",
    ),
    "nested-int": (
        """
fn score(n: Int) -> Int:
    let mut inner: List<Int> = []
    inner.push(n)
    inner.push(n + 1)
    let mut outer: List<List<Int>> = []
    outer.push(inner)
    outer.push(inner)
    let first = outer[0]
    return first[0] + first[1] + outer[1][1]
fn main():
    let mut total = 0
    for i in 0..1000:
        total = total + score(10)
    print(total)
""",
        "32000\n",
    ),
    "nested-string": (
        """
fn score(n: Int) -> Int:
    let mut inner: List<String> = []
    inner.push("a" + str(n))
    let mut outer: List<List<String>> = []
    outer.push(inner)
    inner.push("b")
    return len(outer[0]) + len(inner)
fn main():
    let mut total = 0
    for i in 0..1000:
        total = total + score(3)
    print(total)
""",
        "3000\n",
    ),
    "alias-shared": (
        """
fn main():
    let mut a: List<String> = []
    a.push("first")
    a.push("second")
    let b = a
    print(len(a))
    print(len(b))
    print(b[1])
""",
        "2\n2\nsecond\n",
    ),
    "alias-detach": (
        """
fn main():
    let mut a: List<String> = []
    a.push("first")
    let b = a
    for i in 0..100:
        a.push("x" + str(i))
    print(len(a))
    print(len(b))
    print(b[0])
    print(a[1])
""",
        "101\n1\nfirst\nx0\n",
    ),
    "last-element": (
        """
fn score() -> Int:
    let mut items: List<String> = []
    for i in 0..50:
        items.push("v" + str(i))
    let last = items[49]
    return len(last) + len(items)
fn main():
    let mut total = 0
    for i in 0..1000:
        total = total + score()
    print(total)
""",
        "53000\n",
    ),
    "replace-element": (
        """
fn score() -> Int:
    let mut items: List<String> = []
    items.push("x")
    items[0] = "yy"
    return len(items) + len(items[0])
fn main():
    let mut total = 0
    for i in 0..1000:
        total = total + score()
    print(total)
""",
        "3000\n",
    ),
    "concat-independent": (
        """
fn main():
    let mut a: List<String> = []
    a.push("one")
    let mut b: List<String> = []
    b.push("two")
    let c = a + b
    a.push("three")
    print(len(a))
    print(len(c))
    print(c[0] + c[1])
""",
        "2\n2\nonetwo\n",
    ),
    "return-list": (
        """
fn make(n: Int) -> List<String>:
    let mut out: List<String> = []
    out.push("r" + str(n))
    return out
fn main():
    let mut total = 0
    for i in 0..1000:
        let items: List<String> = make(i)
        total = total + len(items[0])
    print(total)
""",
        "3890\n",
    ),
    "return-alias": (
        """
fn make() -> List<String>:
    let mut a: List<String> = []
    a.push("first")
    let b = a
    for i in 0..100:
        a.push("x" + str(i))
    return b
fn main():
    let kept: List<String> = make()
    print(len(kept))
    print(kept[0])
""",
        "1\nfirst\n",
    ),
    "return-inner": (
        """
fn make() -> List<String>:
    let mut inner: List<String> = []
    inner.push("inner")
    let mut outer: List<List<String>> = []
    outer.push(inner)
    return outer[0]
fn main():
    let kept: List<String> = make()
    print(len(kept))
    print(kept[0])
""",
        "1\ninner\n",
    ),
    "struct-list-copy": (
        """
struct Box:
    items: List<String>

fn make_box(n: Int) -> Box:
    let mut items: List<String> = []
    items.push("v" + str(n))
    return new Box { items: items }

fn choose(n: Int) -> Box:
    let mut first: Box = make_box(n)
    let second: Box = first
    first.items.push("more")
    return second

fn main():
    let mut total = 0
    for i in 0..1000:
        let box: Box = choose(i)
        total = total + len(box.items)
        total = total + len(box.items[0])
    print(total)
""",
        "4890\n",
    ),
    "struct-string-return": (
        """
struct Box:
    text: String
fn make_box(n: Int) -> Box:
    let text = "v" + str(n)
    return new Box { text: text }
fn main():
    let mut total = 0
    for i in 0..1000:
        let box: Box = make_box(i)
        total = total + len(box.text)
    print(total)
""",
        "3890\n",
    ),
    "struct-string-copy-replace": (
        """
struct Box:
    text: String
fn make_box(n: Int) -> Box:
    let text = "v" + str(n)
    return new Box { text: text }
fn choose(n: Int) -> Box:
    let mut first: Box = make_box(n)
    let second: Box = first
    first.text = "changed-" + str(n)
    return second
fn main():
    let mut total = 0
    for i in 0..1000:
        let box: Box = choose(i)
        total = total + len(box.text)
    print(total)
""",
        "3890\n",
    ),
    "struct-map-return": (
        """
struct Box:
    values: Map<String, String>
fn make_box(n: Int) -> Box:
    let mut values: Map<String, String> = #{}
    values["key"] = "v" + str(n)
    return new Box { values: values }
fn main():
    let mut total = 0
    for i in 0..1000:
        let box: Box = make_box(i)
        total = total + len(box.values["key"])
    print(total)
""",
        "3890\n",
    ),
    "struct-map-copy-replace": (
        """
struct Box:
    values: Map<String, String>
fn make_box(n: Int) -> Box:
    let mut values: Map<String, String> = #{}
    values["key"] = "v" + str(n)
    return new Box { values: values }
fn choose(n: Int) -> Box:
    let mut first: Box = make_box(n)
    let second: Box = first
    first.values["key"] = "changed-" + str(n)
    return second
fn main():
    let mut total = 0
    for i in 0..1000:
        let box: Box = choose(i)
        total = total + len(box.values["key"])
    print(total)
""",
        "10890\n",
    ),
    "struct-map-field-reassign": (
        """
struct Box:
    values: Map<String, String>
fn make_box(n: Int) -> Box:
    let mut values: Map<String, String> = #{}
    values["key"] = "v" + str(n)
    return new Box { values: values }
fn main():
    let mut total = 0
    for i in 0..1000:
        let mut box: Box = make_box(i)
        let mut other: Map<String, String> = #{}
        other["key"] = "replacement-" + str(i)
        box.values = other
        total = total + len(box.values["key"])
    print(total)
""",
        "14890\n",
    ),
    "struct-mixed-resources": (
        """
struct Bundle:
    text: String
    items: List<String>
    values: Map<String, String>
fn make_bundle(n: Int) -> Bundle:
    let text = "v" + str(n)
    let mut items: List<String> = []
    items.push(text)
    let mut values: Map<String, String> = #{}
    values["key"] = text
    return new Bundle { text: text, items: items, values: values }
fn main():
    let mut total = 0
    for i in 0..1000:
        let bundle: Bundle = make_bundle(i)
        total = total + len(bundle.text)
        total = total + len(bundle.items[0])
        total = total + len(bundle.values["key"])
    print(total)
""",
        "11670\n",
    ),
    "nested-struct-string": (
        """
struct Inner:
    text: String
struct Outer:
    inner: Inner
fn make_outer(n: Int) -> Outer:
    let text = "v" + str(n)
    let inner = new Inner { text: text }
    return new Outer { inner: inner }
fn main():
    let mut total = 0
    for i in 0..1000:
        let outer: Outer = make_outer(i)
        total = total + len(outer.inner.text)
    print(total)
""",
        "3890\n",
    ),
    "nested-struct-list-map": (
        """
struct Inner:
    items: List<String>
    values: Map<String, String>
struct Outer:
    inner: Inner
fn make_outer(n: Int) -> Outer:
    let text = "v" + str(n)
    let mut items: List<String> = []
    items.push(text)
    let mut values: Map<String, String> = #{}
    values["key"] = text
    let inner = new Inner { items: items, values: values }
    return new Outer { inner: inner }
fn main():
    let mut total = 0
    for i in 0..1000:
        let outer: Outer = make_outer(i)
        total = total + len(outer.inner.items[0])
        total = total + len(outer.inner.values["key"])
    print(total)
""",
        "7780\n",
    ),
    "list-of-string-structs": (
        """
struct Entry:
    text: String
fn make_entries(n: Int) -> List<Entry>:
    let mut entries: List<Entry> = []
    let text = "v" + str(n)
    entries.push(new Entry { text: text })
    return entries
fn main():
    let mut total = 0
    for i in 0..1000:
        let entries: List<Entry> = make_entries(i)
        total = total + len(entries[0].text)
    print(total)
""",
        "3890\n",
    ),
    "list-of-list-map-structs": (
        """
struct Entry:
    items: List<String>
    values: Map<String, String>
fn make_entries(n: Int) -> List<Entry>:
    let text = "v" + str(n)
    let mut items: List<String> = []
    items.push(text)
    let mut values: Map<String, String> = #{}
    values["key"] = text
    let mut entries: List<Entry> = []
    entries.push(new Entry { items: items, values: values })
    return entries
fn main():
    let mut total = 0
    for i in 0..1000:
        let entries: List<Entry> = make_entries(i)
        total = total + len(entries[0].items[0])
        total = total + len(entries[0].values["key"])
    print(total)
""",
        "7780\n",
    ),
    "captured-string-view": (
        """
fn capture(values: List<String>, text: String) -> Int:
    values[0] = text
    return len(values)
fn make_values(n: Int) -> List<String>:
    let values: List<String> = ["old"]
    let text = "captured-" + str(n)
    capture(values, text)
    return values
fn main():
    let mut total = 0
    for i in 0..1000:
        let values: List<String> = make_values(i)
        total = total + len(values[0])
    print(total)
""",
        "11890\n",
    ),
    "view-across-map-mutation": (
        """
fn score(n: Int) -> Int:
    let key = "key-" + str(n)
    let mut values: Map<String, String> = #{key: "old-" + str(n)}
    let saved = values[key]
    values[key] = "new-" + str(n)
    values.remove(key)
    return len(saved)
fn main():
    let mut total: Int = 0
    for i in 0..1000:
        total = total + score(42)
    print(total)
""",
        "6000\n",
    ),
    "enum-owned-struct-payload": (
        """
struct Box:
    text: String
    items: List<String>
enum Wrapped:
    Have(Box)
    Empty
fn score(n: Int) -> Int:
    let box = new Box { text: "x-" + str(n), items: ["y-" + str(n)] }
    let wrapped: Wrapped = Have(box)
    match wrapped:
        Have(value) => return len(value.text) + len(value.items[0])
        _ => return len(box.text) + len(box.items[0])
fn main():
    let mut total: Int = 0
    for i in 0..1000:
        total = total + score(42)
    print(total)
""",
        "8000\n",
    ),
    "option-string-return": (
        """
fn choose(n: Int) -> Option<String>:
    let value: String = "v" + str(n)
    return Some(value)
fn score(n: Int) -> Int:
    let selected: Option<String> = choose(n)
    match selected:
        Some(value) => return len(value)
        _ => return 0
fn main():
    let mut total: Int = 0
    for i in 0..1000:
        total = total + score(i)
    print(total)
""",
        "3890\n",
    ),
    "option-struct-return": (
        """
struct Box:
    text: String
    items: List<String>
fn choose(n: Int) -> Option<Box>:
    let box: Box = new Box { text: "v" + str(n), items: ["z"] }
    return Some(box)
fn score(n: Int) -> Int:
    let selected: Option<Box> = choose(n)
    match selected:
        Some(value) => return len(value.text) + len(value.items[0])
        _ => return 0
fn main():
    let mut total: Int = 0
    for i in 0..1000:
        total = total + score(i)
    print(total)
""",
        "4890\n",
    ),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_nested_containers(
    case: str, backend: str, opt: str, instrumented_core: Path, tmp_path: Path
) -> None:
    clang = shutil.which("clang")
    if sys.platform != "linux" or not clang:
        pytest.skip("requires Linux/WSL and clang")
    source, expected = CASES[case]
    path = tmp_path / "nested.mn"
    path.write_text(source)
    if backend == "native":
        compiler = Path(os.environ.get("MAPANARE_TEST_COMPILER", ROOT / "mapanare/self/mnc-stage1"))
        runtime = ROOT / "runtime/native/libmapanare_rt.a"
        if not compiler.exists() or not runtime.exists():
            pytest.skip("requires native compiler and runtime archive")
        emitted = subprocess.run(
            [str(compiler), "emit-llvm", str(path)], capture_output=True, text=True, timeout=30
        )
        assert emitted.returncode == 0, emitted.stderr
        llvm = emitted.stdout
        # Instrument the core for native programs too; ASan intercepts
        # allocations in an optimized archive but cannot check uninstrumented
        # reads inside its list/map operations.
        link_inputs = [str(instrumented_core), str(runtime)]
    else:
        llvm = _compile_to_llvm_ir(source, str(path), opt_level=MIROptLevel.O2)
        link_inputs = [str(instrumented_core)]
    ir = path.with_suffix(".ll")
    ir.write_text(llvm)
    exe = tmp_path / "nested"
    linked = subprocess.run(
        [
            clang,
            opt,
            "-g",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-Wno-override-module",
            str(ir),
            *link_inputs,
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
    run = subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
