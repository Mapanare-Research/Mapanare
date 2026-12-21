"""Solver, witness, boundary and command-line checks for source contracts."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare import proofs
from mapanare.cli import build_parser

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "proofs" / "clamped_double.mn"
CLAMP = EXAMPLE.read_text(encoding="utf-8")
IDENTITY = "@ensures(result == x)\nfn identity(x: Int) -> Int = x\n"


def test_missing_solver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "z3", None)
    report = proofs.verify_source(IDENTITY)
    assert report["status"] == "error" and "mapanare[proofs]" in report["message"]


def test_proves_clamped_double() -> None:
    pytest.importorskip("z3")
    report = proofs.verify_source(CLAMP + "\n" + IDENTITY)
    assert report["status"] == "proved"
    assert [fn["status"] for fn in report["functions"]] == ["proved", "proved"]
    assert report["functions"][0]["obligations"] == 7
    assert proofs.verify_source(CLAMP + "\n" + IDENTITY, tool=True)["status"] == "error"
    for x, expected in ((0, 0), (21, 42), (50, 100), (51, 100), (proofs.MAX_INT, 100)):
        assert proofs.evaluate_call(CLAMP, {"x": x}) == expected


def test_proves_booleans() -> None:
    pytest.importorskip("z3")
    source = """\
@ensures(result == (n > 0 && !blocked))
fn available(n: Int, blocked: Bool) -> Bool:
    if blocked:
        return false
    else if n > 0:
        return true
    else:
        return false
"""
    assert proofs.verify_source(source)["status"] == "proved"
    assert proofs.evaluate_call(source, {"blocked": False, "n": 2}) is True
    assert proofs.evaluate_call(source, {"blocked": True, "n": 2}) is False
    minimum = "@ensures(result == -9223372036854775808)\nfn low() -> Int = -9223372036854775808\n"
    assert proofs.verify_source(minimum)["status"] == "proved"
    assert proofs.evaluate_call(minimum, {}) == proofs.MIN_INT


@pytest.mark.parametrize(
    "body, message, x",
    [
        ("return (x + 1) - 1", "overflow", proofs.MAX_INT),
        ("return -(-x)", "overflow", proofs.MIN_INT),
        ("if x != 9:\n        return x", "Missing return", 9),
        ("assert x != 8\n    return x", "Assertion failed", 8),
        ("if x == 7:\n        return 0\n    return x", "Postcondition failed", 7),
    ],
)
def test_fails_with_concrete_witness(body: str, message: str, x: int) -> None:
    pytest.importorskip("z3")
    source = "@ensures(result == x)\nfn identity(x: Int) -> Int:\n    " + body + "\n"
    report = proofs.verify_source(source)
    assert report["status"] == "failed"
    fn = report["functions"][0]
    assert message in fn["message"] and fn["counterexample"] == {"x": x}
    assert fn["line"] > 0
    with pytest.raises(ValueError, match=message):
        proofs.evaluate_call(source, {"x": x})


@pytest.mark.parametrize(
    "source",
    [
        "",
        "fn missing(x: Int) -> Int = x",
        "@requires(result)\n" + IDENTITY,
        "@ensures(1)\n" + IDENTITY,
        "@test\n" + IDENTITY,
        "@requires(x == true)\n" + IDENTITY,
        IDENTITY.replace("= x\n", "= x / 1\n"),
        IDENTITY.replace("= x\n", "= abs(x)\n"),
        IDENTITY.replace("Int", "Float"),
        IDENTITY.replace(" = x\n", ":\n    return x\n    print(x)\n"),
        IDENTITY.replace(" = x\n", ":\n    let x = 1\n    return x\n"),
        IDENTITY.replace(" = x\n", ":\n    let mut y = x\n    return y\n"),
        IDENTITY + IDENTITY,
        "x" * (proofs.MAX_SOURCE_BYTES + 1),
        "@ensures(result == )\nfn bad() -> Int = 0",
    ],
)
def test_invalid_spec(source: str) -> None:
    pytest.importorskip("z3")
    report = proofs.verify_source(source)
    assert report["status"] == "error" and report["message"]


def test_bad_input() -> None:
    pytest.importorskip("z3")
    report = proofs.verify_source("@requires(x > 10)\n@requires(x < 5)\n" + IDENTITY)
    assert report["status"] == "failed"
    assert "Unsatisfiable" in report["functions"][0]["message"]
    for seed, status in (("2", "failed"), ("x", "error")):
        source = f"@ensures(result == x)\nfn f(x: Int) -> Int:\n    let y0 = {seed}\n"
        for i in range(40):
            source += f"    let y{i+1} = y{i} * y{i}\n"
        assert proofs.verify_source(source + "    return x\n")["status"] == status


def test_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("z3")
    assert proofs.verify_source(IDENTITY, timeout_ms=0)["status"] == "error"
    ticks = iter([0.0, 1.0])
    monkeypatch.setattr(proofs.time, "monotonic", lambda: next(ticks, 1.0))
    assert proofs.verify_source(IDENTITY, timeout_ms=10)["status"] == "unknown"


@pytest.mark.parametrize("arg", [-1, False, 1.0, 1 << 63, "1", None])
def test_tool_boundary(arg: object) -> None:
    with pytest.raises(ValueError):
        proofs.validate_call(CLAMP, {"x": arg})


def _cli(*args: str) -> None:
    parsed = build_parser().parse_args(args)
    parsed.func(parsed)


def test_cli_prove(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("z3")
    _cli("prove", str(EXAMPLE), "--json")
    assert json.loads(capsys.readouterr().out)["status"] == "proved"
    source = tmp_path / "bad.mn"
    source.write_text(CLAMP.replace("return 100", "return 99"), encoding="utf-8")
    with pytest.raises(SystemExit, match="1"):
        _cli("prove", str(source))
    assert "Counterexample" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="1"):
        _cli("prove", str(tmp_path / "missing.mn"), "--json")
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_cli_cache(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from mapanare.toolchain import detect_toolchain

    pytest.importorskip("z3")
    if detect_toolchain() is None:
        pytest.skip("tool registration requires a C compiler")
    flags = ["--cache-dir", str(tmp_path / "cache")]
    _cli("tool", "register", "double", str(EXAMPLE), *flags, "--json")
    assert json.loads(capsys.readouterr().out)["status"] == "proved"
    _cli("tool", "list", *flags)
    assert "double(x: Int) -> Int" in capsys.readouterr().out
    _cli("tool", "run", "double", '{"x":21}', *flags)
    assert capsys.readouterr().out.strip() == "42"
    for bad in ("[]", "{", '{"x":-1}', '{"x":true}'):
        with pytest.raises(SystemExit, match="1"):
            _cli("tool", "run", "double", bad, *flags, "--json")
        assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_actual_compilers(tmp_path: Path) -> None:
    """The proof companion and each LLVM backend agree on the example."""
    pytest.importorskip("z3")
    root = EXAMPLE.parents[2]
    mnc = Path(os.environ.get("MAPANARE_TEST_MNC", root / "mapanare/self/mnc-stage1")).resolve()
    if sys.platform != "linux" or not mnc.is_file() or not shutil.which("clang"):
        pytest.skip("requires the Linux self-hosted compiler and Clang")
    if not shutil.which("mapanare"):
        pytest.skip("install the mapanare companion on PATH")
    inputs = [0, 21, 50, 51, proofs.MAX_INT]
    source = tmp_path / "reward.mn"
    calls = "".join(f"    print(clamped_double({x}))\n" for x in inputs)
    source.write_text(CLAMP + "\nfn main():\n" + calls, encoding="utf-8")
    expected = [str(proofs.evaluate_call(CLAMP, {"x": x})) for x in inputs]
    for command in ([sys.executable, "-m", "mapanare"], [str(mnc)]):
        proof = subprocess.run(
            [*command, "prove", str(EXAMPLE), "--json"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert proof.returncode == 0, proof.stderr
        assert json.loads(proof.stdout)["status"] == "proved"
        run = subprocess.run(
            [*command, "run", str(source)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert run.returncode == 0, run.stderr
        assert run.stdout.splitlines() == expected
