"""`mnc build` links with gcc when it can and with clang when it cannot."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MNC = ROOT / "mapanare/self/mnc-stage1"
RUNTIME = ROOT / "runtime/native/libmapanare_rt.a"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not MNC.exists() or not RUNTIME.exists(),
    reason="requires Linux, the native compiler and the runtime archive",
)


@pytest.mark.parametrize("gcc", ["installed", "missing", "broken"])
def test_build_links_with_any_gcc(gcc: str, tmp_path: Path) -> None:
    clang = shutil.which("clang")
    if not clang or not shutil.which("gcc"):
        pytest.skip("needs clang and gcc")
    (tmp_path / "lib/mapanare").mkdir(parents=True)
    shutil.copy2(MNC, tmp_path / "mnc")
    shutil.copy2(RUNTIME, tmp_path / "lib/mapanare")
    (tmp_path / "main.mn").write_text("fn main():\n    print(6 * 7)\n")
    # Only the programs a build needs, so that the real gcc can be left out.
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("clang", "sh", "ld", "rm", "mkdir", "mv", "cp"):
        found = shutil.which(name)
        assert found, name
        (tools / name).symlink_to(os.path.realpath(found) if name == "clang" else found)
    if gcc == "installed":
        (tools / "gcc").symlink_to(os.path.realpath(shutil.which("gcc") or ""))
    if gcc == "broken":
        shutil.copy2(os.path.realpath(shutil.which("false") or ""), tools / "gcc")
    build = subprocess.run(
        [tmp_path / "mnc", "build", "main.mn", "--debug", "-o", "app"],
        cwd=tmp_path,
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    run = subprocess.run([tmp_path / "app"], capture_output=True, text=True, timeout=30)
    assert run.stdout == "42\n"
