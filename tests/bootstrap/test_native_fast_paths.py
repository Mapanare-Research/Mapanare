"""Native lexer, MIR instruction dispatch and bounded symbol walks."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MNC = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RT = Path(os.getenv("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")).resolve()
pytestmark = pytest.mark.skipif(
    not MNC.is_file() or not shutil.which("llvm-as"), reason="requires mnc and llvm-as"
)


def test_native_scans_one_long_identifier(tmp_path: Path) -> None:
    # Cross the former 10,000-character limit. The keyword prefix and
    # underscore, uppercase and digit must all stay inside the identifier.
    name = "if_A9_" + "x" * 10001
    source = tmp_path / "large_name.mn"
    source.write_text(f"fn {name}() -> Int = 37\nfn main():\n    print({name}())\n")
    ir = subprocess.check_output([MNC, "emit-llvm", source], timeout=30)
    # The optimizer can inline the call in main.
    assert f"define i64 @{name}(".encode() in ir
    subprocess.run(["llvm-as", "-o", os.devnull], input=ir, check=True, timeout=30)


@pytest.mark.skipif(not RT.is_file() or not shutil.which("clang"), reason="requires runtime")
def test_native_dispatch_inside_loop(tmp_path: Path) -> None:
    source = tmp_path / "mixed.mn"
    source.write_text(
        """enum Outcome:
    Found(Int)
    Missing

fn pick(v: Outcome) -> Int:
    match v:
        Found(n) => return n
        Missing => return 0

fn main():
    let mut total_2X: Int = 0
    for i in 0..4:
        let value: Outcome = Outcome::Found(i)
        total_2X = total_2X + pick(value)
    let none_3Z: Outcome = Outcome::Missing
    print(total_2X + pick(none_3Z))
""",
        encoding="utf-8",
    )
    ir = subprocess.check_output([MNC, "emit-llvm", source], timeout=30)
    subprocess.run(["llvm-as", "-o", os.devnull], input=ir, check=True, timeout=30)
    module = source.with_suffix(".ll")
    module.write_bytes(ir)
    exe = tmp_path / "mixed"
    subprocess.run(
        ["clang", "-O2", module, RT, "-lm", "-ldl", "-lpthread", "-o", exe],
        check=True,
        timeout=30,
    )
    assert subprocess.check_output([exe], text=True, timeout=10) == "6\n"
