"""Which functions sort an integer list into a new one."""

from mapanare.mir import Call, MIRModule, MIRType, Return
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
