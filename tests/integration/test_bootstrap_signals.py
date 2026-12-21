"""Exercise computed signals from source through both bootstrap backends."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_c, _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel as OptLevel
from mapanare.semantic import SemanticErrors

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "runtime/native"
COUNTER = ROOT / "examples/signals/counter.mn"

CASES = {
    "counter": (COUNTER.read_text(encoding="utf-8"), "0\n0\n1\n2\n5\n10\n10\n20\n"),
    "chain": (
        """
fn main() {
    let mut x = signal(3)
    let y = signal(7)
    let sum = signal { x.value + y.value }
    let scaled = signal { sum.value + sum.value }
    let mut alias = x
    print(scaled.value)
    x.value = 13
    print(scaled.value)
    alias.value -= 16
    print(scaled.value)
}
""",
        "20\n40\n8\n",
    ),
    "scalar-types": (
        """
fn main() {
    let mut x = signal(1.5)
    let scaled = signal { x.value * 2.0 }
    let large = signal { scaled.value > 4.0 }
    print(large.value)
    x.value = 3.0
    print(large.value)
}
""",
        "false\ntrue\n",
    ),
}


@pytest.mark.parametrize("backend", ["c", "ll"])
@pytest.mark.parametrize("opt", [OptLevel.O0, OptLevel.O2])
@pytest.mark.parametrize("case", CASES)
def test_bootstrap_signals(case: str, opt: OptLevel, backend: str, tmp_path: Path) -> None:
    clang = shutil.which("clang")
    runtime = NATIVE / "libmapanare_rt.a"
    if sys.platform != "linux" or not clang or not runtime.exists():
        pytest.skip("requires Linux/WSL, clang, and the native runtime")
    source, expected = CASES[case]
    emit = _compile_to_c if backend == "c" else _compile_to_llvm_ir
    generated = tmp_path / f"signals.{backend}"
    generated.write_text(emit(source, f"{case}.mn", opt_level=opt), encoding="utf-8")
    executable = tmp_path / "signals"
    linked = subprocess.run(
        [
            clang,
            "-O2",
            "-fsanitize=address",
            "-no-pie",
            "-I",
            str(NATIVE),
            str(generated),
            str(runtime),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(executable),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert linked.returncode == 0, linked.stderr
    run = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1:symbolize=0"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected


@pytest.mark.parametrize("backend", [_compile_to_c, _compile_to_llvm_ir])
def test_unsupported_computation_is_not_silently_zeroed(backend: Callable[[str, str], str]) -> None:
    source = """
fn main() {
    let text = signal("hello")
    let derived = signal { text.value }
    print(derived.value)
}
"""
    with pytest.raises(ValueError, match="computed signals require"):
        backend(source, "unsupported.mn")


@pytest.mark.parametrize("backend", [_compile_to_c, _compile_to_llvm_ir])
def test_mismatched_signal_write_fails_before_emission(backend: Callable[[str, str], str]) -> None:
    source = """
fn main() {
    let mut count = signal(1)
    count.value = false
}
"""
    with pytest.raises(SemanticErrors, match="Cannot assign Bool to signal of type Int"):
        backend(source, "mismatch.mn")
