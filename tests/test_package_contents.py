"""The PyPI package holds every file that an installed compiler reads."""

from __future__ import annotations

import tomllib
from pathlib import Path

from mapanare.cli import _runtime_link_inputs

ROOT = Path(__file__).resolve().parent.parent


def _packaged(package: str) -> set[str]:
    """Return the data files that pyproject.toml ships for *package*."""
    tools = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]
    config = tools["setuptools"]
    base = ROOT / package

    def match(table: str) -> set[str]:
        patterns = config.get(table, {}).get(package, [])
        return {f.relative_to(base).as_posix() for p in patterns for f in base.glob(p)}

    return match("package-data") - match("exclude-package-data")


def test_package_has_the_runtime_sources_a_build_compiles() -> None:
    names = {Path(i).name for i in _runtime_link_inputs("native", None) if i.endswith(".c")}
    assert names
    assert {f"native/{name}" for name in names} <= _packaged("runtime")


def test_package_has_every_runtime_header() -> None:
    headers = {f"native/{p.name}" for p in (ROOT / "runtime" / "native").glob("*.h")}
    assert headers <= _packaged("runtime")


def test_package_has_the_standard_library_without_its_tests() -> None:
    stdlib = ROOT / "stdlib"
    modules = {
        p.relative_to(stdlib).as_posix() for p in stdlib.rglob("*.mn") if "tests" not in p.parts
    }
    assert len(modules) > 20
    assert _packaged("stdlib") == modules
