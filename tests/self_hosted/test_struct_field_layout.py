"""The native compiler must place every struct field where the source declares it."""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STAGE1 = ROOT / "mapanare/self/mnc-stage1"
RUNTIME = ROOT / "runtime/native/libmapanare_rt.a"

spec = importlib.util.spec_from_file_location(
    "check_struct_registry", ROOT / "scripts/check_struct_registry.py"
)
assert spec and spec.loader
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

SOURCE = """enum Kind:
    A
    B(Int)

struct Inner:
    flag: Bool
    label: String

struct Outer:
    id: Int
    inner: Inner,  // comment
    names: List<String>
    kind: Kind
    next: Option<Int>

fn main():
    print("x")
"""
GOOD = """%struct.Inner = type { i1, {ptr, i64} }
%enum.Kind = type {i64, i64}
%struct.Outer = type { i64, %struct.Inner, {ptr, i64, i64, i64, i64}, %enum.Kind, {i1, ptr} }
"""


def run_gate(tmp_path: Path, source: str, module: str | None) -> tuple[int, list[str]]:
    (tmp_path / "mnc_all.mn").write_text(source)
    (tmp_path / "emit_llvm.mn").write_text("")
    argv = ["gate", "--self-dir", str(tmp_path)]
    if module is not None:
        (tmp_path / "module.ll").write_text(module)
        argv += ["--module", str(tmp_path / "module.ll")]
    return gate.main(argv), argv


def test_consistent_layout_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_gate(tmp_path, SOURCE, GOOD)[0] == 0
    assert "2 structs, 7 fields compared" in capsys.readouterr().out


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("{ i1, {ptr, i64} }", "{ {ptr, i64}, i1 }", "Inner.flag (field 0, Bool)"),
        (", {i1, ptr} }", " }", "Outer: 5 fields declared, 4 emitted"),
        ("%struct.Inner = type { i1, {ptr, i64} }\n", "", "Inner: declared in the source, missing"),
        ("%struct.Inner =", "%struct.Other =", "Other: emitted, but no source struct"),
        ("%enum.Kind, {i1", "{i64, ptr}, {i1", "Outer.kind (field 3, Kind)"),
    ],
)
def test_inconsistent_layout_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], old: str, new: str, message: str
) -> None:
    assert GOOD.count(old) == 1
    assert run_gate(tmp_path, SOURCE, GOOD.replace(old, new))[0] == 1
    assert message in capsys.readouterr().out


@pytest.mark.parametrize(
    "source, module",
    [(SOURCE, "define void @f() { ret void }\n"), ("fn main():\n    print(1)\n", GOOD)],
)
def test_checking_nothing_is_not_a_pass(tmp_path: Path, source: str, module: str) -> None:
    assert run_gate(tmp_path, source, module)[0] == 2


def test_missing_compiler_is_not_a_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_gate(tmp_path, SOURCE, None)[0] == 2
    assert "nothing checked" in capsys.readouterr().err


def test_unknown_field_type_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_gate(tmp_path, SOURCE.replace("id: Int", "id: Mystery"), GOOD)[0] == 1
    assert "no known layout for type 'Mystery'" in capsys.readouterr().out


def test_stale_field_table_is_still_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "a.mn").write_text(SOURCE)
    (tmp_path / "mnc_all.mn").write_text(SOURCE)
    (tmp_path / "module.ll").write_text(GOOD)
    (tmp_path / "emit_llvm.mn").write_text('make_entry("Inner", ["label", "flag"])\n')
    argv = ["gate", "--self-dir", str(tmp_path), "--module", str(tmp_path / "module.ll")]
    assert gate.main(argv) == 1
    assert "struct Inner drift" in capsys.readouterr().out


PROGRAM = """struct Leaf:
    a: Int
    b: Int
    c: Int

struct Row:
    first: String
    x: Float
    second: String
    on: Bool
    off: Bool
    left: Leaf
    y: Float
    right: Leaf
    third: String

fn leaf(at: Int) -> Leaf = new Leaf { c: at + 2, a: at, b: at + 1 }

fn show(r: Row):
    print(r.first + r.second + r.third)
    print(str(r.x) + " " + str(r.y))
    print(str(r.on) + " " + str(r.off))
    print(str(r.left.a) + str(r.left.b) + str(r.left.c))
    print(str(r.right.a) + str(r.right.b) + str(r.right.c))

fn main():
    let mut r: Row = new Row {
        third: "3", second: "2", first: "1", y: 2.5, x: 1.5,
        off: false, on: true, right: leaf(4), left: leaf(1)
    }
    show(r)
    r.second = "B"
    r.right.b = 9
    r.off = true
    r.on = false
    show(r)
"""


def test_fields_of_one_type_keep_their_places(tmp_path: Path) -> None:
    """Swapped same-type fields leave the type definition intact, so run a program."""
    clang = shutil.which("clang")
    if not (STAGE1.exists() and RUNTIME.exists() and clang) or os.name == "nt":
        pytest.skip("needs a built mnc-stage1, the runtime archive and clang")
    source, module, exe = tmp_path / "p.mn", tmp_path / "p.ll", tmp_path / "p"
    source.write_text(PROGRAM)
    emitted = subprocess.run([STAGE1, "emit-llvm", source], capture_output=True, timeout=60)
    assert emitted.returncode == 0, emitted.stderr.decode()
    module.write_bytes(emitted.stdout)
    libs = ["-lm", "-lpthread", *(["-ldl"] if os.uname().sysname == "Linux" else [])]
    flags = [clang, "-O0", "-Wno-override-module"]
    subprocess.run([*flags, module, RUNTIME, *libs, "-o", exe], check=True, timeout=60)
    result = subprocess.run([exe], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout == (
        b"123\n1.5 2.5\ntrue false\n123\n456\n1B3\n1.5 2.5\nfalse true\n123\n496\n"
    )
