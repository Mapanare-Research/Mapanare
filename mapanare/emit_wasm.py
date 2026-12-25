"""WebAssembly text format (WAT) emitter that consumes MIR.

Translates MIR basic blocks, instructions, and phi nodes into WebAssembly
text format (.wat). The emitter produces a self-contained WASM module with:

- Linear memory (bump-allocated heap)
- String constant data section
- Imported JS bridge functions (console_log, etc.)
- Exported main function and memory
- Full control flow via structured blocks/loops/br_if

Type mapping (Mapanare -> WASM):
    Int       -> i64
    Float     -> f64
    Bool      -> i32 (0 or 1)
    String    -> i32 (pointer into linear memory)
    List      -> i32 (pointer to heap-allocated {len, cap, data_ptr})
    Map       -> i32 (pointer to heap-allocated hash table)
    Struct    -> i32 (pointer to heap-allocated fields)
    Option    -> i32 (tagged pointer: tag + payload)
    Result    -> i32 (tagged pointer: tag + payload)
    Agent     -> i32 (pointer to agent struct)
    Stream    -> i32 (pointer to stream struct)
    Signal    -> i32 (pointer to signal struct)
    Tensor    -> i32 (pointer to tensor struct)
    Void      -> (no value)

Usage:
    from mapanare.emit_wasm import compile_to_wasm
    wat_text = compile_to_wasm(mir_module)
"""

from __future__ import annotations

import logging
import struct
import subprocess
from dataclasses import dataclass, field
from typing import Any

from mapanare.mir import (
    AgentSend,
    AgentSpawn,
    AgentSync,
    Assert,
    BasicBlock,
    BinOp,
    BinOpKind,
    Branch,
    Call,
    Cast,
    ClosureCall,
    ClosureCreate,
    Const,
    Copy,
    EnumInit,
    EnumPayload,
    EnumTag,
    EnvLoad,
    ExternCall,
    FieldGet,
    FieldSet,
    IndexGet,
    IndexSet,
    Instruction,
    InterpConcat,
    Jump,
    ListInit,
    ListPush,
    MapInit,
    MIRFunction,
    MIRModule,
    MIRParam,
    MIRType,
    Move,
    Phi,
    Return,
    SignalComputed,
    SignalGet,
    SignalInit,
    SignalSet,
    SignalSubscribe,
    StreamInit,
    StreamOp,
    StructInit,
    Switch,
    UnaryOp,
    UnaryOpKind,
    Unwrap,
    Value,
    WrapErr,
    WrapNone,
    WrapOk,
    WrapSome,
    is_defined_value,
    operands,
    successors,
)
from mapanare.param_writes import BY_REF, settle_parameter_writes
from mapanare.types import TypeInfo, TypeKind

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# WASM type strings
# ---------------------------------------------------------------------------

_WASM_I32 = "i32"
_WASM_I64 = "i64"
_WASM_F64 = "f64"

# Heap layout constants (byte sizes)
_PTR_SIZE = 4  # i32 pointers in wasm32
_I64_SIZE = 8
_F64_SIZE = 8
_I32_SIZE = 4

# String layout: [i32 len][i32 cap][...bytes...]
_STRING_HEADER_SIZE = 8  # len (4) + cap (4)

# List layout: [i32 len][i32 cap][i32 elem_size][i32 data_ptr]
_LIST_HEADER_SIZE = 16

# Every list element has this much room, whatever its type
_LIST_SLOT_SIZE = 8

# Option/Result layout: [i32 tag][i64 payload]
_WRAPPER_TAGS = {"Some": 1, "None": 0, "Ok": 1, "Err": 0}

# Signal layout: [i64 value][i32 subscriber_count][i32 subscribers_ptr]
_SIGNAL_SIZE = 16

# Stream layout: [i32 source_ptr][i32 state][i32 callback_idx]
_STREAM_SIZE = 12

# Agent layout: [i32 state_ptr][i32 inbox_ptr][i32 outbox_ptr][i32 status]
_AGENT_SIZE = 16

# Default linear memory: 1 page = 64 KiB
_INITIAL_MEMORY_PAGES = 1
_MAX_MEMORY_PAGES = 256  # 16 MiB max

# Bump allocator globals
_HEAP_BASE_GLOBAL = "__heap_base"
_HEAP_PTR_GLOBAL = "__heap_ptr"

# Kinds that say nothing about a value yet
_OPEN_KINDS = (
    TypeKind.UNKNOWN,
    TypeKind.UNRESOLVED,
    TypeKind.ERROR,
    TypeKind.ANY,
    TypeKind.TYPE_VAR,
)

# Kinds that can be changed in place, so that two holders need care
_MUTABLE_KINDS = (TypeKind.LIST, TypeKind.STRUCT)

_BUILTIN_RESULTS = {
    "print": TypeKind.VOID,
    "println": TypeKind.VOID,
    "len": TypeKind.INT,
    "str": TypeKind.STRING,
    "int": TypeKind.INT,
    "float": TypeKind.FLOAT,
    "__iter_has_next": TypeKind.BOOL,
}

# WASM names of the operators on Int. Float has the same ones without "_s".
_BINARY_OPS = {
    BinOpKind.ADD: "add",
    BinOpKind.SUB: "sub",
    BinOpKind.MUL: "mul",
    BinOpKind.DIV: "div_s",
    BinOpKind.MOD: "rem_s",
    BinOpKind.EQ: "eq",
    BinOpKind.NE: "ne",
    BinOpKind.LT: "lt_s",
    BinOpKind.GT: "gt_s",
    BinOpKind.LE: "le_s",
    BinOpKind.GE: "ge_s",
}
_COMPARISONS = (
    BinOpKind.EQ,
    BinOpKind.NE,
    BinOpKind.LT,
    BinOpKind.GT,
    BinOpKind.LE,
    BinOpKind.GE,
)

# What a program did to get an instruction that this backend does not know
_INSTRUCTION_NAMES = {
    "TensorInit": "the type Tensor",
    "AwaitSuspend": "await",
    "BlockOn": "await",
}


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


@dataclass
class WasmModuleImport:
    """Describes an imported function from another WASM module."""

    module: str  # Source module name (e.g. "math_utils")
    name: str  # Function name in the source module
    params: list[str] = field(default_factory=list)  # WASM param types
    result: str | None = None  # WASM result type, or None for void


@dataclass(slots=True)
class WasmOptions:
    """Configuration for the WASM emitter."""

    module_name: str = "mapanare_module"
    initial_memory_pages: int = _INITIAL_MEMORY_PAGES
    max_memory_pages: int = _MAX_MEMORY_PAGES
    export_all_functions: bool = False
    debug_names: bool = True
    optimize: bool = False
    # Target WASI (wasm32-wasi) instead of browser (wasm32-unknown-unknown)
    wasi: bool = False
    # Cross-module imports: functions this module needs from other modules
    module_imports: list[WasmModuleImport] = field(default_factory=list)


# ---------------------------------------------------------------------------
# String table
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class StringConstant:
    """A string constant stored in the data section."""

    value: str
    offset: int  # Byte offset in linear memory
    byte_length: int  # Length of UTF-8 encoded bytes


# ---------------------------------------------------------------------------
# Struct layout
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class StructLayout:
    """Memory layout for a struct type."""

    name: str
    fields: list[tuple[str, str]]  # (field_name, wasm_type)
    field_offsets: dict[str, int] = field(default_factory=dict)
    total_size: int = 0


# ---------------------------------------------------------------------------
# WasmEmitter
# ---------------------------------------------------------------------------


class WasmEmitter:
    """Emits WebAssembly text format (WAT) from a MIR module.

    The emitter walks MIR functions and basic blocks, translating each
    instruction into WAT instructions. Control flow is restructured from
    the CFG into WASM's structured control flow (block/loop/br/br_if).

    Phi nodes are lowered to local variables with assignments inserted
    in predecessor blocks before branches.
    """

    def __init__(self, options: WasmOptions | None = None) -> None:
        self._options = options or WasmOptions()

        # Module-level state
        self._string_table: list[StringConstant] = []
        self._string_cache: dict[str, int] = {}  # string value -> offset
        self._data_offset: int = 0  # Next free byte in data section
        self._struct_layouts: dict[str, StructLayout] = {}
        self._enum_variants: dict[str, dict[str, int]] = {}  # enum -> {variant: tag}
        self._func_types: dict[str, tuple[list[str], str | None]] = {}  # fn -> (params, ret)
        self._func_indices: dict[str, int] = {}  # fn -> place in the function table
        self._struct_types: dict[str, dict[str, MIRType]] = {}  # struct -> {field: type}
        self._enum_payloads: dict[str, dict[str, list[MIRType]]] = {}
        self._returns: dict[str, MIRType] = {}  # fn -> result type
        self._types: dict[str, dict[str, MIRType]] = {}  # fn -> {value: inferred type}
        self._formats_floats: bool = False  # the host has to give the text of a Float

        # Per-function state
        self._locals: dict[str, str] = {}  # local name -> wasm type
        self._block_map: dict[str, BasicBlock] = {}
        self._current_fn: MIRFunction | None = None
        self._by_ref: set[str] = set()  # parameters that name the caller's storage
        self._fresh: set[str] = set()  # new objects that nothing else holds
        self._tag_types: dict[str, MIRType] = {}  # tag value -> type it was read from

        # Instruction dispatch table
        self._dispatch: dict[type, Any] = {}
        self._init_dispatch()

    # ------------------------------------------------------------------
    # Dispatch table
    # ------------------------------------------------------------------

    def _init_dispatch(self) -> None:
        """Build instruction dispatch table mapping MIR types to handlers."""
        d = self._dispatch
        d[Const] = self._emit_const
        d[Copy] = self._emit_copy
        d[Cast] = self._emit_cast
        d[BinOp] = self._emit_binop
        d[UnaryOp] = self._emit_unaryop
        d[Call] = self._emit_call
        d[ExternCall] = self._emit_extern_call
        d[Return] = self._emit_return
        d[StructInit] = self._emit_struct_init
        d[FieldGet] = self._emit_field_get
        d[FieldSet] = self._emit_field_set
        d[ListInit] = self._emit_list_init
        d[ListPush] = self._emit_list_push
        d[IndexGet] = self._emit_index_get
        d[IndexSet] = self._emit_index_set
        d[MapInit] = self._emit_map_init
        d[EnumInit] = self._emit_enum_init
        d[EnumTag] = self._emit_enum_tag
        d[EnumPayload] = self._emit_enum_payload
        d[WrapSome] = self._emit_wrap_some
        d[WrapNone] = self._emit_wrap_none
        d[WrapOk] = self._emit_wrap_ok
        d[WrapErr] = self._emit_wrap_err
        d[Unwrap] = self._emit_unwrap
        d[InterpConcat] = self._emit_interp_concat
        d[AgentSpawn] = self._emit_agent_spawn
        d[AgentSend] = self._emit_agent_send
        d[AgentSync] = self._emit_agent_sync
        d[SignalInit] = self._emit_signal_init
        d[SignalGet] = self._emit_signal_get
        d[SignalSet] = self._emit_signal_set
        d[SignalComputed] = self._emit_signal_computed
        d[SignalSubscribe] = self._emit_signal_subscribe
        d[StreamInit] = self._emit_stream_init
        d[StreamOp] = self._emit_stream_op
        d[ClosureCreate] = self._emit_closure_create
        d[ClosureCall] = self._emit_closure_call
        d[EnvLoad] = self._emit_env_load
        d[Assert] = self._emit_assert
        d[Phi] = self._emit_phi

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def emit(self, module: MIRModule) -> str:
        """Emit a complete WAT module from a MIR module.

        Returns the WebAssembly text format as a string. Raises ValueError for
        a program that uses something this backend does not support.
        """
        self._reset_module_state()
        _refuse_agents_and_streams(module)
        settle_parameter_writes(module)
        self._register_types(module)
        self._collect_strings(module)
        self._infer_types(module)
        self._collect_function_signatures(module)

        # Bodies come first: they decide which strings and imports are needed.
        functions: list[str] = []
        for mir_fn in module.functions:
            functions.extend(self._emit_function(mir_fn))
        helpers = self._emit_bump_alloc()
        helpers.extend(self._emit_builtin_stubs())
        helpers.extend(self._emit_value_helpers())

        lines: list[str] = [f"(module ${self._options.module_name}"]
        # Imports (JS bridge) — must come before all non-import definitions
        lines.extend(self._emit_import_section())
        lines.extend(self._emit_memory_section())
        lines.extend(self._emit_globals_section())
        lines.extend(self._emit_type_section(module))
        lines.extend(functions)
        lines.extend(helpers)
        lines.extend(self._emit_data_section())
        lines.extend(self._emit_export_section(module))
        lines.append(")")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------
    # Module-level reset
    # ------------------------------------------------------------------

    def _reset_module_state(self) -> None:
        """Reset all module-level state for a fresh emission."""
        self._string_table = []
        self._string_cache = {}
        self._data_offset = _STRING_HEADER_SIZE  # Reserve space for data section header
        self._struct_layouts = {}
        self._struct_types = {}
        self._enum_variants = {}
        self._enum_payloads = {}
        self._func_types = {}
        self._func_indices = {}
        self._types = {}
        self._returns = {}
        self._formats_floats = False

    # ------------------------------------------------------------------
    # Type registration
    # ------------------------------------------------------------------

    def _register_types(self, module: MIRModule) -> None:
        """Register struct and enum layouts from the MIR module."""
        for name, fields in module.structs.items():
            self._register_struct(name, fields)
        for name, variants in module.enums.items():
            self._register_enum(name, variants)

    def _register_struct(self, name: str, fields: list[tuple[str, MIRType]]) -> None:
        """Compute memory layout for a struct type."""
        layout = StructLayout(name=name, fields=[])
        self._struct_types[name] = dict(fields)
        offset = 0
        for field_name, field_type in fields:
            wasm_ty = self._mir_type_to_wasm(field_type)
            size = self._wasm_type_size(wasm_ty)
            # Align to natural boundary
            alignment = size if size <= 8 else 8
            if offset % alignment != 0:
                offset += alignment - (offset % alignment)
            layout.fields.append((field_name, wasm_ty))
            layout.field_offsets[field_name] = offset
            offset += size
        # Round up total size to 8-byte alignment
        if offset % 8 != 0:
            offset += 8 - (offset % 8)
        layout.total_size = max(offset, _PTR_SIZE)
        self._struct_layouts[name] = layout

    def _register_enum(self, name: str, variants: list[tuple[str, list[MIRType]]]) -> None:
        """Register enum variant tags and payload types."""
        self._enum_variants[name] = {}
        self._enum_payloads[name] = {}
        for tag, (variant_name, payload_types) in enumerate(variants):
            self._enum_variants[name][variant_name] = tag
            self._enum_payloads[name][variant_name] = payload_types

    # ------------------------------------------------------------------
    # String collection
    # ------------------------------------------------------------------

    def _collect_strings(self, module: MIRModule) -> None:
        """Scan all MIR functions for string constants and build the string table."""
        for fn in module.functions:
            for bb in fn.blocks:
                for inst in bb.instructions:
                    if isinstance(inst, Const) and isinstance(inst.value, str):
                        self._intern_string(inst.value)
                    elif isinstance(inst, Assert) and inst.message is None:
                        # Default assertion message
                        msg = f"assertion failed at {inst.filename}:{inst.line}"
                        self._intern_string(msg)

    def _intern_string(self, value: str) -> int:
        """Add a string to the constant table, returning its memory offset.

        The string is stored as: [i32 byte_length][UTF-8 bytes]
        The returned offset points to the length prefix.
        """
        if value in self._string_cache:
            return self._string_cache[value]
        encoded = value.encode("utf-8")
        byte_len = len(encoded)
        # Align to 4-byte boundary
        if self._data_offset % 4 != 0:
            self._data_offset += 4 - (self._data_offset % 4)
        offset = self._data_offset
        self._string_table.append(StringConstant(value=value, offset=offset, byte_length=byte_len))
        self._string_cache[value] = offset
        # Layout: [i32 length][bytes...]
        self._data_offset += _I32_SIZE + byte_len
        # Align next entry
        if self._data_offset % 4 != 0:
            self._data_offset += 4 - (self._data_offset % 4)
        return offset

    # ------------------------------------------------------------------
    # Function signature collection
    # ------------------------------------------------------------------

    def _collect_function_signatures(self, module: MIRModule) -> None:
        """Build function type maps from MIR function signatures.

        A function's index is its place in the table for indirect calls.
        """
        for idx, mir_fn in enumerate(module.functions):
            param_types = [self._param_type(p) for p in mir_fn.params]
            ret_type = self._mir_type_to_wasm_ret(self._returns[mir_fn.name])
            self._func_types[mir_fn.name] = (param_types, ret_type)
            self._func_indices[mir_fn.name] = idx
        for mod_import in self._options.module_imports:
            # Namespace by module to avoid collisions when importing same-named
            # functions from different modules
            namespaced = f"{mod_import.module}__{mod_import.name}"
            self._func_types[namespaced] = (list(mod_import.params), mod_import.result)

    def _param_type(self, param: MIRParam) -> str:
        """The WASM type of a parameter. Closures get their environment as a pointer."""
        if param.name.lstrip("%") == "__env_ptr":
            return _WASM_I32
        return self._mir_type_to_wasm(param.ty)

    # ------------------------------------------------------------------
    # Types that the lowerer left open
    # ------------------------------------------------------------------

    def _infer_types(self, module: MIRModule) -> None:
        """Find the type of each value and result that MIR leaves unknown.

        A piped call, for example, has no result type, and a lambda that
        nothing gives a type to is marked as returning nothing.
        """
        self._returns = {fn.name: fn.return_type for fn in module.functions}
        self._types = {fn.name: {} for fn in module.functions}
        changed = True
        while changed:
            changed = False
            for fn in module.functions:
                self._current_fn = fn
                known = self._types[fn.name]
                for bb in fn.blocks:
                    for inst in bb.instructions:
                        if isinstance(inst, Return):
                            if inst.val is None or not is_defined_value(inst.val):
                                continue
                            if self._returns[fn.name].kind != TypeKind.VOID:
                                continue
                            found = self._type_of(inst.val)
                            if found.kind != TypeKind.VOID:
                                self._returns[fn.name] = found
                                changed = True
                            continue
                        dest = getattr(inst, "dest", None)
                        if not isinstance(dest, Value) or not dest.name:
                            continue
                        if dest.ty.kind not in _OPEN_KINDS or dest.name in known:
                            continue
                        result = self._result_type(inst)
                        if result is not None and result.kind not in _OPEN_KINDS:
                            known[dest.name] = result
                            changed = True

    def _type_of(self, value: Value) -> MIRType:
        """The type of a value, from MIR or from ``_infer_types``."""
        if value.ty.kind not in _OPEN_KINDS or self._current_fn is None:
            return value.ty
        return self._types.get(self._current_fn.name, {}).get(value.name, value.ty)

    def _result_type(self, inst: Instruction) -> MIRType | None:
        """The type that an instruction gives, or None if it is not known yet."""
        if isinstance(inst, Copy):
            return self._type_of(inst.src)
        if isinstance(inst, Call):
            if inst.fn_name in self._returns:
                return self._returns[inst.fn_name]
            kind = _BUILTIN_RESULTS.get(inst.fn_name)
            return MIRType(TypeInfo(kind=kind)) if kind else None
        if isinstance(inst, ClosureCall):
            info = self._type_of(inst.closure).type_info
            if info.return_type is not None:
                return MIRType(info.return_type)
            return MIRType(info.args[-1]) if info.args else None
        if isinstance(inst, BinOp):
            if inst.op in _COMPARISONS or inst.op in (BinOpKind.AND, BinOpKind.OR):
                return MIRType(TypeInfo(kind=TypeKind.BOOL))
            left = self._type_of(inst.lhs)
            return left if left.kind not in _OPEN_KINDS else self._type_of(inst.rhs)
        if isinstance(inst, UnaryOp):
            return self._type_of(inst.operand)
        if isinstance(inst, FieldGet):
            owner = self._type_of(inst.obj).type_info.name
            return self._struct_types.get(owner, {}).get(inst.field_name)
        if isinstance(inst, IndexGet):
            args = self._type_of(inst.obj).type_info.args
            return MIRType(args[0]) if args else None
        if isinstance(inst, EnumPayload):
            info = self._type_of(inst.enum_val).type_info
            payload = self._enum_payloads.get(info.name, {}).get(inst.variant)
            if payload is not None and inst.payload_idx < len(payload):
                return payload[inst.payload_idx]
            position = 1 if inst.variant == "Err" else 0
            return MIRType(info.args[position]) if position < len(info.args) else None
        if isinstance(inst, Unwrap):
            args = self._type_of(inst.val).type_info.args
            return MIRType(args[0]) if args else None
        if isinstance(inst, Phi):
            for _label, value in inst.incoming:
                if is_defined_value(value) and self._type_of(value).kind not in _OPEN_KINDS:
                    return self._type_of(value)
        return None

    # ------------------------------------------------------------------
    # Type mapping
    # ------------------------------------------------------------------

    def _mir_type_to_wasm(self, mir_type: MIRType) -> str:
        """Map a MIR type to a WASM value type string.

        Primitives map to native WASM types. All heap-allocated types
        (String, List, Map, Struct, Agent, etc.) map to i32 pointers.
        """
        kind = mir_type.kind
        if kind == TypeKind.INT:
            return _WASM_I64
        if kind == TypeKind.FLOAT:
            return _WASM_F64
        if kind == TypeKind.BOOL:
            return _WASM_I32
        if kind == TypeKind.CHAR:
            return _WASM_I32
        if kind == TypeKind.VOID:
            return ""  # No WASM type for void
        # All heap-allocated types use i32 pointer
        if kind in (
            TypeKind.STRING,
            TypeKind.LIST,
            TypeKind.MAP,
            TypeKind.STRUCT,
            TypeKind.ENUM,
            TypeKind.OPTION,
            TypeKind.RESULT,
            TypeKind.AGENT,
            TypeKind.SIGNAL,
            TypeKind.STREAM,
            TypeKind.TENSOR,
            TypeKind.PIPE,
            TypeKind.CHANNEL,
            TypeKind.FN,
        ):
            return _WASM_I32
        # Unknown / generic fallback
        if kind == TypeKind.UNKNOWN:
            return _WASM_I64  # Default to i64 for unknown types
        return _WASM_I64

    def _mir_type_to_wasm_ret(self, mir_type: MIRType) -> str | None:
        """Map a MIR return type. Returns None for void."""
        wasm_ty = self._mir_type_to_wasm(mir_type)
        return wasm_ty if wasm_ty else None

    @staticmethod
    def _wasm_type_size(wasm_ty: str) -> int:
        """Return the byte size of a WASM value type."""
        if wasm_ty == _WASM_I64:
            return _I64_SIZE
        if wasm_ty == _WASM_F64:
            return _F64_SIZE
        if wasm_ty == _WASM_I32:
            return _I32_SIZE
        return _I32_SIZE  # Default for pointers

    # ------------------------------------------------------------------
    # Module sections
    # ------------------------------------------------------------------

    def _emit_memory_section(self) -> list[str]:
        """Emit the linear memory declaration."""
        return [
            f'  (memory (export "memory") {self._options.initial_memory_pages}'
            f" {self._options.max_memory_pages})"
        ]

    def _emit_import_section(self) -> list[str]:
        """Emit host imports (JS bridge or WASI depending on target)."""
        lines: list[str] = []
        if self._options.wasi:
            imports: list[tuple[str, str, list[str], str | None]] = [
                (
                    "wasi_snapshot_preview1",
                    "fd_write",
                    [_WASM_I32, _WASM_I32, _WASM_I32, _WASM_I32],
                    _WASM_I32,
                ),
            ]
        else:
            imports = [
                ("env", "console_log_i32", [_WASM_I32], None),
                ("env", "console_log_i64", [_WASM_I64], None),
                ("env", "console_log_f64", [_WASM_F64], None),
                ("env", "console_log_str", [_WASM_I32, _WASM_I32], None),
                ("env", "console_log_newline", [], None),
                ("env", "console_log_bool", [_WASM_I32], None),
                ("env", "abort", [_WASM_I32, _WASM_I32], None),
            ]
            if self._formats_floats:
                # Writes the text of a Float at a pointer and returns its length
                imports.append(("env", "format_f64", [_WASM_F64, _WASM_I32], _WASM_I32))
        for mod, name, params, ret in imports:
            param_str = " ".join(f"(param {p})" for p in params)
            result_str = f" (result {ret})" if ret else ""
            lines.append(f'  (import "{mod}" "{name}" (func ${name} {param_str}{result_str}))')

        # Cross-module imports (functions from other WASM modules)
        for mod_import in self._options.module_imports:
            param_str = " ".join(f"(param {p})" for p in mod_import.params)
            result_str = f" (result {mod_import.result})" if mod_import.result else ""
            safe_name = _sanitize_name(f"{mod_import.module}__{mod_import.name}")
            lines.append(
                f'  (import "{mod_import.module}" "{mod_import.name}"'
                f" (func ${safe_name} {param_str}{result_str}))"
            )

        return lines

    def _emit_globals_section(self) -> list[str]:
        """Emit the bump allocator's heap pointer. The heap starts after the data."""
        return [f"  (global ${_HEAP_PTR_GLOBAL} (mut i32) (i32.const {self._data_offset}))"]

    def _emit_type_section(self, module: MIRModule) -> list[str]:
        """Emit the function table for indirect calls."""
        needs_table = any(
            isinstance(inst, (ClosureCreate, ClosureCall, StreamOp))
            for fn in module.functions
            for bb in fn.blocks
            for inst in bb.instructions
        )
        if not needs_table:
            return []
        func_refs = " ".join(f"${_sanitize_name(fn.name)}" for fn in module.functions)
        return [
            f"  (table {len(module.functions)} funcref)",
            f"  (elem (i32.const 0) func {func_refs})",
        ]

    def _emit_data_section(self) -> list[str]:
        """Emit the data section with string constants."""
        if not self._string_table:
            return []
        lines: list[str] = []
        for sc in self._string_table:
            encoded = sc.value.encode("utf-8")
            # Encode length prefix as little-endian i32
            len_bytes = struct.pack("<I", sc.byte_length)
            all_bytes = len_bytes + encoded
            hex_str = "".join(f"\\{b:02x}" for b in all_bytes)
            lines.append(f'  (data (i32.const {sc.offset}) "{hex_str}")')
        return lines

    def _emit_export_section(self, module: MIRModule) -> list[str]:
        """Emit exports: main function and optionally all public functions."""
        lines: list[str] = []
        # Export main if it exists
        main_fn = module.get_function("main")
        if main_fn is not None:
            lines.append('  (export "main" (func $main))')
        # Export the bump allocator for testing
        lines.append('  (export "__alloc" (func $__alloc))')
        # Export all public or all functions if requested
        if self._options.export_all_functions:
            for fn in module.functions:
                if fn.name != "main":
                    safe_name = _sanitize_name(fn.name)
                    lines.append(f'  (export "{fn.name}" (func ${safe_name}))')
        else:
            for fn in module.functions:
                if fn.is_public and fn.name != "main":
                    safe_name = _sanitize_name(fn.name)
                    lines.append(f'  (export "{fn.name}" (func ${safe_name}))')
        # Start function: initialize heap pointer then call main
        if main_fn is not None:
            lines.append('  (export "_start" (func $_start))')
            start_lines = [
                "  (func $_start",
                f"    (global.set ${_HEAP_PTR_GLOBAL} (i32.const {self._data_offset}))",
                "    (call $main)",
            ]
            # If main returns a value, drop it
            ret = self._mir_type_to_wasm_ret(main_fn.return_type)
            if ret:
                start_lines.append("    drop")
            start_lines.append("  )")
            lines.extend(start_lines)
        else:
            # No main: just an init function for heap
            lines.append('  (export "_initialize" (func $_initialize))')
            lines.append("  (func $_initialize")
            lines.append(f"    (global.set ${_HEAP_PTR_GLOBAL} (i32.const {self._data_offset}))")
            lines.append("  )")
        return lines

    # ------------------------------------------------------------------
    # Bump allocator
    # ------------------------------------------------------------------

    def _emit_bump_alloc(self) -> list[str]:
        """Emit the bump allocator function.

        Signature: __alloc(size: i32, align: i32) -> i32
        Returns a pointer to the allocated block. Bumps the heap pointer
        forward. Does not support freeing.
        """
        return [
            "  (func $__alloc (param $size i32) (param $align i32) (result i32)",
            "    (local $ptr i32)",
            "    (local $missing i32)",
            "    ;; Align the current heap pointer",
            "    (local.set $ptr",
            "      (i32.and",
            "        (i32.add",
            f"          (global.get ${_HEAP_PTR_GLOBAL})",
            "          (i32.sub (local.get $align) (i32.const 1))",
            "        )",
            "        (i32.xor (i32.sub (local.get $align) (i32.const 1)) (i32.const -1))",
            "      )",
            "    )",
            "    ;; Bump heap pointer past the allocation",
            f"    (global.set ${_HEAP_PTR_GLOBAL}",
            "      (i32.add (local.get $ptr) (local.get $size))",
            "    )",
            "    ;; Grow memory by the pages the heap now needs",
            "    (local.set $missing",
            "      (i32.sub",
            f"        (i32.shr_u (i32.add (global.get ${_HEAP_PTR_GLOBAL}) (i32.const 65535))"
            " (i32.const 16))",
            "        (memory.size)",
            "      )",
            "    )",
            "    (if (i32.gt_s (local.get $missing) (i32.const 0))",
            "      (then",
            "        (if (i32.eq (memory.grow (local.get $missing)) (i32.const -1))",
            f"          (then {self._panic('out of memory')})",
            "        )",
            "      )",
            "    )",
            "    (local.get $ptr)",
            "  )",
        ]

    # ------------------------------------------------------------------
    # Lists, structs and strings
    # ------------------------------------------------------------------

    def _emit_value_helpers(self) -> list[str]:
        """Emit the functions that work on strings, lists and structs.

        Lists and structs are values: a change through one name must not show
        through another. An object has two words in front of it, a "shared"
        mark and its size. Whoever stores an object that something else also
        holds marks it, and a change to a marked object is made on a copy.
        """
        wat = """
  (func $__panic (param $ptr i32)
    @ABORT@
    (unreachable)
  )
  (func $__new (param $size i32) (result i32)
    (local $ptr i32)
    (local.set $ptr (i32.add (call $__alloc (i32.add (local.get $size) (i32.const 8))
      (i32.const 8)) (i32.const 8)))
    (i32.store (i32.sub (local.get $ptr) (i32.const 8)) (i32.const 0))
    (i32.store (i32.sub (local.get $ptr) (i32.const 4)) (local.get $size))
    (local.get $ptr)
  )
  (func $__is_shared (param $ptr i32) (result i32)
    (if (result i32) (local.get $ptr)
      (then (i32.load (i32.sub (local.get $ptr) (i32.const 8))))
      (else (i32.const 0))
    )
  )
  (func $__share (param $ptr i32) (result i32)
    (if (local.get $ptr)
      (then (i32.store (i32.sub (local.get $ptr) (i32.const 8)) (i32.const 1)))
    )
    (local.get $ptr)
  )
  ;; A part of a shared object is shared too
  (func $__share_part (param $owner i32) (param $part i32) (result i32)
    (if (result i32) (call $__is_shared (local.get $owner))
      (then (call $__share (local.get $part)))
      (else (local.get $part))
    )
  )
  (func $__clone (param $ptr i32) (result i32)
    (local $size i32)
    (local $copy i32)
    (local.set $size (i32.load (i32.sub (local.get $ptr) (i32.const 4))))
    (local.set $copy (call $__new (local.get $size)))
    (memory.copy (local.get $copy) (local.get $ptr) (local.get $size))
    (local.get $copy)
  )
  ;; $nested: the elements are lists or structs
  (func $__clone_list (param $ptr i32) (param $nested i32) (result i32)
    (local $copy i32)
    (local $data i32)
    (local $end i32)
    (local $bytes i32)
    (if (i32.eqz (local.get $ptr)) (then (return (call $__new_list (i32.const 0)))))
    (local.set $copy (call $__new_list (i32.load (local.get $ptr))))
    (i32.store (local.get $copy) (i32.load (local.get $ptr)))
    (local.set $data (i32.load offset=12 (local.get $copy)))
    (local.set $bytes (i32.mul (i32.load (local.get $ptr)) (i32.const 8)))
    (memory.copy (local.get $data) (i32.load offset=12 (local.get $ptr)) (local.get $bytes))
    (if (local.get $nested)
      (then
        (local.set $end (i32.add (local.get $data) (local.get $bytes)))
        (block $done
          (loop $each
            (br_if $done (i32.ge_u (local.get $data) (local.get $end)))
            (drop (call $__share (i32.load (local.get $data))))
            (local.set $data (i32.add (local.get $data) (i32.const 8)))
            (br $each)
          )
        )
      )
    )
    (local.get $copy)
  )
  (func $__own_list (param $ptr i32) (param $nested i32) (result i32)
    (if (result i32) (i32.or (i32.eqz (local.get $ptr)) (call $__is_shared (local.get $ptr)))
      (then (call $__clone_list (local.get $ptr) (local.get $nested)))
      (else (local.get $ptr))
    )
  )
  ;; Header: [len][capacity][element size][data pointer]
  (func $__new_list (param $cap i32) (result i32)
    (local $ptr i32)
    (local.set $ptr (call $__new (i32.const @HEADER@)))
    (i32.store (local.get $ptr) (i32.const 0))
    (i32.store offset=4 (local.get $ptr) (local.get $cap))
    (i32.store offset=8 (local.get $ptr) (i32.const 8))
    (i32.store offset=12 (local.get $ptr)
      (call $__alloc (i32.mul (local.get $cap) (i32.const 8)) (i32.const 8)))
    (local.get $ptr)
  )
  ;; Make room for one more element and return its address
  (func $__list_push (param $ptr i32) (result i32)
    (local $len i32)
    (local $data i32)
    (local $cap i32)
    (local.set $len (i32.load (local.get $ptr)))
    (if (i32.ge_u (local.get $len) (i32.load offset=4 (local.get $ptr)))
      (then
        (local.set $cap (i32.add (i32.mul (local.get $len) (i32.const 2)) (i32.const 4)))
        (local.set $data
          (call $__alloc (i32.mul (local.get $cap) (i32.const 8)) (i32.const 8)))
        (memory.copy (local.get $data) (i32.load offset=12 (local.get $ptr))
          (i32.mul (local.get $len) (i32.const 8)))
        (i32.store offset=4 (local.get $ptr) (local.get $cap))
        (i32.store offset=12 (local.get $ptr) (local.get $data))
      )
    )
    (i32.store (local.get $ptr) (i32.add (local.get $len) (i32.const 1)))
    (i32.add (i32.load offset=12 (local.get $ptr)) (i32.mul (local.get $len) (i32.const 8)))
  )
  (func $__list_at (param $ptr i32) (param $index i64) (result i32)
    (if (i64.ge_u (local.get $index) (i64.load32_u (local.get $ptr)))
      (then @RANGE@)
    )
    (i32.add (i32.load offset=12 (local.get $ptr))
      (i32.mul (i32.wrap_i64 (local.get $index)) (i32.const 8)))
  )
  (func $__str_concat (param $a i32) (param $b i32) (result i32)
    (local $ptr i32)
    (local $len i32)
    (local.set $len (i32.load (local.get $a)))
    (local.set $ptr
      (call $__alloc
        (i32.add (i32.const 4) (i32.add (local.get $len) (i32.load (local.get $b))))
        (i32.const 4)))
    (i32.store (local.get $ptr) (i32.add (local.get $len) (i32.load (local.get $b))))
    (memory.copy (i32.add (local.get $ptr) (i32.const 4))
      (i32.add (local.get $a) (i32.const 4)) (local.get $len))
    (memory.copy (i32.add (i32.add (local.get $ptr) (i32.const 4)) (local.get $len))
      (i32.add (local.get $b) (i32.const 4)) (i32.load (local.get $b)))
    (local.get $ptr)
  )
  ;; A string builder is [string pointer][capacity]. The string is its result.
  (func $__sb_new (result i32)
    (local $sb i32)
    (local.set $sb (call $__alloc (i32.const 8) (i32.const 4)))
    (i32.store (local.get $sb) (call $__alloc (i32.const 68) (i32.const 4)))
    (i32.store (i32.load (local.get $sb)) (i32.const 0))
    (i32.store offset=4 (local.get $sb) (i32.const 64))
    (local.get $sb)
  )
  (func $__sb_append (param $sb i32) (param $text i32)
    (local $str i32)
    (local $new i32)
    (local $len i32)
    (local $total i32)
    (local.set $str (i32.load (local.get $sb)))
    (local.set $len (i32.load (local.get $str)))
    (local.set $total (i32.add (local.get $len) (i32.load (local.get $text))))
    (if (i32.gt_u (local.get $total) (i32.load offset=4 (local.get $sb)))
      (then
        (i32.store offset=4 (local.get $sb) (i32.mul (local.get $total) (i32.const 2)))
        (local.set $new
          (call $__alloc
            (i32.add (i32.load offset=4 (local.get $sb)) (i32.const 4)) (i32.const 4)))
        (memory.copy (local.get $new) (local.get $str)
          (i32.add (local.get $len) (i32.const 4)))
        (i32.store (local.get $sb) (local.get $new))
        (local.set $str (local.get $new))
      )
    )
    (memory.copy (i32.add (i32.add (local.get $str) (i32.const 4)) (local.get $len))
      (i32.add (local.get $text) (i32.const 4)) (i32.load (local.get $text)))
    (i32.store (local.get $str) (local.get $total))
  )
  ;; Negative, zero or positive, by bytes
  (func $__str_cmp (param $a i32) (param $b i32) (result i32)
    (local $i i32)
    (local $diff i32)
    (block $end
      (loop $each
        (br_if $end (i32.ge_u (local.get $i) (i32.load (local.get $a))))
        (br_if $end (i32.ge_u (local.get $i) (i32.load (local.get $b))))
        (local.set $diff
          (i32.sub
            (i32.load8_u offset=4 (i32.add (local.get $a) (local.get $i)))
            (i32.load8_u offset=4 (i32.add (local.get $b) (local.get $i)))))
        (if (local.get $diff) (then (return (local.get $diff))))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $each)
      )
    )
    (i32.sub (i32.load (local.get $a)) (i32.load (local.get $b)))
  )
"""
        if self._options.wasi:
            abort = "(call $__builtin_println_str (local.get $ptr))"
        else:
            abort = (
                "(call $abort (i32.add (local.get $ptr) (i32.const 4))"
                " (i32.load (local.get $ptr)))"
            )
        wat = wat.replace("@ABORT@", abort)
        wat = wat.replace("@HEADER@", str(_LIST_HEADER_SIZE))
        wat = wat.replace("@RANGE@", self._panic("index out of range"))
        lines = wat.strip("\n").split("\n")

        for name, field_types in self._struct_types.items():
            safe = _sanitize_name(name)
            offsets = self._struct_layouts[name].field_offsets
            lines.append(f"  (func $__clone_struct_{safe} (param $ptr i32) (result i32)")
            for field_name, field_ty in field_types.items():
                if field_ty.kind in _MUTABLE_KINDS:
                    lines.append(
                        f"    (drop (call $__share"
                        f" (i32.load offset={offsets[field_name]} (local.get $ptr))))"
                    )
            lines.append("    (call $__clone (local.get $ptr))")
            lines.append("  )")
            lines.append(f"  (func $__own_struct_{safe} (param $ptr i32) (result i32)")
            lines.append("    (if (result i32) (call $__is_shared (local.get $ptr))")
            lines.append(f"      (then (call $__clone_struct_{safe} (local.get $ptr)))")
            lines.append("      (else (local.get $ptr))")
            lines.append("    )")
            lines.append("  )")

        if self._formats_floats:
            lines.extend(
                [
                    "  (func $__builtin_str_f64 (param $v f64) (result i32)",
                    "    (local $ptr i32)",
                    f"    (local.set $ptr (call $__alloc (i32.const {_I32_SIZE + 32})"
                    " (i32.const 4)))",
                    "    (i32.store (local.get $ptr)",
                    "      (call $format_f64 (local.get $v)"
                    " (i32.add (local.get $ptr) (i32.const 4))))",
                    "    (local.get $ptr)",
                    "  )",
                ]
            )
        return lines

    def _panic(self, message: str) -> str:
        """An expression that stops the program with a message."""
        return f"(call $__panic (i32.const {self._intern_string(message)}))"

    def _get(self, value: Value) -> str:
        """An expression that reads a value."""
        return f"(local.get ${_sanitize_name(value.name)})"

    def _wasm_of(self, value: Value) -> str:
        """The WASM type of the local that holds a value."""
        return self._locals.get(value.name, _WASM_I64)

    def _get_as(self, value: Value, wasm_ty: str) -> str:
        """An expression that reads a value as another WASM type."""
        return _convert(self._get(value), self._wasm_of(value), wasm_ty)

    def _set(self, dest: Value, expr: str, wasm_ty: str) -> list[str]:
        """Store an expression of a WASM type in the local of a value."""
        converted = _convert(expr, wasm_ty, self._wasm_of(dest))
        return [f"      (local.set ${_sanitize_name(dest.name)} {converted})"]

    def _nested(self, ty: MIRType) -> int:
        """1 for a list whose elements are lists or structs."""
        args = ty.type_info.args
        return int(bool(args) and args[0].kind in _MUTABLE_KINDS)

    def _own(self, value: Value) -> list[str]:
        """Make a list or struct safe to change through the name that holds it."""
        ty = self._type_of(value)
        get = self._get(value)
        if value.name in self._by_ref or ty.kind not in _MUTABLE_KINDS:
            return []  # Names the caller's storage, which the caller made its own
        if ty.kind == TypeKind.STRUCT:
            own = f"(call $__own_struct_{_sanitize_name(self._layout_of(value).name)} {get})"
        else:
            own = f"(call $__own_list {get} (i32.const {self._nested(ty)}))"
        return [f"      (local.set ${_sanitize_name(value.name)} {own})"]

    def _held(self, value: Value, separate: bool = False) -> str:
        """An expression for a value that gets one more holder.

        ``separate`` asks for a copy now, for a source that can change while
        the new holder is in use.
        """
        get = self._get(value)
        ty = self._type_of(value)
        if ty.kind not in _MUTABLE_KINDS or value.name in self._fresh:
            return get
        if not separate and value.name not in self._by_ref:
            return f"(call $__share {get})"
        if ty.kind == TypeKind.STRUCT:
            return f"(call $__clone_struct_{_sanitize_name(self._layout_of(value).name)} {get})"
        return f"(call $__clone_list {get} (i32.const {self._nested(ty)}))"

    def _store(self, address: str, value: Value, wasm_ty: str | None = None) -> str:
        """Store a value, which gets one more holder, at an address."""
        source = self._wasm_of(value)
        target = wasm_ty or source
        held = _convert(self._held(value), source, target)
        return f"      ({self._store_op_for_type(target)} {address} {held})"

    def _text_of(self, value: Value) -> str:
        """An expression for the text of a value, as ``str`` gives it."""
        kind = self._type_of(value).kind
        get = self._get(value)
        if kind == TypeKind.STRING:
            return get
        if kind == TypeKind.BOOL:
            yes, no = self._intern_string("true"), self._intern_string("false")
            return f"(select (i32.const {yes}) (i32.const {no}) {self._get_as(value, _WASM_I32)})"
        if kind == TypeKind.FLOAT:
            if self._options.wasi:
                raise self._unsupported("turning a Float into text", "for WASI")
            self._formats_floats = True
            return f"(call $__builtin_str_f64 {get})"
        if kind == TypeKind.INT or kind in _OPEN_KINDS and self._wasm_of(value) == _WASM_I64:
            return f"(call $__builtin_str_i64 {get})"
        raise self._unsupported(f"turning {self._type_of(value).name} into text")

    def _unsupported(self, what: str, where: str = "by the WebAssembly backend") -> ValueError:
        """The error for a program that this backend cannot compile correctly."""
        name = self._current_fn.name if self._current_fn else "?"
        return _unsupported(f"{what} is", name, where)

    # ------------------------------------------------------------------
    # Builtin stubs
    # ------------------------------------------------------------------

    def _emit_builtin_stubs(self) -> list[str]:
        """Emit builtin function implementations.

        These are WASM-native implementations of Mapanare builtins that
        delegate to imported JS bridge functions or operate on linear memory.
        """
        lines: list[str] = []

        # print(value) — polymorphic, we emit typed variants
        # The MIR-level Call to "print" is dispatched by type at emit time.

        # len(string) -> Int: read i32 length from string pointer
        lines.extend(
            [
                "  (func $__builtin_len_str (param $ptr i32) (result i64)",
                "    (i64.extend_i32_u (i32.load (local.get $ptr)))",
                "  )",
            ]
        )

        # len(list) -> Int: read i32 length from list header
        lines.extend(
            [
                "  (func $__builtin_len_list (param $ptr i32) (result i64)",
                "    (i64.extend_i32_u (i32.load (local.get $ptr)))",
                "  )",
            ]
        )

        # int(float) -> Int: truncate f64 to i64
        lines.extend(
            [
                "  (func $__builtin_int_f64 (param $v f64) (result i64)",
                "    (i64.trunc_f64_s (local.get $v))",
                "  )",
            ]
        )

        # float(int) -> Float: convert i64 to f64
        lines.extend(
            [
                "  (func $__builtin_float_i64 (param $v i64) (result f64)",
                "    (f64.convert_i64_s (local.get $v))",
                "  )",
            ]
        )

        # str(int) -> String: convert integer to string (heap-allocated)
        # Extracts digits least-significant-first, then reverses in place.
        lines.extend(
            [
                "  (func $__builtin_str_i64 (param $v i64) (result i32)",
                "    (local $ptr i32)",
                "    (local $buf i32)",
                "    (local $len i32)",
                "    (local $neg i32)",
                "    (local $digit i64)",
                "    (local $tmp i64)",
                "    (local $i i32)",
                "    (local $lo i32)",
                "    (local $hi i32)",
                "    (local $swap i32)",
                "    ;; Allocate 24 bytes: 4 (len) + 20 (max i64 decimal digits)",
                "    (local.set $ptr (call $__alloc (i32.const 24) (i32.const 4)))",
                "    (local.set $buf (i32.add (local.get $ptr) (i32.const 4)))",
                "    (local.set $tmp (local.get $v))",
                "    ;; Handle negative",
                "    (if (i64.lt_s (local.get $tmp) (i64.const 0))",
                "      (then",
                "        (local.set $neg (i32.const 1))",
                "        (local.set $tmp (i64.sub (i64.const 0) (local.get $tmp)))",
                "      )",
                "    )",
                "    ;; Handle zero",
                "    (if (i64.eqz (local.get $tmp))",
                "      (then",
                "        (i32.store8 (local.get $buf) (i32.const 48))",
                "        (local.set $len (i32.const 1))",
                "      )",
                "      (else",
                "        ;; Extract digits least-significant first",
                "        (local.set $i (i32.const 0))",
                "        (block $done",
                "          (loop $digits",
                "            (br_if $done (i64.eqz (local.get $tmp)))",
                "            (local.set $digit (i64.rem_u (local.get $tmp) (i64.const 10)))",
                "            (i32.store8",
                "              (i32.add (local.get $buf) (local.get $i))",
                "              (i32.add (i32.const 48) (i32.wrap_i64 (local.get $digit)))",
                "            )",
                "            (local.set $tmp (i64.div_u (local.get $tmp) (i64.const 10)))",
                "            (local.set $i (i32.add (local.get $i) (i32.const 1)))",
                "            (br $digits)",
                "          )",
                "        )",
                "        (local.set $len (local.get $i))",
                "        ;; Reverse digits in place: lo=0, hi=len-1",
                "        (local.set $lo (i32.const 0))",
                "        (local.set $hi (i32.sub (local.get $len) (i32.const 1)))",
                "        (block $rev_done",
                "          (loop $rev",
                "            (br_if $rev_done (i32.ge_s (local.get $lo) (local.get $hi)))",
                "            ;; swap buf[lo] and buf[hi]",
                "            (local.set $swap"
                " (i32.load8_u (i32.add (local.get $buf) (local.get $lo))))",
                "            (i32.store8",
                "              (i32.add (local.get $buf) (local.get $lo))",
                "              (i32.load8_u (i32.add (local.get $buf) (local.get $hi)))",
                "            )",
                "            (i32.store8",
                "              (i32.add (local.get $buf) (local.get $hi))",
                "              (local.get $swap)",
                "            )",
                "            (local.set $lo (i32.add (local.get $lo) (i32.const 1)))",
                "            (local.set $hi (i32.sub (local.get $hi) (i32.const 1)))",
                "            (br $rev)",
                "          )",
                "        )",
                "      )",
                "    )",
                "    ;; Prepend '-' if negative: shift digits right and insert",
                "    (if (local.get $neg)",
                "      (then",
                "        ;; Shift all digits one position right",
                "        (local.set $i (local.get $len))",
                "        (block $shift_done",
                "          (loop $shift",
                "            (br_if $shift_done (i32.le_s (local.get $i) (i32.const 0)))",
                "            (i32.store8",
                "              (i32.add (local.get $buf) (local.get $i))",
                "              (i32.load8_u (i32.add (local.get $buf)"
                " (i32.sub (local.get $i) (i32.const 1))))",
                "            )",
                "            (local.set $i (i32.sub (local.get $i) (i32.const 1)))",
                "            (br $shift)",
                "          )",
                "        )",
                "        ;; Write '-' at position 0",
                "        (i32.store8 (local.get $buf) (i32.const 45))",
                "        (local.set $len (i32.add (local.get $len) (i32.const 1)))",
                "      )",
                "    )",
                "    ;; Write length prefix",
                "    (i32.store (local.get $ptr) (local.get $len))",
                "    (local.get $ptr)",
                "  )",
            ]
        )

        if self._options.wasi:
            # WASI: write bytes to stdout via fd_write
            lines.extend(
                [
                    "  (func $__wasi_write (param $ptr i32) (param $len i32)",
                    "    ;; Build iovec at scratch area (heap_ptr)",
                    "    (i32.store (global.get $__heap_ptr) (local.get $ptr))",
                    "    (i32.store (i32.add (global.get $__heap_ptr) (i32.const 4))"
                    " (local.get $len))",
                    "    (drop (call $fd_write",
                    "      (i32.const 1)",
                    "      (global.get $__heap_ptr)",
                    "      (i32.const 1)",
                    "      (i32.add (global.get $__heap_ptr) (i32.const 8))",
                    "    ))",
                    "  )",
                ]
            )
            lines.extend(
                [
                    "  (func $__builtin_print_str (param $ptr i32)",
                    "    (call $__wasi_write",
                    "      (i32.add (local.get $ptr) (i32.const 4))",
                    "      (i32.load (local.get $ptr))",
                    "    )",
                    "  )",
                ]
            )
            lines.extend(
                [
                    "  (func $__wasi_write_newline",
                    "    ;; Store newline byte at scratch+12 (after iovec+nwritten)",
                    "    (i32.store8 (i32.add (global.get $__heap_ptr) (i32.const 12))"
                    " (i32.const 10))",
                    "    (call $__wasi_write",
                    "      (i32.add (global.get $__heap_ptr) (i32.const 12))",
                    "      (i32.const 1)",
                    "    )",
                    "  )",
                ]
            )
            lines.extend(
                [
                    "  (func $__builtin_println_str (param $ptr i32)",
                    "    (call $__builtin_print_str (local.get $ptr))",
                    "    (call $__wasi_write_newline)",
                    "  )",
                ]
            )
        else:
            # Browser: print string via imported console_log_str
            lines.extend(
                [
                    "  (func $__builtin_print_str (param $ptr i32)",
                    "    (call $console_log_str",
                    "      (i32.add (local.get $ptr) (i32.const 4))",
                    "      (i32.load (local.get $ptr))",
                    "    )",
                    "  )",
                ]
            )
            lines.extend(
                [
                    "  (func $__builtin_println_str (param $ptr i32)",
                    "    (call $__builtin_print_str (local.get $ptr))",
                    "    (call $console_log_newline)",
                    "  )",
                ]
            )

        return lines

    # ------------------------------------------------------------------
    # Function emission
    # ------------------------------------------------------------------

    def _emit_function(self, mir_fn: MIRFunction) -> list[str]:
        """Emit a single WASM function from its MIR representation."""
        self._reset_function_state(mir_fn)
        param_types, ret_type = self._func_types[mir_fn.name]

        param_parts: list[str] = []
        for p, wasm_ty in zip(mir_fn.params, param_types):
            if wasm_ty:
                param_parts.append(f" (param ${_sanitize_name(p.name)} {wasm_ty})")
                # Instructions refer to a parameter with a % in front
                name = p.name if p.name.startswith("%") else f"%{p.name}"
                self._locals[name] = wasm_ty
                if BY_REF in p.attrs:
                    self._by_ref.add(name)
        param_names = set(self._locals)

        self._collect_locals(mir_fn)
        self._find_fresh_values(mir_fn)
        # The body can add locals of its own, so it comes before the list of them.
        body = self._emit_function_body(mir_fn)

        result_part = f" (result {ret_type})" if ret_type else ""
        lines = [f"  (func ${_sanitize_name(mir_fn.name)}{''.join(param_parts)}{result_part}"]
        for local_name, wasm_ty in self._locals.items():
            if local_name not in param_names:
                lines.append(f"    (local ${_sanitize_name(local_name)} {wasm_ty})")
        lines.extend(body)
        # Every path ends with a branch or a return, so this is never reached.
        # WASM needs it to accept the end of a function that has a result.
        if ret_type:
            lines.append("    (unreachable)")
        lines.append("  )")
        return lines

    def _reset_function_state(self, mir_fn: MIRFunction) -> None:
        """Reset per-function state before emitting a new function."""
        self._locals = {}
        self._current_fn = mir_fn
        self._by_ref = set()
        self._fresh = set()
        self._block_map = {bb.label: bb for bb in mir_fn.blocks}
        self._tag_types = {
            inst.dest.name: self._type_of(inst.enum_val)
            for bb in mir_fn.blocks
            for inst in bb.instructions
            if isinstance(inst, EnumTag)
        }

    def _collect_locals(self, mir_fn: MIRFunction) -> None:
        """Scan all instructions and register every dest Value as a local.

        This flattens SSA into WASM locals — phi nodes become regular
        assignments. Each unique Value name gets exactly one local.
        """
        for bb in mir_fn.blocks:
            for inst in bb.instructions:
                dest = getattr(inst, "dest", None)
                if isinstance(dest, Value) and dest.name and dest.name not in self._locals:
                    # Values without a type of their own still need a local
                    self._locals[dest.name] = (
                        self._mir_type_to_wasm(self._type_of(dest)) or _WASM_I64
                    )

    def _fresh_local(self, prefix: str, wasm_ty: str = _WASM_I32) -> str:
        """Add a local for the emitter's own use and return its WAT name."""
        name = f"_{prefix}{len(self._locals)}"
        self._locals[name] = wasm_ty
        return f"${name}"

    def _find_fresh_values(self, mir_fn: MIRFunction) -> None:
        """Find new objects that move into their one use and so are never shared."""
        made: dict[str, set[str]] = {}
        used: dict[str, list[str]] = {}
        for bb in mir_fn.blocks:
            for inst in bb.instructions:
                dest = getattr(inst, "dest", None)
                if isinstance(dest, Value):
                    new = isinstance(inst, (ListInit, StructInit, Call, ClosureCall))
                    made.setdefault(dest.name, set()).add(bb.label if new else "")
                if not isinstance(inst, Move):
                    for value in operands(inst):
                        used.setdefault(value.name, []).append(bb.label)
        self._fresh = {name for name, blocks in made.items() if used.get(name) == list(blocks)}

    # ------------------------------------------------------------------
    # Function body: linearized block emission
    # ------------------------------------------------------------------

    def _emit_function_body(self, mir_fn: MIRFunction) -> list[str]:
        """Turn the control-flow graph into WASM's nested blocks.

        Works from the dominator tree (Ramsey, "Beyond Relooper", ICFP 2022).
        A block with several forward edges into it goes right behind a
        ``(block $B_<label> ...)`` that holds everything able to reach it, so
        ``br $B_<label>`` lands on it. A block that a later one jumps back to
        opens a ``(loop $L_<label> ...)``. Any other block has one way in and
        is written where that branch is.
        """
        if not mir_fn.blocks:
            return []
        entry = mir_fn.blocks[0].label
        order = self._reverse_postorder(entry)
        rank = {label: i for i, label in enumerate(order)}

        preds: dict[str, list[str]] = {label: [] for label in order}
        for label in order:
            for target in self._get_terminator_targets(self._block_map[label]):
                preds[target].append(label)

        idom = {entry: entry}
        changed = True
        while changed:
            changed = False
            for label in order[1:]:
                new = ""
                for pred in preds[label]:
                    if pred in idom:
                        new = pred if not new else _common_dominator(pred, new, idom, rank)
                if idom.get(label) != new:
                    idom[label] = new
                    changed = True

        loops = {t for t in order if any(rank[p] >= rank[t] for p in preds[t])}
        merges = {t for t in order if sum(rank[p] < rank[t] for p in preds[t]) > 1}
        behind: dict[str, list[str]] = {}
        for label in order[1:]:
            if label in merges:
                behind.setdefault(idom[label], []).append(label)

        lines: list[str] = []
        # Text to write as it is, or (kind, block, target) to expand first
        todo: list[str | tuple[str, str, str]] = [("tree", entry, "")]
        while todo:
            item = todo.pop()
            if isinstance(item, str):
                lines.append(item)
                continue
            kind, label, target = item
            steps: list[str | tuple[str, str, str]] = []
            safe = _sanitize_name(label)
            if kind == "tree":
                followers = behind.get(label, [])
                if label in loops:
                    steps.append(f"    (loop $L_{safe}")
                steps.extend(f"    (block $B_{_sanitize_name(f)}" for f in reversed(followers))
                steps.append(("body", label, ""))
                for follower in followers:
                    steps.extend(["    )", ("tree", follower, "")])
                if label in loops:
                    steps.append("    )")
            elif kind == "body":
                steps.append(f"      ;; -- {label} --")
                instructions = self._block_map[label].instructions
                for inst in instructions:
                    if not isinstance(inst, (Jump, Branch, Switch)):
                        steps.extend(self._emit_instruction(inst, label, mir_fn))
                steps.extend(self._emit_terminator(label, instructions[-1:]))
            else:  # "edge"
                steps.extend(self._emit_phi_assignments(target, label, mir_fn))
                safe = _sanitize_name(target)
                if rank[target] <= rank[label]:
                    if _common_dominator(target, label, idom, rank) != target:
                        raise self._unsupported("a jump into the middle of a loop")
                    steps.append(f"      (br $L_{safe})")
                elif target in merges:
                    steps.append(f"      (br $B_{safe})")
                else:
                    steps.append(("tree", target, ""))
            todo.extend(reversed(steps))
        return lines

    def _emit_terminator(
        self, label: str, last: list[Instruction]
    ) -> list[str | tuple[str, str, str]]:
        """The branches at the end of a block, as steps for ``_emit_function_body``."""
        inst = last[0] if last else None
        if isinstance(inst, Jump):
            return [("edge", label, inst.target)]
        if isinstance(inst, Branch):
            return [
                f"      (if {self._condition(inst.cond)}",
                "        (then",
                ("edge", label, inst.true_block),
                "        )",
                "        (else",
                ("edge", label, inst.false_block),
                "        )",
                "      )",
            ]
        if isinstance(inst, Switch):
            steps: list[str | tuple[str, str, str]] = []
            wasm_ty = self._wasm_of(inst.tag)
            for case, target in inst.cases:
                tag = f"({wasm_ty}.const {self._case_tag(inst.tag, case)})"
                steps.append(f"      (if ({wasm_ty}.eq {self._get(inst.tag)} {tag})")
                steps.extend(["        (then", ("edge", label, target), "        )", "      )"])
            if inst.default_block:
                steps.append(("edge", label, inst.default_block))
            else:
                steps.append("      (unreachable)")
            return steps
        if isinstance(inst, Return):
            return []
        return ["      (unreachable)" if self._func_types[self._fn_name()][1] else "      (return)"]

    def _fn_name(self) -> str:
        return self._current_fn.name if self._current_fn else ""

    def _condition(self, cond: Value) -> str:
        """An i32 that is not zero when ``cond`` is true."""
        if self._wasm_of(cond) == _WASM_I64:
            return f"(i64.ne {self._get(cond)} (i64.const 0))"
        return self._get_as(cond, _WASM_I32)

    def _case_tag(self, tag: Value, case: Any) -> int:
        """The number that a ``match`` case stands for."""
        ty = self._tag_types.get(tag.name)
        if ty is not None and ty.kind in (TypeKind.OPTION, TypeKind.RESULT):
            if case in _WRAPPER_TAGS:
                return _WRAPPER_TAGS[case]
        elif ty is not None and case in self._enum_variants.get(ty.type_info.name, {}):
            return self._enum_variants[ty.type_info.name][case]
        if case in (True, "true"):
            return 1
        if case in (False, "false"):
            return 0
        try:
            return int(case)
        except ValueError:
            raise self._unsupported(f"the pattern '{case}'") from None

    def _reverse_postorder(self, entry: str) -> list[str]:
        """The blocks that ``entry`` reaches, each before the blocks after it."""
        seen = {entry}
        done: list[str] = []
        stack = [(entry, iter(self._get_terminator_targets(self._block_map[entry])))]
        while stack:
            label, targets = stack[-1]
            for target in targets:
                if target not in seen:
                    seen.add(target)
                    stack.append(
                        (target, iter(self._get_terminator_targets(self._block_map[target])))
                    )
                    break
            else:
                done.append(label)
                stack.pop()
        return done[::-1]

    def _get_terminator_targets(self, bb: BasicBlock) -> list[str]:
        """Branch target labels of a block's terminator, once for each edge."""
        return successors(bb.instructions[-1]) if bb.instructions else []

    # ------------------------------------------------------------------
    # Instruction dispatch
    # ------------------------------------------------------------------

    def _emit_instruction(self, inst: Instruction, block_label: str, fn: MIRFunction) -> list[str]:
        """Dispatch a single MIR instruction to its handler."""
        if isinstance(inst, Move):
            return []  # Ownership marker for backends that free memory
        handler = self._dispatch.get(type(inst))
        if handler is None:
            raise self._unsupported(_INSTRUCTION_NAMES.get(type(inst).__name__, "this operation"))
        return list(handler(inst, block_label, fn))

    # ------------------------------------------------------------------
    # Instruction emitters
    # ------------------------------------------------------------------

    def _emit_const(self, inst: Const, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a constant load."""
        dest = _sanitize_name(inst.dest.name)
        wasm_ty = self._wasm_of(inst.dest)
        value = inst.value

        if isinstance(value, str) and self._type_of(inst.dest).kind != TypeKind.CHAR:
            return [f"      (local.set ${dest} (i32.const {self._intern_string(value)}))"]
        if isinstance(value, str):
            value = ord(value) if len(value) == 1 else None
        if value is None:
            value = 0
        if not isinstance(value, (bool, int, float)):
            raise self._unsupported(f"the constant {value!r}")
        number = float(value) if wasm_ty == _WASM_F64 else int(value)
        return [f"      (local.set ${dest} ({wasm_ty}.const {number}))"]

    def _emit_copy(self, inst: Copy, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a value copy (local.set from local.get)."""
        if inst.level:
            # One level of a place, which is written back after it changes
            return self._set(inst.dest, self._get(inst.src), self._wasm_of(inst.src))
        held = self._held(inst.src, separate=inst.share)
        return self._set(inst.dest, held, self._wasm_of(inst.src))

    def _emit_cast(self, inst: Cast, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a type cast."""
        source = self._type_of(inst.src).kind
        target = inst.target_type.kind
        if target == TypeKind.STRING:
            return self._set(inst.dest, self._text_of(inst.src), _WASM_I32)
        if target == TypeKind.BOOL and source == TypeKind.INT:
            return self._set(inst.dest, self._condition(inst.src), _WASM_I32)
        if source in (TypeKind.STRING, *_MUTABLE_KINDS) and source != target:
            raise self._unsupported(
                f"converting {self._type_of(inst.src).name} to {inst.target_type.name}"
            )
        if source == TypeKind.FLOAT and target == TypeKind.INT:
            whole = f"(call $__builtin_int_f64 {self._get(inst.src)})"
            return self._set(inst.dest, whole, _WASM_I64)
        return self._set(inst.dest, self._get(inst.src), self._wasm_of(inst.src))

    def _emit_binop(self, inst: BinOp, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a binary operation."""
        left = self._type_of(inst.lhs)
        kind = left.kind if left.kind not in _OPEN_KINDS else self._type_of(inst.rhs).kind
        lhs, rhs = self._get(inst.lhs), self._get(inst.rhs)
        name = _BINARY_OPS.get(inst.op)

        if inst.op in (BinOpKind.AND, BinOpKind.OR):
            word = "and" if inst.op == BinOpKind.AND else "or"
            expr = f"(i32.{word} {self._condition(inst.lhs)} {self._condition(inst.rhs)})"
            return self._set(inst.dest, expr, _WASM_I32)

        if name is not None and kind == TypeKind.STRING:
            if inst.op == BinOpKind.ADD:
                return self._set(inst.dest, f"(call $__str_concat {lhs} {rhs})", _WASM_I32)
            if inst.op in _COMPARISONS:
                compared = f"(call $__str_cmp {lhs} {rhs})"
                return self._set(inst.dest, f"(i32.{name} {compared} (i32.const 0))", _WASM_I32)

        if name is not None and kind in (TypeKind.BOOL, TypeKind.CHAR):
            if inst.op in _COMPARISONS:
                right = self._get_as(inst.rhs, _WASM_I32)
                expr = f"(i32.{name} {self._get_as(inst.lhs, _WASM_I32)} {right})"
                return self._set(inst.dest, expr, _WASM_I32)

        if name is not None and (kind in (TypeKind.INT, TypeKind.FLOAT) or kind in _OPEN_KINDS):
            wasm_ty = self._wasm_of(inst.lhs)
            right_ty = self._wasm_of(inst.rhs)
            if _WASM_F64 in (wasm_ty, right_ty):
                wasm_ty = _WASM_F64
                name = name.removesuffix("_s")
            if wasm_ty != _WASM_F64 or name != "rem":
                left_get = self._get_as(inst.lhs, wasm_ty)
                expr = f"({wasm_ty}.{name} {left_get} {self._get_as(inst.rhs, wasm_ty)})"
                result = _WASM_I32 if inst.op in _COMPARISONS else wasm_ty
                return self._set(inst.dest, expr, result)

        raise self._unsupported(f"'{inst.op.value}' on {left.name}")

    def _emit_unaryop(self, inst: UnaryOp, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a unary operation."""
        wasm_ty = self._wasm_of(inst.operand)
        if inst.op == UnaryOpKind.NEG:
            get = self._get(inst.operand)
            if wasm_ty == _WASM_F64:
                return self._set(inst.dest, f"(f64.neg {get})", wasm_ty)
            return self._set(inst.dest, f"({wasm_ty}.sub ({wasm_ty}.const 0) {get})", wasm_ty)
        if inst.op == UnaryOpKind.NOT:
            return self._set(inst.dest, f"(i32.eqz {self._condition(inst.operand)})", _WASM_I32)
        raise self._unsupported(f"the operator '{inst.op.value}'")

    def _emit_call(self, inst: Call, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a function call."""
        if inst.fn_name not in self._func_types:
            return self._emit_builtin_call(inst)

        param_types, ret_type = self._func_types[inst.fn_name]
        lines, args = self._call_args(inst.args, inst.writes, param_types)
        call_expr = f"(call ${_sanitize_name(inst.fn_name)}{args})"
        if not ret_type:
            return [*lines, f"      {call_expr}"]
        return [*lines, *self._set(inst.dest, call_expr, ret_type)]

    def _call_args(
        self, args: list[Value], writes: tuple[int, ...], param_types: list[str]
    ) -> tuple[list[str], str]:
        """The arguments of a call, and what to do before it.

        The callee changes the arguments in ``writes`` in place, so the caller
        makes them its own first.
        """
        before = [line for index in writes for line in self._own(args[index])]
        gets = [self._get_as(arg, ty) for arg, ty in zip(args, param_types) if ty]
        return before, "".join(f" {get}" for get in gets)

    def _emit_builtin_call(self, inst: Call) -> list[str]:
        """Emit a call to a function that the program does not define."""
        fn = inst.fn_name
        arg = inst.args[0] if inst.args else None
        kind = self._type_of(arg).kind if arg is not None else TypeKind.UNKNOWN

        if fn in ("print", "println"):
            return self._emit_print_call(inst, True)

        if arg is None:
            raise self._unsupported(f"the function '{fn}'")
        get = self._get(arg)
        wasm_ty = self._wasm_of(arg)

        if fn == "len" and kind in (TypeKind.STRING, TypeKind.LIST):
            name = "str" if kind == TypeKind.STRING else "list"
            return self._set(inst.dest, f"(call $__builtin_len_{name} {get})", _WASM_I64)

        if fn == "str":
            return self._set(inst.dest, self._text_of(arg), _WASM_I32)

        if fn == "int" and kind in (TypeKind.INT, TypeKind.FLOAT, TypeKind.BOOL):
            if wasm_ty == _WASM_F64:
                return self._set(inst.dest, f"(call $__builtin_int_f64 {get})", _WASM_I64)
            return self._set(inst.dest, get, wasm_ty)

        if fn == "float" and kind in (TypeKind.INT, TypeKind.FLOAT):
            if wasm_ty == _WASM_I64:
                return self._set(inst.dest, f"(call $__builtin_float_i64 {get})", _WASM_F64)
            return self._set(inst.dest, get, wasm_ty)

        if fn in _WRAPPER_TAGS:
            return self._emit_wrap(inst.dest, fn, arg)

        if fn == "signal":
            return self._emit_new_signal(inst.dest, arg)

        # Range iterator: {current, end} in linear memory
        if fn in ("__mn_range", "__mn_range_inclusive") and len(inst.args) >= 2:
            ptr = self._fresh_local("range")
            end = self._get(inst.args[1])
            if fn == "__mn_range_inclusive":
                end = f"(i64.add {end} (i64.const 1))"
            return [
                f"      (local.set {ptr} (call $__alloc (i32.const 16) (i32.const 8)))",
                f"      (i64.store (local.get {ptr}) {get})",
                f"      (i64.store offset=8 (local.get {ptr}) {end})",
                *self._set(inst.dest, f"(local.get {ptr})", _WASM_I32),
            ]

        if kind == TypeKind.RANGE or kind in _OPEN_KINDS:
            ptr = self._get_as(arg, _WASM_I32)
            # Range iterators live in linear memory, which is never freed.
            if fn == "__mn_range_free":
                return ["      ;; __mn_range_free"]
            if fn == "__iter_has_next":
                expr = f"(i64.lt_s (i64.load {ptr}) (i64.load offset=8 {ptr}))"
                return self._set(inst.dest, expr, _WASM_I32)
            if fn == "__iter_next":
                return [
                    *self._set(inst.dest, f"(i64.load {ptr})", _WASM_I64),
                    f"      (i64.store {ptr} (i64.add (i64.load {ptr}) (i64.const 1)))",
                ]

        # The optimizer turns a loop that extends a string into these
        if fn == "__mn_sb_new":
            return self._set(inst.dest, "(call $__sb_new)", _WASM_I32)
        if fn == "__mn_sb_append" and len(inst.args) == 2:
            builder = self._get_as(arg, _WASM_I32)
            return [f"      (call $__sb_append {builder} {self._text_of(inst.args[1])})"]
        if fn == "__mn_sb_finish":
            return self._set(inst.dest, f"(i32.load {self._get_as(arg, _WASM_I32)})", _WASM_I32)

        name = fn.removeprefix("__mn_").removeprefix("__")
        raise self._unsupported(f"the function '{name}'")

    def _emit_print_call(self, inst: Call, with_newline: bool) -> list[str]:
        """Emit a print/println call, dispatching by argument type and target."""
        lines: list[str] = []
        for value in inst.args:
            kind = self._type_of(value).kind
            get = self._get(value)
            wasm_ty = self._wasm_of(value)
            if kind == TypeKind.STRING or self._options.wasi:
                # WASI has no way to print anything but text
                lines.append(f"      (call $__builtin_print_str {self._text_of(value)})")
            elif kind == TypeKind.BOOL:
                lines.append(f"      (call $console_log_bool {self._get_as(value, _WASM_I32)})")
            elif kind == TypeKind.FLOAT:
                lines.append(f"      (call $console_log_f64 {get})")
            elif kind == TypeKind.INT or kind in _OPEN_KINDS and wasm_ty == _WASM_I64:
                lines.append(f"      (call $console_log_i64 {get})")
            else:
                raise self._unsupported(f"printing {self._type_of(value).name}")

        if with_newline:
            if self._options.wasi:
                lines.append("      (call $__wasi_write_newline)")
            else:
                lines.append("      (call $console_log_newline)")
        return lines

    def _emit_extern_call(self, inst: ExternCall, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit an external function call (FFI)."""
        if inst.fn_name not in self._func_types:
            raise self._unsupported(f"the external function '{inst.fn_name}'")
        param_types, ret_type = self._func_types[inst.fn_name]
        lines, args = self._call_args(inst.args, (), param_types)
        call_expr = f"(call ${_sanitize_name(inst.fn_name)}{args})"
        if not ret_type:
            return [*lines, f"      {call_expr}"]
        return [*lines, *self._set(inst.dest, call_expr, ret_type)]

    def _emit_return(self, inst: Return, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a return instruction."""
        ret_type = self._func_types[_fn.name][1]
        if not ret_type:
            return ["      (return)"]
        if inst.val is None or not is_defined_value(inst.val):
            return ["      (unreachable)"]
        return [
            f"      (return {_convert(self._held(inst.val), self._wasm_of(inst.val), ret_type)})"
        ]

    def _emit_phi_assignments(
        self, target_label: str, from_label: str, fn: MIRFunction
    ) -> list[str]:
        """Emit the assignments for the phi nodes of a block, in front of a jump to it.

        They happen at the same time: every value is read before any is set.
        """
        reads: list[str] = []
        writes: list[str] = []
        for inst in self._block_map[target_label].instructions:
            if not isinstance(inst, Phi):
                break
            for lbl, val in inst.incoming:
                if lbl == from_label and is_defined_value(val):
                    dest_ty = self._wasm_of(inst.dest)
                    reads.append(f"      {_convert(self._held(val), self._wasm_of(val), dest_ty)}")
                    writes.append(f"      (local.set ${_sanitize_name(inst.dest.name)})")
                    break
        return reads + writes[::-1]

    # ------------------------------------------------------------------
    # Memory / Aggregate instructions
    # ------------------------------------------------------------------

    def _layout_of(self, value: Value) -> StructLayout:
        """The memory layout of a struct value."""
        ty = self._type_of(value)
        layout = self._struct_layouts.get(ty.type_info.name)
        if layout is None:
            raise self._unsupported(f"the type {ty.name}")
        return layout

    def _emit_phi(self, inst: Phi, _bl: str, _fn: MIRFunction) -> list[str]:
        """Phi nodes are handled by _emit_phi_assignments. No-op here."""
        return [f"      ;; phi {inst.dest.name} (handled at branch sites)"]

    # ------------------------------------------------------------------
    # Memory / Aggregate instructions
    # ------------------------------------------------------------------

    def _emit_struct_init(self, inst: StructInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit struct construction: allocate and initialize fields."""
        layout = self._struct_layouts.get(inst.struct_type.type_info.name)
        if layout is None:
            raise self._unsupported(f"the type {inst.struct_type.name}")
        new = self._fresh_local("struct")
        field_types = dict(layout.fields)
        lines = [f"      (local.set {new} (call $__new (i32.const {layout.total_size})))"]
        for field_name, field_val in inst.fields:
            address = f"(i32.add (local.get {new}) (i32.const {layout.field_offsets[field_name]}))"
            lines.append(self._store(address, field_val, field_types[field_name]))
        return lines + self._set(inst.dest, f"(local.get {new})", _WASM_I32)

    def _emit_field_get(self, inst: FieldGet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit struct field read."""
        layout = self._layout_of(inst.obj)
        field_ty = dict(layout.fields)[inst.field_name]
        obj = self._get(inst.obj)
        offset = layout.field_offsets[inst.field_name]
        expr = f"({self._load_op_for_type(field_ty)} (i32.add {obj} (i32.const {offset})))"
        return self._set(inst.dest, self._part(inst.obj, inst.dest, expr), field_ty)

    def _part(self, owner: Value, dest: Value, expr: str) -> str:
        """A list or struct that was read from ``owner`` is shared if the owner is."""
        if self._type_of(dest).kind in _MUTABLE_KINDS:
            return f"(call $__share_part {self._get(owner)} {expr})"
        return expr

    def _emit_field_set(self, inst: FieldSet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit struct field write."""
        layout = self._layout_of(inst.obj)
        field_ty = dict(layout.fields)[inst.field_name]
        offset = layout.field_offsets[inst.field_name]
        address = f"(i32.add {self._get(inst.obj)} (i32.const {offset}))"
        written = self._write_back if inst.level or inst.writeback else self._store
        return [*self._own(inst.obj), written(address, inst.val, field_ty)]

    def _write_back(self, address: str, value: Value, wasm_ty: str | None = None) -> str:
        """Store a changed part back into the place it was read from."""
        target = wasm_ty or self._wasm_of(value)
        return f"      ({self._store_op_for_type(target)} {address} {self._get_as(value, target)})"

    def _emit_list_init(self, inst: ListInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit list construction: allocate header + data, store elements."""
        count = len(inst.elements)
        new = self._fresh_local("list")
        lines = [f"      (local.set {new} (call $__new_list (i32.const {count})))"]
        if count:
            lines.append(f"      (i32.store (local.get {new}) (i32.const {count}))")
        for i, elem_val in enumerate(inst.elements):
            data = f"(i32.load offset=12 (local.get {new}))"
            address = f"(i32.add {data} (i32.const {i * _LIST_SLOT_SIZE}))"
            lines.append(self._store(address, elem_val))
        return lines + self._set(inst.dest, f"(local.get {new})", _WASM_I32)

    def _emit_list_push(self, inst: ListPush, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit list push: append an element, with room for more when it is full."""
        lines = self._own(inst.list_val)
        address = f"(call $__list_push {self._get(inst.list_val)})"
        lines.append(self._store(address, inst.element))
        if inst.dest.name != inst.list_val.name:
            lines.extend(self._set(inst.dest, self._get(inst.list_val), _WASM_I32))
        return lines

    def _element_address(self, obj: Value, index: Value) -> str:
        """The address of ``obj[index]``, or a stop if there is no such element."""
        if self._type_of(obj).kind != TypeKind.LIST:
            raise self._unsupported(f"indexing {self._type_of(obj).name}")
        return f"(call $__list_at {self._get(obj)} {self._get_as(index, _WASM_I64)})"

    def _emit_index_get(self, inst: IndexGet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit list[i] read."""
        wasm_ty = self._wasm_of(inst.dest)
        address = self._element_address(inst.obj, inst.index)
        expr = f"({self._load_op_for_type(wasm_ty)} {address})"
        return self._set(inst.dest, self._part(inst.obj, inst.dest, expr), wasm_ty)

    def _emit_index_set(self, inst: IndexSet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit list[i] write."""
        address = self._element_address(inst.obj, inst.index)
        written = self._write_back if inst.level else self._store
        return [*self._own(inst.obj), written(address, inst.val)]

    def _emit_map_init(self, inst: MapInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Maps need a hash table, which this backend does not have."""
        raise self._unsupported("the type Map")

    # ------------------------------------------------------------------
    # Enum / Tagged Union instructions
    # ------------------------------------------------------------------

    def _emit_enum_init(self, inst: EnumInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit enum variant construction."""
        enum_name = inst.enum_type.type_info.name
        tag = self._enum_variants.get(enum_name, {}).get(inst.variant)
        if tag is None:
            raise self._unsupported(f"the type {inst.enum_type.name}")
        types = self._enum_payloads[enum_name][inst.variant]
        return self._emit_tagged(inst.dest, tag, inst.payload, types)

    def _emit_tagged(
        self, dest: Value, tag: int, payload: list[Value], types: list[MIRType] | None = None
    ) -> list[str]:
        """Emit a tagged union: [i32 tag][8 bytes for each payload value]."""
        new = self._fresh_local("enum")
        size = _I32_SIZE + max(len(payload), 1) * 8
        lines = [
            f"      (local.set {new} (call $__alloc (i32.const {size}) (i32.const 4)))",
            f"      (i32.store (local.get {new}) (i32.const {tag}))",
        ]
        for i, value in enumerate(payload):
            address = f"(i32.add (local.get {new}) (i32.const {_I32_SIZE + i * 8}))"
            declared = None
            if types and types[i].kind not in _OPEN_KINDS:
                declared = self._mir_type_to_wasm(types[i])
            lines.append(self._store(address, value, declared))
        return lines + self._set(dest, f"(local.get {new})", _WASM_I32)

    def _emit_enum_tag(self, inst: EnumTag, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit enum tag extraction. A plain value is its own tag."""
        kind = self._type_of(inst.enum_val).kind
        get = self._get(inst.enum_val)
        if kind in (TypeKind.INT, TypeKind.BOOL, TypeKind.CHAR):
            return self._set(inst.dest, get, self._wasm_of(inst.enum_val))
        if kind not in (TypeKind.ENUM, TypeKind.OPTION, TypeKind.RESULT):
            raise self._unsupported(f"matching on {self._type_of(inst.enum_val).name}")
        return self._set(inst.dest, f"(i32.load {get})", _WASM_I32)

    def _emit_enum_payload(self, inst: EnumPayload, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit enum payload extraction."""
        return self._emit_payload(inst.dest, inst.enum_val, inst.payload_idx)

    def _emit_payload(self, dest: Value, owner: Value, index: int) -> list[str]:
        """Read a payload value. The union still holds it, so it is shared."""
        wasm_ty = self._wasm_of(dest)
        address = f"(i32.add {self._get(owner)} (i32.const {_I32_SIZE + index * 8}))"
        expr = f"({self._load_op_for_type(wasm_ty)} {address})"
        if self._type_of(dest).kind in _MUTABLE_KINDS:
            expr = f"(call $__share {expr})"
        return self._set(dest, expr, wasm_ty)

    # ------------------------------------------------------------------
    # Option / Result instructions
    # ------------------------------------------------------------------

    def _emit_wrap(self, dest: Value, variant: str, val: Value) -> list[str]:
        """Emit Some, Ok or Err around a value."""
        return self._emit_tagged(dest, _WRAPPER_TAGS[variant], [val])

    # ------------------------------------------------------------------
    # Option / Result instructions
    # ------------------------------------------------------------------

    def _emit_wrap_some(self, inst: WrapSome, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit Some(val)."""
        return self._emit_wrap(inst.dest, "Some", inst.val)

    def _emit_wrap_none(self, inst: WrapNone, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit None."""
        return self._emit_tagged(inst.dest, _WRAPPER_TAGS["None"], [])

    def _emit_wrap_ok(self, inst: WrapOk, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit Ok(val)."""
        return self._emit_wrap(inst.dest, "Ok", inst.val)

    def _emit_wrap_err(self, inst: WrapErr, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit Err(val)."""
        return self._emit_wrap(inst.dest, "Err", inst.val)

    def _emit_unwrap(self, inst: Unwrap, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit unwrap: extract payload from Option/Result."""
        return self._emit_payload(inst.dest, inst.val, 0)

    # ------------------------------------------------------------------
    # String interpolation
    # ------------------------------------------------------------------

    def _emit_interp_concat(self, inst: InterpConcat, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit string interpolation: join the text of all parts."""
        text = f"(i32.const {self._intern_string('')})" if not inst.parts else ""
        for part in inst.parts:
            piece = self._text_of(part)
            text = f"(call $__str_concat {text} {piece})" if text else piece
        return self._set(inst.dest, text, _WASM_I32)

    def _emit_new_signal(self, dest: Value, value: Value) -> list[str]:
        """Emit a signal that holds a value."""
        new = self._fresh_local("signal")
        return [
            "      ;; signal_init",
            f"      (local.set {new} (call $__alloc (i32.const {_SIGNAL_SIZE}) (i32.const 8)))",
            self._store(f"(local.get {new})", value),
            *self._set(dest, f"(local.get {new})", _WASM_I32),
        ]

    # ------------------------------------------------------------------
    # Agent instructions
    # ------------------------------------------------------------------

    def _emit_agent_spawn(self, inst: AgentSpawn, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit agent spawn: allocate agent struct."""
        dest = _sanitize_name(inst.dest.name)
        return [
            "      ;; agent_spawn",
            f"      (local.set ${dest}"
            f" (call $__alloc (i32.const {_AGENT_SIZE}) (i32.const 4)))",
            "      ;; Initialize agent status = RUNNING (1)",
            f"      (i32.store (i32.add (local.get ${dest}) (i32.const 12)) (i32.const 1))",
        ]

    def _emit_agent_send(self, inst: AgentSend, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit agent send: write value to agent's inbox."""
        agent = _sanitize_name(inst.agent.name)
        val = _sanitize_name(inst.val.name)
        val_ty = self._locals.get(inst.val.name, _WASM_I64)
        store_op = self._store_op_for_type(val_ty)
        return [
            f"      ;; agent_send {inst.channel}",
            f"      ({store_op}"
            f" (i32.load (i32.add (local.get ${agent}) (i32.const 4)))"
            f" (local.get ${val}))",
        ]

    def _emit_agent_sync(self, inst: AgentSync, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit agent sync: read from agent's outbox."""
        dest = _sanitize_name(inst.dest.name)
        agent = _sanitize_name(inst.agent.name)
        dest_ty = self._locals.get(inst.dest.name, _WASM_I64)
        load_op = self._load_op_for_type(dest_ty)
        return [
            f"      ;; agent_sync {inst.channel}",
            f"      (local.set ${dest} ({load_op}"
            f" (i32.load (i32.add (local.get ${agent}) (i32.const 8)))))",
        ]

    # ------------------------------------------------------------------
    # Signal instructions
    # ------------------------------------------------------------------

    def _emit_signal_init(self, inst: SignalInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit signal initialization."""
        return self._emit_new_signal(inst.dest, inst.initial_val)

    def _emit_signal_get(self, inst: SignalGet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit signal value read."""
        wasm_ty = self._wasm_of(inst.dest)
        expr = f"({self._load_op_for_type(wasm_ty)} {self._get(inst.signal)})"
        if self._type_of(inst.dest).kind in _MUTABLE_KINDS:
            expr = f"(call $__share {expr})"
        return self._set(inst.dest, expr, wasm_ty)

    def _emit_signal_set(self, inst: SignalSet, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit signal value write."""
        return ["      ;; signal_set", self._store(self._get(inst.signal), inst.val)]

    def _emit_signal_computed(self, inst: SignalComputed, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit computed signal creation.

        Signal layout: [i64 value (offset 0)][i32 compute_fn_idx (offset 8)][i32 dirty (offset 12)]
        The compute function is called once to get the initial value.
        """
        dest = _sanitize_name(inst.dest.name)
        fn_idx = self._func_indices.get(inst.compute_fn, 0)

        lines: list[str] = [
            "      ;; signal_computed",
            # Allocate signal struct (16 bytes)
            f"      (local.set ${dest}"
            f" (call $__alloc (i32.const {_SIGNAL_SIZE}) (i32.const 8)))",
            # Store compute function index at offset 8
            f"      (i32.store (i32.add (local.get ${dest}) (i32.const 8))"
            f" (i32.const {fn_idx}))",
            # Mark as not dirty (offset 12)
            f"      (i32.store (i32.add (local.get ${dest}) (i32.const 12))" f" (i32.const 0))",
            # Call compute function to get initial value and store at offset 0
            f"      (i64.store (local.get ${dest})" f" (call ${_sanitize_name(inst.compute_fn)}))",
        ]
        return lines

    def _emit_signal_subscribe(
        self, inst: SignalSubscribe, _bl: str, _fn: MIRFunction
    ) -> list[str]:
        """Emit signal subscription.

        Allocates an 8-byte subscription entry [signal_ptr, subscriber_ptr]
        and appends it to the signal's subscriber list. The signal stores
        subscriber_count at offset 8 and subscribers_ptr at offset 12.
        """
        signal = _sanitize_name(inst.signal.name)
        subscriber = _sanitize_name(inst.subscriber.name)

        # Temp locals for subscription bookkeeping
        count_local = f"_sub_cnt_{id(inst) & 0xFFFF}"
        subs_ptr_local = f"_sub_ptr_{id(inst) & 0xFFFF}"
        for loc_name in (count_local, subs_ptr_local):
            if loc_name not in self._locals:
                self._locals[loc_name] = _WASM_I32
        safe_count = _sanitize_name(count_local)
        safe_subs = _sanitize_name(subs_ptr_local)

        return [
            "      ;; signal_subscribe",
            # Read current subscriber count from signal offset 8
            f"      (local.set ${safe_count}"
            f" (i32.load (i32.add (local.get ${signal}) (i32.const 8))))",
            # Read subscribers_ptr from signal offset 12
            f"      (local.set ${safe_subs}"
            f" (i32.load (i32.add (local.get ${signal}) (i32.const 12))))",
            # If subscribers_ptr is null, allocate initial block (capacity for 4 entries = 32 bytes)
            f"      (if (i32.eqz (local.get ${safe_subs}))",
            "        (then",
            f"          (local.set ${safe_subs}" f" (call $__alloc (i32.const 32) (i32.const 4)))",
            f"          (i32.store (i32.add (local.get ${signal}) (i32.const 12))"
            f" (local.get ${safe_subs}))",
            "        )",
            "      )",
            # Store subscriber pointer at subscribers_ptr[count * 4]
            f"      (i32.store"
            f" (i32.add (local.get ${safe_subs})"
            f" (i32.mul (local.get ${safe_count}) (i32.const 4)))"
            f" (local.get ${subscriber}))",
            # Increment subscriber count
            f"      (i32.store (i32.add (local.get ${signal}) (i32.const 8))"
            f" (i32.add (local.get ${safe_count}) (i32.const 1)))",
        ]

    # ------------------------------------------------------------------
    # Stream instructions
    # ------------------------------------------------------------------

    def _emit_stream_init(self, inst: StreamInit, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit stream initialization from a source list."""
        dest = _sanitize_name(inst.dest.name)
        source = _sanitize_name(inst.source.name)
        return [
            "      ;; stream_init",
            f"      (local.set ${dest}"
            f" (call $__alloc (i32.const {_STREAM_SIZE}) (i32.const 4)))",
            f"      (i32.store (local.get ${dest}) (local.get ${source}))",
            f"      (i32.store (i32.add (local.get ${dest}) (i32.const 4)) (i32.const 0))",
        ]

    def _emit_stream_op(self, inst: StreamOp, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a stream operation (map, filter, fold, etc.).

        Uses eager evaluation: each operator immediately produces a new list
        by iterating the source stream's underlying list. This is simpler than
        lazy chains and still correct for all operators.

        Stream layout: [i32 source_ptr (list)][i32 position][i32 callback_idx]
        List layout: [i32 len][i32 cap][i32 elem_size][i32 data_ptr]
        """
        from mapanare.mir import StreamOpKind

        dest = _sanitize_name(inst.dest.name)
        source = _sanitize_name(inst.source.name)
        op = inst.op_kind

        if op == StreamOpKind.MAP:
            return self._emit_stream_map(inst, dest, source)
        elif op == StreamOpKind.FILTER:
            return self._emit_stream_filter(inst, dest, source)
        elif op == StreamOpKind.TAKE:
            return self._emit_stream_take(inst, dest, source)
        elif op == StreamOpKind.SKIP:
            return self._emit_stream_skip(inst, dest, source)
        elif op == StreamOpKind.COLLECT:
            return self._emit_stream_collect(inst, dest, source)
        elif op == StreamOpKind.FOLD:
            return self._emit_stream_fold(inst, dest, source)
        else:
            return [
                f"      ;; stream_{op.name.lower()} (unsupported)",
                f"      (local.set ${dest} (local.get ${source}))",
            ]

    def _stream_ensure_locals(self, tag: str) -> tuple[str, str, str, str, str, str]:
        """Create and register temporary locals for stream loop operations.

        Returns sanitized names for: src_list, src_len, src_data, idx, dst_list, dst_data.
        """
        names = {
            "src_list": f"_strm_sl_{tag}",
            "src_len": f"_strm_ln_{tag}",
            "src_data": f"_strm_sd_{tag}",
            "idx": f"_strm_ix_{tag}",
            "dst_list": f"_strm_dl_{tag}",
            "dst_data": f"_strm_dd_{tag}",
        }
        for n in names.values():
            if n not in self._locals:
                self._locals[n] = _WASM_I32
        return tuple(_sanitize_name(n) for n in names.values())  # type: ignore[return-value]

    def _emit_stream_map(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream map: iterate source list, apply fn, build new list.

        Uses call_indirect to invoke the map function for each element.
        """
        tag = f"{id(inst) & 0xFFFF}"
        src_list, src_len, src_data, idx, dst_list, dst_data = self._stream_ensure_locals(tag)
        # Temp for mapped element value
        tmp_val = f"_strm_mv_{tag}"
        if tmp_val not in self._locals:
            self._locals[tmp_val] = _WASM_I64
        safe_tmp = _sanitize_name(tmp_val)

        fn_name = _sanitize_name(inst.fn_name) if inst.fn_name else ""
        blk = f"$strm_map_brk_{tag}"
        lp = f"$strm_map_lp_{tag}"

        lines: list[str] = [
            "      ;; stream_map (eager)",
            # Get source list from stream (offset 0)
            f"      (local.set ${src_list} (i32.load (local.get ${source})))",
            # Read source length
            f"      (local.set ${src_len} (i32.load (local.get ${src_list})))",
            # Read source data pointer
            f"      (local.set ${src_data}"
            f" (i32.load (i32.add (local.get ${src_list}) (i32.const 12))))",
            # Allocate new list header
            f"      (local.set ${dst_list}"
            f" (call $__alloc (i32.const {_LIST_HEADER_SIZE}) (i32.const 4)))",
            # Set new list len = source len, cap = source len, elem_size = 8
            f"      (i32.store (local.get ${dst_list}) (local.get ${src_len}))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 4))"
            f" (local.get ${src_len}))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 8))" f" (i32.const 8))",
            # Allocate data array (len * 8)
            f"      (local.set ${dst_data}"
            f" (call $__alloc (i32.mul (local.get ${src_len}) (i32.const 8)) (i32.const 8)))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 12))"
            f" (local.get ${dst_data}))",
            # Loop over source elements
            f"      (local.set ${idx} (i32.const 0))",
            f"      (block {blk}",
            f"        (loop {lp}",
            f"          (br_if {blk} (i32.ge_u (local.get ${idx}) (local.get ${src_len})))",
        ]
        if fn_name:
            # Call the map function with the source element
            lines.extend(
                [
                    f"          (local.set ${safe_tmp}"
                    f" (call ${fn_name}"
                    f" (i64.load (i32.add (local.get ${src_data})"
                    f" (i32.mul (local.get ${idx}) (i32.const 8))))))",
                ]
            )
        else:
            # No function: identity map
            lines.extend(
                [
                    f"          (local.set ${safe_tmp}"
                    f" (i64.load (i32.add (local.get ${src_data})"
                    f" (i32.mul (local.get ${idx}) (i32.const 8))))))",
                ]
            )
        lines.extend(
            [
                # Store result in destination
                f"          (i64.store (i32.add (local.get ${dst_data})"
                f" (i32.mul (local.get ${idx}) (i32.const 8)))"
                f" (local.get ${safe_tmp}))",
                # Increment index
                f"          (local.set ${idx}" f" (i32.add (local.get ${idx}) (i32.const 1)))",
                f"          (br {lp})",
                "        )",
                "      )",
                # Allocate new stream wrapping the new list
                f"      (local.set ${dest}"
                f" (call $__alloc (i32.const {_STREAM_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dest}) (local.get ${dst_list}))",
                f"      (i32.store (i32.add (local.get ${dest}) (i32.const 4)) (i32.const 0))",
            ]
        )
        return lines

    def _emit_stream_filter(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream filter: iterate source list, keep elements where fn returns true."""
        tag = f"{id(inst) & 0xFFFF}"
        src_list, src_len, src_data, idx, dst_list, dst_data = self._stream_ensure_locals(tag)
        dst_len_local = f"_strm_fl_{tag}"
        tmp_val = f"_strm_fv_{tag}"
        cond_local = f"_strm_fc_{tag}"
        for loc_name in (dst_len_local, tmp_val, cond_local):
            if loc_name not in self._locals:
                self._locals[loc_name] = _WASM_I32 if loc_name == cond_local else _WASM_I64
        if dst_len_local not in self._locals:
            self._locals[dst_len_local] = _WASM_I32
        safe_dst_len = _sanitize_name(dst_len_local)
        safe_tmp = _sanitize_name(tmp_val)
        safe_cond = _sanitize_name(cond_local)

        fn_name = _sanitize_name(inst.fn_name) if inst.fn_name else ""
        blk = f"$strm_flt_brk_{tag}"
        lp = f"$strm_flt_lp_{tag}"

        lines: list[str] = [
            "      ;; stream_filter (eager)",
            f"      (local.set ${src_list} (i32.load (local.get ${source})))",
            f"      (local.set ${src_len} (i32.load (local.get ${src_list})))",
            f"      (local.set ${src_data}"
            f" (i32.load (i32.add (local.get ${src_list}) (i32.const 12))))",
            # Allocate output list (worst case: same size as input)
            f"      (local.set ${dst_list}"
            f" (call $__alloc (i32.const {_LIST_HEADER_SIZE}) (i32.const 4)))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 4))"
            f" (local.get ${src_len}))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 8))" f" (i32.const 8))",
            f"      (local.set ${dst_data}"
            f" (call $__alloc (i32.mul (local.get ${src_len}) (i32.const 8)) (i32.const 8)))",
            f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 12))"
            f" (local.get ${dst_data}))",
            # Initialize output length counter
            f"      (local.set ${safe_dst_len} (i32.const 0))",
            f"      (local.set ${idx} (i32.const 0))",
            f"      (block {blk}",
            f"        (loop {lp}",
            f"          (br_if {blk} (i32.ge_u (local.get ${idx}) (local.get ${src_len})))",
            # Load element
            f"          (local.set ${safe_tmp}"
            f" (i64.load (i32.add (local.get ${src_data})"
            f" (i32.mul (local.get ${idx}) (i32.const 8)))))",
        ]
        if fn_name:
            lines.append(
                f"          (local.set ${safe_cond}"
                f" (i32.wrap_i64 (call ${fn_name} (local.get ${safe_tmp}))))"
            )
        else:
            # No filter function: keep all (identity)
            lines.append(f"          (local.set ${safe_cond} (i32.const 1))")
        lines.extend(
            [
                f"          (if (local.get ${safe_cond})",
                "            (then",
                f"              (i64.store (i32.add (local.get ${dst_data})"
                f" (i32.mul (local.get ${safe_dst_len}) (i32.const 8)))"
                f" (local.get ${safe_tmp}))",
                f"              (local.set ${safe_dst_len}"
                f" (i32.add (local.get ${safe_dst_len}) (i32.const 1)))",
                "            )",
                "          )",
                f"          (local.set ${idx}" f" (i32.add (local.get ${idx}) (i32.const 1)))",
                f"          (br {lp})",
                "        )",
                "      )",
                # Set actual length
                f"      (i32.store (local.get ${dst_list}) (local.get ${safe_dst_len}))",
                # Wrap in stream
                f"      (local.set ${dest}"
                f" (call $__alloc (i32.const {_STREAM_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dest}) (local.get ${dst_list}))",
                f"      (i32.store (i32.add (local.get ${dest}) (i32.const 4)) (i32.const 0))",
            ]
        )
        return lines

    def _emit_stream_take(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream take: produce a new list with at most N elements from source."""
        tag = f"{id(inst) & 0xFFFF}"
        src_list, src_len, src_data, idx, dst_list, dst_data = self._stream_ensure_locals(tag)
        take_n_local = f"_strm_tn_{tag}"
        if take_n_local not in self._locals:
            self._locals[take_n_local] = _WASM_I32
        safe_take_n = _sanitize_name(take_n_local)

        # The count arg is the first element of inst.args
        count_name = _sanitize_name(inst.args[0].name) if inst.args else "0"
        blk = f"$strm_take_brk_{tag}"
        lp = f"$strm_take_lp_{tag}"

        lines: list[str] = [
            "      ;; stream_take (eager)",
            f"      (local.set ${src_list} (i32.load (local.get ${source})))",
            f"      (local.set ${src_len} (i32.load (local.get ${src_list})))",
            f"      (local.set ${src_data}"
            f" (i32.load (i32.add (local.get ${src_list}) (i32.const 12))))",
        ]
        if inst.args:
            lines.append(
                f"      (local.set ${safe_take_n}" f" (i32.wrap_i64 (local.get ${count_name})))"
            )
        else:
            lines.append(f"      (local.set ${safe_take_n} (i32.const 0))")
        lines.extend(
            [
                # Clamp take_n to source length
                f"      (if (i32.gt_u (local.get ${safe_take_n}) (local.get ${src_len}))",
                f"        (then (local.set ${safe_take_n} (local.get ${src_len})))",
                "      )",
                # Allocate output list
                f"      (local.set ${dst_list}"
                f" (call $__alloc (i32.const {_LIST_HEADER_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dst_list}) (local.get ${safe_take_n}))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 4))"
                f" (local.get ${safe_take_n}))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 8))"
                f" (i32.const 8))",
                f"      (local.set ${dst_data}"
                " (call $__alloc"
                f" (i32.mul (local.get ${safe_take_n}) (i32.const 8))"
                " (i32.const 8)))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 12))"
                f" (local.get ${dst_data}))",
                # Copy elements
                f"      (local.set ${idx} (i32.const 0))",
                f"      (block {blk}",
                f"        (loop {lp}",
                f"          (br_if {blk} (i32.ge_u (local.get ${idx}) (local.get ${safe_take_n})))",
                f"          (i64.store (i32.add (local.get ${dst_data})"
                f" (i32.mul (local.get ${idx}) (i32.const 8)))"
                f" (i64.load (i32.add (local.get ${src_data})"
                f" (i32.mul (local.get ${idx}) (i32.const 8)))))",
                f"          (local.set ${idx}" f" (i32.add (local.get ${idx}) (i32.const 1)))",
                f"          (br {lp})",
                "        )",
                "      )",
                # Wrap in stream
                f"      (local.set ${dest}"
                f" (call $__alloc (i32.const {_STREAM_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dest}) (local.get ${dst_list}))",
                f"      (i32.store (i32.add (local.get ${dest}) (i32.const 4)) (i32.const 0))",
            ]
        )
        return lines

    def _emit_stream_skip(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream skip: produce a new list skipping the first N elements."""
        tag = f"{id(inst) & 0xFFFF}"
        src_list, src_len, src_data, idx, dst_list, dst_data = self._stream_ensure_locals(tag)
        skip_n_local = f"_strm_sn_{tag}"
        new_len_local = f"_strm_nl_{tag}"
        for loc_name in (skip_n_local, new_len_local):
            if loc_name not in self._locals:
                self._locals[loc_name] = _WASM_I32
        safe_skip_n = _sanitize_name(skip_n_local)
        safe_new_len = _sanitize_name(new_len_local)

        count_name = _sanitize_name(inst.args[0].name) if inst.args else "0"
        blk = f"$strm_skip_brk_{tag}"
        lp = f"$strm_skip_lp_{tag}"

        lines: list[str] = [
            "      ;; stream_skip (eager)",
            f"      (local.set ${src_list} (i32.load (local.get ${source})))",
            f"      (local.set ${src_len} (i32.load (local.get ${src_list})))",
            f"      (local.set ${src_data}"
            f" (i32.load (i32.add (local.get ${src_list}) (i32.const 12))))",
        ]
        if inst.args:
            lines.append(
                f"      (local.set ${safe_skip_n}" f" (i32.wrap_i64 (local.get ${count_name})))"
            )
        else:
            lines.append(f"      (local.set ${safe_skip_n} (i32.const 0))")
        lines.extend(
            [
                # Clamp skip_n to source length
                f"      (if (i32.gt_u (local.get ${safe_skip_n}) (local.get ${src_len}))",
                f"        (then (local.set ${safe_skip_n} (local.get ${src_len})))",
                "      )",
                # Calculate new length
                f"      (local.set ${safe_new_len}"
                f" (i32.sub (local.get ${src_len}) (local.get ${safe_skip_n})))",
                # Allocate output list
                f"      (local.set ${dst_list}"
                f" (call $__alloc (i32.const {_LIST_HEADER_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dst_list}) (local.get ${safe_new_len}))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 4))"
                f" (local.get ${safe_new_len}))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 8))"
                f" (i32.const 8))",
                f"      (local.set ${dst_data}"
                " (call $__alloc"
                f" (i32.mul (local.get ${safe_new_len}) (i32.const 8))"
                " (i32.const 8)))",
                f"      (i32.store (i32.add (local.get ${dst_list}) (i32.const 12))"
                f" (local.get ${dst_data}))",
                # Copy elements starting from skip_n
                f"      (local.set ${idx} (i32.const 0))",
                f"      (block {blk}",
                f"        (loop {lp}",
                f"          (br_if {blk}"
                f" (i32.ge_u (local.get ${idx}) (local.get ${safe_new_len})))",
                f"          (i64.store (i32.add (local.get ${dst_data})"
                f" (i32.mul (local.get ${idx}) (i32.const 8)))"
                f" (i64.load (i32.add (local.get ${src_data})"
                f" (i32.mul (i32.add (local.get ${idx}) (local.get ${safe_skip_n}))"
                f" (i32.const 8)))))",
                f"          (local.set ${idx}" f" (i32.add (local.get ${idx}) (i32.const 1)))",
                f"          (br {lp})",
                "        )",
                "      )",
                # Wrap in stream
                f"      (local.set ${dest}"
                f" (call $__alloc (i32.const {_STREAM_SIZE}) (i32.const 4)))",
                f"      (i32.store (local.get ${dest}) (local.get ${dst_list}))",
                f"      (i32.store (i32.add (local.get ${dest}) (i32.const 4)) (i32.const 0))",
            ]
        )
        return lines

    def _emit_stream_collect(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream collect: extract the underlying list from the stream.

        Since all operators eagerly produce lists, collect just returns
        the stream's current source list pointer.
        """
        return [
            "      ;; stream_collect (extract list from stream)",
            f"      (local.set ${dest} (i32.load (local.get ${source})))",
        ]

    def _emit_stream_fold(self, inst: StreamOp, dest: str, source: str) -> list[str]:
        """Emit stream fold: reduce all elements using an accumulator function.

        fold(init, fn) where fn(acc, elem) -> acc
        args[0] = initial accumulator value
        fn_name = fold function name
        """
        tag = f"{id(inst) & 0xFFFF}"
        src_list_local = f"_strm_fsl_{tag}"
        src_len_local = f"_strm_fln_{tag}"
        src_data_local = f"_strm_fsd_{tag}"
        idx_local = f"_strm_fix_{tag}"
        acc_local = f"_strm_fac_{tag}"
        for loc_name in (src_list_local, src_len_local, src_data_local, idx_local):
            if loc_name not in self._locals:
                self._locals[loc_name] = _WASM_I32
        if acc_local not in self._locals:
            self._locals[acc_local] = _WASM_I64
        safe_sl = _sanitize_name(src_list_local)
        safe_ln = _sanitize_name(src_len_local)
        safe_sd = _sanitize_name(src_data_local)
        safe_ix = _sanitize_name(idx_local)
        safe_acc = _sanitize_name(acc_local)

        fn_name = _sanitize_name(inst.fn_name) if inst.fn_name else ""
        init_name = _sanitize_name(inst.args[0].name) if inst.args else "0"
        blk = f"$strm_fold_brk_{tag}"
        lp = f"$strm_fold_lp_{tag}"

        lines: list[str] = [
            "      ;; stream_fold (eager)",
            f"      (local.set ${safe_sl} (i32.load (local.get ${source})))",
            f"      (local.set ${safe_ln} (i32.load (local.get ${safe_sl})))",
            f"      (local.set ${safe_sd}"
            f" (i32.load (i32.add (local.get ${safe_sl}) (i32.const 12))))",
        ]
        # Initialize accumulator
        if inst.args:
            init_ty = self._locals.get(inst.args[0].name, _WASM_I64)
            if init_ty == _WASM_I64:
                lines.append(f"      (local.set ${safe_acc} (local.get ${init_name}))")
            else:
                lines.append(
                    f"      (local.set ${safe_acc}" f" (i64.extend_i32_u (local.get ${init_name})))"
                )
        else:
            lines.append(f"      (local.set ${safe_acc} (i64.const 0))")
        lines.extend(
            [
                f"      (local.set ${safe_ix} (i32.const 0))",
                f"      (block {blk}",
                f"        (loop {lp}",
                f"          (br_if {blk} (i32.ge_u (local.get ${safe_ix}) (local.get ${safe_ln})))",
            ]
        )
        if fn_name:
            lines.append(
                f"          (local.set ${safe_acc}"
                f" (call ${fn_name} (local.get ${safe_acc})"
                f" (i64.load (i32.add (local.get ${safe_sd})"
                f" (i32.mul (local.get ${safe_ix}) (i32.const 8))))))"
            )
        lines.extend(
            [
                f"          (local.set ${safe_ix}"
                f" (i32.add (local.get ${safe_ix}) (i32.const 1)))",
                f"          (br {lp})",
                "        )",
                "      )",
                f"      (local.set ${dest} (local.get ${safe_acc}))",
            ]
        )
        return lines

    # ------------------------------------------------------------------
    # Closure instructions
    # ------------------------------------------------------------------

    def _emit_closure_create(self, inst: ClosureCreate, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit closure creation: [i32 fn_index, i32 env_ptr] and the captures."""
        new = self._fresh_local("closure")
        lines = [
            f"      ;; closure_create {inst.fn_name}",
            f"      (local.set {new} (call $__alloc (i32.const 8) (i32.const 4)))",
            f"      (i32.store (local.get {new}) (i32.const {self._func_indices[inst.fn_name]}))",
        ]
        if inst.captures:
            env = self._fresh_local("env")
            size = len(inst.captures) * 8
            lines.append(
                f"      (local.set {env} (call $__alloc (i32.const {size}) (i32.const 8)))"
            )
            lines.append(f"      (i32.store offset=4 (local.get {new}) (local.get {env}))")
            for i, capture in enumerate(inst.captures):
                address = f"(i32.add (local.get {env}) (i32.const {i * 8}))"
                lines.append(self._store(address, capture))
        else:
            lines.append(f"      (i32.store offset=4 (local.get {new}) (i32.const 0))")
        return lines + self._set(inst.dest, f"(local.get {new})", _WASM_I32)

    def _emit_closure_call(self, inst: ClosureCall, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit closure call via call_indirect through the function table.

        The function gets env_ptr as its first argument, then the others.
        """
        closure = self._get(inst.closure)
        ret = self._result_type(inst)
        ret_type = self._mir_type_to_wasm(ret if ret is not None else self._type_of(inst.dest))
        param_types = [self._wasm_of(arg) for arg in inst.args]
        lines, args = self._call_args(inst.args, inst.writes, param_types)
        signature = "".join(f" (param {ty})" for ty in [_WASM_I32, *param_types])
        if ret_type:
            signature += f" (result {ret_type})"
        call_expr = (
            f"(call_indirect{signature} (i32.load offset=4 {closure}){args} (i32.load {closure}))"
        )
        if not ret_type:
            return [*lines, f"      {call_expr}"]
        return [*lines, *self._set(inst.dest, call_expr, ret_type)]

    def _emit_env_load(self, inst: EnvLoad, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit loading a captured variable, which the closure still holds."""
        wasm_ty = self._wasm_of(inst.dest)
        address = f"(i32.add {self._get(inst.env)} (i32.const {inst.index * 8}))"
        expr = f"({self._load_op_for_type(wasm_ty)} {address})"
        if self._type_of(inst.dest).kind in _MUTABLE_KINDS:
            expr = f"(call $__share {expr})"
        return self._set(inst.dest, expr, wasm_ty)

    # ------------------------------------------------------------------
    # Assert instruction
    # ------------------------------------------------------------------

    def _emit_assert(self, inst: Assert, _bl: str, _fn: MIRFunction) -> list[str]:
        """Emit a runtime assertion."""
        if inst.message is not None:
            stop = f"(call $__panic {self._text_of(inst.message)})"
        else:
            stop = self._panic(f"assertion failed at {inst.filename}:{inst.line}")
        return [f"      (if (i32.eqz {self._condition(inst.cond)}) (then {stop}))"]

    # ------------------------------------------------------------------
    # Memory operation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _store_op_for_type(wasm_ty: str) -> str:
        """Return the WASM store instruction for a given type."""
        if wasm_ty == _WASM_I64:
            return "i64.store"
        if wasm_ty == _WASM_F64:
            return "f64.store"
        return "i32.store"

    @staticmethod
    def _load_op_for_type(wasm_ty: str) -> str:
        """Return the WASM load instruction for a given type."""
        if wasm_ty == _WASM_I64:
            return "i64.load"
        if wasm_ty == _WASM_F64:
            return "f64.load"
        return "i32.load"


def _unsupported(what: str, fn_name: str, where: str = "by the WebAssembly backend") -> ValueError:
    return ValueError(
        f"{what} not supported {where} (in '{fn_name}'); "
        "build a native program with mnc or `mapanare build`"
    )


def _refuse_agents_and_streams(module: MIRModule) -> None:
    """This backend has no thread or queue for agents, and its stream code was
    never run against the stream engine, so it refuses both rather than emit a
    program that gives wrong answers."""
    for fn in module.functions:
        for block in fn.blocks:
            for inst in block.instructions:
                if isinstance(inst, (AgentSpawn, AgentSend, AgentSync)):
                    raise _unsupported("agents are", fn.name)
                if isinstance(inst, (StreamInit, StreamOp)):
                    raise _unsupported("streams are", fn.name)


# ---------------------------------------------------------------------------
# Helpers without state
# ---------------------------------------------------------------------------


def _convert(expr: str, source: str, target: str) -> str:
    """Change an expression from one WASM type to another."""
    if source == target:
        return expr
    if target == _WASM_F64:
        return f"(f64.convert_{source}_s {expr})"
    if source == _WASM_I64 and target == _WASM_I32:
        return f"(i32.wrap_i64 {expr})"
    if source == _WASM_I32 and target == _WASM_I64:
        return f"(i64.extend_i32_s {expr})"
    # Only a program with a type error gets here, and a guess would hide it.
    raise ValueError(f"cannot use a value of WASM type {source} as {target}")


def _common_dominator(a: str, b: str, idom: dict[str, str], rank: dict[str, int]) -> str:
    """The last block that every path to ``a`` and every path to ``b`` goes through."""
    while a != b:
        if rank[a] > rank[b]:
            a = idom[a]
        else:
            b = idom[b]
    return a


# ---------------------------------------------------------------------------
# Name sanitization
# ---------------------------------------------------------------------------


def _sanitize_name(name: str) -> str:
    """Sanitize a MIR name for use as a WASM identifier.

    WASM identifiers (after $) allow most printable ASCII characters,
    but we replace problematic ones for safety.
    """
    if not name:
        return "_unnamed"
    # Strip leading % from SSA names
    if name.startswith("%"):
        name = name[1:]
    # Replace characters that could confuse WAT parsers
    result = name.replace(".", "_").replace("-", "_").replace("::", "__")
    result = result.replace(" ", "_").replace("<", "_").replace(">", "_")
    result = result.replace(",", "_").replace("(", "_").replace(")", "_")
    if not result:
        return "_unnamed"
    # Ensure doesn't start with a digit
    if result[0].isdigit():
        result = "v" + result
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compile_to_wasm(
    mir_module: MIRModule,
    options: WasmOptions | None = None,
) -> str:
    """Compile a MIR module to WebAssembly text format (WAT).

    Args:
        mir_module: The MIR module to compile.
        options: Optional configuration for the emitter.

    Returns:
        A string containing the complete WAT module.
    """
    emitter = WasmEmitter(options=options)
    return emitter.emit(mir_module)


def compile_to_wasm_binary(
    mir_module: MIRModule,
    options: WasmOptions | None = None,
) -> bytes:
    """Compile a MIR module to WebAssembly binary format (.wasm).

    This first emits WAT text, then invokes ``wat2wasm`` (from the
    WebAssembly Binary Toolkit) to convert it to binary. Raises
    RuntimeError if wat2wasm is not available.

    Args:
        mir_module: The MIR module to compile.
        options: Optional configuration for the emitter.

    Returns:
        The WASM binary as bytes.

    Raises:
        RuntimeError: If wat2wasm is not found or the conversion fails.
    """
    wat_text = compile_to_wasm(mir_module, options=options)

    try:
        result = subprocess.run(
            ["wat2wasm", "-", "--output=-"],
            input=wat_text.encode("utf-8"),
            capture_output=True,
            timeout=30,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "wat2wasm is required for binary WASM output. "
            "Install the WebAssembly Binary Toolkit: "
            "https://github.com/WebAssembly/wabt"
        ) from None

    if result.returncode != 0:
        error_msg = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"wat2wasm failed:\n{error_msg}")

    return result.stdout
