"""Lower complete, side-effect-checked integer loops at the LLVM entry edge.

The loop itself stays intact. A helper that cannot prove its bounds or
buffer ownership returns the original counter without touching the output.
Other MIR consumers continue to see only the source operations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeVar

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
from mapanare.vectorize import _int_list


@dataclass(frozen=True)
class Kernel:
    counter: Value
    source: Value
    output: Value
    first: Value
    second: Value
    # A blur carries its input byte offset. A merge carries no offset.
    offset: int | None = None


class _Mismatch(Exception):
    """An unrecognized shape leaves the original loop alone."""


def _need(condition: bool) -> None:
    if not condition:
        raise _Mismatch


_Op = TypeVar("_Op", bound=Instruction)


class _Pattern:
    """Consume each instruction in order, following and checking both branches."""

    def __init__(self, blocks: dict[str, BasicBlock]) -> None:
        self.blocks = blocks
        self.seen: set[str] = set()
        self.defs: set[Value] = set()
        self.ops: list[Instruction] = []
        self.pos = 0

    def enter(self, label: str) -> None:
        _need(self.pos == len(self.ops) and label in self.blocks and label not in self.seen)
        self.seen.add(label)
        self.ops = []
        for inst in self.blocks[label].instructions:
            if isinstance(inst, Phi) or isinstance(inst, Const) and inst.ty.kind == TypeKind.VOID:
                # Assignment expressions leave a result at a join. Its name
                # must not alias a live input, a local or an escaping value.
                _need(inst.dest not in self.defs)
                self.defs.add(inst.dest)
            elif not isinstance(inst, Move):
                # Move is static ownership information in the LLVM emitter.
                self.ops.append(inst)
        self.pos = 0

    def take(self, ty: type[_Op], *, update: Value | None = None) -> _Op:
        if self.pos == len(self.ops):
            raise _Mismatch
        op = self.ops[self.pos]
        if not isinstance(op, ty):
            raise _Mismatch
        self.pos += 1
        dest = getattr(op, "dest", None)
        if dest is not None:
            _need(dest == update if update is not None else dest not in self.defs)
            self.defs.add(dest)
        return op

    def jump(self) -> str:
        jump = self.take(Jump)
        _need(self.pos == len(self.ops))
        return jump.target

    def branch(self, cond: Value) -> tuple[str, str]:
        branch = self.take(Branch)
        _need(self.pos == len(self.ops) and branch.cond == cond and cond.ty.kind == TypeKind.BOOL)
        return branch.true_block, branch.false_block

    def literal(self, n: int) -> Value:
        op = self.take(Const)
        _need(op.dest.ty.kind == TypeKind.INT and type(op.value) is int and op.value == n)
        return op.dest

    def binary(self, op: BinOpKind, left: Value, right: Value) -> Value:
        expr = self.take(BinOp)
        _need(expr.op == op and expr.lhs == left and expr.rhs == right)
        ty = TypeKind.BOOL if op == BinOpKind.AND else TypeKind.INT
        _need(expr.lhs.ty.kind == ty and expr.rhs.ty.kind == ty)
        result = (
            TypeKind.BOOL
            if op in (BinOpKind.AND, BinOpKind.LE, BinOpKind.EQ, BinOpKind.GT, BinOpKind.LT)
            else TypeKind.INT
        )
        _need(expr.dest.ty.kind == result)
        return expr.dest

    def copy(self, source: Value, dest: Value | None = None) -> Value:
        op = self.take(Copy, update=dest)
        _need(op.src == source and op.dest.ty.kind == source.ty.kind)
        return op.dest

    def increment(self, counter: Value) -> None:
        value = self.binary(BinOpKind.ADD, counter, self.literal(1))
        self.copy(value, counter)

    def clamp(self, value: Value, limit: Value) -> None:
        yes, no = self.branch(self.binary(BinOpKind.GT, value, limit))
        self.enter(yes)
        self.copy(limit, value)
        self.join_else_empty(no)

    def join_else_empty(self, no: str) -> None:
        join = self.jump()
        self.enter(no)
        _need(self.jump() == join)
        self.enter(join)

    def read(self, index: Value) -> IndexGet:
        op = self.take(IndexGet)
        _need(op.index == index and op.dest.ty.kind == TypeKind.INT and _int_list(op.obj))
        return op

    def write(self, at: Value, val: Value) -> Value:
        op = self.take(IndexSet)
        _need(op.index == at and op.val == val and _int_list(op.obj))
        return op.obj

    def private(self, fn: MIRFunction, plan: Kernel, exit_label: str) -> None:
        from mapanare.mir_opt import _get_dest, _get_uses

        # Everything but the counter and output must be private to the loop.
        # In particular a Copy may assign to an outer variable, and is not
        # necessarily a source-level let binding.
        _need(exit_label not in self.seen)
        _need(plan.source != plan.output)
        _need(not self.defs.intersection((plan.source, plan.output, plan.first, plan.second)))
        internal = self.defs - {plan.counter}
        _need(all(v.name.lstrip("%") not in {p.name for p in fn.params} for v in internal))
        for bb in fn.blocks:
            if bb.label in self.seen:
                continue
            for inst in bb.instructions:
                _need(
                    _get_dest(inst) not in internal and not internal.intersection(_get_uses(inst))
                )


def _merge(p: _Pattern, head: str, base: Value) -> tuple[Kernel, str]:
    # For each pair of adjacent runs, clamp both boundaries to count.
    check = p.take(BinOp)
    count = check.rhs
    _need(check.op == BinOpKind.LT and check.lhs == base and count.ty.kind == TypeKind.INT)
    body, exit_label = p.branch(check.dest)
    p.enter(body)
    first = p.take(BinOp)
    width = first.rhs
    _need(first.op == BinOpKind.ADD and first.lhs == base and width.ty.kind == TypeKind.INT)
    split = p.copy(first.dest)
    p.clamp(split, count)
    span = p.binary(BinOpKind.MUL, width, p.literal(2))
    end = p.copy(p.binary(BinOpKind.ADD, base, span))
    p.clamp(end, count)
    left, right, cursor = p.copy(base), p.copy(split), p.copy(base)

    inner = p.jump()
    p.enter(inner)
    step, done = p.branch(p.binary(BinOpKind.LT, cursor, end))
    p.enter(step)
    choose = p.copy(p.binary(BinOpKind.EQ, right, end))
    have_right = p.binary(BinOpKind.LT, right, end)
    have_left = p.binary(BinOpKind.LT, left, split)
    yes, no = p.branch(p.binary(BinOpKind.AND, have_right, have_left))
    p.enter(yes)
    a, b = p.read(left), p.read(right)
    _need(a.obj == b.obj)
    p.copy(p.binary(BinOpKind.LE, a.dest, b.dest), choose)
    p.join_else_empty(no)

    take_left, take_right = p.branch(choose)
    p.enter(take_left)
    item = p.read(left)
    _need(item.obj == a.obj)
    dest = p.write(cursor, item.dest)
    p.increment(left)
    join = p.jump()
    p.enter(take_right)
    item = p.read(right)
    _need(item.obj == a.obj and p.write(cursor, item.dest) == dest)
    p.increment(right)
    _need(p.jump() == join)
    p.enter(join)
    p.increment(cursor)
    _need(p.jump() == inner)
    p.enter(done)
    p.copy(end, base)
    _need(p.jump() == head)
    return Kernel(base, a.obj, dest, count, width), exit_label


def _interior(p: _Pattern, index: Value) -> tuple[Value, str, str]:
    one = p.literal(1)
    stop = p.take(BinOp)
    _need(stop.op == BinOpKind.SUB and stop.rhs == one and stop.lhs.ty.kind == TypeKind.INT)
    yes, no = p.branch(p.binary(BinOpKind.LT, index, stop.dest))
    return stop.lhs, yes, no


def _blur(p: _Pattern, head: str, y: Value) -> tuple[Kernel, str]:
    height, body, exit_label = _interior(p, y)
    p.enter(body)
    x = p.copy(p.literal(1))
    inner = p.jump()
    p.enter(inner)
    width, step, done = _interior(p, x)
    p.enter(step)
    pos = p.binary(BinOpKind.ADD, p.binary(BinOpKind.MUL, y, width), x)
    offset = 0
    if p.pos < len(p.ops) and isinstance(p.ops[p.pos], Const):
        amount = p.take(Const)
        offset = amount.value
        _need(type(offset) is int and 0 <= offset < (1 << 63))
        pos = p.binary(BinOpKind.ADD, pos, amount.dest)
    center = p.copy(pos)
    # MIR simplification can turn an explicit + 0 or - 0 into a Copy.
    if offset == 0 and p.pos < len(p.ops) and isinstance(p.ops[p.pos], Copy):
        center = p.copy(center)
    # Verify all nine reads and their exact order. The byte offset of
    # the source center must cancel in the destination index.
    source = None
    rows: list[Value] = []
    for vertical in (BinOpKind.SUB, None, BinOpKind.ADD):
        row = None
        for horizontal in (BinOpKind.SUB, None, BinOpKind.ADD):
            at = p.binary(vertical, center, width) if vertical else center
            if horizontal:
                at = p.binary(horizontal, at, p.literal(1))
            call = p.take(Call)
            _need(call.fn_name == "byte_at" and len(call.args) == 2 and call.args[1] == at)
            if source is None:
                source = call.args[0]
            _need(source == call.args[0] and source.ty.kind == TypeKind.STRING)
            _need(call.dest.ty.kind == TypeKind.INT)
            row = p.binary(BinOpKind.ADD, row, call.dest) if row else call.dest
        if row is None:
            raise _Mismatch
        rows.append(p.copy(row))
    total = p.binary(BinOpKind.ADD, p.binary(BinOpKind.ADD, rows[0], rows[1]), rows[2])
    avg = p.binary(BinOpKind.DIV, total, p.literal(9))
    target = center
    if p.pos < len(p.ops) and isinstance(p.ops[p.pos], Const):
        target = p.binary(BinOpKind.SUB, center, p.literal(offset))
    elif offset:
        raise _Mismatch
    elif p.pos < len(p.ops) and isinstance(p.ops[p.pos], Copy):
        target = p.copy(center)
    out = p.write(target, avg)
    p.increment(x)
    _need(p.jump() == inner)
    p.enter(done)
    p.increment(y)
    _need(p.jump() == head)
    if source is None:
        raise _Mismatch
    return Kernel(y, source, out, width, height, offset), exit_label


def kernel_plan(fn: MIRFunction, current: str, jump: Jump) -> Kernel | None:
    """Match the initial edge only, never an iteration or a back edge."""
    if fn.is_async or not jump.target.startswith("while_header"):
        return None
    blocks = fn.block_map()
    pre = blocks.get(current)
    if pre is None or len(pre.instructions) < 3:
        return None
    start, copy, end = pre.instructions[-3:]
    if not isinstance(start, Const) or not isinstance(copy, Copy) or end is not jump:
        return None
    index = copy.dest
    if (
        copy.src != start.dest
        or type(start.value) is not int
        or start.value not in (0, 1)
        or start.dest.ty.kind != TypeKind.INT
        or index.ty.kind != TypeKind.INT
    ):
        return None
    try:
        p = _Pattern(blocks)
        p.defs.add(index)
        p.enter(jump.target)
        match = _merge if start.value == 0 else _blur
        plan, exit_label = match(p, jump.target, index)
        _need(current not in p.seen)
        p.private(fn, plan, exit_label)
        return plan
    except _Mismatch:
        return None
