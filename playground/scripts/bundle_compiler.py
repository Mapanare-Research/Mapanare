#!/usr/bin/env python3
"""Pack the compiler modules that the playground needs into one archive.

Follows the imports of ``playground/compiler/playground.py`` through this
repository, so there is no list of modules to keep up to date. Exits with an
error, and leaves no archive, when a module or data file is missing. The site
build imports the archive, so it fails too when this script did not succeed.

Usage: python playground/scripts/bundle_compiler.py
"""

from __future__ import annotations

import ast
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
ENTRY = REPO / "playground" / "compiler" / "playground.py"
ARCHIVE = REPO / "playground" / "generated" / "compiler.zip"

# Read by the parser at run time, so no import leads to it.
DATA_FILES = ("mapanare/mapanare.lark",)

# Installed by the worker with micropip.
PROVIDED = {"lark"}


class BundleError(Exception):
    """The archive would not contain a working compiler."""


def _imported_names(source: str, filename: str) -> list[tuple[str, tuple[str, ...]]]:
    """The modules that ``source`` imports, each with the names it takes from it."""
    found: list[tuple[str, tuple[str, ...]]] = []
    for node in ast.walk(ast.parse(source, filename=filename)):
        if isinstance(node, ast.Import):
            found += [(alias.name, ()) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module is None:
                raise BundleError(f"{filename}:{node.lineno}: relative imports are not followed")
            found.append((node.module, tuple(alias.name for alias in node.names)))
    return found


def _find_module(repo: Path, module: str) -> Path | None:
    base = repo.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _bound_names(path: Path) -> set[str]:
    """The names that a package's ``__init__.py`` gives a value to."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name.split(".")[0])
    return names


def find_files(repo: Path, entry: Path) -> dict[str, Path]:
    """Map each path in the archive to the file that belongs there."""
    files = {entry.name: entry}
    waiting = [entry]
    while waiting:
        importer = waiting.pop()
        where = importer.relative_to(repo).as_posix()
        for module, names in _imported_names(importer.read_text(encoding="utf-8"), where):
            package = module.split(".")[0]
            if package in sys.stdlib_module_names or package in PROVIDED:
                continue
            path = _find_module(repo, module)
            if path is None:
                raise BundleError(f"{where} imports {module}, which does not exist")
            wanted = [path]
            if path.name == "__init__.py":
                # `from package import module` names a file, not a value.
                for name in names:
                    submodule = _find_module(repo, f"{module}.{name}")
                    if submodule:
                        wanted.append(submodule)
                    elif name not in _bound_names(path):
                        raise BundleError(
                            f"{where} imports {name} from {module}, which does not have it"
                        )
            for parent in path.relative_to(repo).parents:
                init = repo / parent / "__init__.py"
                if parent != Path(".") and init.is_file():
                    wanted.append(init)
            for file in wanted:
                name = file.relative_to(repo).as_posix()
                if name not in files:
                    files[name] = file
                    waiting.append(file)

    for name in DATA_FILES:
        if not (repo / name).is_file():
            raise BundleError(f"the compiler needs {name}, which does not exist")
        files[name] = repo / name
    return files


def write_archive(files: dict[str, Path], archive: Path) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, path in sorted(files.items()):
            # A fixed date makes the same sources give the same archive.
            bundle.writestr(zipfile.ZipInfo(name), path.read_bytes(), zipfile.ZIP_DEFLATED)


def main() -> int:
    ARCHIVE.unlink(missing_ok=True)
    try:
        files = find_files(REPO, ENTRY)
    except BundleError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_archive(files, ARCHIVE)
    for name in sorted(files):
        print(f"  {name}")
    size = ARCHIVE.stat().st_size // 1024
    print(f"Bundled {len(files)} files into {ARCHIVE.relative_to(REPO).as_posix()} ({size} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
