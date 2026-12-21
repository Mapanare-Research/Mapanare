"""CLI output paths must preserve the original source, including filesystem aliases."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from mapanare import cli


def _invoke(*argv: str) -> None:
    args: argparse.Namespace = cli.build_parser().parse_args(argv)
    args.func(args)


@pytest.mark.parametrize("command", ["emit-c", "emit-llvm", "emit-wasm", "doc", "transpile"])
def test_default_output_preserves_php(tmp_path: Path, command: str) -> None:
    src = tmp_path / "demo.php"
    original = b"<?php\necho 42;\n"
    src.write_bytes(original)
    _invoke(command, str(src))
    assert src.read_bytes() == original
    assert len(list(tmp_path.iterdir())) == 2


def test_binary_wasm_uses_distinct_input_and_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "demo.mn"
    src.write_text("fn main():\n    print(101)\n")
    output = tmp_path / "target.wasm"
    monkeypatch.setattr(shutil, "which", lambda name: name)

    def convert(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert argv == ["wat2wasm", str(output.with_suffix(".wat")), "-o", str(output)]
        assert "(module" in Path(argv[1]).read_text(encoding="utf-8")
        output.write_bytes(b"\x00asm")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", convert)
    _invoke("emit-wasm", str(src), "--binary", "-o", str(output))
    assert output.read_bytes() == b"\x00asm"


@pytest.mark.parametrize(
    ("command", "suffix", "marker"),
    [
        ("emit-llvm", ".ll", "define "),
        ("emit-c", ".c", "#include"),
        ("emit-wasm", ".wat", "(module"),
        ("doc", ".html", "<html"),
        ("transpile", ".mn", "fn main"),
    ],
)
def test_outputs_use_final_suffix_only(
    tmp_path: Path, command: str, suffix: str, marker: str
) -> None:
    folder = tmp_path / "with spaces.mn"
    folder.mkdir()
    src = folder / "task.mn.py"
    original = b"print(101)\r\n"
    src.write_bytes(original)
    _invoke(command, str(src))
    assert src.read_bytes() == original
    assert marker in src.with_suffix(suffix).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "command",
    ["emit-c", "emit-llvm", "emit-wasm", "emit-mir", "doc", "transpile", "build"],
)
@pytest.mark.parametrize("alias", ["same", "hardlink", "symlink"])
def test_output_alias_is_rejected(tmp_path: Path, command: str, alias: str) -> None:
    source = tmp_path / "example.py"
    source.write_bytes(b"print(101)\n")
    dest = tmp_path / "output"
    if alias == "hardlink":
        os.link(source, dest)
    elif alias == "symlink":
        try:
            dest.symlink_to(source)
        except OSError as exc:
            pytest.skip(f"Windows symlink privilege unavailable (v5.54.2): {exc}")
    else:
        dest = source
    with pytest.raises(SystemExit, match="refusing to overwrite input"):
        _invoke(command, str(source), "-o", str(dest))
    assert source.read_bytes() == b"print(101)\n"
    assert dest.samefile(source)


def test_wasm_output_cannot_overwrite_later_source(tmp_path: Path) -> None:
    first = tmp_path / "one.mn"
    second = tmp_path / "one.wat"
    src = "fn main():\n    print(1)\n"
    first.write_text(src)
    second.write_text(src)
    with pytest.raises(SystemExit, match="refusing to overwrite input"):
        _invoke("emit-wasm", str(first), str(second))
    assert second.read_text() == src


def test_diagnostic_alias_is_rejected(tmp_path: Path) -> None:
    src = tmp_path / "run.mn"
    original = "fn main():\n    print(1)\n"
    src.write_text(original)
    with pytest.raises(SystemExit, match="refusing to overwrite input"):
        _invoke("check", str(src), "--diag-json", str(src))
    assert src.read_text() == original


def test_object_alias_is_rejected_before_compilation(tmp_path: Path) -> None:
    source = tmp_path / "example.py"
    source.write_bytes(b"print(101)\n")
    os.link(source, source.with_suffix(".obj" if os.name == "nt" else ".o"))
    with pytest.raises(SystemExit, match="refusing to overwrite input"):
        _invoke("build", str(source))
    assert source.read_bytes() == b"print(101)\n"


def test_compilation_failure_preserves_previous_result(tmp_path: Path) -> None:
    src = tmp_path / "broken.py"
    src.write_bytes(b"def invalid(\n")
    output = src.with_suffix(".ll")
    output.write_bytes(b"last successful build")
    with pytest.raises(SystemExit):
        _invoke("emit-llvm", str(src))
    assert output.read_bytes() == b"last successful build"
    assert src.read_bytes() == b"def invalid(\n"


def test_failed_replace_leaves_no_partial_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "app.py"
    src.write_bytes(b"print(101)\n")
    output = src.with_suffix(".ll")
    output.write_bytes(b"previous IR")

    def fail_replace(self: Path, target: Path) -> None:
        raise PermissionError("write denied")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(SystemExit, match="write denied"):
        _invoke("emit-llvm", str(src))
    assert output.read_bytes() == b"previous IR"
    assert src.read_bytes() == b"print(101)\n"
    assert set(tmp_path.iterdir()) == {src, output}


def test_lint_fix_preserves_python_source(tmp_path: Path) -> None:
    src = tmp_path / "app.py"
    src.write_bytes(b"print(101)\n")
    with pytest.raises(SystemExit, match="translated source"):
        _invoke("lint", "--fix", str(src))
    assert src.read_bytes() == b"print(101)\n"
