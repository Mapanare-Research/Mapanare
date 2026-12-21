"""Exercise the native command boundary with a local stand-in for the companion."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

DRIVER = Path(__file__).resolve().parents[2] / "mapanare/self/mnc_main.c"
EXE = ".exe" if os.name == "nt" else ""


@pytest.fixture(scope="module")
def native_driver(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("native driver tests need a C compiler")
    work = tmp_path_factory.mktemp("driver with spaces")
    (work / "stub.c").write_text(
        """
#include <stdint.h>
#include <stdio.h>
void __mn_install_crash_handler(void) {}
void __mn_set_current_phase(const char *p) {}
void __mn_set_current_source(const char *s, int32_t line) {}
void __mn_argv_init(int argc, char **argv) {}
void mn_main(void) { puts("native"); }
""",
        encoding="utf-8",
    )
    (work / "echo.c").write_text(
        """
#include <stdio.h>
int main(int argc, char **argv) {
    for (int i = 1; i < argc; ++i) puts(argv[i]);
    return 23;
}
""",
        encoding="utf-8",
    )
    for name, sources in (("mnc", [str(DRIVER), "stub.c"]), ("mapanare", ["echo.c"])):
        if Path(cc).stem.lower() in ("cl", "clang-cl"):
            cmd = [cc, "/nologo", "/std:c11", *sources, f"/Fe:{name}.exe"]
        else:
            cmd = [cc, "-std=c11", *sources, "-o", name + EXE]
            if os.name != "nt":
                cmd.append("-pthread")
        subprocess.run(cmd, cwd=work, check=True, timeout=60)
    return work / ("mnc" + EXE)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["help", "prove"], ["prove", "--help"]),
        (["help", "tool"], ["tool", "--help"]),
        (["prove", "--help"], ["prove", "--help"]),
        (["prove", "my folder/app.mn", "--json"], None),
        (["tool", "run", "abc", "--json", '{"title": "A & B", "count": 2}', "", "end\\"], None),
        (["tool", "register", *[str(i) for i in range(80)]], None),
    ],
)
def test_companion_dispatch(
    native_driver: Path, args: list[str], expected: list[str] | None
) -> None:
    result = subprocess.run(
        [str(native_driver), *args],
        env={**os.environ, "PATH": str(native_driver.parent)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 23, result.stderr
    assert result.stdout.splitlines() == (expected if expected is not None else args)


def test_companion_recursion(native_driver: Path, tmp_path: Path) -> None:
    env = {**os.environ, "PATH": str(tmp_path)}
    cmd = [str(native_driver), "prove", "sample.mn"]
    missing = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
    assert missing.returncode == 127
    assert "companion" in missing.stderr
    shutil.copy2(native_driver, tmp_path / ("mapanare" + EXE))
    loop = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
    assert loop.returncode == 126
    assert "recursive" in loop.stderr


def test_native_fallthrough(native_driver: Path) -> None:
    result = subprocess.run(
        [str(native_driver), "run", "tool"], capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 0
    assert result.stdout == "native\n"
