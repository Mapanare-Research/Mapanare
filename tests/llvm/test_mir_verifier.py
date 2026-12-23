"""MIR Verifier integration tests.

Runs the MIR verifier on all golden test files (tests/golden/*.mn) to
ensure the lowering pipeline produces structurally valid MIR.
"""

from __future__ import annotations

import glob
import os

import pytest

from mapanare.lower import lower
from mapanare.mir import (
    BasicBlock,
    Branch,
    Const,
    Copy,
    Jump,
    MIRFunction,
    MIRModule,
    MIRParam,
    MIRVerifier,
    Phi,
    Return,
    Value,
    mir_bool,
    mir_int,
    verify,
)
from mapanare.mir_opt import MIROptLevel, optimize_module
from mapanare.parser import parse
from mapanare.semantic import check

_GOLDEN_DIR = os.path.join(
    os.path.dirname(__file__),
    os.pardir,
    "golden",
)

_GOLDEN_FILES = sorted(glob.glob(os.path.join(_GOLDEN_DIR, "*.mn")))

# Sanity-check: we expect at least 15 golden tests
assert len(_GOLDEN_FILES) >= 15, f"Expected >=15 golden files, found {len(_GOLDEN_FILES)}"


def _lower_file(filepath: str):
    """Parse, check, and lower a .mn file to MIR."""
    with open(filepath, encoding="utf-8") as f:
        source = f.read()
    module_name = os.path.splitext(os.path.basename(filepath))[0]
    ast = parse(source, filename=filepath)
    check(ast, filename=filepath)
    return lower(ast, module_name=module_name)


@pytest.mark.parametrize(
    "golden_file",
    _GOLDEN_FILES,
    ids=[os.path.basename(f) for f in _GOLDEN_FILES],
)
class TestMIRVerifierGolden:
    """Run the MIR verifier on every golden test file."""

    def test_verifier_passes(self, golden_file: str) -> None:
        """Lowered MIR from golden file passes structural verification."""
        mir_module = _lower_file(golden_file)
        errors = verify(mir_module)
        assert (
            errors == []
        ), f"MIR verification errors in {os.path.basename(golden_file)}:\n" + "\n".join(
            str(e) for e in errors
        )

    def test_verifier_class_passes(self, golden_file: str) -> None:
        """MIRVerifier class (relaxed SSA, default mode) produces no errors."""
        mir_module = _lower_file(golden_file)
        verifier = MIRVerifier(strict_ssa=False)
        errors = verifier.verify_module(mir_module)
        assert (
            errors == []
        ), f"MIRVerifier errors in {os.path.basename(golden_file)}:\n" + "\n".join(
            str(e) for e in errors
        )

    def test_optimized_module_passes(self, golden_file: str) -> None:
        """The optimizer keeps every use behind its definition."""
        module, _ = optimize_module(_lower_file(golden_file), MIROptLevel.O2)
        assert verify(module) == []


def _messages(*blocks: BasicBlock) -> list[str]:
    fn = MIRFunction(
        name="f",
        params=[MIRParam(name="c", ty=mir_bool())],
        return_type=mir_int(),
        blocks=list(blocks),
    )
    return [e.message for e in verify(MIRModule(name="t", functions=[fn]))]


def _int(name: str) -> Value:
    return Value(name=name, ty=mir_int())


def _number(name: str) -> Const:
    return Const(dest=_int(name), ty=mir_int(), value=1)


_FORK = Branch(cond=Value(name="%c", ty=mir_bool()), true_block="a", false_block="b")


class TestFlow:
    """Uses need a definition on every path, and phi inputs need an edge."""

    def test_undefined_value(self) -> None:
        found = _messages(BasicBlock("entry", [Return(val=_int("%ghost"))]))
        assert found == ["'%ghost' may be used before it is defined"]

    def test_value_defined_on_one_path(self) -> None:
        found = _messages(
            BasicBlock("entry", [_FORK]),
            BasicBlock("a", [_number("%x"), Jump(target="end")]),
            BasicBlock("b", [Jump(target="end")]),
            BasicBlock("end", [Return(val=_int("%x"))]),
        )
        assert found == ["'%x' may be used before it is defined"]

    def test_value_redefined_on_every_path(self) -> None:
        found = _messages(
            BasicBlock("entry", [_FORK]),
            BasicBlock("a", [_number("%x"), Jump(target="end")]),
            BasicBlock("b", [_number("%x"), Jump(target="end")]),
            BasicBlock("end", [Return(val=_int("%x"))]),
        )
        assert found == []

    def test_value_carried_around_a_loop(self) -> None:
        found = _messages(
            BasicBlock("entry", [_number("%x"), Jump(target="head")]),
            BasicBlock(
                "head",
                [Branch(cond=Value(name="%c", ty=mir_bool()), true_block="a", false_block="b")],
            ),
            BasicBlock("a", [Copy(dest=_int("%x"), src=_int("%x")), Jump(target="head")]),
            BasicBlock("b", [Return(val=_int("%x"))]),
        )
        assert found == []

    def test_phi_input_without_an_edge(self) -> None:
        found = _messages(
            BasicBlock("entry", [_FORK]),
            BasicBlock("a", [_number("%x"), Jump(target="end")]),
            BasicBlock("b", [_number("%y"), Return(val=_int("%y"))]),
            BasicBlock(
                "end",
                [
                    Phi(dest=_int("%r"), incoming=[("a", _int("%x")), ("b", _int("%y"))]),
                    Return(val=_int("%r")),
                ],
            ),
        )
        assert found == ["phi '%r' has input from 'b', which does not lead here"]

    def test_phi_without_an_input(self) -> None:
        found = _messages(
            BasicBlock("entry", [_FORK]),
            BasicBlock("a", [_number("%x"), Jump(target="end")]),
            BasicBlock("b", [Jump(target="end")]),
            BasicBlock(
                "end",
                [Phi(dest=_int("%r"), incoming=[("a", _int("%x"))]), Return(val=_int("%r"))],
            ),
        )
        assert found == ["phi '%r' has no input for 'b'"]


class TestStrictSSA:
    """Test that strict_ssa mode detects redefinitions."""

    def test_strict_rejects_mutable_redef(self) -> None:
        """Mutable variable reassignment triggers strict SSA error."""
        source = """\
fn main() {
    let mut x: Int = 0
    x = 1
    print(str(x))
}
"""
        ast = parse(source)
        check(ast)
        mir_module = lower(ast, module_name="test")
        verifier = MIRVerifier(strict_ssa=True)
        errors = verifier.verify_module(mir_module)
        # Mutable reassignment should produce at least one SSA violation
        ssa_errors = [e for e in errors if "SSA violation" in e.message]
        assert len(ssa_errors) >= 1, (
            "Expected strict SSA to flag mutable redefinition, " f"but got errors: {errors}"
        )

    def test_relaxed_allows_mutable_redef(self) -> None:
        """Mutable variable reassignment passes relaxed (default) verification."""
        source = """\
fn main() {
    let mut x: Int = 0
    x = 1
    print(str(x))
}
"""
        ast = parse(source)
        check(ast)
        mir_module = lower(ast, module_name="test")
        verifier = MIRVerifier(strict_ssa=False)
        errors = verifier.verify_module(mir_module)
        # Filter to only SSA-related errors (structural errors are OK to flag)
        ssa_errors = [e for e in errors if "SSA violation" in e.message]
        assert ssa_errors == [], f"Relaxed SSA should not flag redefinitions: {ssa_errors}"
