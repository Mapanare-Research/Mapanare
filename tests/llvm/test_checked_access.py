"""v5.57.0 checked byte loads and scalar list stores on both native paths."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir

ROOT = Path(__file__).resolve().parents[2]
MNC = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RUNTIME = Path(
    os.getenv("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")
).resolve()

BYTE_LOOP = """\
fn main():
    let file: String = read_file("binary.dat")
    print(len(file))
    print(file.byte_at(-1))
    let mut i: Int = 0
    while i < len(file):
        print(file.byte_at(i))
        i = i + 1
    print(file.byte_at(len(file)))
    let empty: String = ""
    print(empty.byte_at(0))
    let literal: String = "OK"
    print(literal.byte_at(1))
    let part: String = file.substr(1, 2)
    print(len(part))
    print(part.byte_at(0))
    print(part.byte_at(1))
    print(part.byte_at(2))
"""

SNAPSHOT = """\
fn main():
    let mut inner: List<Int> = [7, 8]
    let mut snapshots: List<List<Int>> = []
    snapshots.push(inner)
    inner[0] = 42
    inner[1] = 99
    print(snapshots[0][0])
    print(snapshots[0][1])
    print(inner[0])
    print(inner[1])
    let mut nums: List<Float> = [0.0, 1.0]
    nums[1] = -2.5
    print(nums[1])
"""


def test_single_checked_byte_helper() -> None:
    ir = _compile_to_llvm_ir(BYTE_LOOP, "bytes.mn")
    assert ir.count("define internal i64 @.mn.byte.at(") == 1
    assert "call i64 @__mn_str_len(" not in ir
    assert "call i64 @__mn_str_byte_at(" not in ir
    assert "icmp ult i64" in ir
    assert "zext i8" in ir


def test_scalar_store_has_shared_buffer_fallback() -> None:
    ir = _compile_to_llvm_ir(SNAPSHOT, "snapshot.mn")
    assert ir.count("define private void @.mn.list.write8(") == 1
    assert "load atomic i64" in ir
    assert "call void @__mn_list_set(" in ir


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang") or not RUNTIME.is_file(),
    reason="v5.57.0 access checks require Linux, Clang and the native runtime archive",
)
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
@pytest.mark.parametrize(
    "case",
    ["bootstrap-bytes", "native-bytes", "bootstrap-forward", "native-forward", "bootstrap-cow"],
)
def test_checked_access_executes(case: str, opt: str, tmp_path: Path) -> None:
    source = SNAPSHOT if case == "bootstrap-cow" else BYTE_LOOP
    if case.endswith("-forward"):
        # Forward the same owned file on each iteration, then read it again.
        source = "fn pick(s: String, i: Int) -> Int = s.byte_at(i)\n" + BYTE_LOOP.replace(
            "file.byte_at(i)", "pick(file, i)"
        )
    (tmp_path / "binary.dat").write_bytes(bytes([0, 128, 255, 127]))
    if case.startswith("native-"):
        if not MNC.is_file() and "MAPANARE_TEST_MNC" not in os.environ:
            pytest.skip("v5.57.0 native byte checks require a built mnc-stage1")
        program = tmp_path / "bytes.mn"
        program.write_text(source, encoding="utf-8")
        ir = subprocess.check_output([MNC, "emit-llvm", program], text=True, timeout=30)
        assert "call i64 @.mn.byte.at(" in ir
        assert "call i64 @__mn_str_len(" not in ir
    else:
        ir = _compile_to_llvm_ir(source, "access.mn")
    module = tmp_path / "access.ll"
    module.write_text(ir, encoding="utf-8")
    exe = tmp_path / "access"
    subprocess.run(
        [
            "clang",
            opt,
            "-fsanitize=address",
            "-no-pie",
            str(module),
            str(RUNTIME),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        check=True,
        timeout=60,
    )
    output = subprocess.check_output([exe], text=True, cwd=tmp_path, timeout=10)
    if case == "bootstrap-cow":
        # The saved snapshot stays unchanged, then the private buffer can be
        # updated a second time without detaching. Float bits are preserved.
        assert output == "7\n8\n42\n99\n-2.500000\n"
    else:
        assert output == "4\n-1\n0\n128\n255\n127\n-1\n-1\n75\n2\n128\n255\n-1\n"
