"""Identify independent, unit-stride reductions before LLVM emission.

Only match a complete straight-line loop body with a single back edge.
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
    Jump,
    MIRFunction,
    Move,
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
