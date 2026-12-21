"""Sanitized bootstrap programs exercising local Option payloads in aggregates."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

pytest_plugins = ["tests.integration.test_map_return_ownership"]

RECORD = """
struct Item:
    text: String
    names: List<String>
struct Record:
    item: Option<Item>
"""

CASES = {
    "field": (
        RECORD + """
fn show(record: Record):
    let looked: Option<Item> = record.item
    match looked:
        Some(it) =>:
            print(it.text)
            print(it.names[0])
        _ => print("n/a")
fn main():
    let item: Item = new Item { text: "x" + str(1), names: ["sample"] }
    let r: Record = new Record { item: Some(item) }
    show(r)
    show(r)
    match r.item:
        Some(it) => print(it.text)
        _ => print("n/a")
""",
        "x1\nsample\nx1\nsample\nx1\n",
    ),
    "enum-payload": (
        """
struct Item:
    text: String
enum Op:
    Ret(Option<Item>)
fn get(op: Op) -> Option<Item>:
    match op:
        Ret(v) =>:
            match v:
                Some(it) => return Some(it)
                _ => return None
        _ => return None
fn see(op: Op):
    let val: Option<Item> = get(op)
    match val:
        Some(it) => print(it.text)
        _ => print("n/a")
fn main():
    let r: Item = new Item { text: "x" + str(1) }
    let op: Op = Op::Ret(Some(r))
    see(op)
    see(op)
    let absent: Op = Op::Ret(None)
    see(absent)
""",
        "x1\nx1\nn/a\n",
    ),
    "string-in-loop": (
        """
struct Record:
    name: Option<String>
fn show(r: Record):
    match r.name:
        Some(n) => print(n)
        _ => print("n/a")
fn main():
    for i in 0..3:
        let rec: Record = new Record { name: Some("x" + str(i)) }
        show(rec)
        show(rec)
""",
        "x0\nx0\nx1\nx1\nx2\nx2\n",
    ),
    "nested-loops": (
        RECORD + """
fn show(record: Record):
    match record.item:
        Some(it) => print(it.text)
        _ => print("n/a")
fn main():
    let item: Item = new Item { text: "x" + str(1), names: ["sample"] }
    for i in 0..2:
        for j in 0..2:
            let r: Record = new Record { item: Some(item) }
            show(r)
""",
        "x1\nx1\nx1\nx1\n",
    ),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_nested_option_lifetime(
    case: str, opt: str, instrumented_core: Path, tmp_path: Path
) -> None:
    source, expected = CASES[case]
    ir = tmp_path / "option.ll"
    ir.write_text(_compile_to_llvm_ir(source, "option.mn", opt_level=MIROptLevel.O2))
    exe = tmp_path / "option"
    linked = subprocess.run(
        [
            "clang",
            opt,
            "-g",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-Wno-override-module",
            str(ir),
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
    run = subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
