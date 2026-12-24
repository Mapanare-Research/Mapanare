"""Which matches may take the struct out of an ``Option`` or ``Result``.

``Some``, ``Ok`` and ``Err`` give the struct they wrap references of its own.
Nothing releases those when the container goes away, so a match that is the only
reader of a new container takes them. Any other match leaves them in place and
takes references of its own.
"""

from __future__ import annotations

from collections import defaultdict

from mapanare.mir import (
    Call,
    Const,
    Copy,
    EnumPayload,
    EnumTag,
    Instruction,
    MIRFunction,
    Move,
    Phi,
    Return,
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


def _returns_fresh(fn: MIRFunction, fresh: set[str]) -> bool:
    """Whether every container that ``fn`` returns is new and held by nothing else."""
    made, read = _places(fn)
    returned = {
        value.name
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, Return)
        for value in operands(inst)
    }
    seen = set(returned)
    pending = list(returned)
    while pending:
        name = pending.pop()
        if name == "zeroinitializer":
            continue  # a path that returns nothing holds nothing
        # A match only reads the container, because the return needs it too.
        holders = [inst for _, inst in read[name] if not isinstance(inst, EnumPayload)]
        if not made[name] or (
            any(not isinstance(inst, Return) for inst in holders)
            if name in returned
            else len(holders) != 1
        ):
            return False
        for _, inst in made[name]:
            if isinstance(inst, (Copy, Phi)):
                sources = {value.name for value in operands(inst)}
                if sources & seen:
                    return False
                seen |= sources
                pending.extend(sources)
            elif isinstance(inst, Call):
                if inst.fn_name.lstrip("%") not in fresh:
                    return False
            elif isinstance(inst, EnumPayload):
                # The return copies an Option that was read out of an enum.
                if name not in returned or inst.dest.ty.kind != TypeKind.OPTION:
                    return False
            elif not isinstance(inst, (Const, WrapErr, WrapNone, WrapOk, WrapSome)):
                return False
    return bool(returned)


def fresh_results(functions: list[MIRFunction]) -> set[str]:
    """The functions whose ``Option`` or ``Result`` belongs to the caller alone."""
    checked = {
        fn.name.lstrip("%"): fn
        for fn in functions
        if fn.blocks and not fn.is_async and fn.return_type.kind in _CONTAINERS
    }
    fresh = set(checked)
    while True:
        kept = {name for name in fresh if _returns_fresh(checked[name], fresh)}
        if kept == fresh:
            return fresh
        fresh = kept


def moved_payloads(fn: MIRFunction, in_loop: set[str], fresh: set[str]) -> set[str]:
    """The match variables that take the struct out of their container.

    ``in_loop`` holds the blocks that can run more than once in a call, and
    ``fresh`` the functions from ``fresh_results``.
    """
    made, read = _places(fn)
    after = {
        block.label: {label for inst in block.instructions for label in successors(inst)}
        for block in fn.blocks
    }

    def maker(name: str) -> str | None:
        """The block that makes the container ``name``, if it is a new one."""
        while len(made[name]) == 1:
            label, inst = made[name][0]
            if isinstance(inst, (WrapErr, WrapOk, WrapSome)):
                return label
            if isinstance(inst, Call):
                return label if inst.fn_name.lstrip("%") in fresh else None
            if not isinstance(inst, Copy) or len(read[inst.src.name]) != 1:
                return None
            name = inst.src.name
            if [where for where, _ in made[name]] != [label]:
                return None
        return None

    def repeats(label: str, start: str) -> bool:
        """Whether block ``label`` can run twice without ``start`` in between."""
        if label == start or label not in in_loop:
            return False
        seen: set[str] = set()
        pending = [label]
        while pending:
            for target in after.get(pending.pop(), ()):
                if target == label:
                    return True
                if target != start and target not in seen:
                    seen.add(target)
                    pending.append(target)
        return False

    moved: set[str] = set()
    for name, uses in list(read.items()):
        payloads = [(label, inst) for label, inst in uses if isinstance(inst, EnumPayload)]
        if not payloads or len(payloads) != len(uses):
            continue
        start = maker(name)
        if start is None or len({inst.variant for _, inst in payloads}) != len(payloads):
            continue
        moved |= {inst.dest.name for label, inst in payloads if not repeats(label, start)}
    return moved
