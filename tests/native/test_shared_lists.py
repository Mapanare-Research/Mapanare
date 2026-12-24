"""A list shared between threads stays valid while each of them changes it."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("sanitizer", ["thread", "address,undefined"])
def test_two_owners_change_one_list(sanitizer: str, tmp_path: Path) -> None:
    clang = shutil.which("clang")
    if sys.platform != "linux" or not clang:
        pytest.skip("requires Linux and clang sanitizers")
    program = tmp_path / "shared"
    sources = ["tests/native/fixtures/shared_lists.c", "runtime/native/mapanare_core.c"]
    build = subprocess.run(
        [clang, "-O1", "-g", f"-fsanitize={sanitizer}", "-I", str(ROOT / "runtime/native")]
        + [str(ROOT / source) for source in sources]
        + ["-lm", "-lpthread", "-o", str(program)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert build.returncode == 0, build.stderr
    # ThreadSanitizer needs a fixed layout on kernels with more address bits.
    run = subprocess.run(
        ["setarch", "-R", str(program)], capture_output=True, text=True, timeout=60
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == "ok\n"
