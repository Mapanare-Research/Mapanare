"""Validate the native loop-reduction guards and scalar/SSE2 arithmetic."""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "runtime/native"


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"),
    reason="requires Linux Clang and sanitizers",
)
@pytest.mark.parametrize("mode", ["scalar", "sse2"])
def test_reduction_helpers(mode: str, tmp_path: Path) -> None:
    if mode == "sse2" and platform.machine().lower() not in {"x86_64", "amd64"}:
        pytest.skip("SSE2 tests require an x86-64 target")
    flags = (
        ["-DMN_PACKED_SCALAR=1", "-fno-vectorize", "-fno-slp-vectorize"]
        if mode == "scalar"
        else ["-msse2"]
    )
    executable = tmp_path / "reductions"
    subprocess.run(
        [
            "clang",
            "-O2",
            *flags,
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            "-I",
            str(NATIVE),
            str(NATIVE / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/auto_reductions.c"),
            "-lm",
            "-o",
            str(executable),
        ],
        check=True,
        timeout=90,
    )
    subprocess.run([executable], check=True, timeout=10)
