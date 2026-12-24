"""Conservative MIR proof that a function only borrows its arguments.

Keep this whitelist aligned with borrow_instruction_safe/function_borrows_strings
in self/emit_llvm.mn. Unknown operations, mutation, capture, allocation, indirect
calls and resource-bearing returns all fail closed. This is not a purity proof:
a pure function may still return or capture an input's storage.
"""

from __future__ import annotations

from mapanare.mir import (
    BinOp,
    Branch,
    Call,
    Cast,
    Const,
    Copy,
    IndexGet,
    IndexSet,
    Instruction,
    Jump,
    MIRFunction,
    MIRModule,
    MIRType,
    Phi,
    Return,
    StreamInit,
    StreamOp,
    Switch,
    UnaryOp,
)
from mapanare.types import TypeKind

# Only these exact C signatures borrow all input buffers and return either
# a scalar or separate storage. An arbitrary extern has no such guarantee.
_PACKED_READERS: dict[str, tuple[tuple[TypeKind, ...], TypeKind]] = {
    "__mn_packed_u32_at": ((TypeKind.STRING, TypeKind.INT), TypeKind.INT),
    "__mn_packed_u32_sum": ((TypeKind.STRING,), TypeKind.INT),
    "__mn_packed_u32_add": ((TypeKind.STRING, TypeKind.STRING), TypeKind.STRING),
    "__mn_packed_u32_lower_bounds": ((TypeKind.STRING, TypeKind.STRING), TypeKind.STRING),
    "__mn_packed_u32_with": ((TypeKind.STRING, TypeKind.INT, TypeKind.INT), TypeKind.STRING),
    "__mn_packed_blur3": ((TypeKind.STRING, TypeKind.INT, TypeKind.INT), TypeKind.STRING),
}


def _borrows_byte_loop(fn: MIRFunction) -> bool:
    """Keep ownership in the caller for read-only loops over String bytes."""
    if fn.is_async or len(fn.blocks) < 2 or fn.return_type.kind != TypeKind.INT:
        return False
    if not any(p.ty.kind == TypeKind.STRING for p in fn.params):
        return False
    if not all(_read_type(p.ty) for p in fn.params):
        return False
    reads_bytes = False
    for block in fn.blocks:
        for inst in block.instructions:
            if isinstance(inst, Call) and inst.fn_name == "byte_at":
                if (
                    tuple(a.ty.kind for a in inst.args) != (TypeKind.STRING, TypeKind.INT)
                    or inst.dest.ty.kind != TypeKind.INT
                ):
                    return False
                reads_bytes = True
            elif isinstance(inst, IndexSet) or not _instruction_borrows(inst):
                return False
    return reads_bytes


def runtime_wrapper_borrowers(module: MIRModule) -> set[str]:
    """Recognize direct forwarding wrappers only after module symbol resolution."""
    signatures = {
        name: sig
        for abi, namespace, name, params, ret in module.extern_fns
        if abi == "C"
        and not namespace
        and (sig := _PACKED_READERS.get(name)) is not None
        and sig == (tuple(t.kind for t in params), ret.kind)
    }
    # A user function or external declaration can shadow the byte_at builtin.
    if not any(name == "byte_at" for _, _, name, _, _ in module.extern_fns):
        signatures["byte_at"] = ((TypeKind.STRING, TypeKind.INT), TypeKind.INT)
    for fn in module.functions:
        signatures.pop(fn.name, None)

    borrowers: set[str] = set()
    for fn in module.functions:
        if "byte_at" in signatures and _borrows_byte_loop(fn):
            borrowers.add(fn.name)
            continue
        if fn.is_async or len(fn.blocks) != 1 or len(fn.blocks[0].instructions) != 2:
            continue
        call, result = fn.blocks[0].instructions
        if not isinstance(call, Call) or not isinstance(result, Return) or result.val is None:
            continue
        signature = signatures.get(call.fn_name)
        if signature is None:
            continue
        inputs, output = signature
        if (
            fn.return_type.kind == call.dest.ty.kind == result.val.ty.kind == output
            and result.val.name == call.dest.name
            and tuple(p.ty.kind for p in fn.params) == inputs
            and tuple(a.ty.kind for a in call.args) == inputs
            and all(
                a.name == "%" + p.name and a.name != call.dest.name
                for a, p in zip(call.args, fn.params, strict=True)
            )
        ):
            borrowers.add(fn.name)
    return borrowers


def _scalar(ty: MIRType) -> bool:
    return ty.kind in (TypeKind.INT, TypeKind.FLOAT, TypeKind.BOOL, TypeKind.CHAR)


def _read_type(ty: MIRType, depth: int = 0) -> bool:
    if depth > 32:
        return False
    if _scalar(ty) or ty.kind == TypeKind.STRING:
        return True
    if ty.kind == TypeKind.LIST and len(ty.type_info.args) == 1:
        return _read_type(MIRType(ty.type_info.args[0]), depth + 1)
    return False


def _instruction_borrows(inst: Instruction) -> bool:
    if isinstance(inst, Jump):
        return True
    if isinstance(inst, Const):
        # Containers must come from parameters or borrowed loads, not constants.
        return _scalar(inst.ty) or inst.ty.kind in (TypeKind.STRING, TypeKind.VOID)
    if isinstance(inst, Copy):
        if inst.src.ty.kind == TypeKind.STREAM:
            return inst.dest.ty.kind == TypeKind.STREAM
        return _read_type(inst.dest.ty) and _read_type(inst.src.ty)
    # Python-only stream instructions. A stream reads its list while it runs,
    # and the lowerer never lets one be stored, passed or returned, so it is
    # gone by the time the function returns. ``collect`` makes a list and is
    # left out.
    if isinstance(inst, StreamInit):
        return inst.source.ty.kind == TypeKind.LIST and _read_type(inst.source.ty)
    if isinstance(inst, StreamOp):
        return inst.dest.ty.kind == TypeKind.STREAM or _scalar(inst.dest.ty)
    if isinstance(inst, IndexGet):
        return (
            inst.obj.ty.kind == TypeKind.LIST
            and _read_type(inst.obj.ty)
            and inst.index.ty.kind == TypeKind.INT
            and _read_type(inst.dest.ty)
        )
    if isinstance(inst, IndexSet):
        return (
            inst.obj.ty.kind == TypeKind.LIST
            and len(inst.obj.ty.type_info.args) == 1
            and inst.obj.ty.type_info.args[0].kind == TypeKind.STRING
            and inst.index.ty.kind == TypeKind.INT
            and inst.val.ty.kind == TypeKind.STRING
        )
    if isinstance(inst, BinOp):
        return all(_scalar(v.ty) for v in (inst.dest, inst.lhs, inst.rhs))
    if isinstance(inst, UnaryOp):
        return _scalar(inst.dest.ty) and _scalar(inst.operand.ty)
    if isinstance(inst, Cast):
        return _scalar(inst.dest.ty) and _scalar(inst.src.ty) and _scalar(inst.target_type)
    if isinstance(inst, Call):
        args = inst.args
        if inst.fn_name == "len":
            return (
                len(args) == 1
                and args[0].ty.kind in (TypeKind.STRING, TypeKind.LIST)
                and _read_type(args[0].ty)
                and inst.dest.ty.kind == TypeKind.INT
            )
        if inst.fn_name in ("__mn_range", "__mn_range_inclusive"):
            return (
                len(args) == 2
                and all(a.ty.kind == TypeKind.INT for a in args)
                and inst.dest.ty.kind == TypeKind.RANGE
            )
        if inst.fn_name in ("__mn_range_start", "__mn_range_end"):
            return (
                len(args) == 1
                and args[0].ty.kind == TypeKind.RANGE
                and inst.dest.ty.kind == TypeKind.INT
            )
        if inst.fn_name in ("__iter_has_next", "__iter_next", "__mn_stream_free_chain"):
            if len(args) == 1 and args[0].ty.kind == TypeKind.STREAM:
                return _scalar(inst.dest.ty) or inst.dest.ty.kind == TypeKind.VOID
        # Python lowering represents range loops using a private iterator;
        # unlike container iteration, these calls only touch range state.
        if inst.fn_name in ("__iter_has_next", "__iter_next", "__mn_range_free"):
            result_kind = {
                "__iter_has_next": TypeKind.BOOL,
                "__iter_next": TypeKind.INT,
                "__mn_range_free": TypeKind.BOOL,  # lowerer's ignored sentinel result
            }[inst.fn_name]
            return (
                len(args) == 1
                and args[0].ty.kind == TypeKind.RANGE
                and inst.dest.ty.kind == result_kind
            )
        return False
    if isinstance(inst, Phi):
        return _read_type(inst.dest.ty) and all(_read_type(v.ty) for _, v in inst.incoming)
    if isinstance(inst, Return):
        return inst.val is None or _scalar(inst.val.ty)
    if isinstance(inst, Branch):
        return _scalar(inst.cond.ty)
    if isinstance(inst, Switch):
        return _scalar(inst.tag.ty)
    return False


def function_borrows_arguments(fn: MIRFunction) -> bool:
    """Prove all arguments stay borrowed throughout every block of a body."""
    if not fn.blocks or fn.is_async:
        return False
    if not _scalar(fn.return_type) and fn.return_type.kind != TypeKind.VOID:
        return False
    if not all(_read_type(param.ty) for param in fn.params):
        return False
    return all(_instruction_borrows(inst) for block in fn.blocks for inst in block.instructions)
