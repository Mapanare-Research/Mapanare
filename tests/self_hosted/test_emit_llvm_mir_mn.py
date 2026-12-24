"""Tests for the self-hosted emit_llvm.mn module (MIR-based).

Validates that emit_llvm.mn:
1. Works on MIR and the ownership plan, never on syntax-tree nodes
2. Dispatches every MIR instruction kind that mir.mn defines
3. Has the emit_mir_module public API
4. Has type resolution from MIR types to LLVM types
5. Passes structural validation
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

SELF_DIR = Path(__file__).resolve().parent.parent.parent / "mapanare" / "self"
EMIT_LLVM_MN = SELF_DIR / "emit_llvm.mn"
EMIT_LLVM_IR_MN = SELF_DIR / "emit_llvm_ir.mn"
MIR_MN = SELF_DIR / "mir.mn"


def _function(source: str, name: str) -> str:
    """The text of one top-level function, up to the next top-level item."""
    start = re.search(rf"^(pub )?fn {name}\(", source, re.MULTILINE)
    assert start, f"fn {name} not found"
    rest = source[start.end() :]
    first = rest.find("\n") + 1
    end = re.search(r"^\S", rest[first:], re.MULTILINE)
    return rest[: first + end.start()] if end else rest


def _instruction_kinds() -> list[str]:
    """Every kind name that mir.mn's instr_kind returns."""
    body = _function(MIR_MN.read_text(encoding="utf-8"), "instr_kind")
    return re.findall(r'=> return "([a-z_]+)"', body)


def test_emitter_visits_each_module_item(tmp_path: Path) -> None:
    """The 501st extern used to disappear even when called from main."""
    name = "mnc-stage1.exe" if os.name == "nt" else "mnc-stage1"
    compiler = Path(os.environ.get("MAPANARE_TEST_COMPILER", SELF_DIR / name))
    if not compiler.is_file():
        pytest.skip("build mnc-stage1 to exercise the self-hosted emitter")
    source = tmp_path / "many.mn"
    declarations = "".join(f'extern "C" fn ext{i}() -> Int\n' for i in range(503))
    source.write_text(declarations + "fn main():\n    print(ext502())\n", encoding="utf-8")
    ir = subprocess.check_output([compiler, "emit-llvm", source], text=True, timeout=30)
    assert ir.count("declare i64 @ext") == 503
    assert "call i64 @ext502()" in ir


@pytest.fixture
def emit_llvm_source() -> str:
    """Read the emit_llvm.mn source file."""
    assert EMIT_LLVM_MN.exists(), f"emit_llvm.mn not found at {EMIT_LLVM_MN}"
    return EMIT_LLVM_MN.read_text(encoding="utf-8")


@pytest.fixture
def emit_llvm_combined() -> str:
    """Read both emit_llvm.mn and emit_llvm_ir.mn combined."""
    src = EMIT_LLVM_MN.read_text(encoding="utf-8")
    if EMIT_LLVM_IR_MN.exists():
        src += "\n" + EMIT_LLVM_IR_MN.read_text(encoding="utf-8")
    return src


# ===================================================================
# Structural validation
# ===================================================================


class TestEmitLlvmMnStructure:
    """Validate the structure of the MIR-based emit_llvm.mn."""

    def test_file_exists(self) -> None:
        assert EMIT_LLVM_MN.exists()

    def test_minimum_line_count(self, emit_llvm_source: str) -> None:
        """emit_llvm.mn should be at least 1000 lines."""
        lines = emit_llvm_source.strip().split("\n")
        assert len(lines) >= 1000, f"emit_llvm.mn has only {len(lines)} lines (expected >= 1000)"

    def test_works_on_mir(self, emit_llvm_source: str) -> None:
        """The emitter reads MIR and the ownership plan, not syntax-tree nodes."""
        assert "import self::mir" in emit_llvm_source
        assert "import self::ownership" in emit_llvm_source
        assert "Expr::" not in emit_llvm_source
        assert "Stmt::" not in emit_llvm_source

    def test_has_emit_state(self, emit_llvm_source: str) -> None:
        assert "struct EmitState" in emit_llvm_source

    def test_has_public_api(self, emit_llvm_source: str) -> None:
        assert "fn emit_mir_module" in emit_llvm_source


# ===================================================================
# MIR type resolution
# ===================================================================


class TestEmitLlvmMnTypeResolution:
    """Ensure emit_llvm.mn resolves MIR types to LLVM types."""

    def test_has_resolve_mir_type(self, emit_llvm_combined: str) -> None:
        assert "fn resolve_mir_type" in emit_llvm_combined

    @pytest.mark.parametrize(
        "llvm_type_fn",
        [
            "llvm_int",
            "llvm_float",
            "llvm_bool",
            "llvm_char",
            "llvm_void",
            "llvm_string",
            "llvm_ptr",
        ],
    )
    def test_has_llvm_type_fn(self, emit_llvm_combined: str, llvm_type_fn: str) -> None:
        assert f"fn {llvm_type_fn}" in emit_llvm_combined

    @pytest.mark.parametrize(
        "composite_fn",
        [
            "llvm_option_type",
            "llvm_result_type",
            "llvm_tensor_type",
            "llvm_list_rt",
            "llvm_map_type",
        ],
    )
    def test_has_composite_type_fn(self, emit_llvm_combined: str, composite_fn: str) -> None:
        assert f"fn {composite_fn}" in emit_llvm_combined


# ===================================================================
# LLVM IR instruction builders
# ===================================================================


class TestEmitLlvmMnInstructionBuilders:
    """Ensure all LLVM IR string builders are present."""

    @pytest.mark.parametrize(
        "builder_fn",
        [
            "emit_alloca",
            "emit_store",
            "emit_load",
            "emit_add",
            "emit_sub",
            "emit_mul",
            "emit_sdiv",
            "emit_srem",
            "emit_fadd",
            "emit_fsub",
            "emit_fmul",
            "emit_fdiv",
            "emit_frem",
            "emit_fneg",
            "emit_neg",
            "emit_not",
            "emit_icmp",
            "emit_fcmp",
            "emit_br",
            "emit_cbranch",
            "emit_ret",
            "emit_ret_void",
            "emit_gep",
            "emit_insertvalue",
            "emit_extractvalue",
            "emit_bitcast",
        ],
    )
    def test_has_builder(self, emit_llvm_combined: str, builder_fn: str) -> None:
        assert f"fn {builder_fn}" in emit_llvm_combined


# ===================================================================
# MIR instruction handlers
# ===================================================================


class TestEmitLlvmMnMirHandlers:
    """Ensure emit_llvm.mn handles all MIR instruction types."""

    def test_has_emit_mir_instruction(self, emit_llvm_source: str) -> None:
        assert "fn emit_mir_instruction" in emit_llvm_source

    @pytest.mark.parametrize("kind", _instruction_kinds())
    def test_dispatches_kind(self, emit_llvm_source: str, kind: str) -> None:
        """Each MIR instruction kind reaches the emitter's dispatch."""
        dispatch = _function(emit_llvm_source, "emit_mir_by_kind") + _function(
            emit_llvm_source, "emit_terminator"
        )
        if kind == "switch":
            # The terminator's last case: what is neither return, jump nor branch.
            assert "instr_switch_cases" in dispatch
        else:
            assert f'kind == "{kind}"' in dispatch

    def test_knows_every_kind(self) -> None:
        assert len(_instruction_kinds()) >= 34

    @pytest.mark.parametrize(
        "handler_fn",
        [
            "emit_const",
            "emit_copy",
            "emit_cast",
            "emit_operator",
            "emit_unaryop",
            "emit_struct_init",
            "emit_field_get",
            "emit_field_set",
            "emit_list_init",
            "emit_index_get",
            "emit_index_set",
            "emit_map_init",
            "emit_tensor_init",
            "emit_enum_init",
            "emit_enum_tag",
            "emit_enum_payload",
            "emit_wrap_some",
            "emit_wrap_result",
            "emit_unwrap",
            "emit_mir_call",
            "emit_mir_return",
            "emit_terminator",
            "emit_interp_concat",
            "emit_phi",
            "emit_await",
            "emit_block_on",
            # Agents are calls into the runtime; the emitter writes each
            # agent's start function and step helper.
            "emit_agent_start",
            "emit_agent_helper",
        ],
    )
    def test_has_handler(self, emit_llvm_source: str, handler_fn: str) -> None:
        assert f"fn {handler_fn}" in emit_llvm_source


# ===================================================================
# MIR walking functions
# ===================================================================


class TestEmitLlvmMnMirWalking:
    """Ensure emit_llvm.mn walks MIR structures correctly."""

    def test_has_emit_mir_basic_block(self, emit_llvm_source: str) -> None:
        assert "fn emit_mir_basic_block" in emit_llvm_source

    def test_has_emit_mir_function(self, emit_llvm_source: str) -> None:
        assert "fn emit_mir_function" in emit_llvm_source

    def test_has_register_mir_struct(self, emit_llvm_source: str) -> None:
        assert "fn register_mir_struct" in emit_llvm_source

    def test_has_register_mir_enum(self, emit_llvm_source: str) -> None:
        assert "fn register_mir_enum" in emit_llvm_source

    def test_has_declare_mir_extern(self, emit_llvm_source: str) -> None:
        assert "fn declare_mir_extern" in emit_llvm_source


# ===================================================================
# Built-in function support
# ===================================================================


class TestEmitLlvmMnBuiltins:
    """Ensure emit_llvm.mn handles built-in function calls."""

    @pytest.mark.parametrize(
        "builtin_fn",
        [
            "emit_builtin_call",
            "emit_print",
            "emit_len",
            "emit_to_string",
        ],
    )
    def test_has_builtin(self, emit_llvm_source: str, builtin_fn: str) -> None:
        assert f"fn {builtin_fn}" in emit_llvm_source


# ===================================================================
# Runtime declarations
# ===================================================================


class TestEmitLlvmMnRuntime:
    """Ensure runtime function declarations are present."""

    def test_has_declare_all_runtime(self, emit_llvm_source: str) -> None:
        assert "fn declare_all_runtime" in emit_llvm_source

    @pytest.mark.parametrize(
        "runtime_fn",
        [
            "__mn_str_concat",
            "__mn_str_eq",
            "__mn_str_len",
            "__mn_str_println",
            "__mn_str_from_int",
            "__mn_list_new",
            "__mn_list_push",
            "__mn_list_get",
            "__mn_list_len",
            "__mn_panic",
            "__mn_agent_start",
            "__mn_agent_put",
            "__mn_agent_take",
            "__mn_agent_halt",
        ],
    )
    def test_declares_runtime_fn(self, emit_llvm_source: str, runtime_fn: str) -> None:
        assert runtime_fn in emit_llvm_source


# ===================================================================
# BinOp coverage — all operators mapped
# ===================================================================


class TestEmitLlvmMnBinOpCoverage:
    """Ensure every BinOp variant reaches an LLVM instruction."""

    @pytest.mark.parametrize(
        "variant",
        ["add", "sub", "mul", "div", "mod", "eq", "ne", "lt", "gt", "le", "ge", "and", "or"],
    )
    def test_binop_variant(self, emit_llvm_source: str, variant: str) -> None:
        names = _function(MIR_MN.read_text(encoding="utf-8"), "binop_kind_to_str")
        assert f'return "{variant}"' in names
        ints = _function(emit_llvm_source, "emit_int_binop")
        if variant in ("lt", "gt", "le", "ge"):
            # Orderings become signed icmp predicates.
            assert f'"{variant}"' in _function(emit_llvm_source, "is_ordering")
            assert '"s" + op' in ints
        elif variant in ("eq", "ne"):
            # The variant name is the icmp predicate itself.
            assert "emit_icmp(dn, op," in ints
        else:
            assert f'op == "{variant}"' in ints
