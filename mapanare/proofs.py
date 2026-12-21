"""Source-level proofs for pure Mapanare functions with signed Int and Bool values.

The same expression evaluator handles symbolic inputs during verification and
concrete inputs at a tool boundary. Specifications use mathematical integers.
Every arithmetic operation in a function body must fit in a signed i64.
"""

from __future__ import annotations

import importlib
import operator
import re
import time
from typing import Any

from mapanare import ast_nodes as ast
from mapanare.parser import ParseError, parse

MIN_INT = -(1 << 63)
MAX_INT = (1 << 63) - 1
MAX_SOURCE_BYTES = 16_384
_ARITHMETIC = {"+": operator.add, "-": operator.sub, "*": operator.mul}
_COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
_Env = dict[str, Any]


class ProofError(ValueError):
    """A source construct is outside the proof language, or a tool input is invalid."""


def _type(t: ast.TypeExpr | None) -> str:
    if isinstance(t, ast.NamedType) and not t.module_path and t.name in ("Int", "Bool"):
        return t.name
    raise ProofError("Expected an explicit Int or Bool type")


def _safe_name(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) or name in ("result", "main"):
        raise ProofError(f"Reserved or unsupported name {name!r}")


def _parse(source: str, filename: str, tool: bool) -> list[ast.FnDef]:
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ProofError(f"Expected at most {MAX_SOURCE_BYTES} bytes of Mapanare source")
    try:
        program = parse(source, filename=filename)
    except ParseError as exc:
        raise ProofError(f"{exc.line}:{exc.column}: {exc.message}") from exc
    functions: list[ast.FnDef] = []
    for definition in program.definitions:
        item = definition.definition if isinstance(definition, ast.DocComment) else definition
        if not isinstance(item, ast.FnDef) or item.type_params or item.trait_bounds:
            raise ProofError("Only ordinary, non-generic functions are supported")
        _safe_name(item.name)
        if any(f.name == item.name for f in functions):
            raise ProofError(f"Duplicate function {item.name}")
        if len(item.params) > 16 or len(item.decorators) > 16:
            raise ProofError("At most 16 parameters and 16 contracts per function")
        seen: set[str] = set()
        for param in item.params:
            _safe_name(param.name)
            if param.name in seen:
                raise ProofError(f"Duplicate parameter {param.name}")
            seen.add(param.name)
            _type(param.type_annotation)
        _type(item.return_type)
        for dec in item.decorators:
            if dec.name not in ("requires", "ensures") or len(dec.args) != 1:
                raise ProofError(
                    f"Expected @requires(condition) or @ensures(condition), got @{dec.name}"
                )
        if not any(d.name == "ensures" for d in item.decorators):
            raise ProofError(f"{item.name} needs at least one @ensures condition")
        functions.append(item)
    if tool and len(functions) != 1:
        raise ProofError("A tool must contain exactly one contracted function")
    if not 1 <= len(functions) <= 16:
        raise ProofError("Provide 1 to 16 contracted functions")
    return functions


class _Checker:
    def __init__(self, fn: ast.FnDef, inputs: _Env, z3: Any = None) -> None:
        self.fn = fn
        self.inputs = inputs
        self.names = set(inputs)
        self.z3 = z3
        self.obligations: list[tuple[Any, str, int, Any]] = []
        self.result: Any = None
        self.steps = 0
        self.nonlinear_products = 0

    def _kind(self, value: Any) -> str:
        if type(value) is bool or (self.z3 and self.z3.is_bool(value)):
            return "Bool"
        if type(value) is int or (self.z3 and self.z3.is_int(value)):
            return "Int"
        raise ProofError("Expected Int or Bool")

    def _require(self, value: Any, expected: str) -> Any:
        if self._kind(value) != expected:
            raise ProofError(f"Expected {expected}, got {self._kind(value)}")
        return value

    def _and(self, a: Any, b: Any) -> Any:
        if type(a) is bool:
            return b if a else False
        if type(b) is bool:
            return a if b else False
        return self.z3.And(a, b)

    def _not(self, a: Any) -> Any:
        return not a if type(a) is bool else self.z3.Not(a)

    def _obligation(
        self, path: Any, ok: Any, message: str, node: ast.ASTNode, result: Any = None
    ) -> None:
        violation = self._and(path, self._not(ok))
        if self.z3 is None:
            if violation:
                raise ProofError(message)
            return
        self.obligations.append((violation, message, node.span.line, result))

    def _expression(self, expr: ast.Expr, env: _Env, path: Any = None) -> Any:
        # None denotes mathematical arithmetic in a specification. In a body
        # even a statically false path must be checked for unsupported nodes.
        self.steps += 1
        if self.steps > 1024:
            raise ProofError("Proof expression budget exceeded")
        if isinstance(expr, ast.Identifier):
            if expr.name not in env:
                raise ProofError(f"Unknown contract or local name {expr.name!r}")
            return env[expr.name]
        if isinstance(expr, ast.BoolLiteral):
            return expr.value
        if isinstance(expr, ast.IntLiteral):
            if not MIN_INT <= expr.value <= (MAX_INT if path is not None else MAX_INT + 1):
                raise ProofError("Integer literal outside the supported range")
            return expr.value
        if isinstance(expr, ast.UnaryExpr) and expr.op in ("!", "-"):
            # The parser represents the smallest signed literal as negation
            # of a positive magnitude that cannot be used on its own.
            if (
                expr.op == "-"
                and isinstance(expr.operand, ast.IntLiteral)
                and expr.operand.value == -MIN_INT
            ):
                return MIN_INT
            a = self._expression(expr.operand, env, path)
            if expr.op == "!":
                return self._not(self._require(a, "Bool"))
            value = -self._require(a, "Int")
        elif isinstance(expr, ast.BinaryExpr):
            # Both operands are evaluated, including for && and ||.
            a = self._expression(expr.left, env, path)
            b = self._expression(expr.right, env, path)
            op = expr.op
            if op in ("==", "!="):
                self._require(b, self._kind(a))
                return a == b if op == "==" else a != b
            if op in ("&&", "||"):
                self._require(a, "Bool")
                self._require(b, "Bool")
                if op == "&&":
                    return self._and(a, b)
                return self._not(self._and(self._not(a), self._not(b)))
            self._require(a, "Int")
            self._require(b, "Int")
            if op in _COMPARE:
                return _COMPARE[op](a, b)
            if op not in _ARITHMETIC:
                raise ProofError(f"Unsupported operator {op!r}")
            if op == "*" and not isinstance(a, int) and not isinstance(b, int):
                self.nonlinear_products += 1
                if self.nonlinear_products > 5:
                    raise ProofError("Nonlinear multiplication budget exceeded")
            value = _ARITHMETIC[op](a, b)
        else:
            raise ProofError(f"Unsupported expression {type(expr).__name__}")
        if path is not None:
            fits = self._and(value >= MIN_INT, value <= MAX_INT)
            self._obligation(path, fits, "Signed Int overflow", expr)
            if fits is False:
                # A constant overflow already fails every path reaching it.
                # Avoid carrying enormous constants through repeated squaring.
                return 0
        return value

    def _contracts(self) -> Any:
        condition: Any = True
        for dec in self.fn.decorators:
            if dec.name == "requires":
                test = self._expression(dec.args[0], self.inputs)
                condition = self._and(condition, self._require(test, "Bool"))
        return condition

    def _branch(self, expr: ast.IfExpr, env: _Env, path: Any) -> Any:
        condition = self._require(self._expression(expr.condition, env, path), "Bool")
        left = self._block(expr.then_block, dict(env), self._and(path, condition))
        right = self._and(path, self._not(condition))
        if isinstance(expr.else_block, ast.Block):
            right = self._block(expr.else_block, dict(env), right)
        elif isinstance(expr.else_block, ast.IfExpr):
            right = self._branch(expr.else_block, dict(env), right)
        # The continuation is reachable if either arm can fall through.
        return self._not(self._and(self._not(left), self._not(right)))

    def _block(self, block: ast.Block, env: _Env, path: Any) -> Any:
        for stmt in block.stmts:
            if self.z3 is None and not path:
                break
            if isinstance(stmt, ast.LetBinding) and not stmt.mutable:
                _safe_name(stmt.name)
                if stmt.name in self.names:
                    raise ProofError(f"Shadowing is unsupported: {stmt.name}")
                self.names.add(stmt.name)
                value = self._expression(stmt.value, env, path)
                if stmt.type_annotation is not None:
                    self._require(value, _type(stmt.type_annotation))
                env[stmt.name] = value
            elif isinstance(stmt, ast.ExprStmt) and isinstance(stmt.expr, ast.IfExpr):
                path = self._branch(stmt.expr, env, path)
            elif isinstance(stmt, ast.AssertStmt) and stmt.message is None:
                test = self._require(self._expression(stmt.condition, env, path), "Bool")
                self._obligation(path, test, "Assertion failed", stmt)
            elif isinstance(stmt, ast.ReturnStmt) and stmt.value is not None:
                result = self._expression(stmt.value, env, path)
                self._require(result, _type(self.fn.return_type))
                self.result = result
                for dec in self.fn.decorators:
                    if dec.name == "ensures":
                        test = self._expression(dec.args[0], {**self.inputs, "result": result})
                        self._obligation(
                            path, self._require(test, "Bool"), "Postcondition failed", dec, result
                        )
                path = False
            else:
                raise ProofError(f"Unsupported statement {type(stmt).__name__}")
        return path

    def _execute(self) -> Any:
        remains = self._block(self.fn.body, dict(self.inputs), True)
        self._obligation(remains, False, "Missing return on a reachable path", self.fn)
        return self.result


def _verify_function(fn: ast.FnDef, z3: Any, context: Any, deadline: float) -> dict[str, Any]:
    solver = z3.Solver(ctx=context)
    params = [{"name": p.name, "type": _type(p.type_annotation)} for p in fn.params]
    report: dict[str, Any] = {
        "name": fn.name,
        "params": params,
        "return_type": _type(fn.return_type),
    }
    inputs: _Env = {}
    for param in params:
        name = param["name"]
        if param["type"] == "Int":
            x = z3.Int(name, ctx=context)
            solver.add(x >= MIN_INT, x <= MAX_INT)
        else:
            x = z3.Bool(name, ctx=context)
        inputs[name] = x
    checker = _Checker(fn, inputs, z3)
    solver.add(checker._contracts())
    checker._execute()
    report["obligations"] = len(checker.obligations)

    def _query() -> Any:
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            return z3.unknown
        solver.set(timeout=remaining)
        return solver.check()

    # A contradictory precondition must never produce a vacuous success.
    status = _query()
    if status == z3.unsat:
        return dict(report, status="failed", message="Unsatisfiable preconditions")
    if status == z3.sat:
        # Bind plain Python booleans to the same context as symbolic paths.
        bad = [
            z3.BoolVal(v, ctx=context) if type(v) is bool else v
            for v, _, _, _ in checker.obligations
        ]
        solver.add(z3.Or(*bad))
        status = _query()
        if status == z3.unsat:
            return dict(report, status="proved")
        if status == z3.sat:
            model = solver.model()

            def _value(term: Any) -> int | bool:
                if isinstance(term, int):
                    return term
                val = model.eval(term, model_completion=True)
                return bool(z3.is_true(val)) if z3.is_bool(val) else int(val.as_long())

            report["counterexample"] = {name: _value(term) for name, term in inputs.items()}
            for violation, message, line, result in checker.obligations:
                if _value(violation):
                    if result is not None:
                        report["result"] = _value(result)
                    return dict(report, status="failed", message=message, line=line)
    return dict(report, status="unknown", message="Solver timeout or inconclusive result")


def verify_source(
    source: str, filename: str = "<input>", *, timeout_ms: int = 5000, tool: bool = False
) -> dict[str, Any]:
    """Prove all functions or return a diagnostic. Only 'proved' authorizes registration."""
    report: dict[str, Any] = {"status": "error", "functions": [], "solver": None}
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        return dict(report, message="timeout_ms must be between 1 and 60000")
    try:
        z3 = importlib.import_module("z3")
        report["solver"] = "Z3 " + z3.get_version_string()
    except (ImportError, AttributeError, OSError):
        return dict(report, message="Install the proof solver with pip install 'mapanare[proofs]'")
    try:
        functions = _parse(source, filename, tool)
        context = z3.Context()
        deadline = time.monotonic() + timeout_ms / 1000
        for fn in functions:
            report["functions"].append(_verify_function(fn, z3, context, deadline))
        statuses = {f["status"] for f in report["functions"]}
        report["status"] = next(s for s in ("failed", "unknown", "proved") if s in statuses)
    except (ValueError, RecursionError, z3.Z3Exception) as exc:
        report["message"] = str(exc)[:500]
    return report


def _call(source: str, arguments: dict[str, Any]) -> _Checker:
    fn = _parse(source, "<tool>", True)[0]
    if not isinstance(arguments, dict) or set(arguments) != {p.name for p in fn.params}:
        raise ProofError(
            "Expected exactly these arguments: " + ", ".join(p.name for p in fn.params)
        )
    inputs = {p.name: arguments[p.name] for p in fn.params}
    checker = _Checker(fn, inputs)
    for p in fn.params:
        value = checker._require(inputs[p.name], _type(p.type_annotation))
        if type(value) is int and not MIN_INT <= value <= MAX_INT:
            raise ProofError("Argument outside signed Int range")
    if not checker._contracts():
        raise ProofError("Arguments violate @requires precondition")
    return checker


def validate_call(source: str, arguments: dict[str, Any]) -> list[int | bool]:
    """Check the exact names, scalar types, ranges and preconditions of a registered tool."""
    return list(_call(source, arguments).inputs.values())


def evaluate_call(source: str, arguments: dict[str, Any]) -> int | bool:
    """Evaluate a registered function independently of its compiled implementation."""
    value = _call(source, arguments)._execute()
    if not isinstance(value, int):
        raise ProofError("Expected an Int or Bool result")
    return value
