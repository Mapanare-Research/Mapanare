"""Which matches may take the struct out of an ``Option`` or ``Result``.

``Some``, ``Ok`` and ``Err`` give what they wrap references of its own. A match
that is the only reader of a new container takes them. Any other match leaves
them in place and takes references of its own. ``owned_containers`` finds the
containers whose function has to release what no match took.
"""

from __future__ import annotations

from collections import defaultdict

from mapanare.mir import (
    BinOp,
    Call,
    Const,
    Copy,
    EnumInit,
    EnumPayload,
    EnumTag,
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


def _variant(inst: Instruction) -> str:
    """The variant that a payload read belongs to; ``x?`` reads Some or Ok."""
    if isinstance(inst, EnumPayload):
        return inst.variant
    assert isinstance(inst, Unwrap)
    return "Some" if inst.val.ty.kind == TypeKind.OPTION else "Ok"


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
        holders = [inst for _, inst in read[name] if not isinstance(inst, (EnumPayload, Unwrap))]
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


def moved_payloads(fn: MIRFunction, in_loop: set[str], fresh: set[str] | None) -> set[str]:
    """The match variables that take the struct out of their container.

    ``in_loop`` holds the blocks that can run more than once in a call, and
    ``fresh`` the functions from ``fresh_results``. Without ``fresh``, a match
    qualifies whatever made its container.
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
            if isinstance(inst, _WRAPS):
                return label
            if fresh is None and not isinstance(inst, Copy):
                return label
            if isinstance(inst, Call) and fresh is not None:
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

    def reaches(label: str, target: str) -> bool:
        """Whether ``target`` can run after ``label``, or is the same block."""
        seen = {label}
        pending = [label]
        while pending:
            for following in after.get(pending.pop(), ()):
                if following not in seen:
                    seen.add(following)
                    pending.append(following)
        return target in seen

    moved: set[str] = set()
    for name, uses in list(read.items()):
        payloads = [
            (label, inst) for label, inst in uses if isinstance(inst, (EnumPayload, Unwrap))
        ]
        returns = [label for label, inst in uses if isinstance(inst, Return)]
        if not payloads or len(payloads) + len(returns) != len(uses):
            continue
        start = maker(name)
        if start is None or len({_variant(inst) for _, inst in payloads}) != len(payloads):
            continue
        for label, inst in payloads:
            assert isinstance(inst, (EnumPayload, Unwrap))
            # Only another Result can take the box of an enum.
            takers = [taker for _, taker in read[inst.dest.name]]
            if inst.dest.ty.kind == TypeKind.ENUM and not (
                len(takers) == 1 and isinstance(takers[0], (WrapErr, WrapOk))
            ):
                continue
            if not repeats(label, start) and not any(reaches(label, end) for end in returns):
                moved.add(inst.dest.name)
    return moved


def sole_payloads(fn: MIRFunction, in_loop: set[str]) -> set[str]:
    """The match variables whose container has no other reader and is read once."""
    _, read = _places(fn)
    sole = moved_payloads(fn, in_loop, None)
    for uses in read.values():
        payloads = [inst for _, inst in uses if isinstance(inst, EnumPayload)]
        if len(payloads) == len(uses) == len({inst.variant for inst in payloads}):
            places = {label for label, _ in uses}
            sole |= {inst.dest.name for inst in payloads} if not places & in_loop else set()
    return sole


def owned_containers(
    fn: MIRFunction, in_loop: set[str], fresh: set[str], borrowed: dict[str, set[int]]
) -> dict[str, set[str]]:
    """The containers that ``fn`` makes and has to release.

    Maps every variable that can hold one to the instructions, named by their
    result, that make it. All variables that copies connect qualify together,
    or not at all. A variable that gets new ones in a loop is its own maker.
    ``borrowed`` tells which arguments a function only reads.
    """
    if fn.is_async:
        return {}
    made, read = _places(fn)
    group: dict[str, str] = {}

    def root(name: str) -> str:
        while group.setdefault(name, name) != name:
            name = group[name]
        return name

    bad = {param.name for param in fn.params} | {f"%{param.name}" for param in fn.params}
    for block in fn.blocks:
        for inst in block.instructions:
            for position, value in enumerate(operands(inst)):
                if value.ty.kind not in _CONTAINERS or value.name == "zeroinitializer":
                    continue
                root(value.name)
                if isinstance(inst, (Copy, Phi)):
                    group[root(value.name)] = root(inst.dest.name)
                elif isinstance(inst, Call):
                    reads = borrowed.get(inst.fn_name.lstrip("%"), set())
                    if any(
                        v.name == value.name and k not in reads for k, v in enumerate(inst.args)
                    ):
                        bad.add(value.name)
                elif not isinstance(inst, (*_WRAPS, EnumPayload, EnumTag, Move, Return, Unwrap)):
                    bad.add(value.name)
    makers: dict[str, set[str]] = defaultdict(set)
    looped: set[str] = set()
    for name, places in made.items():
        for label, inst in places:
            dest = inst.dest if isinstance(inst, (*_WRAPS, Call)) else getattr(inst, "dest", None)
            if not isinstance(dest, Value) or dest.ty.kind not in _CONTAINERS:
                continue
            if (
                isinstance(inst, (*_WRAPS, Unwrap))
                or (isinstance(inst, EnumPayload) and inst.enum_val.ty.kind in _CONTAINERS)
                or (isinstance(inst, Call) and inst.fn_name.lstrip("%") in fresh)
            ):
                makers[root(name)].add(name)
                if label in in_loop:
                    looped.add(root(name))
            elif not isinstance(inst, (Const, Copy, Phi, WrapNone)):
                bad.add(name)
    # A maker that runs again releases what it made before. A variable with
    # one definition cannot still hold that. One that is assigned again can, so
    # it takes over each container that it gets, if nothing else reads it.
    several = {name for name, places in made.items() if len(places) > 1 and name in group}
    skip = {root(name) for name in bad if name in group}
    takers: dict[str, set[str]] = defaultdict(set)
    for name in several:
        top = root(name)
        if top in looped and top not in skip:
            sources = [inst.src.name for _, inst in made[name] if isinstance(inst, Copy)]
            if (
                len(sources) == len(made[name])
                and all(len(read[src]) == len(made[src]) == 1 for src in sources)
                and not any(isinstance(inst, (Copy, Phi)) for _, inst in read[name])
            ):
                takers[top].add(name)
            else:
                skip.add(top)
    owned: dict[str, set[str]] = {}
    for name in [*group, *(name for names in makers.values() for name in names)]:
        top = root(name)
        if top not in skip and makers[top]:
            alone = top in takers
            owned[name] = {name} & (makers[top] | takers[top]) if alone else makers[top]
    return owned


def owned_enum_results(
    fn: MIRFunction,
    owned: dict[str, set[str]],
    moved: set[str],
    fresh: set[str],
    borrowed: dict[str, set[int]],
) -> set[str]:
    """The makers in ``owned`` whose Result also owns the box of its enum.

    A box has no reference count. So the Result has to be its only holder, and
    nothing may keep a part of the box without a copy. ``fresh`` holds the
    functions that return such a Result.
    """
    made, read = _places(fn)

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
                callee = inst.fn_name.lstrip("%")
                reads = borrowed.get(callee, set())
                if callee not in ("print", "len", "str") and any(
                    value.name == name and k not in reads for k, value in enumerate(inst.args)
                ):
                    return False
            elif isinstance(inst, Return):
                if inst.val is None or inst.val.ty.kind != TypeKind.STRING:
                    return False
            elif not isinstance(inst, (BinOp, InterpConcat)):
                return False
        return True

    def makes(inst: Instruction, seen: frozenset[str]) -> bool:
        """Whether ``inst`` makes a Result that alone holds its enum."""
        if isinstance(inst, Call):
            return inst.fn_name.lstrip("%") in fresh
        if not isinstance(inst, (WrapErr, WrapOk)):
            return False
        if inst.val.ty.kind != TypeKind.ENUM:
            return True
        name = inst.val.name
        if len(made[name]) != 1 or len(read[name]) != 1:
            return False
        source = made[name][0][1]
        if isinstance(source, EnumPayload) and name in moved:
            return holds(source.enum_val.name, seen)
        return isinstance(source, EnumInit)

    def holds(name: str, seen: frozenset[str] = frozenset()) -> bool:
        if name in seen:
            return True
        makers = owned.get(name, set())
        if not makers or name in makers and any(isinstance(i, Copy) for _, i in made[name]):
            return False
        group = [other for other, others in owned.items() if others == makers]
        return all(
            makes(inst, seen | set(group)) for maker in makers for _, inst in made[maker]
        ) and all(
            isinstance(inst, (Copy, EnumTag, Phi, Return))
            or isinstance(inst, EnumPayload)
            and (
                inst.dest.ty.kind != TypeKind.ENUM
                or inst.dest.name in moved
                or only_read(inst.dest.name)
            )
            or isinstance(inst, Unwrap)
            and inst.dest.ty.kind != TypeKind.ENUM
            for other in group
            for _, inst in read[other]
        )

    return {maker for name, makers in owned.items() if holds(name) for maker in makers}


def fresh_enum_results(
    functions: list[MIRFunction], fresh: set[str], borrowed: dict[str, set[int]]
) -> set[str]:
    """The functions in ``fresh`` whose Result alone holds the box of its enum."""
    checked = {
        fn.name.lstrip("%"): fn
        for fn in functions
        if fn.name.lstrip("%") in fresh and fn.return_type.kind == TypeKind.RESULT
    }
    plans: dict[str, tuple[dict[str, set[str]], set[str]]] = {}
    for name, fn in checked.items():
        in_loop = blocks_in_loops(fn)
        plans[name] = (
            owned_containers(fn, in_loop, fresh, borrowed),
            moved_payloads(fn, in_loop, fresh),
        )
    found = set(checked)
    while True:
        kept = set()
        for name in found:
            owned, moved = plans[name]
            makers = owned_enum_results(checked[name], owned, moved, found, borrowed)
            returned = {
                inst.val.name
                for block in checked[name].blocks
                for inst in block.instructions
                if isinstance(inst, Return) and inst.val is not None
            }
            if all(
                value == "zeroinitializer" or (owned.get(value) and owned[value] <= makers)
                for value in returned
            ):
                kept.add(name)
        if kept == found:
            return found
        found = kept


def blocks_in_loops(fn: MIRFunction) -> set[str]:
    """The blocks that can run more than once in a call."""
    after = {
        block.label: {label for inst in block.instructions for label in successors(inst)}
        for block in fn.blocks
    }
    looped = set()
    for start in after:
        seen: set[str] = set()
        pending = list(after[start])
        while pending and start not in seen:
            label = pending.pop()
            if label not in seen:
                seen.add(label)
                pending.extend(after.get(label, ()))
        if start in seen:
            looped.add(start)
    return looped
