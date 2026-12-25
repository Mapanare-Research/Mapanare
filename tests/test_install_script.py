"""Run packaging/install.sh against a fake release and start what it installs."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or BASH is None, reason="install.sh is for Linux and macOS"
)

# Like the real PyInstaller program: it only starts when _internal sits
# beside its own real path, however it was called.
PROGRAM = """#!/usr/bin/env bash
self="$0"
while [ -L "$self" ]; do self="$(readlink "$self")"; done
cat "$(dirname "$self")/_internal/version" || exit 1
"""

CURL = """#!/usr/bin/env bash
out=""; url=""; head=false
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    -fsI) head=true ;;
    http*) url="$1" ;;
  esac
  shift
done
$head && exit 0
case "$url" in
  *.tar.gz) cp "$FAKE_RELEASE" "$out" ;;
  *) exit 22 ;;
esac
"""


SUDO = """#!/usr/bin/env bash
exec "$@"
"""


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _release(tmp: Path, version: str, *, libraries: bool = True) -> Path:
    dist = tmp / f"dist-{version}" / "mapanare"
    _script(dist / "mapanare", PROGRAM)
    if libraries:
        (dist / "_internal").mkdir()
        (dist / "_internal" / "version").write_text(f"mapanare {version}\n", encoding="utf-8")
        (dist / "_internal" / f"only-{version}").write_text("", encoding="utf-8")
    archive = tmp / f"{version}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(dist, arcname="mapanare")
    return archive


def _install(tmp: Path, target: Path, version: str, archive: Path) -> subprocess.CompletedProcess:
    _script(tmp / "stubs" / "curl", CURL)
    _script(tmp / "stubs" / "sudo", SUDO)
    (tmp / "home").mkdir(exist_ok=True)
    env = {
        "PATH": f"{tmp / 'stubs'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp / "home"),
        "FAKE_RELEASE": str(archive),
    }
    script = ROOT / "packaging" / "install.sh"
    return subprocess.run(
        [str(BASH), str(script), "--version", version, "--install-dir", str(target)],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _version(program: Path) -> str:
    return subprocess.run(
        [str(program), "--version"], capture_output=True, text=True, timeout=30
    ).stdout.strip()


def test_installed_program_starts_under_both_names(tmp_path: Path) -> None:
    target = tmp_path / "prefix" / "bin"
    done = _install(tmp_path, target, "1.0.0", _release(tmp_path, "1.0.0"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert _version(target / "mapanare") == "mapanare 1.0.0"
    assert _version(target / "mnc") == "mapanare 1.0.0"


def test_upgrade_replaces_old_layout_and_libraries(tmp_path: Path) -> None:
    target = tmp_path / "prefix" / "bin"
    # What the installer left behind before: a plain copy in bin.
    _script(target / "mapanare", "#!/usr/bin/env bash\nexit 1\n")
    for version in ("1.0.0", "2.0.0"):
        done = _install(tmp_path, target, version, _release(tmp_path, version))
        assert done.returncode == 0, done.stdout + done.stderr
    assert _version(target / "mnc") == "mapanare 2.0.0"
    libraries = tmp_path / "prefix" / "lib" / "mapanare" / "_internal"
    assert not (libraries / "only-1.0.0").exists()


def test_reports_a_program_that_does_not_start(tmp_path: Path) -> None:
    target = tmp_path / "prefix" / "bin"
    archive = _release(tmp_path, "1.0.0", libraries=False)
    done = _install(tmp_path, target, "1.0.0", archive)
    assert done.returncode != 0
    assert "does not start" in done.stdout
