"""Identify independent, unit-stride loops before LLVM emission.

Only match a complete loop body with a single back edge.
Emit a guarded prefix on the entry edge and leave the scalar loop intact.
"""

from __future__ import annotations

from dataclasses import dataclass

from mapanare.mir import (
    BasicBlock,
    BinOp,
    BinOpKind,
    Branch,
    Call,
    Const,
    Copy,
    IndexGet,
    IndexSet,
    Instruction,
    Jump,
    MIRFunction,
    Move,
    Phi,
    Value,
)
from mapanare.types import TypeKind


@dataclass(frozen=True)
class Reduction:
    runtime: str
    source: Value
    result: Value
    index: Value
    limit: Value | None  # None denotes the length of the input.


def _int_list(value: Value) -> bool:
    args = value.ty.type_info.args
    return value.ty.kind == TypeKind.LIST and len(args) == 1 and args[0].kind == TypeKind.INT


def _local_key(fn: MIRFunction, body: BasicBlock, key: Value) -> bool:
    # Both a local let and an assignment to an outer variable become Copy.
    # Skipping the body must not lose an observable final key assignment.
    from mapanare.mir_opt import _get_dest, _get_uses

    if any(key.name in (p.name, "%" + p.name) for p in fn.params):
        return False
    for block in fn.blocks:
        if block is body:
            continue
        for inst in block.instructions:
            dest = _get_dest(inst)
            if dest is not None and dest.name == key.name:
                return False
            if any(value.name == key.name for value in _get_uses(inst)):
                return False
    return True


def _match(fn: MIRFunction, header: BasicBlock, body: BasicBlock) -> Reduction | None:
    head = header.instructions
    if len(head) not in (2, 3):
        return None
    test, branch = head[-2:]
    if (
        not isinstance(test, BinOp)
        or test.op != BinOpKind.LT
        or not isinstance(branch, Branch)
        or branch.cond.name != test.dest.name
        or branch.true_block != body.label
        or branch.false_block in (body.label, header.label)
    ):
        return None
    index = test.lhs
    if index.ty.kind != TypeKind.INT or test.rhs.ty.kind != TypeKind.INT:
        return None
    ops = [i for i in body.instructions if not isinstance(i, Move)]
    if len(ops) not in (7, 10):
        return None
    one, inc, write, jump = ops[-4:]
    if not (
        isinstance(one, Const)
        and one.ty.kind == TypeKind.INT
        and one.value == 1
        and isinstance(inc, BinOp)
        and inc.op == BinOpKind.ADD
        and inc.lhs.name == index.name
        and inc.rhs.name == one.dest.name
        and isinstance(write, Copy)
        and write.src.name == inc.dest.name
        and write.dest.name == index.name
        and isinstance(jump, Jump)
        and jump.target == header.label
    ):
        return None

    read = ops[0]
    if isinstance(read, Call) and read.fn_name == "byte_at" and len(read.args) == 2:
        source, offset = read.args
        if source.ty.kind != TypeKind.STRING:
            return None
        runtime = "__mn_vec_sum_u8"
    elif isinstance(read, IndexGet) and _int_list(read.obj):
        source, offset = read.obj, read.index
        runtime = "__mn_vec_sum_i64"
    else:
        return None
    if offset.name != index.name or read.dest.ty.kind != TypeKind.INT:
        return None

    if len(ops) == 7:
        add, store = ops[1:3]
        if not (
            isinstance(add, BinOp)
            and add.op == BinOpKind.ADD
            and add.rhs.name == read.dest.name
            and isinstance(store, Copy)
            and store.src.name == add.dest.name
            and store.dest.name == add.lhs.name
            and store.dest.ty.kind == TypeKind.INT
        ):
            return None
        result = store.dest
    else:
        key, get, unit, plus, put = ops[1:6]
        if not (
            isinstance(read, Call)
            and isinstance(key, Copy)
            and key.src.name == read.dest.name
            and key.dest.name not in (index.name, test.rhs.name)
            and isinstance(get, IndexGet)
            and get.index.name == key.dest.name
            and _int_list(get.obj)
            and isinstance(unit, Const)
            and unit.ty.kind == TypeKind.INT
            and unit.value == 1
            and isinstance(plus, BinOp)
            and plus.op == BinOpKind.ADD
            and plus.lhs.name == get.dest.name
            and plus.rhs.name == unit.dest.name
            and isinstance(put, IndexSet)
            and put.obj.name == get.obj.name
            and put.index.name == key.dest.name
            and put.val.name == plus.dest.name
            and _local_key(fn, body, key.dest)
        ):
            return None
        result = get.obj
        runtime = "__mn_vec_hist_u8"

    limit: Value | None = test.rhs
    if len(head) == 3:
        length = head[0]
        if not (
            isinstance(length, Call)
            and length.fn_name == "len"
            and length.dest.name == test.rhs.name
            and len(length.args) == 1
            and length.args[0].name == source.name
        ):
            return None
        limit = None
    if len({index.name, test.rhs.name, source.name, result.name}) != 4:
        return None
    return Reduction(runtime, source, result, index, limit)


def reduction_prefixes(fn: MIRFunction) -> dict[str, Reduction]:
    """Map preheader labels to reductions. Reject side entries and ambiguous loops."""
    if fn.is_async or not any(bb.label.startswith("while_header") for bb in fn.blocks):
        return {}
    blocks = fn.block_map()
    matches: dict[str, Reduction] = {}
    for bb in fn.blocks:
        jump = bb.terminator
        if not isinstance(jump, Jump) or not jump.target.startswith("while_header"):
            continue
        header = blocks.get(jump.target)
        if header is None or not isinstance(header.terminator, Branch):
            continue
        body = blocks.get(header.terminator.true_block)
        if body is None or bb is body or bb is header:
            continue
        match = _match(fn, header, body)
        if match is not None:
            matches[bb.label] = match
    return matches


def search_plan(fn: MIRFunction, iterator: Call) -> tuple[Value, Value, Value, Value, bool] | None:
    """Match an entire for-range containing a lower-bound search per query.

    Return keys, queries, output, key count and whether queries start at
    that count. The iterator must be private and freshly created. Require
    the exact comparison and updates even on unsorted inputs.
    """
    if fn.is_async or iterator.fn_name != "__mn_range" or len(iterator.args) != 2:
        return None
    blocks = fn.block_map()
    pre = next(
        (b for b in fn.blocks if len(b.instructions) >= 3 and b.instructions[-2] is iterator),
        None,
    )
    if pre is None:
        return None
    start, end = iterator.args
    match pre.instructions[-3:]:
        case [Const(dest=zero, value=0), _, Jump(target=header)] if zero == start:
            pass
        case _:
            return None

    def ops(label: str) -> list[Instruction]:
        block = blocks.get(label)
        if block is None:
            return []
        return [inst for inst in block.instructions if not isinstance(inst, Move)]

    match ops(header):
        case [
            Call(dest=test, fn_name="__iter_has_next", args=[it]),
            Branch(cond=cond, true_block=body, false_block=exit_label),
        ] if (
            it == iterator.dest and test == cond
        ):
            pass
        case _:
            return None
    setup = ops(body)
    match setup:
        case [
            Call(dest=index, fn_name="__iter_next", args=[it]),
            *offset,
            IndexGet(obj=queries, index=query_at, dest=read),
            Copy(dest=target, src=query),
            Const(dest=init, value=0),
            Copy(dest=low, src=initial),
            Copy(dest=high, src=size),
            Jump(target=check),
        ] if (
            it == iterator.dest and query == read and initial == init
        ):
            pass
        case _:
            return None
    if offset:
        match offset:
            case [BinOp(op=BinOpKind.ADD, lhs=base, rhs=idx, dest=pos)] if (
                base == size and idx == index and pos == query_at
            ):
                pass
            case _:
                return None
    elif query_at != index:
        return None
    match ops(check):
        case [
            BinOp(op=BinOpKind.LT, lhs=lo, rhs=hi, dest=more),
            Branch(cond=active, true_block=step, false_block=save),
        ] if (
            lo == low and hi == high and more == active
        ):
            pass
        case _:
            return None
    match ops(step):
        case [
            BinOp(op=BinOpKind.SUB, lhs=upper, rhs=lower, dest=span),
            Const(dest=two, value=2),
            BinOp(op=BinOpKind.DIV, lhs=width, rhs=divisor, dest=half),
            BinOp(op=BinOpKind.ADD, lhs=origin, rhs=delta, dest=middle),
            Copy(dest=pivot, src=mid),
            IndexGet(obj=keys, index=at, dest=key),
            BinOp(op=BinOpKind.LT, lhs=item, rhs=needle, dest=less),
            Branch(cond=take_right, true_block=yes, false_block=no),
        ] if (upper, lower, width, divisor, origin, delta) == (
            high,
            low,
            span,
            two,
            low,
            half,
        ) and (
            mid,
            at,
            item,
            needle,
            take_right,
        ) == (
            middle,
            pivot,
            key,
            target,
            less,
        ):
            pass
        case _:
            return None
    match ops(yes), ops(no):
        case [
            Const(dest=one, value=1),
            BinOp(op=BinOpKind.ADD, lhs=base, rhs=inc, dest=after),
            Copy(dest=left, src=next_pos),
            Jump(target=join),
        ], [Copy(dest=right, src=stop), Jump(target=other)] if (
            base,
            inc,
            left,
            next_pos,
            right,
            stop,
            other,
        ) == (
            pivot,
            one,
            low,
            after,
            high,
            pivot,
            join,
        ):
            pass
        case _:
            return None
    match ops(join):
        case [Jump(target=back)] | [Phi(), Jump(target=back)] if back == check:
            pass
        case _:
            return None
    match ops(save):
        case [IndexSet(obj=out, index=slot, val=answer), Jump(target=top)] if (
            slot == index and answer == low and top == header
        ):
            pass
        case _:
            return None

    # Reject aliases through shared variable names, including shadowing and
    # assignments to the loop invariants. The runtime also checks buffers.
    labels = {header, body, check, step, save, yes, no, join}
    if len(labels) != 8 or exit_label in labels or pre.label in labels:
        return None
    if not all(_int_list(v) for v in (keys, queries, out)) or out in (keys, queries):
        return None
    integers = (
        start,
        end,
        index,
        size,
        low,
        high,
        target,
        pivot,
        query_at,
        read,
        init,
        zero,
        span,
        two,
        half,
        middle,
        key,
        one,
        after,
        left,
        right,
    )
    if any(v.ty.kind != TypeKind.INT for v in integers):
        return None
    if len({index, low, high, pivot, target}) != 5:
        return None
    fixed = {keys, queries, out, size, iterator.dest}
    if any(getattr(inst, "dest", None) in fixed for label in labels for inst in ops(label)):
        return None
    return keys, queries, out, size, bool(offset)
