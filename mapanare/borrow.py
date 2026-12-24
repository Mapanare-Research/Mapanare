"""Conservative MIR proofs that a function only borrows its arguments.

``function_borrows_arguments`` proves a whole function from the instructions it
uses. ``borrowed_parameters`` follows each parameter instead, through the calls
the function makes.

Keep this whitelist aligned with borrow_instruction_safe/function_borrows_strings
in self/emit_llvm.mn. Unknown operations, mutation, capture, allocation, indirect
calls and resource-bearing returns all fail closed. This is not a purity proof:
a pure function may still return or capture an input's storage.
"""

from __future__ import annotations

from mapanare.container_policy import (
    list_copies_inputs,
    list_shares_buffer,
    map_copies_inputs,
)
from mapanare.mir import (
    Assert,
    BinOp,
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
    MIRType,
    Move,
    Phi,
    Return,
    StreamInit,
    StreamOp,
    StructInit,
    Switch,
    UnaryOp,
    Unwrap,
    Value,
    WrapErr,
    WrapOk,
    WrapSome,
    operands,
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


# Built-in functions that only read their arguments. A String or List result
# can still be one of them.
_READERS = frozenset("""
    print println len str toString int float ord join char_at byte_at substr starts_with
    ends_with find contains trim trim_start trim_end to_upper to_lower split replace
    __mn_map_contains __mn_map_del __mn_map_keys __mn_sb_append
    __mn_str_eprint __mn_str_eprintln __mn_stream_free_chain __iter_has_next __iter_next
    """.split())
_READS = (Assert, BinOp, Branch, Const, EnumTag, InterpConcat, Move, Switch, UnaryOp)
_PARTS = (Cast, Copy, EnumPayload, FieldGet, IndexGet, Phi, StreamInit, Unwrap)

Structs = dict[str, list[tuple[str, MIRType]]]


def _contains_itself(ty: MIRType, structs: Structs) -> bool:
    """Whether ``ty`` is a struct that is stored in a box of its own."""
    seen: set[str] = set()
    pending = [ty]
    while pending:
        for _, part in structs.get(pending.pop().type_info.name, ()):
            name = part.type_info.name
            if part.kind != TypeKind.STRUCT or name in seen:
                continue
            if name == ty.type_info.name:
                return True
            seen.add(name)
            pending.append(part)
    return False


def _escapes(fn: MIRFunction, param: str, borrowed: dict[str, set[int]], structs: Structs) -> bool:
    """Whether ``fn`` can leave a part of ``param`` somewhere without its own reference."""
    parts = {param}

    def held(value: Value) -> bool:
        return value.name in parts

    def copied(value: Value, *kinds: TypeKind) -> bool:
        """Whether storing ``value`` gives its new owner a reference."""
        if not held(value) or _scalar(value.ty):
            return True
        kind, args = value.ty.kind, value.ty.type_info.args
        if kind == TypeKind.LIST and kind in kinds:
            return bool(args) and list_shares_buffer(args[0].kind)
        if kind == TypeKind.STRUCT and _contains_itself(value.ty, structs):
            return False
        return kind in kinds

    def wrapped(ty: MIRType) -> bool:
        """Whether an Option or Result gives a value of this type a reference."""
        kind, args = ty.kind, [MIRType(arg) for arg in ty.type_info.args]
        if kind in (TypeKind.OPTION, TypeKind.RESULT):
            return bool(args) and all(wrapped(arg) for arg in args)
        if kind == TypeKind.LIST:
            return bool(args) and list_shares_buffer(args[0].kind)
        if kind == TypeKind.STRUCT:
            return not _contains_itself(ty, structs)
        return _scalar(ty) or kind in (TypeKind.STRING, TypeKind.MAP)

    def element(container: MIRType, value: Value) -> bool:
        args = container.type_info.args
        if not held(value) or _scalar(value.ty):
            return True
        if container.kind == TypeKind.MAP:
            return len(args) >= 2 and map_copies_inputs(args[0].kind, args[1].kind)
        # An owned list copies its elements in; nothing else does.
        return bool(args) and args[0].kind == value.ty.kind and list_copies_inputs(args[0].kind)

    def safe(inst: Instruction) -> bool:
        if isinstance(inst, StructInit):
            owners = (TypeKind.STRING, TypeKind.LIST, TypeKind.MAP, TypeKind.STRUCT)
            return all(copied(value, *owners) for _, value in inst.fields)
        if isinstance(inst, (WrapErr, WrapOk, WrapSome)):
            return not held(inst.val) or wrapped(inst.val.ty)
        if isinstance(inst, EnumInit):
            return all(copied(value, TypeKind.STRING, TypeKind.STRUCT) for value in inst.payload)
        if isinstance(inst, ListInit):
            values = [value for value in inst.elements if held(value) and not _scalar(value.ty)]
            return all(
                value.ty.kind == inst.elem_type.kind and list_copies_inputs(value.ty.kind)
                for value in values
            )
        if isinstance(inst, ListPush):
            return element(inst.list_val.ty, inst.element)
        if isinstance(inst, IndexSet):
            return element(inst.obj.ty, inst.val) and element(inst.obj.ty, inst.index)
        if isinstance(inst, MapInit):
            known = map_copies_inputs(inst.key_type.kind, inst.val_type.kind)
            return known or not any(held(v) for pair in inst.pairs for v in pair)
        if isinstance(inst, FieldSet):
            return inst.level or copied(inst.val, TypeKind.LIST, TypeKind.STRUCT)
        if isinstance(inst, Return):
            kinds = (TypeKind.STRING, TypeKind.LIST, TypeKind.STRUCT)
            if inst.val is None or not held(inst.val) or _scalar(inst.val.ty):
                return True
            if fn.return_type.kind in (TypeKind.OPTION, TypeKind.RESULT):
                return inst.val.ty.kind == fn.return_type.kind and wrapped(inst.val.ty)
            return inst.val.ty.kind == fn.return_type.kind and fn.return_type.kind in kinds
        if isinstance(inst, StreamOp):
            return inst.dest.ty.kind == TypeKind.STREAM or _scalar(inst.dest.ty)
        if isinstance(inst, Call):
            callee = inst.fn_name.lstrip("%")
            if callee in borrowed:
                return all(k in borrowed[callee] for k, v in enumerate(inst.args) if held(v))
            return callee in _READERS
        if isinstance(inst, ClosureCall):
            kept = borrowed.get(_ANY_CLOSURE, set())
            return not held(inst.closure) and all(
                k in kept for k, v in enumerate(inst.args) if held(v)
            )
        return isinstance(inst, _READS + _PARTS)

    changed = True
    while changed:
        changed = False
        for block in fn.blocks:
            for inst in block.instructions:
                if not any(held(value) for value in operands(inst)):
                    continue
                if not safe(inst):
                    return True
                into: Value | None = None
                if isinstance(inst, FieldSet):
                    into = inst.obj
                elif isinstance(inst, _PARTS + (StreamOp,)) or (
                    isinstance(inst, Call) and inst.fn_name.lstrip("%") not in borrowed
                ):
                    into = inst.dest
                if into is not None and into.name not in parts and not _scalar(into.ty):
                    parts.add(into.name)
                    changed = True
    return False


def stays_inside(
    fn: MIRFunction, name: str, borrowed: dict[str, set[int]], structs: Structs
) -> bool:
    """Whether ``fn`` makes the map ``name`` and is done with it when it returns."""
    names = {name}
    pending = [name]
    made = False
    while pending:
        current = pending.pop()
        if current.lstrip("%") in {param.name.lstrip("%") for param in fn.params}:
            return False
        for block in fn.blocks:
            for inst in block.instructions:
                if getattr(getattr(inst, "dest", None), "name", None) != current:
                    continue
                if isinstance(inst, (Copy, Phi)):
                    sources = {value.name for value in operands(inst)} - names
                    names |= sources
                    pending.extend(sources)
                elif isinstance(inst, MapInit):
                    made = True
                else:
                    return False
    return made and not any(_escapes(fn, each, borrowed, structs) for each in names)


# Stands for whichever function a closure calls, without its environment.
_ANY_CLOSURE = "<closure>"


def _closure_borrows(targets: set[str], borrowed: dict[str, set[int]], arity: int) -> set[int]:
    """The arguments that every function made into a closure leaves to its caller."""
    kept = set(range(arity))
    for target in targets:
        kept &= {k - 1 for k in borrowed.get(target, set())}
    return kept


def borrowed_parameters(
    functions: list[MIRFunction],
    structs: Structs,
    proven: set[str] | None = None,
) -> dict[str, set[int]]:
    """The parameters of each function that its callers keep owning.

    ``proven`` names functions already known to only read their arguments, such
    as checked wrappers of the runtime's readers. Some are the readers themselves.

    The function takes a reference of its own to whatever it stores or returns,
    so the caller can release the argument when it is done with it.
    """
    owned = (
        TypeKind.ENUM,
        TypeKind.STRING,
        TypeKind.LIST,
        TypeKind.STRUCT,
        TypeKind.MAP,
        TypeKind.OPTION,
        TypeKind.RESULT,
    )
    borrowed = {
        fn.name.lstrip("%"): {
            k
            for k, param in enumerate(fn.params)
            if _scalar(param.ty) or param.ty.kind in owned or function_borrows_arguments(fn)
        }
        for fn in functions
        if fn.blocks and not fn.is_async
    }
    proven = {name.lstrip("%") for name in proven or ()}
    arity = {fn.name.lstrip("%"): len(fn.params) for fn in functions}
    borrowed.update({name: set(range(arity.get(name, 1))) for name in proven})
    targets = {
        inst.fn_name.lstrip("%")
        for fn in functions
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, ClosureCreate)
    }
    widest = max(arity.values(), default=0)
    changed = True
    while changed:
        changed = False
        borrowed[_ANY_CLOSURE] = _closure_borrows(targets, borrowed, widest)
        for fn in functions:
            if fn.name.lstrip("%") in proven:
                continue
            current = borrowed.get(fn.name.lstrip("%"), set())
            kept = {
                k
                for k in current
                if _scalar(fn.params[k].ty)
                or not _escapes(fn, "%" + fn.params[k].name.lstrip("%"), borrowed, structs)
            }
            if kept != current:
                borrowed[fn.name.lstrip("%")] = kept
                changed = True
    return borrowed
