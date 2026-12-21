"""Scalar Rust declarations, manifest integrity and staged publication."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare import bind, cli


def test_rust_scalar_abi(tmp_path: Path) -> None:
    spec = bind.extract_binding_spec(
        "fn score(x: Int, y: Float) -> Float:\n    return y\n", "scores"
    )
    declarations = bind.render_bindings(spec, "rust")
    assert '#[link(name = "scores")]' in declarations
    assert 'unsafe extern "C"' in declarations
    assert "pub fn score(arg0: i64, arg1: f64) -> f64;" in declarations
    ir = (
        'target triple = "x86_64-unknown-linux-gnu"\n'
        "define noundef double @score(i64 noundef %x, double noundef %y) {\n"
    )
    library = tmp_path / "libscores.so"
    library.write_bytes(b"fixture")
    for wrong in ("i64 @score", "fastcc double @score", "internal double @score"):
        with pytest.raises(bind.BindError, match="signature mismatch"):
            bind.rust_manifest(spec, library, ir.replace("double @score", wrong), "test")
    with pytest.raises(bind.BindError, match="signature mismatch"):
        bind.rust_manifest(spec, library, ir.replace("i64", "i32"), "test")
    with pytest.raises(bind.BindError, match="requires target"):
        bind.rust_manifest(spec, library, ir.replace("x86_64", "aarch64"), "test")


@pytest.mark.parametrize(
    ("source", "error"),
    [
        ("fn f(b: Bool) -> Int:\n    return 1", "Bool"),
        ("fn f() -> Bool:\n    return true", "Bool"),
        ("fn f(s: String) -> Int:\n    return 0", "String"),
        ('fn f() -> String:\n    return "test"', "String"),
        ("fn f(xs: List<Int>) -> Int:\n    return 0", "List<Int>"),
        ("struct Data:\n    n: Int", "structs"),
        ("enum State:\n    Active\n    Idle", "enums"),
        ("fn f<T>(x: T) -> T:\n    return x", "generic"),
        ("fn main():\n    pass", "no functions"),
    ],
)
def test_rust_refuses_unsupported_exports(source: str, error: str) -> None:
    with pytest.raises(bind.BindError, match=error):
        bind.generate_bindings(source + "\n", "rust")


@pytest.mark.parametrize("name", ["type", "self", "gen", "x);", "9foo"])
def test_rust_symbol_safety(name: str) -> None:
    with pytest.raises(bind.BindError, match="identifier"):
        bind.generate_rust(bind.BindingSpec("api", [bind.BindFunction(name)]))


def test_rust_export_selection(tmp_path: Path) -> None:
    source = tmp_path / "api.mn"
    source.write_text(
        "fn square(x: Int) -> Int:\n    return x * x\n"
        "fn _internal() -> Int:\n    return 0\n"
        "fn flag() -> Bool:\n    return true\n"
        "fn main():\n    pass\n"
    )
    args = argparse.Namespace(source=str(source), o=str(tmp_path / "out"), lang="rust")
    for name in ("_internal", "main", "typo"):
        args.export = [name]
        with pytest.raises(SystemExit, match="unknown Rust export"):
            cli.cmd_bind(args)
    args.export = ["square", "square"]
    with pytest.raises(SystemExit, match="duplicate"):
        cli.cmd_bind(args)
    args.export = ["square"]
    args.lang = "python"
    with pytest.raises(SystemExit, match="requires --lang rust"):
        cli.cmd_bind(args)
    assert not Path(args.o).exists()


def test_rust_preserves_outputs(tmp_path: Path) -> None:
    source = tmp_path / "api.mn"
    source.write_text("fn one() -> Int:\n    return 1\n")
    path = tmp_path / "api.abi.json"
    path.write_text('{"important":"unrelated document"}')
    args = argparse.Namespace(source=str(source), o=str(tmp_path), lang="rust")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        cli.cmd_bind(args)
    assert path.read_text() == '{"important":"unrelated document"}'
    assert not (tmp_path / "api.rs").exists()
    assert not (tmp_path / "libapi.so").exists()


@pytest.mark.parametrize("existing", [True, False])
def test_rust_rollback(tmp_path: Path, existing: bool) -> None:
    staging = tmp_path / "stage"
    staging.mkdir()
    names = ("api.rs", "libapi.so", "api.abi.json")
    for name in names:
        if existing:
            (tmp_path / name).write_text("old " + name)
        if name != "api.rs":
            (staging / name).write_text("new " + name)
    # Fail on the last rename, once the library and manifest have been replaced.
    with pytest.raises(FileNotFoundError):
        bind.publish_bindings(
            staging / "api.rs", staging / "libapi.so", tmp_path, staging / "api.abi.json"
        )
    for name in names:
        if existing:
            assert (tmp_path / name).read_text() == "old " + name
        else:
            assert not (tmp_path / name).exists()


@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"),
    reason="requires Linux x86-64 Rust ABI v1",
)
def test_rust_numeric_round_trip(tmp_path: Path) -> None:
    for tool in ("clang", "cc", "rustc"):
        if not shutil.which(tool):
            pytest.skip(f"{tool} required")
    source = tmp_path / "api.mn"
    source.write_text(
        "fn twice(x: Float) -> Float:\n    return x * 2.0\n"
        "fn invert(n: Int) -> Int:\n    return -n\n"
        "fn noop():\n    pass\n"
    )
    dest = tmp_path / "out"
    args = argparse.Namespace(source=str(source), o=str(dest), lang="rust")
    cli.cmd_bind(args)
    cli.cmd_bind(args)
    previous = {p.name: p.read_bytes() for p in dest.iterdir()}
    assert set(previous) == {"api.rs", "api.abi.json", "libapi.so"}
    data = json.loads(previous["api.abi.json"])
    assert data["calling_convention"] == "C"
    assert data["target"] == "x86_64-unknown-linux-gnu"
    assert data["compiler_version"] == cli.__version__
    assert [fn["return_type"] for fn in data["exports"]] == ["f64", "i64", "()"]
    source.write_text("fn damaged() -> Bool:\n    return false\n")
    with pytest.raises(SystemExit, match="Bool"):
        cli.cmd_bind(args)
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == previous
    (dest / "check.rs").write_text("""mod api;
fn main() {
    unsafe {
        assert_eq!(api::twice(-3.25), -6.5);
        assert_eq!(api::invert(4_294_967_298), -4_294_967_298);
        api::noop();
    }
}
""")
    subprocess.run(
        ["rustc", "--edition=2024", "check.rs", "-L", ".", "-o", "check"],
        cwd=dest,
        check=True,
        timeout=60,
    )
    subprocess.run(
        [str(dest / "check")],
        cwd=dest,
        check=True,
        timeout=30,
        env={**os.environ, "LD_LIBRARY_PATH": str(dest)},
    )
