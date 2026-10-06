"""The native compiler resolves shipped stdlib modules from the repo root."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
COMPILER = ROOT / "mapanare" / "self" / "mnc-stage1"


def test_desktop_module_import_from_external_source(tmp_path: Path) -> None:
    if not COMPILER.is_file():
        pytest.skip("mnc-stage1 not built")

    source = tmp_path / "app.mn"
    source.write_text(
        "import desktop::window { open, label }\n"
        "fn main():\n"
        '    if open("Import test", 200, 100) == 0:\n'
        "        return\n"
        '    label(1, "Ready", 10, 10, 100, 30)\n',
        encoding="utf-8",
    )
    output = tmp_path / "app.ll"
    result = subprocess.run(
        [str(COMPILER), "emit-llvm", str(source), "-o", str(output)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    ir = output.read_text(encoding="utf-8")
    assert "@mn_window_open" in ir
    assert "@mn_window_add_label" in ir
