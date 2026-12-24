"""Element writes through a list parameter reach the caller (SPEC section 4.5).

Assigning an element of a list parameter, or of a list reached through one,
changes the caller's list. A function that also grows, reassigns or sets a
field of the parameter works on its own copy from the start instead. This is
the rule of find_param_writes and pass_storage in self/ownership.mn.

``settle_parameter_writes`` makes the rule explicit in MIR, so that neither the
optimizer nor a backend has to know it:

- A written parameter is marked ``by_ref``: it names the caller's storage.
- A call lists the arguments it passes by address in ``writes``. Each of them
  is a variable, or a part of one that is read in front of the call and stored
  back after it.
- Everything else that was read from such a variable and is still in use takes
  a share of its own (``Copy.share``).
- A parameter that the function changes for itself is copied on entry.

Two arguments of one call can be parts of the same variable. Different fields
and elements each reach the caller. Writes through one parameter are never seen
through another, so of two arguments that share storage the outer or first one
gets it, and the other works on a copy.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from mapanare.mir import (
    BasicBlock,
    Call,
    ClosureCall,
    ClosureCreate,
    Const,
    Copy,
    FieldGet,
    FieldSet,
    IndexGet,
    IndexSet,
    Instruction,
    ListInit,
    ListPush,
    MIRFunction,
    MIRModule,
    MIRType,
    Phi,
    StructInit,
    Value,
    operands,
)
from mapanare.types import TypeKind

BY_REF = "by_ref"

# Instructions whose result holds a reference of its own.
_OWNING = (Call, Copy, ListInit, ListPush, StructInit)


def holds_list(ty: MIRType, structs: dict[str, list[tuple[str, MIRType]]]) -> bool:
    """Whether a value of type ``ty`` is a list or a struct with one inside."""

    def visit(ty: MIRType, seen: frozenset[str]) -> bool:
        if ty.kind == TypeKind.LIST:
            return True
        name = ty.type_info.name
        if ty.kind != TypeKind.STRUCT or name in seen:
            return False
        return any(visit(part, seen | {name}) for _, part in structs.get(name, ()))

    return visit(ty, frozenset())


@dataclass
class _Place:
    """Where a value was read from: a variable and the reads that lead there."""

    root: Value
    steps: list[FieldGet | IndexGet]
    in_map: bool = False

    @property
    def indexed(self) -> bool:
        return any(isinstance(step, IndexGet) for step in self.steps)


@dataclass
class _Function:
    """A function's definitions, and what it does with its list parameters."""

    fn: MIRFunction
    params: dict[str, int] = field(default_factory=dict)  # value name -> index
    defs: dict[str, list[Instruction]] = field(default_factory=dict)
    own: set[int] = field(default_factory=set)
    writes: set[int] = field(default_factory=set)

    def place(self, value: Value) -> _Place:
        steps: list[FieldGet | IndexGet] = []
        in_map = False
        at = value
        while at.name not in self.params:
            defs = self.defs.get(at.name, [])
            if len(defs) != 1 or len(steps) > len(self.defs):
                break
            read = defs[0]
            if isinstance(read, FieldGet):
                steps.append(read)
                at = read.obj
            elif isinstance(read, IndexGet) and read.obj.ty.kind in (TypeKind.LIST, TypeKind.MAP):
                in_map = in_map or read.obj.ty.kind == TypeKind.MAP
                steps.append(read)
                at = read.obj
            elif isinstance(read, Copy) and read.level:
                at = read.src
            else:
                break
        steps.reverse()
        return _Place(at, steps, in_map)

    def index_key(self, index: Value) -> int | str:
        """A constant index as a number, any other as the name of its value."""
        defs = self.defs.get(index.name, [])
        if len(defs) == 1 and isinstance(defs[0], Const) and isinstance(defs[0].value, int):
            return defs[0].value
        return index.name

    def param_of(self, place: _Place) -> int | None:
        return None if place.in_map else self.params.get(place.root.name)


class _Settler:
    def __init__(self, module: MIRModule) -> None:
        self.module = module
        self.functions: dict[str, _Function] = {}
        for fn in module.functions:
            if fn.blocks:
                self.functions[fn.name.lstrip("%")] = self._scan(fn)
        # The lambdas, which only closure calls run.
        self.closures = {
            inst.fn_name.lstrip("%")
            for info in self.functions.values()
            for block in info.fn.blocks
            for inst in block.instructions
            if isinstance(inst, ClosureCreate)
        }
        # The runtime calls these by value.
        by_value = {name.lstrip("%") for a in module.agents.values() for name in a.method_names}
        self.by_value = by_value | {name for name, f in self.functions.items() if f.fn.is_async}

    def _holds_list(self, ty: MIRType) -> bool:
        return holds_list(ty, self.module.structs)

    def _scan(self, fn: MIRFunction) -> _Function:
        info = _Function(fn)
        for index, param in enumerate(fn.params):
            if self._holds_list(param.ty):
                info.params[f"%{param.name}"] = index
        for block in fn.blocks:
            for inst in block.instructions:
                dest = getattr(inst, "dest", None)
                # A push that stores its result where the list came from does
                # not change where that list was read.
                in_place = isinstance(inst, ListPush) and inst.dest.name == inst.list_val.name
                if isinstance(dest, Value) and dest.name and not in_place:
                    info.defs.setdefault(dest.name, []).append(inst)
        return info

    def _written(self, inst: Instruction) -> list[int]:
        """The arguments that the call ``inst`` passes by address."""
        if isinstance(inst, ClosureCall):
            return [k for k, arg in enumerate(inst.args) if self._holds_list(arg.ty)]
        if isinstance(inst, Call):
            callee = self.functions.get(inst.fn_name.lstrip("%"))
            if callee is not None:
                params = callee.fn.params[: len(inst.args)]
                return [k for k, param in enumerate(params) if BY_REF in param.attrs]
        return []

    def run(self) -> None:
        self._find_writes()
        for name, info in self.functions.items():
            for index in info.params.values():
                written = index in info.writes and index not in info.own
                if name not in self.by_value and (written or name in self.closures):
                    info.fn.params[index].attrs.add(BY_REF)
        for name, info in self.functions.items():
            _Rewriter(self, info).run()
            for value_name, index in info.params.items():
                if index in info.own or (index in info.writes and name in self.by_value):
                    self._copy_on_entry(info.fn, value_name, index)

    def _find_writes(self) -> None:
        # (caller, its parameter) -> (callee, its parameter)
        edges: list[tuple[_Function, int, _Function, int]] = []
        for info in self.functions.values():
            if not info.params:
                continue
            for block in info.fn.blocks:
                for inst in block.instructions:
                    self._note_changes(info, inst, edges)
        for name in self.by_value:
            # Its caller keeps the value whatever this function does with it.
            if name in self.functions:
                info = self.functions[name]
                info.own.update(info.writes)
        changed = True
        while changed:
            changed = False
            for info, index, callee, target in edges:
                if index not in info.writes and target in callee.writes - callee.own:
                    info.writes.add(index)
                    changed = True

    def _note_changes(
        self,
        info: _Function,
        inst: Instruction,
        edges: list[tuple[_Function, int, _Function, int]],
    ) -> None:
        dest = getattr(inst, "dest", None)
        if isinstance(dest, Value) and dest.name in info.params:
            info.own.add(info.params[dest.name])
        changed: Value | None = None
        if isinstance(inst, IndexSet) and inst.obj.ty.kind == TypeKind.LIST:
            index = info.param_of(info.place(inst.obj))
            if index is not None:
                info.writes.add(index)
        elif isinstance(inst, FieldSet) and not inst.level:
            changed = inst.obj
        elif isinstance(inst, ListPush):
            changed = inst.list_val
        if changed is not None:
            place = info.place(changed)
            index = info.param_of(place)
            if index is not None:
                (info.writes if place.indexed else info.own).add(index)
        if not isinstance(inst, (Call, ClosureCall)):
            return
        callee = None
        if isinstance(inst, Call):
            callee = self.functions.get(inst.fn_name.lstrip("%"))
            if callee is None:
                return
        for k, arg in enumerate(inst.args):
            if not self._holds_list(arg.ty):
                continue
            index = info.param_of(info.place(arg))
            if index is None:
                continue
            if callee is None:
                info.writes.add(index)  # an unknown function may write
            else:
                edges.append((info, index, callee, k))

    @staticmethod
    def _copy_on_entry(fn: MIRFunction, name: str, index: int) -> None:
        param = fn.params[index]
        taken = {other.name for other in fn.params}
        for block in fn.blocks:
            for inst in block.instructions:
                dest = getattr(inst, "dest", None)
                if isinstance(dest, Value):
                    taken.add(dest.name.lstrip("%"))
        incoming = f"__in_{param.name}"
        while incoming in taken:
            incoming += "_"
        param.name = incoming
        source = Value(name=f"%{incoming}", ty=param.ty)
        copy = Copy(dest=Value(name=name, ty=param.ty), src=source, share=True)
        fn.blocks[0].instructions.insert(0, copy)


# How a place is reached: ("f", name) for a field, ("i", key) for an element.
_Path = tuple[tuple[str, int | str], ...]


def _meeting(a: _Path, b: _Path) -> bool | None:
    """Whether two places in one variable share storage, or ``None`` if it depends.

    Behind two indices that can be equal, even different fields are parts of
    what may be one element, so opening both would lose a change.
    """
    for one, other in zip(a, b):
        if one == other:
            continue
        if one[0] == "f" or (isinstance(one[1], int) and isinstance(other[1], int)):
            return False
        return None
    return True


@dataclass
class _Argument:
    """An argument that a call passes by address."""

    index: int
    place: _Place
    path: _Path
    held: Value | None = None  # its own variable, if it may share with `meets`
    meets: list[_Argument] = field(default_factory=list)


class _Rewriter:
    """Makes the calls of one function pass the storage of its variables."""

    def __init__(self, settler: _Settler, info: _Function) -> None:
        self.settler = settler
        self.info = info
        self.counter = 0
        self.dead: Counter[str] = Counter()
        # Reads whose index variable changes later -> the index they used.
        self.indices: dict[int, Value] = {}

    def _fresh(self, ty: MIRType) -> Value:
        self.counter += 1
        return Value(name=f"%by{self.counter}.ref", ty=ty)

    def run(self) -> None:
        fn = self.info.fn
        calls: list[tuple[BasicBlock, int, set[str]]] = []
        roots: set[str] = set()
        for block in fn.blocks:
            for at, inst in enumerate(block.instructions):
                written = self.settler._written(inst)
                if not written:
                    continue
                assert isinstance(inst, (Call, ClosureCall))
                names = {self.info.place(inst.args[k]).root.name for k in written}
                calls.append((block, at, names))
                roots |= names
        if not calls:
            return
        copied = self._stale_reads(calls)
        for name in roots:
            # A payload or a captured value belongs to whatever it is part of.
            if not all(isinstance(d, _OWNING) for d in self.info.defs.get(name, [])):
                copied.add(name)
        for block in fn.blocks:
            block.instructions = self._rewrite(block, copied)
        self._keep_indices()
        self._drop_unused_reads()

    def _stale_reads(self, calls: list[tuple[BasicBlock, int, set[str]]]) -> set[str]:
        """Reads of a variable that are used after a call that can change it."""
        home: dict[str, tuple[str, int]] = {}
        uses: dict[str, list[tuple[str, int]]] = {}
        opened: set[str] = set()  # lists that are changed and stored back
        for block in self.info.fn.blocks:
            for at, inst in enumerate(block.instructions):
                if isinstance(inst, (FieldGet, IndexGet)):
                    home[inst.dest.name] = (block.label, at)
                if isinstance(inst, FieldSet) and inst.writeback:
                    opened.add(inst.val.name)
                for value in operands(inst):
                    uses.setdefault(value.name, []).append((block.label, at))
        stale: set[str] = set()
        for name, (label, start) in home.items():
            read = self.info.defs[name][0]
            if len(self.info.defs[name]) != 1 or not isinstance(read, (FieldGet, IndexGet)):
                continue
            if name in opened or not self._borrows(read):
                continue
            root = self.info.place(read.dest).root.name
            later = max((at for where, at in uses.get(name, []) if where == label), default=-1)
            leaves = any(where != label for where, _ in uses.get(name, []))
            for block, at, roots in calls:
                if root in roots and (leaves or (block.label == label and start < at < later)):
                    stale.add(name)
        return stale

    @staticmethod
    def _borrows(read: FieldGet | IndexGet) -> bool:
        """Whether the value is still part of what it was read from."""
        kinds = [TypeKind.STRUCT, TypeKind.LIST]
        if isinstance(read, FieldGet):
            kinds.append(TypeKind.STRING)
        return read.dest.ty.kind in kinds

    def _rewrite(self, block: BasicBlock, copied: set[str]) -> list[Instruction]:
        out: list[Instruction] = []
        after_phis: list[Instruction] = []
        for inst in block.instructions:
            if after_phis and not isinstance(inst, Phi):
                out += after_phis
                after_phis = []
            written = self.settler._written(inst)
            after: list[Instruction] = []
            if written:
                assert isinstance(inst, (Call, ClosureCall))
                after = self._pass_storage(inst, written, out)
            out.append(inst)
            out += after
            dest = getattr(inst, "dest", None)
            if isinstance(dest, Value) and dest.name in copied and not isinstance(inst, _OWNING):
                source = Value(name=f"{dest.name}.in", ty=dest.ty)
                setattr(inst, "dest", source)
                copy = Copy(span=inst.span, dest=dest, src=source, share=True)
                (after_phis if isinstance(inst, Phi) else out).append(copy)
        return out + after_phis

    def _pass_storage(
        self, inst: Call | ClosureCall, written: list[int], out: list[Instruction]
    ) -> list[Instruction]:
        """Name storage for each written argument; returns the stores to do after."""
        places = [self.info.place(arg) for arg in inst.args]
        args = list(inst.args)
        chosen = self._choose(places, written)
        by_index = {each.index: each for each in chosen}
        roots = {each.place.root.name for each in chosen}
        # Everything else is read before any level is opened.
        for k, arg in enumerate(args):
            shares = places[k].root.name in roots and self._still_part(arg, places[k])
            given = by_index.get(k)
            if (given is None or given.held is not None) and (k in written or shares):
                held = self._fresh(arg.ty)
                out.append(Copy(span=inst.span, dest=held, src=arg, share=True))
                args[k] = held
                if given is not None:
                    given.held = held
        # Open each level once, so that two parts of it are both stored back.
        levels: dict[tuple[str, _Path], Value] = {}
        opened: list[tuple[int, Value, FieldGet | IndexGet, Value]] = []
        for each in chosen:
            if not each.place.steps or each.held is not None:
                continue
            self.dead[args[each.index].name] += 1
            at = each.place.root
            for depth, step in enumerate(each.place.steps):
                key = (each.place.root.name, each.path[: depth + 1])
                if key not in levels:
                    levels[key] = self._read(at, step, inst, out)
                    opened.append((depth, at, step, levels[key]))
                at = levels[key]
            args[each.index] = at
        opened.sort(key=lambda level: -level[0])
        after = [self._store(outer, step, inner, inst) for _, outer, step, inner in opened]
        for each in chosen:
            if each.held is None:
                continue
            # If both are the same place after all, the first argument wins.
            first = [(other, self._reread(other.place, inst, after)) for other in each.meets]
            self._assign(each.place, each.held, inst, after)
            for other, value in first:
                self._assign(other.place, value, inst, after)
        inst.args = args
        inst.writes = tuple(written)
        return after

    def _choose(self, places: list[_Place], written: list[int]) -> list[_Argument]:
        """The written arguments whose changes reach the caller, outer ones first."""
        chosen: list[_Argument] = []
        for k in sorted(written, key=lambda k: (len(places[k].steps), k)):
            place = places[k]
            if place.in_map:
                continue
            each = _Argument(k, place, self._path(place))
            shared = False
            for other in chosen:
                if other.place.root.name == place.root.name:
                    meets = _meeting(each.path, other.path)
                    shared = shared or meets is True
                    if meets is None:
                        each.meets.append(other)
            if shared:
                continue
            if each.meets:
                each.held = place.root  # replaced by a variable of its own
            chosen.append(each)
        return chosen

    def _path(self, place: _Place) -> _Path:
        return tuple(
            (
                ("f", step.field_name)
                if isinstance(step, FieldGet)
                else ("i", self.info.index_key(self._index_of(step)))
            )
            for step in place.steps
        )

    def _index_of(self, step: IndexGet) -> Value:
        """The index that ``step`` used, even if its variable changes later."""
        if id(step) in self.indices:
            return self.indices[id(step)]
        name = step.index.name
        is_param = any(name == f"%{p.name}" for p in self.info.fn.params)
        if len(self.info.defs.get(name, [])) <= (0 if is_param else 1):
            return step.index
        self.indices[id(step)] = self._fresh(step.index.ty)
        return self.indices[id(step)]

    def _keep_indices(self) -> None:
        """Copy the index variables that change later in front of their reads."""
        if not self.indices:
            return
        for block in self.info.fn.blocks:
            out: list[Instruction] = []
            for inst in block.instructions:
                kept = self.indices.get(id(inst))
                if kept is not None and isinstance(inst, IndexGet):
                    out.append(Copy(span=inst.span, dest=kept, src=inst.index))
                out.append(inst)
            block.instructions = out

    def _reread(self, place: _Place, inst: Instruction, out: list[Instruction]) -> Value:
        """What ``place`` holds now, with a reference of its own."""
        at = place.root
        for step in place.steps:
            value = self._fresh(step.dest.ty)
            if isinstance(step, FieldGet):
                out.append(FieldGet(span=inst.span, dest=value, obj=at, field_name=step.field_name))
            else:
                index = self._index_of(step)
                out.append(IndexGet(span=inst.span, dest=value, obj=at, index=index))
            at = value
        own = self._fresh(at.ty)
        out.append(Copy(span=inst.span, dest=own, src=at, share=True))
        return own

    def _assign(
        self, place: _Place, value: Value, inst: Instruction, out: list[Instruction]
    ) -> None:
        """Store ``value`` in ``place`` and every level around it."""
        if not place.steps:
            out.append(Copy(span=inst.span, dest=place.root, src=value, share=True))
            return
        levels = [place.root]
        for step in place.steps[:-1]:
            levels.append(self._read(levels[-1], step, inst, out))
        last = place.steps[-1]
        if isinstance(last, FieldGet):
            out.append(
                FieldSet(span=inst.span, obj=levels[-1], field_name=last.field_name, val=value)
            )
        else:
            index = self._index_of(last)
            out.append(IndexSet(span=inst.span, obj=levels[-1], index=index, val=value))
        for step, outer, inner in reversed(list(zip(place.steps, levels, levels[1:]))):
            out.append(self._store(outer, step, inner, inst))

    def _still_part(self, arg: Value, place: _Place) -> bool:
        if place.steps:
            return not place.in_map and self._borrows(place.steps[-1])
        return self.settler._holds_list(arg.ty)

    def _read(
        self, obj: Value, step: FieldGet | IndexGet, inst: Instruction, out: list[Instruction]
    ) -> Value:
        level = self._fresh(step.dest.ty)
        if isinstance(step, FieldGet):
            out.append(FieldGet(span=inst.span, dest=level, obj=obj, field_name=step.field_name))
        else:
            index = self._index_of(step)
            out.append(IndexGet(span=inst.span, dest=level, obj=obj, index=index, level=True))
        if level.ty.kind == TypeKind.STRUCT:
            own = self._fresh(level.ty)
            out.append(Copy(span=inst.span, dest=own, src=level, level=True))
            level = own
        return level

    def _store(
        self, obj: Value, step: FieldGet | IndexGet, val: Value, inst: Instruction
    ) -> Instruction:
        if isinstance(step, IndexGet):
            index = self._index_of(step)
            return IndexSet(span=inst.span, obj=obj, index=index, val=val, level=True)
        kept = val.ty.kind != TypeKind.STRUCT
        return FieldSet(
            span=inst.span, obj=obj, field_name=step.field_name, val=val, writeback=kept, level=True
        )

    def _drop_unused_reads(self) -> None:
        """Remove the reads that only led to an argument that is now re-read."""
        blocks = self.info.fn.blocks
        uses = Counter(v.name for b in blocks for i in b.instructions for v in operands(i))
        pending = [name for name in self.dead if not uses[name]]
        gone: set[int] = set()
        while pending:
            defs = self.info.defs.get(pending.pop(), [])
            if len(defs) != 1 or not isinstance(defs[0], (FieldGet, IndexGet, Copy)):
                continue
            gone.add(id(defs[0]))
            for value in operands(defs[0]):
                uses[value.name] -= 1
                if not uses[value.name]:
                    pending.append(value.name)
        for block in blocks:
            block.instructions = [inst for inst in block.instructions if id(inst) not in gone]


def settle_parameter_writes(module: MIRModule) -> None:
    """Apply the rule to every function of a complete module, once."""
    if not module.param_writes_settled:
        module.param_writes_settled = True
        _Settler(module).run()
