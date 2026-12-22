"""Conservative ownership summaries for direct list returns.

Mirrors map_ownership.py: only lists rooted in local construction or another
proven factory qualify. Borrowed, mixed, recursive, indirect and externally
produced results stay unproven.
"""

from mapanare.borrow import function_borrows_arguments
from mapanare.mir import (
    BinOp,
    Branch,
    Call,
    Const,
    Copy,
    EnumTag,
    IndexGet,
    IndexSet,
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
    StructInit,
    Switch,
    UnaryOp,
    Value,
)
from mapanare.types import TypeKind


def _is_integer_list(ty: MIRType) -> bool:
    args = ty.type_info.args
    return ty.kind == TypeKind.LIST and len(args) == 1 and args[0].kind == TypeKind.INT


def integer_sort_wrappers(module: MIRModule) -> set[str]:
    """The integer sort primitive and direct forwarders borrow and return fresh lists."""
    symbol = "__mn_sort_ints"
    declarations = [entry for entry in module.extern_fns if entry[2] == symbol]
    if len(declarations) != 1 or any(f.name == symbol for f in module.functions):
        return set()
    abi, namespace, _, params, result = declarations[0]
    if abi != "C" or namespace or len(params) != 1:
        return set()
    if not _is_integer_list(params[0]) or not _is_integer_list(result):
        return set()
    verified = {symbol}
    for fn in module.functions:
        if fn.is_async or len(fn.params) != 1 or len(fn.blocks) != 1:
            continue
        instructions = fn.blocks[0].instructions
        if len(instructions) != 2:
            continue
        call, ret = instructions
        if (
            isinstance(call, Call)
            and call.fn_name == symbol
            and len(call.args) == 1
            and call.args[0].name == "%" + fn.params[0].name
            and call.args[0].name != call.dest.name
            and isinstance(ret, Return)
            and ret.val is not None
            and ret.val.name == call.dest.name
            and all(
                _is_integer_list(t)
                for t in (
                    fn.params[0].ty,
                    call.args[0].ty,
                    call.dest.ty,
                    ret.val.ty,
                    fn.return_type,
                )
            )
        ):
            verified.add(fn.name)
    return verified


def owned_list_factories(functions: list[MIRFunction]) -> set[str]:
    """Find factories whose every returned list has a fresh allocation origin."""
    proven: set[str] = set()
    borrowers = {fn.name for fn in functions if function_borrows_arguments(fn)}
    changed = True
    while changed:
        changed = False
        for fn in functions:
            if fn.name in proven or fn.is_async or fn.return_type.kind != TypeKind.LIST:
                continue
            definitions: dict[str, list[object]] = {}
            returns: list[Value] = []
            unsafe = False
            for block in fn.blocks:
                for inst in block.instructions:
                    if not isinstance(
                        inst,
                        (
                            BinOp,
                            Branch,
                            Call,
                            Const,
                            Copy,
                            EnumTag,
                            IndexGet,
                            IndexSet,
                            Jump,
                            ListInit,
                            ListPush,
                            MapInit,
                            Move,
                            Phi,
                            Return,
                            StructInit,
                            Switch,
                            UnaryOp,
                        ),
                    ):
                        unsafe = True
                    dest = getattr(inst, "dest", None)
                    if isinstance(dest, Value):
                        definitions.setdefault(dest.name, []).append(inst)
                    if isinstance(inst, Return):
                        if inst.val is None:
                            unsafe = True
                        else:
                            returns.append(inst.val)
                    # Unknown list consumers may capture a local allocation.
                    if isinstance(inst, Call) and any(
                        a.ty.kind == TypeKind.LIST for a in inst.args
                    ):
                        if (
                            inst.fn_name not in ("len", "__mn_list_push")
                            and inst.fn_name not in borrowers
                        ):
                            unsafe = True

            parameters = {param.name for param in fn.params}

            def fresh(value: Value, visiting: frozenset[str] = frozenset()) -> bool:
                if len(visiting) >= 64 or value.name in visiting or value.name in parameters:
                    return False
                origins = definitions.get(value.name, [])
                if not origins:
                    return False
                visiting = visiting | {value.name}
                for origin in origins:
                    if isinstance(origin, ListInit):
                        continue
                    if isinstance(origin, Copy):
                        if not fresh(origin.src, visiting):
                            return False
                    elif isinstance(origin, ListPush):
                        # In-place push (dest == list_val) keeps the same
                        # allocation; a push into a different value must be
                        # traced like a copy.
                        if origin.list_val.name != value.name and not fresh(
                            origin.list_val, visiting
                        ):
                            return False
                    elif isinstance(origin, Phi):
                        if not origin.incoming or not all(
                            fresh(v, visiting) for _, v in origin.incoming
                        ):
                            return False
                    elif isinstance(origin, IndexGet):
                        # The emitter retains nested-list reads, so a read
                        # from a fresh outer list yields an owned handle.
                        if (
                            origin.obj.ty.kind != TypeKind.LIST
                            or origin.dest.ty.kind != TypeKind.LIST
                            or not fresh(origin.obj, visiting)
                        ):
                            return False
                    elif isinstance(origin, Call):
                        if origin.fn_name not in proven:
                            return False
                    else:
                        return False
                return True

            if not unsafe and returns and all(fresh(value) for value in returns):
                proven.add(fn.name)
                changed = True
    return proven
