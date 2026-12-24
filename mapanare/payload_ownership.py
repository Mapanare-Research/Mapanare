"""Who releases the contents of an ``Option`` or ``Result``.

``Some``, ``Ok`` and ``Err`` give what they wrap references of its own. The
variable that a container is made for owns them until the function ends or the
variable gets another container. A parameter stays with the caller, and a
result belongs to it.

Every other variable that gets the container takes references of its own. Two
things avoid that: a variable or a match that is the only reader of a container
takes the contents over, and a variable set once from another is only a second
name for it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from mapanare.mir import (
    BinOp,
    Call,
    ClosureCall,
    Const,
    Copy,
    EnumInit,
    EnumPayload,
    EnumTag,
    FieldGet,
    IndexGet,
    Instruction,
    InterpConcat,
    MIRFunction,
    Move,
    Phi,
    Return,
    Unwrap,
    Value,
    WrapErr,
    WrapNone,
    WrapOk,
    WrapSome,
    operands,
    successors,
)
from mapanare.types import TypeKind

_CONTAINERS = (TypeKind.OPTION, TypeKind.RESULT)
_WRAPS = (WrapErr, WrapOk, WrapSome)
_EMPTY = "zeroinitializer"  # what a path that returns nothing gives

Places = dict[str, list[tuple[str, Instruction]]]


def _places(fn: MIRFunction) -> tuple[Places, Places]:
    """Where each value is made, and where it is read other than for its tag."""
    made: Places = defaultdict(list)
    read: Places = defaultdict(list)
    for block in fn.blocks:
        for inst in block.instructions:
            dest = getattr(inst, "dest", None)
            if isinstance(dest, Value):
                made[dest.name].append((block.label, inst))
            if not isinstance(inst, (EnumTag, Move)):
                for value in operands(inst):
                    read[value.name].append((block.label, inst))
    return made, read


class _Flow:
    """Which blocks can run after which."""

    def __init__(self, fn: MIRFunction) -> None:
        self.after = {
            block.label: {label for inst in block.instructions for label in successors(inst)}
            for block in fn.blocks
        }

    def reaches(self, start: str, target: str, without: str | None = None) -> bool:
        """Whether ``target`` can run after ``start``, and not through ``without``."""
        seen: set[str] = set()
        pending = [start]
        while pending:
            for label in self.after.get(pending.pop(), ()):
                if label == target:
                    return True
                if label != without and label not in seen:
                    seen.add(label)
                    pending.append(label)
        return False

    def repeats(self, label: str, maker: str) -> bool:
        """Whether block ``label`` can run twice for one run of block ``maker``."""
        return label != maker and self.reaches(label, label, without=maker)


def repeated_copies(fn: MIRFunction) -> set[str]:
    """The lists that a Copy in a loop reads again in a later pass."""
    if not any(
        isinstance(inst, Copy) and inst.src.ty.kind == TypeKind.LIST
        for block in fn.blocks
        for inst in block.instructions
    ):
        return set()
    made, read = _places(fn)
    flow = _Flow(fn)
    return {
        name
        for name, uses in read.items()
        for label, inst in uses
        if isinstance(inst, Copy)
        and any(flow.repeats(label, maker) for maker, _ in made[name] or [("", inst)])
    }


def container_functions(functions: list[MIRFunction]) -> set[str]:
    """The functions that give their caller an ``Option`` or ``Result`` to release."""
    return {
        fn.name.lstrip("%")
        for fn in functions
        if fn.blocks and not fn.is_async and fn.return_type.kind in _CONTAINERS
    }


def _variant(inst: Instruction) -> str:
    """The variant that a payload read belongs to; ``x?`` reads Some or Ok."""
    if isinstance(inst, EnumPayload):
        return inst.variant
    assert isinstance(inst, Unwrap)
    return "Some" if inst.val.ty.kind == TypeKind.OPTION else "Ok"


def _source(name: str, made: Places, read: Places, given: set[str]) -> str | None:
    """The block that makes the container ``name``, if only this name can reach it.

    ``given`` holds the functions from ``container_functions``.
    """
    while len(made[name]) == 1:
        label, inst = made[name][0]
        if isinstance(inst, _WRAPS):
            return label
        if isinstance(inst, Call):
            return label if inst.fn_name.lstrip("%") in given else None
        if not isinstance(inst, Copy) or len(read[inst.src.name]) != 1:
            return None
        name = inst.src.name
        if [where for where, _ in made[name]] != [label]:
            return None
    return None


def moved_payloads(fn: MIRFunction, given: set[str]) -> set[str]:
    """The match variables that take the contents out of their container."""
    if not any(
        isinstance(inst, (EnumPayload, Unwrap))
        for block in fn.blocks
        for inst in block.instructions
    ):
        return set()
    made, read = _places(fn)
    flow = _Flow(fn)
    moved: set[str] = set()
    for name, uses in list(read.items()):
        payloads = [
            (label, inst) for label, inst in uses if isinstance(inst, (EnumPayload, Unwrap))
        ]
        returns = [label for label, inst in uses if isinstance(inst, Return)]
        if not payloads or len(payloads) + len(returns) != len(uses):
            continue
        maker = _source(name, made, read, given)
        if maker is None or len({_variant(inst) for _, inst in payloads}) != len(payloads):
            continue
        for label, inst in payloads:
            assert isinstance(inst, (EnumPayload, Unwrap))
            # Only one other Result can take the box of an enum.
            if inst.dest.ty.kind == TypeKind.ENUM:
                takers = read[inst.dest.name]
                if len(takers) != 1 or not isinstance(takers[0][1], (WrapErr, WrapOk)):
                    continue
                if flow.repeats(takers[0][0], label):
                    continue
            if not flow.repeats(label, maker) and not any(
                label == end or flow.reaches(label, end) for end in returns
            ):
                moved.add(inst.dest.name)
    return moved


@dataclass
class Containers:
    """The containers that a function has to release."""

    owner: dict[str, str]
    """The variable that owns what each variable holds, which can be itself."""
    changing: set[str]
    """The owners that can get another container."""
    taken: set[str]
    """The variables whose only reader, a Copy, takes over what they own."""


def owned_containers(fn: MIRFunction, given: set[str], borrowed: dict[str, set[int]]) -> Containers:
    """Find an owner for each container of ``fn``.

    A container without one is never released, because something that does not
    release it holds it too. ``borrowed`` tells which arguments a function only
    reads.
    """
    dests = (getattr(inst, "dest", None) for block in fn.blocks for inst in block.instructions)
    names = {dest.name for dest in dests if isinstance(dest, Value) and dest.ty.kind in _CONTAINERS}
    if fn.is_async or not names:
        return Containers({}, set(), set())
    made, read = _places(fn)
    params = {name for param in fn.params for name in (param.name, f"%{param.name}")}
    changing = {
        name
        for name, places in made.items()
        if len(places) > 1 or any(isinstance(inst, Phi) for _, inst in places)
    }
    makers = (*_WRAPS, ClosureCall, Const, EnumPayload, FieldGet, IndexGet, Phi, Unwrap, WrapNone)
    owner: dict[str, str | None] = {}

    def find(name: str) -> str | None:
        if name in owner:
            return owner[name]
        owner[name] = None  # a cycle has no maker
        if made[name] and all(
            isinstance(inst, (*makers, Copy))
            or isinstance(inst, Call)
            and inst.fn_name.lstrip("%") in given
            for _, inst in made[name]
        ):
            inst = made[name][0][1]
            source = inst.src.name if isinstance(inst, Copy) and name not in changing else None
            # A second name for a container that cannot change, or an owner.
            alias = source is not None and source not in changing and source not in params
            owner[name] = (find(source) if source and alias else None) or name
        return owner[name]

    for name in sorted(names):
        find(name)
    kept_elsewhere: set[str | None] = {None}
    for block in fn.blocks:
        for inst in block.instructions:
            for value in operands(inst):
                if value.name not in names:
                    continue
                if isinstance(inst, (Call, ClosureCall)):
                    callee = inst.fn_name if isinstance(inst, Call) else "<closure>"
                    reads = borrowed.get(callee.lstrip("%"), set())
                    safe = all(k in reads for k, v in enumerate(inst.args) if v.name == value.name)
                    safe = safe and not (
                        isinstance(inst, ClosureCall) and inst.closure.name == value.name
                    )
                else:
                    safe = isinstance(
                        inst, (*_WRAPS, Copy, EnumPayload, EnumTag, Move, Phi, Return, Unwrap)
                    )
                if not safe:
                    kept_elsewhere.add(owner[value.name])
    owned = {name: top for name, top in owner.items() if top is not None}
    owned = {name: top for name, top in owned.items() if top not in kept_elsewhere}
    flow = _Flow(fn)
    taken: set[str] = set()
    for name in owned:
        for label, inst in made[name] if owned[name] == name else ():
            if isinstance(inst, Copy) and inst.src.name in owned and len(read[inst.src.name]) == 1:
                maker = _source(inst.src.name, made, read, given)
                if maker is not None and not flow.repeats(label, maker):
                    taken.add(inst.src.name)
    return Containers(owned, changing & set(owned), taken)


def owned_enum_results(
    fn: MIRFunction,
    plan: Containers,
    moved: set[str],
    fresh: set[str],
    borrowed: dict[str, set[int]],
) -> set[str]:
    """The owners in ``plan`` whose Result also owns the box of its enum.

    A box has no reference count. So the Result has to be its only holder, and
    nothing may keep a part of the box without a copy. ``fresh`` holds the
    functions that return such a Result.
    """
    if not plan.owner:
        return set()
    made, read = _places(fn)
    flow = _Flow(fn)
    names: dict[str, list[str]] = defaultdict(list)
    for name, top in plan.owner.items():
        names[top].append(name)

    def only_reads(call: Call, name: str) -> bool:
        callee = call.fn_name.lstrip("%")
        reads = borrowed.get(callee, set())
        return callee in ("print", "len", "str") or all(
            k in reads for k, value in enumerate(call.args) if value.name == name
        )

    def only_read(name: str) -> bool:
        """Whether no reader of an enum, or of a String in it, can keep it."""
        for _, inst in read[name]:
            if isinstance(inst, Copy):
                if len(made[inst.dest.name]) != 1 or not only_read(inst.dest.name):
                    return False
            elif isinstance(inst, EnumPayload):
                kind = inst.dest.ty.kind
                if kind == TypeKind.STRING:
                    if len(made[inst.dest.name]) != 1 or not only_read(inst.dest.name):
                        return False
                elif kind not in (TypeKind.INT, TypeKind.FLOAT, TypeKind.BOOL, TypeKind.CHAR):
                    return False
            elif isinstance(inst, Call):
                if not only_reads(inst, name):
                    return False
            elif isinstance(inst, Return):
                if inst.val is None or inst.val.ty.kind != TypeKind.STRING:
                    return False
            elif not isinstance(inst, (BinOp, InterpConcat)):
                return False
        return True

    def makes(inst: Instruction) -> bool:
        """Whether ``inst`` gives its variable a Result that alone holds its enum."""
        if isinstance(inst, (Const, WrapNone)):
            return True
        if isinstance(inst, Call):
            return inst.fn_name.lstrip("%") in fresh
        if isinstance(inst, Copy):
            return inst.src.name in plan.taken and plan.owner[inst.src.name] in kept
        if not isinstance(inst, (WrapErr, WrapOk)):
            return False
        if inst.val.ty.kind != TypeKind.ENUM:
            return True
        name = inst.val.name
        if len(made[name]) != 1 or len(read[name]) != 1:
            return False
        maker, source = made[name][0]
        if flow.repeats(read[name][0][0], maker):
            return False
        if isinstance(source, EnumPayload) and name in moved:
            return plan.owner.get(source.enum_val.name) in kept
        return isinstance(source, EnumInit)

    def lends(inst: Instruction, name: str) -> bool:
        """Whether ``inst`` leaves the enum in the Result ``name``, or takes both."""
        if isinstance(inst, Copy):
            taker = plan.owner.get(inst.dest.name)
            return taker in kept if name in plan.taken else taker == plan.owner[name]
        if isinstance(inst, Call):
            return only_reads(inst, name)
        if isinstance(inst, (EnumPayload, Unwrap)):
            if inst.dest.ty.kind != TypeKind.ENUM or inst.dest.name in moved:
                return True
            # Another Result in the same variable would release what is read here.
            return plan.owner[name] not in plan.changing and only_read(inst.dest.name)
        return isinstance(inst, Return)

    # Handing a Result over needs an owner on both sides, so losing one can
    # rule out others.
    kept = set(names)
    while True:
        still = {
            top
            for top in kept
            if all(makes(inst) for _, inst in made[top])
            and all(lends(inst, name) for name in names[top] for _, inst in read[name])
        }
        if still == kept:
            return kept
        kept = still


def fresh_enum_results(
    functions: list[MIRFunction], given: set[str], borrowed: dict[str, set[int]]
) -> set[str]:
    """The functions in ``given`` whose Result alone holds the box of its enum."""
    checked = {
        fn.name.lstrip("%"): fn
        for fn in functions
        if fn.name.lstrip("%") in given and fn.return_type.kind == TypeKind.RESULT
    }
    plans = {
        name: (owned_containers(fn, given, borrowed), moved_payloads(fn, given))
        for name, fn in checked.items()
    }
    found = set(checked)
    while True:
        kept = set()
        for name, fn in checked.items():
            plan, moved = plans[name]
            if name not in found:
                continue
            makers = owned_enum_results(fn, plan, moved, found, borrowed)
            if all(
                inst.val is not None
                and (inst.val.name == _EMPTY or plan.owner.get(inst.val.name) in makers)
                for block in fn.blocks
                for inst in block.instructions
                if isinstance(inst, Return)
            ):
                kept.add(name)
        if kept == found:
            return found
        found = kept
