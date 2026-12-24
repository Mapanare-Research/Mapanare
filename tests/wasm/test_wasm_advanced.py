"""Tests for advanced WASM emitter features -- signals, streams, closures.

Tests cover:
  1. Signal computed emits call to compute function
  2. Signal subscribe emits memory store operations
  3. Agents and streams are refused rather than miscompiled
  4. A range loop calls no free function
  9. Closure call emits call_indirect
  10. Function table populated with (table) and (elem) for closures
  11. Signal computed output contains no stubs
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mapanare.parser import parse
from mapanare.semantic import check_or_raise

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Skip all tests if the WASM emitter module is not yet available
_wasm_emitter_available = True
try:
    from mapanare.emit_wasm import WasmEmitter  # type: ignore[import-not-found]
except ImportError:
    _wasm_emitter_available = False

pytestmark = pytest.mark.skipif(
    not _wasm_emitter_available,
    reason="mapanare.emit_wasm not yet implemented (v2.0.0 target)",
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _emit(source: str) -> str:
    """Parse, type-check, lower to MIR, and emit WASM/WAT text."""
    from mapanare.lower import lower as build_mir

    ast = parse(source, filename="test.mn")
    check_or_raise(ast, filename="test.mn")
    mir_module = build_mir(ast, module_name="test")
    emitter = WasmEmitter()  # type: ignore[possibly-undefined]
    return emitter.emit(mir_module)


def _emit_from_mir(mir_module) -> str:  # type: ignore[no-untyped-def]
    """Emit WASM/WAT directly from a pre-built MIR module."""
    emitter = WasmEmitter()  # type: ignore[possibly-undefined]
    return emitter.emit(mir_module)


def _make_signal_computed_module():  # type: ignore[no-untyped-def]
    """Build a MIR module containing a SignalComputed instruction.

    Since the current lowerer does not produce SignalComputed from source,
    we construct the MIR manually to test the emitter.
    """
    from mapanare.mir import (
        BasicBlock,
        Const,
        MIRFunction,
        MIRModule,
        MIRType,
        Return,
        SignalComputed,
        Value,
    )
    from mapanare.types import TypeInfo, TypeKind

    sig_ty = MIRType(TypeInfo(kind=TypeKind.SIGNAL))
    int_ty = MIRType(TypeInfo(kind=TypeKind.INT))
    void_ty = MIRType(TypeInfo(kind=TypeKind.VOID))

    # A compute function that returns a constant
    ret_val = Value(name="%ret", ty=int_ty)
    compute_fn = MIRFunction(
        name="compute_val",
        params=[],
        return_type=int_ty,
        blocks=[
            BasicBlock(
                label="entry",
                instructions=[
                    Const(dest=ret_val, value=42, ty=int_ty),
                    Return(val=ret_val),
                ],
            )
        ],
    )

    # Main function that creates a computed signal
    sig_dest = Value(name="%sig0", ty=sig_ty)
    main_fn = MIRFunction(
        name="main",
        params=[],
        return_type=void_ty,
        blocks=[
            BasicBlock(
                label="entry",
                instructions=[
                    SignalComputed(dest=sig_dest, compute_fn="compute_val"),
                    Return(val=None),
                ],
            )
        ],
    )

    return MIRModule(name="test", functions=[compute_fn, main_fn])


def _make_signal_subscribe_module():  # type: ignore[no-untyped-def]
    """Build a MIR module containing a SignalSubscribe instruction.

    Since the current lowerer does not produce SignalSubscribe from source,
    we construct the MIR manually to test the emitter.
    """
    from mapanare.mir import (
        BasicBlock,
        Const,
        MIRFunction,
        MIRModule,
        MIRType,
        Return,
        SignalInit,
        SignalSubscribe,
        Value,
    )
    from mapanare.types import TypeInfo, TypeKind

    sig_ty = MIRType(TypeInfo(kind=TypeKind.SIGNAL))
    int_ty = MIRType(TypeInfo(kind=TypeKind.INT))
    void_ty = MIRType(TypeInfo(kind=TypeKind.VOID))

    sig_dest = Value(name="%sig0", ty=sig_ty)
    init_val = Value(name="%init", ty=int_ty)
    sub_val = Value(name="%sub", ty=int_ty)

    main_fn = MIRFunction(
        name="main",
        params=[],
        return_type=void_ty,
        blocks=[
            BasicBlock(
                label="entry",
                instructions=[
                    Const(dest=init_val, value=0, ty=int_ty),
                    SignalInit(dest=sig_dest, signal_type=sig_ty, initial_val=init_val),
                    Const(dest=sub_val, value=1, ty=int_ty),
                    SignalSubscribe(signal=sig_dest, subscriber=sub_val),
                    Return(val=None),
                ],
            )
        ],
    )

    return MIRModule(name="test", functions=[main_fn])


# ===========================================================================
# Signal tests
# ===========================================================================


class TestSignalComputed:
    """Test that computed signal emission calls the compute function."""

    def test_signal_computed_emits_call(self) -> None:
        """A computed signal should emit `call $compute_fn` in WAT."""
        mir_mod = _make_signal_computed_module()
        wat = _emit_from_mir(mir_mod)
        assert "signal_computed" in wat, "Expected signal_computed comment in WAT output"
        assert (
            "call $compute_val" in wat
        ), "Computed signal must call the compute function to get initial value"

    def test_no_empty_stubs_in_signals(self) -> None:
        """Signal computed output should NOT contain the word 'stub'."""
        mir_mod = _make_signal_computed_module()
        wat = _emit_from_mir(mir_mod)
        assert (
            "stub" not in wat.lower()
        ), "Signal computed should have a real implementation, not a stub"


class TestSignalSubscribe:
    """Test that signal subscription emits memory store operations."""

    def test_signal_subscribe_emits_store(self) -> None:
        """Subscribing to a signal should emit i32.store for the subscriber list."""
        mir_mod = _make_signal_subscribe_module()
        wat = _emit_from_mir(mir_mod)
        assert "signal_subscribe" in wat, "Expected signal_subscribe comment in WAT output"
        assert "i32.store" in wat, "Signal subscribe must store subscriber pointer in linear memory"

    def test_signal_subscribe_manages_count(self) -> None:
        """Signal subscribe should read and increment the subscriber count."""
        mir_mod = _make_signal_subscribe_module()
        wat = _emit_from_mir(mir_mod)
        # The subscriber count is loaded from offset 8 and incremented
        assert "i32.load" in wat, "Must load current subscriber count"
        assert "i32.add" in wat, "Must increment subscriber count"


# ===========================================================================
# Stream tests
# ===========================================================================


class TestAgentsAndStreamsRefused:
    """The WebAssembly backend refuses agents and streams instead of emitting
    code that gives wrong answers (see ``_refuse_agents_and_streams``)."""

    @pytest.mark.parametrize(
        "body, what",
        [
            (
                "    let s = stream(items)\n    let m: List<Int> = s.map(double).collect()\n",
                "streams",
            ),
            ("    let total = stream(items).fold(0, add)\n", "streams"),
            (
                "    let d = spawn Doubler()\n    d.value <- 21\n    print(str(sync d.result))\n",
                "agents",
            ),
        ],
    )
    def test_refused(self, body: str, what: str) -> None:
        src = (
            "agent Doubler:\n"
            "    input value: Int\n"
            "    output result: Int\n"
            "    fn handle(value: Int) -> Int = value * 2\n"
            "fn double(x: Int) -> Int = x * 2\n"
            "fn add(a: Int, b: Int) -> Int = a + b\n"
            "fn main():\n"
            "    let items: List<Int> = [1, 2, 3]\n" + body
        )
        with pytest.raises(ValueError, match=f"{what} are not supported by the WebAssembly"):
            _emit(src)

    def test_range_loop_needs_no_free(self) -> None:
        wat = _emit("fn main():\n    let mut t = 0\n    for i in 0..5:\n        t = t + i\n")
        assert "call $__mn_range_free" not in wat


# ===========================================================================
# Closure tests
# ===========================================================================


class TestClosureCall:
    """Test closure call emits call_indirect."""

    def test_closure_call_emits_call_indirect(self) -> None:
        """Calling a closure should emit call_indirect in WAT."""
        src = (
            "fn main() -> Int {\n"
            "    let y: Int = 10\n"
            "    let f = (x) => x + y\n"
            "    return f(5)\n"
            "}\n"
        )
        wat = _emit(src)
        assert (
            "call_indirect" in wat
        ), "Closure call must use call_indirect for indirect function dispatch"


class TestFunctionTable:
    """Test function table is populated when closures are used."""

    def test_function_table_populated(self) -> None:
        """When closures are used, WAT should contain (table) and (elem) declarations."""
        src = (
            "fn main() -> Int {\n"
            "    let y: Int = 10\n"
            "    let f = (x) => x + y\n"
            "    return f(5)\n"
            "}\n"
        )
        wat = _emit(src)
        assert "(table" in wat, "WAT must declare a function table for indirect calls"
        assert (
            "(elem" in wat
        ), "WAT must have an (elem) section populating the table with function references"

    def test_function_table_has_funcref(self) -> None:
        """The table declaration should specify funcref type."""
        src = (
            "fn main() -> Int {\n"
            "    let y: Int = 10\n"
            "    let f = (x) => x + y\n"
            "    return f(5)\n"
            "}\n"
        )
        wat = _emit(src)
        assert "funcref" in wat, "Table must use funcref type"
