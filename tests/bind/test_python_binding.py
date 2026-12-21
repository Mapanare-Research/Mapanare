"""End-to-end tests for ``mapanare bind --lang python``.

These tests exercise the full FFI pipeline:

1. ``mapanare bind`` parses a .mn file, generates a Python ctypes wrapper, and
   compiles the source into a shared library.
2. The generated wrapper is imported as a real Python module.
3. Each function is called and the return value is compared against the
   expected Python value.

v4.27.0 recovery: v4.25.0 shipped this feature with multiple CRITICAL
defects the v4.26.0 panel surfaced —

- ``bind.py`` produced ctypes wrappers with no ``argtypes`` / ``restype``,
  so every type except ``Int`` silently corrupted.
- ``cli.cmd_bind`` dead-code-eliminated every function not reachable from
  ``main``, so ``libmath_lib.so`` only exported ``add``.
- The runtime archive was not built with ``-fPIC``, so the ``mapanare bind``
  fallback path produced a .so that ``ctypes.RTLD_NOW`` would reject.
- ``_MnString.to_str`` did not strip the low-bit heap tag Mapanare applies
  to heap-allocated strings, so ``greet('world')`` returned ``ello, world``.

All of those are fixed in v4.27.0. This file is the regression gate: every
new bind feature lands with a pytest here, not a CHANGELOG claim.
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from mapanare import bind, cli
from mapanare.toolchain import Toolchain

REPO_ROOT = Path(__file__).resolve().parents[2]
MATH_LIB_SOURCE = REPO_ROOT / "examples" / "bind" / "math_lib.mn"


def _run_bind(source: Path, tmp_path: Path) -> Path:
    """Invoke ``mapanare bind --lang python`` and return the output directory.

    Both files are mandatory whenever the command succeeds.
    """
    out_dir = tmp_path / "bind_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    # Ensure the CLI uses the in-repo package and not a stale site-packages copy.
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mapanare",
            "bind",
            "--lang",
            "python",
            str(source),
            "-o",
            str(out_dir),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        pytest.fail(
            "mapanare bind failed:\n"
            f"  stdout: {result.stdout.strip()}\n"
            f"  stderr: {result.stderr.strip()}"
        )

    module_name = source.stem
    so_path = out_dir / f"lib{module_name}.so"
    py_path = out_dir / f"{module_name}.py"
    assert so_path.is_file(), f"Shared library not produced at {so_path}"
    if not py_path.exists():
        pytest.fail(f"Wrapper not produced at {py_path}")
    return out_dir


def _load_wrapper(out_dir: Path, module_name: str) -> Any:
    """Import the generated wrapper from *out_dir*.

    Uses ``importlib`` so repeated test runs do not collide with a cached
    module from a previous tmp_path.
    """
    py_path = out_dir / f"{module_name}.py"
    spec_ref = importlib.util.spec_from_file_location(f"_bind_{module_name}", py_path)
    assert spec_ref is not None and spec_ref.loader is not None
    module = importlib.util.module_from_spec(spec_ref)
    spec_ref.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Baseline round trips — one test per CHANGELOG claim
# ---------------------------------------------------------------------------


def test_math_lib_wrapper_is_generated(tmp_path: Path) -> None:
    """``mapanare bind`` produces both the wrapper and the shared library."""
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    assert (out_dir / "math_lib.py").exists()
    assert (out_dir / "libmath_lib.so").exists()


def test_wrapper_populates_argtypes_and_restype(tmp_path: Path) -> None:
    """v4.27.0 CRITICAL #1: the generated wrapper must set ``argtypes``/``restype``.

    Without this, ctypes defaults every argument and return to ``c_int`` and
    ``Float`` / ``String`` / ``Struct`` silently corrupt. The v4.25.0 panel
    verdict specifically called this out.
    """
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    wrapper_src = (out_dir / "math_lib.py").read_text()
    assert "_lib.add.argtypes" in wrapper_src
    assert "_lib.add.restype" in wrapper_src
    assert "_lib.multiply.argtypes = [ctypes.c_double, ctypes.c_double]" in wrapper_src
    assert "_lib.multiply.restype = ctypes.c_double" in wrapper_src
    assert "_lib.greet.argtypes = [_MnString]" in wrapper_src
    assert "_lib.greet.restype = _MnString" in wrapper_src


def test_so_exports_every_public_function(tmp_path: Path) -> None:
    """v4.27.0 CRITICAL #2/#3: the .so must expose every public function.

    v4.25.0 lost ``multiply``, ``greet``, and the struct constructors to MIR
    dead-code elimination because they were not reachable from ``main``. The
    ``.replace("define internal ", ...)`` sledgehammer that masked this has
    been removed; ``ffi_mode=True`` is now the supported path.
    """
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    so_path = out_dir / "libmath_lib.so"
    nm = subprocess.run(["nm", "--defined-only", str(so_path)], capture_output=True, text=True)
    assert nm.returncode == 0, nm.stderr
    # macOS Mach-O prepends ``_`` to every external symbol; Linux ELF does not.
    # Strip that prefix on Darwin so the assertion is platform-agnostic.
    raw = {line.split()[-1] for line in nm.stdout.splitlines() if line.strip()}
    if sys.platform == "darwin":
        symbols = {s[1:] if s.startswith("_") else s for s in raw}
    else:
        symbols = raw
    for name in ("add", "multiply", "greet", "mn_main"):
        assert name in symbols, f"Expected {name!r} in {so_path}, got {sorted(symbols)}"


def test_rtld_now_succeeds(tmp_path: Path) -> None:
    """v4.27.0 CRITICAL #4: the .so must load under ``RTLD_NOW``.

    The runtime archive is now built ``-fPIC``; without that, any symbol
    pulled in from ``libmapanare_rt.a`` produced a text relocation and the
    ``dlopen`` with ``RTLD_NOW`` (which resolves every symbol up front) would
    fail with an ``undefined symbol`` or ``TEXTREL`` error.
    """
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    so_path = out_dir / "libmath_lib.so"
    # os.RTLD_NOW exists on POSIX; Windows uses a different flag set.
    rtld_now = getattr(os, "RTLD_NOW", 0)
    lib = ctypes.CDLL(str(so_path), mode=rtld_now)
    # The library loaded; sanity-check that ``add`` is actually callable.
    lib.add.argtypes = [ctypes.c_int64, ctypes.c_int64]
    lib.add.restype = ctypes.c_int64
    assert lib.add(3, 4) == 7


def test_add_int_round_trip(tmp_path: Path) -> None:
    """``Int`` → ``Int`` — the v4.25.0 baseline that always worked."""
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    wrapper = _load_wrapper(out_dir, "math_lib")
    assert wrapper.add(3, 4) == 7
    assert wrapper.add(-5, 10) == 5
    assert wrapper.add(0, 0) == 0


def test_multiply_float_round_trip(tmp_path: Path) -> None:
    """``Float`` → ``Float`` — silently corrupted in v4.25.0, fixed in v4.27.0.

    Without ``restype = c_double``, ctypes would read the low 32 bits of the
    XMM0 register as a ``c_int`` and produce nonsense.
    """
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    wrapper = _load_wrapper(out_dir, "math_lib")
    assert wrapper.multiply(2.0, 3.0) == pytest.approx(6.0)
    assert wrapper.multiply(0.25, 8.0) == pytest.approx(2.0)
    assert wrapper.multiply(-1.5, 4.0) == pytest.approx(-6.0)


def test_greet_string_round_trip(tmp_path: Path) -> None:
    """``String`` → ``String`` — the hardest case.

    Mapanare strings are ``{ptr, len}`` pairs, not C ``char*``. Heap-allocated
    strings carry a low-bit tag (``mn_tag_heap``) that consumers must strip
    before dereferencing. v4.25.0 did neither, so ``greet('world')`` returned
    ``'ello, world\\x00'`` — off-by-one, NUL-terminated, completely wrong.
    """
    out_dir = _run_bind(MATH_LIB_SOURCE, tmp_path)
    wrapper = _load_wrapper(out_dir, "math_lib")
    assert wrapper.greet("world") == "Hello, world"
    assert wrapper.greet("") == "Hello, "
    assert wrapper.greet("ctypes") == "Hello, ctypes"


def test_struct_return_round_trip(tmp_path: Path) -> None:
    """User struct returned by value — second hardest case after String.

    Exercised via ``make_point(Float, Float) -> Point``. The wrapper declares
    a ``ctypes.Structure`` subclass with matching ``_fields_`` and the call
    round-trips two doubles.
    """
    source = tmp_path / "pointlib.mn"
    source.write_text("""\
struct Point {
    x: Float,
    y: Float
}

fn make_point(a: Float, b: Float) -> Point {
    return new Point { x: a, y: b }
}

fn main() {
    let p = make_point(1.0, 2.0)
    print(p.x)
}
""")
    out_dir = _run_bind(source, tmp_path)
    wrapper = _load_wrapper(out_dir, "pointlib")
    p = wrapper.make_point(1.5, 2.5)
    assert p.x == pytest.approx(1.5)
    assert p.y == pytest.approx(2.5)


def test_define_internal_replace_hack_deleted() -> None:
    """v4.27.0 CRITICAL #3: the ``.replace("define internal ", ...)`` sledgehammer is gone.

    Guards against a future regression that reintroduces the textual hack to
    "make all functions exported". The right path is ``ffi_mode=True`` on the
    AST, which flows through DCE and emitter linkage per-function.
    """
    cli_source = (REPO_ROOT / "mapanare" / "cli.py").read_text()
    assert 'll_text.replace("define internal ", "define ")' not in cli_source
    assert 'llvm_ir.replace("define internal ", "define ")' not in cli_source


def test_ffi_mode_flag_exists() -> None:
    """``_compile_to_llvm_ir`` must accept ``ffi_mode`` — the replacement for the hack."""
    import inspect

    from mapanare.cli import _compile_to_llvm_ir

    params = inspect.signature(_compile_to_llvm_ir).parameters
    assert "ffi_mode" in params, "_compile_to_llvm_ir must expose ffi_mode parameter"


# ---------------------------------------------------------------------------
# v4.32.0 Phase 2.4 — struct String unwrap + annotation fallback
# ---------------------------------------------------------------------------


def test_struct_with_string_field() -> None:
    """Keep this ownership-sensitive signature unavailable until it can round-trip."""
    from mapanare.bind import BindError, generate_bindings

    source = """\
struct Person {
    name: String,
    age: Int
}

fn make_person(name: String, age: Int) -> Person {
    return new Person { name: name, age: age }
}
"""
    with pytest.raises(BindError, match=r"unsupported String field 'Person\.name'"):
        generate_bindings(source, "python", "personlib")


def test_unknown_type_raises_bind_error() -> None:
    """v4.32.0 Boa M3: ``_py_annotation_for`` must raise ``BindError`` on
    compound types it doesn't know how to marshal, instead of silently
    falling back to ``"int"``.
    """
    from mapanare.bind import BindError, _py_annotation_for

    with pytest.raises(BindError, match="unsupported type.*List<Int>"):
        _py_annotation_for("List<Int>", set())

    with pytest.raises(BindError, match="unsupported type.*Result<T, E>"):
        _py_annotation_for("Result<T, E>", set())

    with pytest.raises(BindError, match="unsupported type.*Option<T>"):
        _py_annotation_for("Option<T>", set())

    # Known types should NOT raise
    assert _py_annotation_for("Int", set()) == "int"
    assert _py_annotation_for("String", set()) == "str"
    assert _py_annotation_for("MyStruct", {"MyStruct"}) == "MyStruct"


@pytest.mark.parametrize(
    "source, diagnostic",
    [
        ("fn f(xs: List<Int>) -> Int:\n    return 0", "List<Int>"),
        ("fn f() -> Option<Int>:\n    return none", "Option<Int>"),
        ("fn f() -> Result<Int, String>:\n    return Ok(1)", "Result<Int, String>"),
        ("fn f(cb: fn(Int) -> Int) -> Int:\n    return cb(1)", "fn(Int) -> Int"),
        ("fn f(x: Thing) -> Int:\n    return 1", "Thing"),
        ("fn f<T>(x: T) -> T:\n    return x", "generic"),
        ("struct Data { values: List<Int> }", "Data.values"),
        ("enum Response { Ok(Int), Empty }", "payload enum"),
    ],
)
def test_binding_rejects_unsupported_ast(source: str, diagnostic: str) -> None:
    with pytest.raises(bind.BindError) as error:
        bind.generate_bindings(source + "\n", "python")
    assert diagnostic in str(error.value)


def test_bind_import_keeps_public_root_functions(tmp_path: Path) -> None:
    (tmp_path / "arithmetic.mn").write_text(
        "pub fn double(x: Int) -> Int:\n    return x * 2\n", encoding="utf-8"
    )
    source = tmp_path / "numbers_api.mn"
    source.write_text(
        "import arithmetic { double }\n"
        "fn twice(x: Int) -> Int:\n    return double(x)\n"
        "fn inc(x: Int) -> Int:\n    return x + 1\n",
        encoding="utf-8",
    )
    wrapper = _load_wrapper(_run_bind(source, tmp_path), source.stem)
    assert wrapper.twice(21) == 42
    assert wrapper.inc(41) == 42
    assert not hasattr(wrapper, "double")


def test_string_returns_use_runtime_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "strings.mn"
    source.write_text(
        'fn fixed() -> String:\n    return "fixed"\n'
        "fn echo(s: String) -> String:\n    return s\n"
        "fn join(a: String, b: String) -> String:\n    return a + b\n",
        encoding="utf-8",
    )
    wrapper = _load_wrapper(_run_bind(source, tmp_path), source.stem)
    release = wrapper._lib.__mn_str_free
    freed: list[int] = []

    def count_release(ptr: int, length: int) -> None:
        assert length & (1 << 63)
        freed.append(ptr)
        release(ptr, length)

    monkeypatch.setattr(wrapper._lib, "__mn_str_free", count_release)
    assert wrapper.fixed() == "fixed"
    assert wrapper.echo("") == ""
    assert wrapper.echo("mañana") == "mañana"
    start = len(freed)
    for _ in range(100):
        assert wrapper.join("a", "b") == "ab"
    assert len(freed) == start + 100


def test_bind_preserves_existing_source_and_output_aliases(tmp_path: Path) -> None:
    source = tmp_path / "app.mn"
    source.write_text("fn one() -> Int:\n    return 1\n", encoding="utf-8")
    original = source.read_bytes()
    wrapper = tmp_path / "app.py"
    wrapper.write_text("print('original')\n", encoding="utf-8")
    args = argparse.Namespace(source=str(source), o=str(tmp_path), lang="python")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        cli.cmd_bind(args)
    assert wrapper.read_text(encoding="utf-8") == "print('original')\n"
    wrapper.unlink()
    wrapper.hardlink_to(source)
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        cli.cmd_bind(args)
    assert source.read_bytes() == original
    assert not (tmp_path / "libapp.so").exists()


def test_bind_failed_rebuild_preserves_previous_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "api.mn"
    source.write_text("fn old() -> Int:\n    return 1\n", encoding="utf-8")
    dest = tmp_path / "out"
    args = argparse.Namespace(source=str(source), o=str(dest), lang="python")
    cli.cmd_bind(args)
    source.write_text("fn current() -> Int:\n    return 2\n", encoding="utf-8")
    cli.cmd_bind(args)
    original = {p.name: p.read_bytes() for p in dest.iterdir()}
    assert set(original) == {"api.py", "libapi.so"}
    assert b"def current" in original["api.py"]
    source.write_text("fn proposed() -> Int:\n    return 3\n", encoding="utf-8")
    monkeypatch.setattr(bind, "detect_toolchain", lambda: None)
    with pytest.raises(SystemExit, match="clang is required"):
        cli.cmd_bind(args)
    source.write_text("fn ids(xs: List<Int>) -> List<Int>:\n    return xs\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="List<Int>"):
        cli.cmd_bind(args)
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == original


@pytest.mark.parametrize(
    "failure, diagnostic",
    [
        ("compile", "failed to compile"),
        ("link", "failed to link"),
        ("missing", "did not produce"),
        ("invalid", "failed to load"),
        ("exports", "absent"),
    ],
)
def test_bind_requires_a_loadable_library_with_exports(
    failure: str, diagnostic: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "api.mn"
    source.write_text("fn absent() -> Int:\n    return 42\n", encoding="utf-8")
    output = tmp_path / "out"
    args = argparse.Namespace(source=str(source), o=str(output), lang="python")
    tc = Toolchain(name="clang", compiler="link", clang="compile", bin_dir=None, rt_archive=None)
    monkeypatch.setattr(bind, "detect_toolchain", lambda: tc)
    real_run = subprocess.run

    def simulate(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if command[0] == "compile":
            return subprocess.CompletedProcess(command, int(failure == "compile"), "", "bad IR")
        if command[0] == "link":
            library = Path(command[command.index("-o") + 1])
            if failure == "invalid":
                library.write_bytes(b"invalid library")
            if failure == "exports":
                return real_run(
                    ["clang", "-shared", "-x", "c", "-", "-o", str(library)],
                    input="int different(void) { return 1; }",
                    **kwargs,
                )
            return subprocess.CompletedProcess(command, int(failure == "link"), "", "bad link")
        return real_run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", simulate)
    with pytest.raises(SystemExit, match=diagnostic):
        cli.cmd_bind(args)
    assert not list(output.iterdir())
