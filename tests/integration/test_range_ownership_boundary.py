"""First-class Range values must fail explicitly until they have an ownership ABI."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir

ROOT = Path(__file__).resolve().parents[2]

SOURCES = {
    "returned": """
fn make(n: Int) -> Range:
    return n..n + 2
fn main():
    let values: Range = make(1)
    let mut total: Int = 0
    for i in values:
        total = total + i
    print(total)
""",
    "copied-alias": """
fn main():
    let first: Range = 1..3
    let second: Range = first
    let mut total: Int = 0
    for i in first:
        total = total + i
    for i in second:
        total = total + i
    print(total)
""",
}


@pytest.mark.parametrize("case", SOURCES)
def test_python_rejects_escaping_ranges(case: str) -> None:
    with pytest.raises(ValueError, match="Range ownership error"):
        _compile_to_llvm_ir(SOURCES[case], f"{case}.mn")


@pytest.mark.parametrize("case", SOURCES)
def test_native_rejects_escaping_ranges(case: str, tmp_path: Path) -> None:
    compiler = Path(os.environ.get("MAPANARE_TEST_COMPILER", ROOT / "mapanare/self/mnc-stage1"))
    if not compiler.exists():
        pytest.skip("requires native compiler")
    source = tmp_path / f"{case}.mn"
    source.write_text(SOURCES[case])
    result = subprocess.run(
        [str(compiler), "emit-llvm", str(source)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "Range ownership" in result.stderr
