"""Python-to-Mapanare transpiler.

Translates Python source code into Mapanare (.mn) source text, which can then
be fed through the standard Mapanare compilation pipeline.

Usage::

    from mapanare.from_python import translate_to_mn

    mn_source = translate_to_mn(python_source, "example.py")
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from mapanare.format import to_terse

# ---------------------------------------------------------------------------
# Type mapping
# ---------------------------------------------------------------------------

_PY_TYPE_MAP: dict[str, str] = {
    "int": "Int",
    "float": "Float",
    "str": "String",
    "bool": "Bool",
    "list": "List",
    "dict": "Map",
    "None": "Void",
    "NoneType": "Void",
}

# Python operator → Mapanare operator
_BINOP_MAP: dict[type[ast.operator], str] = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Pow: "**",
    ast.BitAnd: "&",
    ast.BitOr: "|",
    ast.BitXor: "^",
    ast.LShift: "<<",
    ast.RShift: ">>",
}

# Use private functions so each operand is evaluated once. Mapanare integer
# division truncates toward zero. Python floors and uses the divisor's sign
# for the remainder. Avoid signed MIN / -1 (also invalid for LLVM srem).
_DIVISION_HELPERS: dict[type[ast.operator], tuple[str, str]] = {
    ast.Div: (
        "_py_true_div",
        """fn _py_true_div(a: Float, b: Float) -> Float {
    if b == 0.0 {
        __mn_str_eprint("ZeroDivisionError: division by zero")
        __mn_exit(1)
        return 0.0
    }
    return a / b
}""",
    ),
    ast.FloorDiv: (
        "_py_floor_div",
        """fn _py_floor_div(a: Int, b: Int) -> Int {
    if b == 0 {
        __mn_str_eprint("ZeroDivisionError: integer division by zero")
        __mn_exit(1)
        return 0
    }
    if b == -1 {
        if a == (-9223372036854775807 - 1) {
            __mn_str_eprint("OverflowError: quotient exceeds signed 64-bit range")
            __mn_exit(1)
            return 0
        }
        return -a
    }
    let q = a / b
    let r = a % b
    if (r != 0) && ((r < 0) != (b < 0)) {
        return q - 1
    }
    return q
}""",
    ),
    ast.Mod: (
        "_py_mod",
        """fn _py_mod(a: Int, b: Int) -> Int {
    if b == 0 {
        __mn_str_eprint("ZeroDivisionError: integer modulo by zero")
        __mn_exit(1)
        return 0
    }
    if b == -1 { return 0 }
    let r = a % b
    if (r != 0) && ((r < 0) != (b < 0)) {
        return r + b
    }
    return r
}""",
    ),
}

_CMPOP_MAP: dict[type[ast.cmpop], str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}

_UNARYOP_MAP: dict[type[ast.unaryop], str] = {
    ast.USub: "-",
    ast.UAdd: "+",
    ast.Not: "!",
    ast.Invert: "~",
}

_BOOLOP_MAP: dict[type[ast.boolop], str] = {
    ast.And: "&&",
    ast.Or: "||",
}


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------


class TranslateError(Exception):
    """Raised when a Python construct cannot be translated to Mapanare."""

    def __init__(self, message: str, lineno: int = 0, filename: str = "<unknown>"):
        self.message = message
        self.lineno = lineno
        self.filename = filename
        super().__init__(f"{filename}:{lineno}: {message}")


# ---------------------------------------------------------------------------
# Helper: indentation
# ---------------------------------------------------------------------------


@dataclass
class _Indent:
    """Tracks current indentation level for output formatting."""

    level: int = 0
    _tab: str = "    "

    def push(self) -> None:
        self.level += 1

    def pop(self) -> None:
        self.level = max(0, self.level - 1)

    def prefix(self) -> str:
        return self._tab * self.level


# ---------------------------------------------------------------------------
# Translator
# ---------------------------------------------------------------------------


@dataclass
class PythonTranslator:
    """Translates a Python AST into Mapanare source text.

    The translator walks top-level definitions (functions, classes, global
    assignments) and emits valid ``.mn`` source that can be parsed by the
    standard Mapanare parser.
    """

    filename: str = "<unknown>"
    _indent: _Indent = field(default_factory=_Indent)
    _lines: list[str] = field(default_factory=list)
    # Track classes being translated (for self-reference resolution)
    _current_class: str | None = None
    # Track variables that have been assigned (for let vs reassignment)
    _declared_vars: list[set[str]] = field(default_factory=lambda: [set()])
    # Track function return types for call-site type inference
    _func_return_types: dict[str, str] = field(default_factory=dict)
    _helpers_used: set[type[ast.operator]] = field(default_factory=set)

    def _unsupported(self, node: ast.expr | ast.stmt, feature: str) -> TranslateError:
        return TranslateError(
            f"unsupported Python {feature}", lineno=node.lineno, filename=self.filename
        )

    def _validate_arguments(self, node: ast.FunctionDef | ast.Lambda) -> None:
        args = node.args
        if args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults:
            raise self._unsupported(node, "parameter list (use simple positional parameters)")

    # -- Scope helpers --

    def _push_scope(self) -> None:
        self._declared_vars.append(set())

    def _pop_scope(self) -> None:
        if len(self._declared_vars) > 1:
            self._declared_vars.pop()

    def _is_declared(self, name: str) -> bool:
        for scope in reversed(self._declared_vars):
            if name in scope:
                return True
        return False

    def _declare(self, name: str) -> None:
        self._declared_vars[-1].add(name)

    # -- Output helpers --

    def _emit(self, text: str) -> None:
        self._lines.append(self._indent.prefix() + text)

    def _emit_raw(self, text: str) -> None:
        self._lines.append(text)

    # -- Type translation --

    def _translate_type(self, node: ast.expr | None) -> str:
        """Translate a Python type annotation to a Mapanare type string."""
        if node is None:
            return "any"

        if isinstance(node, ast.Constant):
            if node.value is None:
                return "Void"
            return "any"

        if isinstance(node, ast.Name):
            return _PY_TYPE_MAP.get(node.id, node.id)

        if isinstance(node, ast.Attribute):
            # e.g. typing.List — just use the attribute name
            return _PY_TYPE_MAP.get(node.attr, node.attr)

        if isinstance(node, ast.Subscript):
            # e.g. list[int], dict[str, int], Optional[int]
            base = self._translate_type(node.value)
            slice_node = node.slice

            if base == "Optional" or base == "Option":
                inner = self._translate_type(slice_node)
                return f"Option<{inner}>"

            if base == "Result":
                if isinstance(slice_node, ast.Tuple):
                    parts = [self._translate_type(e) for e in slice_node.elts]
                    return f"Result<{', '.join(parts)}>"
                inner = self._translate_type(slice_node)
                return f"Result<{inner}, String>"

            if isinstance(slice_node, ast.Tuple):
                parts = [self._translate_type(e) for e in slice_node.elts]
                return f"{base}<{', '.join(parts)}>"

            inner = self._translate_type(slice_node)
            return f"{base}<{inner}>"

        return "any"

    def _infer_type_from_value(self, node: ast.expr) -> str:
        """Infer a Mapanare type from a Python value expression."""
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                return "Float"
            if isinstance(node.op, (ast.Mod, ast.FloorDiv)):
                return "Int"
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return "Bool"
            if isinstance(node.value, int):
                return "Int"
            if isinstance(node.value, float):
                return "Float"
            if isinstance(node.value, str):
                return "String"
            if node.value is None:
                return "Option<any>"
        if isinstance(node, ast.List):
            if node.elts:
                inner = self._infer_type_from_value(node.elts[0])
                return f"List<{inner}>"
            return "List<any>"
        if isinstance(node, ast.Dict):
            if node.keys and node.keys[0] is not None:
                kt = self._infer_type_from_value(node.keys[0])
                vt = self._infer_type_from_value(node.values[0])
                return f"Map<{kt}, {vt}>"
            return "Map<any, any>"
        if isinstance(node, ast.JoinedStr):
            return "String"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                name = node.func.id
                if name in _PY_TYPE_MAP:
                    return _PY_TYPE_MAP[name]
                # Check if we know the function's return type
                if name in self._func_return_types:
                    return self._func_return_types[name]
                # Constructor call — assume it returns the class type
                return name
        if isinstance(node, ast.BoolOp):
            return "Bool"
        if isinstance(node, ast.Compare):
            return "Bool"
        return "any"

    # -- Expression translation --

    def _translate_binary(self, node: ast.BinOp | ast.AugAssign) -> str:
        lhs = node.left if isinstance(node, ast.BinOp) else node.target
        rhs = node.right if isinstance(node, ast.BinOp) else node.value
        left, right = self._translate_expr(lhs), self._translate_expr(rhs)
        kind = type(node.op)
        if kind in _DIVISION_HELPERS:
            for operand in (lhs, rhs):
                value = operand
                while isinstance(value, ast.UnaryOp) and isinstance(value.op, (ast.USub, ast.UAdd)):
                    value = value.operand
                if operand is rhs and isinstance(value, ast.Constant) and value.value == 0:
                    raise self._unsupported(node, "division or modulo by zero")
                value_type = self._infer_type_from_value(value)
                if value_type == "String" or isinstance(value, (ast.List, ast.Dict)):
                    raise self._unsupported(node, "non-numeric division or modulo")
                if kind is not ast.Div and value_type == "Float":
                    raise self._unsupported(node, "non-integer // or %")
            if kind is ast.Div:
                left, right = f"float({left})", f"float({right})"
            self._helpers_used.add(kind)
            name, _ = _DIVISION_HELPERS[kind]
            return f"{name}({left}, {right})"
        op = _BINOP_MAP.get(kind)
        if op is None:
            raise self._unsupported(node, f"binary operator {kind.__name__}")
        expr = f"{left} {op} {right}"
        return f"({expr})" if isinstance(node, ast.BinOp) else expr

    def _translate_expr(self, node: ast.expr) -> str:
        """Translate a Python expression to a Mapanare expression string."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return "true" if node.value else "false"
            if isinstance(node.value, int):
                if not -(2**63) <= node.value < 2**63:
                    raise self._unsupported(node, "integer outside signed 64-bit range")
                return str(node.value)
            if isinstance(node.value, float):
                return str(node.value)
            if isinstance(node.value, str):
                escaped = node.value.replace("\\", "\\\\").replace('"', '\\"')
                return f'"{escaped}"'
            if node.value is None:
                return "None"
            raise self._unsupported(node, f"literal {type(node.value).__name__}")

        if isinstance(node, ast.Name):
            name = node.id
            if name == "True":
                return "true"
            if name == "False":
                return "false"
            if name == "None":
                return "None"
            if name == "self" and self._current_class:
                return "self"
            return name

        if isinstance(node, ast.BinOp):
            return self._translate_binary(node)

        if isinstance(node, ast.UnaryOp):
            if (
                isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant)
                and node.operand.value == 2**63
                and isinstance(node.operand.value, int)
            ):
                return "(-9223372036854775807 - 1)"
            operand = self._translate_expr(node.operand)
            op = _UNARYOP_MAP.get(type(node.op))
            if op is None:
                raise TranslateError(
                    f"unsupported unary operator: {type(node.op).__name__}",
                    lineno=node.lineno,
                    filename=self.filename,
                )
            return f"{op}{operand}"

        if isinstance(node, ast.BoolOp):
            op = _BOOLOP_MAP[type(node.op)]
            parts = [self._translate_expr(v) for v in node.values]
            return f" {op} ".join(parts)

        if isinstance(node, ast.Compare):
            if len(node.ops) != 1:
                raise self._unsupported(node, "chained comparisons")
            result = self._translate_expr(node.left)
            for cmp_op, comparator in zip(node.ops, node.comparators):
                mn_op = _CMPOP_MAP.get(type(cmp_op))
                if mn_op is None:
                    if isinstance(cmp_op, ast.In):
                        # `x in y` is not directly supported; approximate
                        raise TranslateError(
                            "'in' membership test not yet supported in expressions",
                            lineno=node.lineno,
                            filename=self.filename,
                        )
                    if isinstance(cmp_op, ast.NotIn):
                        raise TranslateError(
                            "'not in' membership test not yet supported in expressions",
                            lineno=node.lineno,
                            filename=self.filename,
                        )
                    raise self._unsupported(node, f"comparison {type(cmp_op).__name__}")
                right = self._translate_expr(comparator)
                result = f"({result} {mn_op} {right})"
            return result

        if isinstance(node, ast.Call):
            return self._translate_call(node)

        if isinstance(node, ast.Attribute):
            value = self._translate_expr(node.value)
            return f"{value}.{node.attr}"

        if isinstance(node, ast.Subscript):
            value = self._translate_expr(node.value)
            idx = self._translate_expr(node.slice)
            return f"{value}[{idx}]"

        if isinstance(node, ast.List):
            elts = ", ".join(self._translate_expr(e) for e in node.elts)
            return f"[{elts}]"

        if isinstance(node, ast.Dict):
            pairs: list[str] = []
            for k, v in zip(node.keys, node.values):
                if k is None:
                    raise self._unsupported(node, "dictionary unpacking")
                ks = self._translate_expr(k)
                vs = self._translate_expr(v)
                pairs.append(f"{ks}: {vs}")
            return "{" + ", ".join(pairs) + "}"

        if isinstance(node, ast.JoinedStr):
            # f-string → string concatenation
            return self._translate_fstring(node)

        if isinstance(node, ast.IfExp):
            # Ternary: `a if cond else b` → inline if/else expression
            cond = self._translate_expr(node.test)
            body = self._translate_expr(node.body)
            orelse = self._translate_expr(node.orelse)
            return f"if {cond} {{ {body} }} else {{ {orelse} }}"

        if isinstance(node, ast.Lambda):
            self._validate_arguments(node)
            params = ", ".join(a.arg for a in node.args.args)
            body = self._translate_expr(node.body)
            return f"({params}) => {body}"

        if isinstance(node, ast.Index):
            # Python 3.8 compat
            return self._translate_expr(node.value)  # type: ignore[attr-defined]

        raise TranslateError(
            f"unsupported expression: {type(node).__name__}",
            lineno=getattr(node, "lineno", 0),
            filename=self.filename,
        )

    def _translate_call(self, node: ast.Call) -> str:
        """Translate a function call expression."""
        if node.keywords:
            raise self._unsupported(node, "keyword arguments")
        args = ", ".join(self._translate_expr(a) for a in node.args)

        if isinstance(node.func, ast.Name):
            name = node.func.id
            # Map Python builtins to Mapanare equivalents
            if name == "print":
                if len(node.args) <= 1:
                    return f"print({args})"
                # Multi-arg print: join with spaces via str() conversion
                parts = [f"str({self._translate_expr(a)})" for a in node.args]
                joined = ' + " " + '.join(parts)
                return f"print({joined})"
            if name == "len":
                return f"len({args})"
            if name == "str":
                return f"str({args})"
            if name == "int":
                return f"int({args})"
            if name == "float":
                return f"float({args})"
            if name == "range":
                return self._translate_range(node)
            if name == "isinstance":
                # Not directly supported
                raise TranslateError(
                    "isinstance() is not supported; use pattern matching instead",
                    lineno=node.lineno,
                    filename=self.filename,
                )
            return f"{name}({args})"

        if isinstance(node.func, ast.Attribute):
            obj = self._translate_expr(node.func.value)
            method = node.func.attr
            # Map common Python methods
            method_map: dict[str, str] = {
                "append": "push",
                "upper": "to_upper",
                "lower": "to_lower",
                "strip": "trim",
                "lstrip": "trim_start",
                "rstrip": "trim_end",
                "startswith": "starts_with",
                "endswith": "ends_with",
                "replace": "replace",
                "split": "split",
                "join": "join",
                "find": "index_of",
                "format": "format",
            }
            mn_method = method_map.get(method, method)
            return f"{obj}.{mn_method}({args})"

        func = self._translate_expr(node.func)
        return f"{func}({args})"

    def _translate_range(self, node: ast.Call) -> str:
        """Translate range() to Mapanare range expression (start..end)."""
        if node.keywords:
            raise self._unsupported(node, "range keyword arguments")
        nargs = len(node.args)
        if nargs == 1:
            end = self._translate_expr(node.args[0])
            return f"0..{end}"
        if nargs == 2:
            start = self._translate_expr(node.args[0])
            end = self._translate_expr(node.args[1])
            return f"{start}..{end}"
        raise self._unsupported(node, "range arguments (use range(end) or range(start, end))")

    def _translate_fstring(self, node: ast.JoinedStr) -> str:
        """Translate an f-string to Mapanare string concatenation."""
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                escaped = value.value.replace("\\", "\\\\").replace('"', '\\"')
                parts.append(f'"{escaped}"')
            elif isinstance(value, ast.FormattedValue):
                if value.conversion != -1 or value.format_spec is not None:
                    raise self._unsupported(node, "f-string conversions or format specifications")
                expr = self._translate_expr(value.value)
                parts.append(f"str({expr})")
            else:
                parts.append(self._translate_expr(value))
        if not parts:
            return '""'
        return " + ".join(parts)

    # -- Statement translation --

    def _translate_body(self, stmts: list[ast.stmt]) -> None:
        """Translate a block of statements with indentation."""
        self._indent.push()
        self._push_scope()
        for stmt in stmts:
            self._translate_stmt(stmt)
        self._pop_scope()
        self._indent.pop()

    def _translate_stmt(self, node: ast.stmt) -> None:
        """Translate a single Python statement."""
        if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
            self._translate_function(node)
        elif isinstance(node, ast.ClassDef):
            self._translate_class(node)
        elif isinstance(node, ast.Return):
            self._translate_return(node)
        elif isinstance(node, ast.Assign):
            self._translate_assign(node)
        elif isinstance(node, ast.AugAssign):
            self._translate_aug_assign(node)
        elif isinstance(node, ast.AnnAssign):
            self._translate_ann_assign(node)
        elif isinstance(node, ast.If):
            self._translate_if(node)
        elif isinstance(node, ast.For):
            self._translate_for(node)
        elif isinstance(node, ast.While):
            self._translate_while(node)
        elif isinstance(node, ast.Expr):
            # Expression statement (e.g., function call)
            expr = self._translate_expr(node.value)
            self._emit(expr)
        elif isinstance(node, ast.Pass):
            self._emit("// pass")
        elif isinstance(node, ast.Break):
            self._emit("break")
        elif isinstance(node, ast.Continue):
            self._emit("continue")
        else:
            raise self._unsupported(node, f"statement {type(node).__name__.lower()}")

    def _infer_param_types(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
        """Infer parameter types from function body usage when annotations are missing."""
        inferred: dict[str, str] = {}
        # Only infer for params that lack annotations
        unannotated = {a.arg for a in node.args.args if a.arg != "self" and not a.annotation}
        for child in ast.walk(node):
            if isinstance(child, (ast.BinOp, ast.AugAssign)):
                # Arithmetic with a param → Int or Float
                operands = []
                if isinstance(child, ast.BinOp):
                    operands = [child.left, child.right]
                else:
                    operands = [child.target, child.value]
                for op in operands:
                    if isinstance(op, ast.Name) and op.id in unannotated and op.id not in inferred:
                        # Check what it interacts with
                        other = [o for o in operands if o is not op]
                        if other and isinstance(other[0], ast.Constant):
                            if isinstance(other[0].value, float):
                                inferred[op.id] = "Float"
                            elif isinstance(other[0].value, int):
                                inferred[op.id] = "Int"
                            else:
                                inferred[op.id] = "Int"
                        else:
                            inferred[op.id] = "Int"
            elif isinstance(child, ast.Compare):
                # Comparison with int literal → Int
                all_operands = [child.left] + child.comparators
                for op in all_operands:
                    if isinstance(op, ast.Name) and op.id in unannotated and op.id not in inferred:
                        inferred[op.id] = "Int"

        # Default remaining unannotated to Int (most common in pure-compute Python)
        for p in unannotated:
            if p not in inferred:
                inferred[p] = "Int"

        # Build type context: annotated + inferred params
        all_param_types: dict[str, str] = {}
        for a in node.args.args:
            if a.arg != "self":
                if a.annotation:
                    all_param_types[a.arg] = self._translate_type(a.annotation)
                elif a.arg in inferred:
                    all_param_types[a.arg] = inferred[a.arg]

        # Infer return type from body if not annotated
        if not node.returns:
            for child in ast.walk(node):
                if isinstance(child, ast.Return) and child.value is not None:
                    ret = self._infer_type_from_value(child.value)
                    if ret == "any" and isinstance(child.value, ast.Name):
                        ret = all_param_types.get(child.value.id, "any")
                    if ret == "any" and isinstance(child.value, ast.BinOp):
                        # Arithmetic expression → infer from operands
                        for op in (child.value.left, child.value.right):
                            if isinstance(op, ast.Name) and op.id in all_param_types:
                                ret = all_param_types[op.id]
                                break
                            if isinstance(op, ast.Call) and isinstance(op.func, ast.Name):
                                if op.func.id in self._func_return_types:
                                    ret = self._func_return_types[op.func.id]
                                    break
                    if ret != "any":
                        self._func_return_types[node.name] = ret
                        break

        return inferred

    def _translate_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Translate a Python function definition."""
        if isinstance(node, ast.AsyncFunctionDef):
            raise self._unsupported(node, "async function")
        if node.decorator_list:
            raise self._unsupported(node.decorator_list[0], "function decorator")
        self._validate_arguments(node)
        name = node.name
        if name.startswith("__") and name.endswith("__"):
            raise self._unsupported(node, f"special method {name}")

        inferred_types = self._infer_param_types(node)
        params = self._translate_params(node.args, inferred_types)
        ret_type = self._translate_type(node.returns)
        if ret_type == "Int":
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.Return)
                    and isinstance(child.value, ast.BinOp)
                    and isinstance(child.value.op, ast.Div)
                ):
                    raise self._unsupported(child, "integer return annotation for / (use float)")

        # Use body-inferred return type if annotation is missing
        if ret_type in ("any", "Void") and name in self._func_return_types:
            ret_type = self._func_return_types[name]

        # Track return type for call-site type inference
        if ret_type not in ("any", "Void"):
            self._func_return_types[name] = ret_type

        ret_annotation = f" -> {ret_type}" if ret_type not in ("any", "Void") else ""
        self._emit(f"fn {name}({params}){ret_annotation} {{")

        self._translate_body(node.body)
        self._emit("}")
        self._emit_raw("")

    def _translate_params(self, args: ast.arguments, inferred: dict[str, str] | None = None) -> str:
        """Translate function parameters."""
        params: list[str] = []
        for arg in args.args:
            if arg.arg == "self":
                if self._current_class:
                    params.append("self")
                continue
            ann_type = self._translate_type(arg.annotation)
            if ann_type == "any" and inferred and arg.arg in inferred:
                ann_type = inferred[arg.arg]
            if ann_type != "any":
                params.append(f"{arg.arg}: {ann_type}")
            else:
                params.append(f"{arg.arg}: Int")
        return ", ".join(params)

    def _translate_return(self, node: ast.Return) -> None:
        """Translate a return statement."""
        if node.value is None:
            self._emit("return")
        else:
            val = self._translate_expr(node.value)
            self._emit(f"return {val}")

    def _translate_assign(self, node: ast.Assign) -> None:
        """Translate an assignment statement."""
        if len(node.targets) != 1:
            raise self._unsupported(node, "multiple assignment targets")

        target = node.targets[0]

        if isinstance(target, ast.Attribute):
            # e.g. self.x = value (field assignment)
            obj = self._translate_expr(target.value)
            val = self._translate_expr(node.value)
            self._emit(f"{obj}.{target.attr} = {val}")
            return

        if isinstance(target, ast.Subscript):
            # e.g. items[0] = value
            obj = self._translate_expr(target.value)
            idx = self._translate_expr(target.slice)
            val = self._translate_expr(node.value)
            self._emit(f"{obj}[{idx}] = {val}")
            return

        if isinstance(target, ast.Name):
            name = target.id
            val = self._translate_expr(node.value)
            if self._is_declared(name):
                # Reassignment
                self._emit(f"{name} = {val}")
            else:
                # First assignment → let mut
                inferred = self._infer_type_from_value(node.value)
                if inferred != "any":
                    self._emit(f"let mut {name}: {inferred} = {val}")
                else:
                    self._emit(f"let mut {name} = {val}")
                self._declare(name)
            return

        raise self._unsupported(node, f"assignment target {type(target).__name__}")

    def _translate_aug_assign(self, node: ast.AugAssign) -> None:
        """Translate augmented assignment (+=, -=, etc.)."""
        if not isinstance(node.target, ast.Name):
            raise self._unsupported(node, "augmented assignment to a field or index")
        if isinstance(node.op, ast.Div):
            raise self._unsupported(node, "/= (use a fresh floating-point binding)")
        self._emit(f"{node.target.id} = {self._translate_binary(node)}")

    def _translate_ann_assign(self, node: ast.AnnAssign) -> None:
        """Translate annotated assignment: x: int = 5."""
        if not isinstance(node.target, ast.Name) or node.value is None:
            raise self._unsupported(node, "annotated assignment (initialize a named variable)")

        name = node.target.id
        ann_type = self._translate_type(node.annotation)

        val = self._translate_expr(node.value)
        self._emit(f"let mut {name}: {ann_type} = {val}")
        self._declare(name)

    def _translate_if(self, node: ast.If) -> None:
        """Translate an if/elif/else chain."""
        cond = self._translate_expr(node.test)
        self._emit(f"if {cond} {{")
        self._translate_body(node.body)

        orelse = node.orelse
        while orelse:
            if len(orelse) == 1 and isinstance(orelse[0], ast.If):
                # elif
                elif_node = orelse[0]
                cond = self._translate_expr(elif_node.test)
                self._emit(f"}} else if {cond} {{")
                self._translate_body(elif_node.body)
                orelse = elif_node.orelse
            else:
                # else
                self._emit("} else {")
                self._translate_body(orelse)
                orelse = []

        self._emit("}")

    def _translate_for(self, node: ast.For) -> None:
        """Translate a for loop."""
        if node.orelse:
            raise self._unsupported(node, "for/else")
        target = self._translate_expr(node.target)

        # Check if iterating over range()
        if isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name):
            if node.iter.func.id == "range":
                range_expr = self._translate_range(node.iter)
                self._emit(f"for {target} in {range_expr} {{")
                self._declare(target)
                self._translate_body(node.body)
                self._emit("}")
                return

        iter_expr = self._translate_expr(node.iter)
        self._emit(f"for {target} in {iter_expr} {{")
        self._declare(target)
        self._translate_body(node.body)
        self._emit("}")

    def _translate_while(self, node: ast.While) -> None:
        """Translate a while loop."""
        if node.orelse:
            raise self._unsupported(node, "while/else")
        cond = self._translate_expr(node.test)
        self._emit(f"while {cond} {{")
        self._translate_body(node.body)
        self._emit("}")

    def _translate_class(self, node: ast.ClassDef) -> None:
        """Translate a Python class to a Mapanare struct + impl block."""
        if node.bases or node.keywords or node.decorator_list:
            raise self._unsupported(node, "class inheritance, keywords or decorators")
        name = node.name
        self._current_class = name

        # Find __init__ to extract fields
        fields: list[tuple[str, str]] = []
        init_method: ast.FunctionDef | None = None
        methods: list[ast.FunctionDef] = []

        for item in node.body:
            if isinstance(item, ast.FunctionDef):
                if item.name == "__init__":
                    if item.decorator_list:
                        raise self._unsupported(item, "constructor decorator")
                    self._validate_arguments(item)
                    for stmt in item.body:
                        if not (
                            isinstance(stmt, ast.Assign)
                            and len(stmt.targets) == 1
                            and isinstance(stmt.targets[0], ast.Attribute)
                            and isinstance(stmt.targets[0].value, ast.Name)
                            and stmt.targets[0].value.id == "self"
                            and isinstance(stmt.value, (ast.Name, ast.Constant))
                        ):
                            raise self._unsupported(stmt, "constructor logic")
                    init_method = item
                else:
                    methods.append(item)
            elif (
                isinstance(item, ast.AnnAssign)
                and isinstance(item.target, ast.Name)
                and item.value is None
            ):
                # Class-level annotated field
                field_name = item.target.id
                field_type = self._translate_type(item.annotation)
                fields.append((field_name, field_type))
            else:
                raise self._unsupported(item, "class body statement")

        # Extract fields from __init__ (self.x = ... assignments)
        if init_method is not None:
            init_fields = self._extract_init_fields(init_method)
            # Merge: init fields take precedence if duplicated
            existing_names = {f[0] for f in fields}
            for fname, ftype in init_fields:
                if fname not in existing_names:
                    fields.append((fname, ftype))

        # Emit struct
        self._emit(f"struct {name} {{")
        self._indent.push()
        for i, (fname, ftype) in enumerate(fields):
            comma = "," if i < len(fields) - 1 else ""
            self._emit(f"{fname}: {ftype}{comma}")
        self._indent.pop()
        self._emit("}")
        self._emit_raw("")

        # Emit impl block with methods
        if methods:
            self._emit(f"impl {name} {{")
            self._indent.push()
            for method in methods:
                self._translate_function(method)
            self._indent.pop()
            self._emit("}")
            self._emit_raw("")

        self._current_class = None

    def _extract_init_fields(self, init: ast.FunctionDef) -> list[tuple[str, str]]:
        """Extract fields from __init__ body by looking at self.x = ... assignments."""
        fields: list[tuple[str, str]] = []
        seen: set[str] = set()

        # Also check __init__ parameter annotations for types
        param_types: dict[str, str] = {}
        for arg in init.args.args:
            if arg.arg != "self" and arg.annotation:
                param_types[arg.arg] = self._translate_type(arg.annotation)

        for stmt in init.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                ):
                    fname = target.attr
                    if fname in seen:
                        continue
                    seen.add(fname)
                    # Try to get type from init param or infer from value
                    if isinstance(stmt.value, ast.Name) and stmt.value.id in param_types:
                        ftype = param_types[stmt.value.id]
                    else:
                        ftype = self._infer_type_from_value(stmt.value)
                    fields.append((fname, ftype))

        return fields

    # -- Top-level translation --

    def translate(self, source: str) -> str:
        """Translate Python source text to Mapanare source text."""
        try:
            tree = ast.parse(source, filename=self.filename)
        except SyntaxError as e:
            raise TranslateError(
                f"Python syntax error: {e.msg}",
                lineno=e.lineno or 0,
                filename=self.filename,
            ) from e

        self._lines = []
        self._helpers_used.clear()
        self._emit_raw(f"// Translated from {self.filename} by mapanare transpile")
        self._emit_raw("")

        # Separate top-level constructs
        functions: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        classes: list[ast.ClassDef] = []
        global_stmts: list[ast.stmt] = []

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(node)
            elif isinstance(node, ast.ClassDef):
                classes.append(node)
            else:
                global_stmts.append(node)

        if classes or functions:
            self._emit_raw("")

        # Emit structs from classes
        for cls in classes:
            self._translate_class(cls)

        # Emit functions
        for func in functions:
            self._translate_function(func)

        if global_stmts and any(f.name == "main" for f in functions):
            # Mapanare runs main automatically. Only a single explicit launch
            # duplicates that behavior. Never discard other module-level work.
            launch = global_stmts[0]
            if isinstance(launch, ast.If) and not launch.orelse and len(launch.body) == 1:
                if ast.unparse(launch.test) == "__name__ == '__main__'":
                    launch = launch.body[0]
            if len(global_stmts) != 1 or ast.unparse(launch) != "main()":
                raise self._unsupported(global_stmts[0], "top-level statements alongside main()")
        elif global_stmts:
            self._emit("fn main() {")
            self._translate_body(global_stmts)
            self._emit("}")
            self._emit_raw("")

        for kind, (name, implementation) in _DIVISION_HELPERS.items():
            if kind in self._helpers_used:
                for item in ast.walk(tree):
                    if (
                        isinstance(item, (ast.FunctionDef, ast.ClassDef)) and item.name == name
                    ) or (isinstance(item, ast.Name) and item.id == name):
                        raise self._unsupported(item, f"reserved helper name {name}")
                self._emit_raw(implementation)
                self._emit_raw("")

        # Convert statement blocks, leaving expression-position braces intact.
        return to_terse("\n".join(self._lines))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def translate_to_mn(source: str, filename: str = "<stdin>") -> str:
    """Translate Python source code into Mapanare (.mn) source text.

    Parameters
    ----------
    source:
        The Python source code to translate.
    filename:
        The filename used in error messages and the output header comment.

    Returns
    -------
    str
        Valid Mapanare source code that can be parsed by the Mapanare parser.

    Raises
    ------
    TranslateError
        If a Python construct cannot be translated.
    """
    translator = PythonTranslator(filename=filename)
    return translator.translate(source)
