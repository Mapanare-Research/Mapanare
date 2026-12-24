"""The bootstrap gate must reject crashes, empty IR, and any output drift."""

import sys
from pathlib import Path

import pytest

from scripts import verify_fixed_point
from scripts.verify_fixed_point import (
    require_fixed_point,
    require_output,
    run_checked,
    validate_ir,
)


def test_compiler_crash_with_output_is_failure(tmp_path: Path) -> None:
    output = tmp_path / "stage3.ll"
    with pytest.raises(RuntimeError, match="exit 7"):
        run_checked(
            [sys.executable, "-c", "print('valid-looking IR'); raise SystemExit(7)"], output
        )
    assert output.read_text().strip() == "valid-looking IR"


def test_empty_ir_is_failure(tmp_path: Path) -> None:
    output = tmp_path / "empty.ll"
    output.touch()
    with pytest.raises(RuntimeError, match="empty"):
        validate_ir(output)


@pytest.mark.parametrize("other", [b"", b"same\n ", b"different\n"])
def test_fixed_point_has_no_tolerance(tmp_path: Path, other: bytes) -> None:
    first, second = tmp_path / "stage2.ll", tmp_path / "stage3.ll"
    first.write_bytes(b"same\n")
    second.write_bytes(other)
    with pytest.raises(RuntimeError, match="strict fixed point failed"):
        require_fixed_point(first, second)


def test_identical_nonempty_stages_pass(tmp_path: Path) -> None:
    first, second = tmp_path / "stage2.ll", tmp_path / "stage3.ll"
    first.write_bytes(b"same\n")
    second.write_bytes(b"same\n")
    require_fixed_point(first, second)


def test_extra_golden_requires_exact_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adding an expected file opts the fixture into both native execution gates."""
    golden = tmp_path / "tests/golden"
    expected = tmp_path / "tests/integration/expected"
    golden.mkdir(parents=True)
    expected.mkdir(parents=True)
    (golden / "extra.mn").touch()
    (expected / "extra.expected").write_text("15\n")
    monkeypatch.setattr(verify_fixed_point, "ROOT", tmp_path)
    monkeypatch.setattr(verify_fixed_point, "EXECUTABLE_GOLDENS", ())

    def successful_command(command: list[str], output: Path, timeout: int = 300) -> None:
        output.write_text("15" if output.suffix == ".stdout" else "ok")

    monkeypatch.setattr(verify_fixed_point, "run_checked", successful_command)
    with pytest.raises(RuntimeError, match="wrong executable output: extra"):
        verify_fixed_point.check_goldens(tmp_path / "mnc", tmp_path / "run", tmp_path / "rt.a")


@pytest.mark.parametrize(
    "printed",
    [b"  15\n", b"15 \n", b"15", b"15\n\n", b"15\r\n", b"\n15\n", b""],
)
def test_output_whitespace_is_significant(tmp_path: Path, printed: bytes) -> None:
    """The comparison used to strip both sides and accepted all but the last."""
    actual, expected = tmp_path / "x.stdout", tmp_path / "x.expected"
    expected.write_bytes(b"15\n")
    actual.write_bytes(printed)
    with pytest.raises(RuntimeError, match="wrong executable output: x; first difference"):
        require_output(actual, expected)
    actual.write_bytes(b"15\n")
    require_output(actual, expected)


def test_required_golden_needs_a_recorded_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    golden = tmp_path / "tests/golden"
    expected = tmp_path / "tests/integration/expected"
    golden.mkdir(parents=True)
    expected.mkdir(parents=True)
    for name in ("kept", "lost"):
        (golden / f"{name}.mn").touch()
    (expected / "kept.expected").write_text("1\n")
    monkeypatch.setattr(verify_fixed_point, "ROOT", tmp_path)
    monkeypatch.setattr(verify_fixed_point, "EXECUTABLE_GOLDENS", ("kept", "lost"))
    with pytest.raises(RuntimeError, match="without a recorded output: .'lost'"):
        verify_fixed_point.check_goldens(tmp_path / "mnc", tmp_path / "run", tmp_path / "rt.a")
