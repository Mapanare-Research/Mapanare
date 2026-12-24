"""Mapanare parser -- builds AST from token stream."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextvars import ContextVar
from functools import cached_property
from pathlib import Path
from typing import Any

from lark import Lark, Token, Transformer
from lark.exceptions import UnexpectedCharacters, UnexpectedToken

from mapanare.ast_nodes import (
    AgentDef,
    AgentInput,
    AgentOutput,
    AssertStmt,
    AssignExpr,
    ASTNode,
    AsyncFnDef,
    AwaitExpr,
    BinaryExpr,
    Block,
    BoolLiteral,
    BreakStmt,
    CallExpr,
    ChainedCompare,
    CharLiteral,
    CompClause,
    Comprehension,
    ConstDef,
    ConstructExpr,
    ConstructorPattern,
    ContinueStmt,
    Decorator,
    Definition,
    DocComment,
    EnumDef,
    EnumVariant,
    ErrorPropExpr,
    ExportDef,
    Expr,
    ExprStmt,
    ExternFnDef,
    FieldAccessExpr,
    FieldInit,
    FieldPattern,
    FloatLiteral,
    FnDef,
    FnType,
    ForAwaitLoop,
    ForLoop,
    GenericType,
    Identifier,
    IdentPattern,
    IfExpr,
    IfLetExpr,
    ImplDef,
    ImportDef,
    IndexExpr,
    IndexItem,
    InterpString,
    IntLiteral,
    LambdaExpr,
    LetBinding,
    LetDestructure,
    LetElseStmt,
    ListLiteral,
    LiteralPattern,
    MapEntry,
    MapLiteral,
    MatchArm,
    MatchExpr,
    MethodCallExpr,
    ModuleLetDef,
    NamedType,
    NamespaceAccessExpr,
    NoneLiteral,
    OrPattern,
    Param,
    PassStmt,
    Pattern,
    PipeDef,
    PipeExpr,
    PrintStmt,
    Program,
    RangeExpr,
    ReturnStmt,
    SendExpr,
    SignalExpr,
    Span,
    SpawnExpr,
    Stmt,
    StringLiteral,
    StructDef,
    StructField,
    StructPattern,
    StructUpdate,
    SyncExpr,
    TensorLiteral,
    TensorType,
    TraitDef,
    TraitMethod,
    TypeAlias,
    TypeExpr,
    TypeParam,
    UnaryExpr,
    WhileLetStmt,
    WhileLoop,
    WildcardPattern,
)


class ParseError(Exception):
    """Raised when parsing fails."""

    def __init__(
        self,
        message: str,
        line: int = 0,
        column: int = 0,
        filename: str = "<input>",
    ) -> None:
        self.message = message
        self.line = line
        self.column = column
        self.filename = filename
        super().__init__(f"{filename}:{line}:{column}: {message}")


class ParseErrors(Exception):
    """Raised when parsing finds multiple errors (with error recovery)."""

    def __init__(self, errors: list[ParseError], program: Program | None = None) -> None:
        self.errors = errors
        self.program = program
        msgs = "\n".join(str(e) for e in errors)
        super().__init__(f"Parse errors ({len(errors)}):\n{msgs}")


# The line in the source for each line that the grammar sees, while parsing.
# The two differ because closing a colon block adds a line with a ``}``.
_source_lines: ContextVar[list[int] | None] = ContextVar("_source_lines", default=None)


def _source_line(line: int | None) -> int:
    lines = _source_lines.get()
    if lines is None or not line:
        return line or 0
    return lines[min(line, len(lines)) - 1]


def _span_from_token(t: Token) -> Span:
    return Span(
        line=_source_line(t.line),
        column=t.column or 0,
        end_line=_source_line(t.end_line or t.line),
        end_column=t.end_column or (t.column or 0) + len(str(t)),
    )


def _child_span(child: Any) -> tuple[int, int, int, int] | None:
    """Extract (start_line, start_col, end_line, end_col) from a child."""
    if isinstance(child, Token):
        sl = child.line or 0
        if sl == 0:
            return None
        sc = child.column or 0
        end = child.end_column or (sc + len(str(child)))
        return (_source_line(sl), sc, _source_line(child.end_line or sl), end)
    if isinstance(child, ASTNode):
        sl = child.span.line
        if sl == 0:
            return None
        sc = child.span.column
        return (sl, sc, child.span.end_line or sl, child.span.end_column or sc)
    return None


def _span_from_children(children: list[Any] | tuple[Any, ...]) -> Span:
    """Build a Span covering all children (tokens + AST nodes).

    Optimized: scans from the front for start position, from the back for
    end position, avoiding full iteration when possible.
    """
    first_line = 0
    first_col = 0
    last_line = 0
    last_col = 0

    # Find first child with a valid span (start position)
    for child in children:
        span = _child_span(child)
        if span is not None:
            first_line, first_col = span[0], span[1]
            last_line, last_col = span[2], span[3]
            break
    else:
        return Span()

    # Find last child with a valid span (end position)
    for child in reversed(children):
        span = _child_span(child)
        if span is not None:
            if (span[2], span[3]) > (last_line, last_col):
                last_line, last_col = span[2], span[3]
            break

    return Span(
        line=first_line,
        column=first_col,
        end_line=last_line,
        end_column=last_col,
    )


def _unescape(s: str) -> str:
    """Process escape sequences in a string literal."""
    return (
        s.replace("\\n", "\n")
        .replace("\\t", "\t")
        .replace("\\r", "\r")
        .replace("\\\\", "\x00")  # temp placeholder
        .replace('\\"', '"')
        .replace("\\0", "\0")
        .replace("\x00", "\\")  # restore backslashes
    )


def _split_interp(s: str) -> list[tuple[str, str]] | None:
    """Split a string into literal and interpolation parts.

    Returns None if no interpolation is found.
    Returns list of ('lit', text) and ('expr', text) tuples.
    """
    parts: list[tuple[str, str]] = []
    i = 0
    buf: list[str] = []
    found = False

    while i < len(s):
        # Check for escaped dollar: \$
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "$":
            buf.append("$")
            i += 2
            continue
        # Check for ${
        if s[i] == "$" and i + 1 < len(s) and s[i + 1] == "{":
            found = True
            # Flush literal buffer
            if buf:
                parts.append(("lit", "".join(buf)))
                buf = []
            # Find matching }
            depth = 1
            j = i + 2
            while j < len(s) and depth > 0:
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                elif s[j] == "\\" and j + 1 < len(s):
                    j += 1  # skip escaped char
                j += 1
            expr_text = s[i + 2 : j - 1]
            parts.append(("expr", expr_text))
            i = j
            continue
        buf.append(s[i])
        i += 1

    if not found:
        return None

    if buf:
        parts.append(("lit", "".join(buf)))
    return parts


def _parse_interp_expr(expr_text: str, parent_span: Span) -> Expr:
    """Parse an interpolated expression using the Mapanare parser."""
    # Wrap in a minimal program: fn __interp__() -> Void { return <expr> }
    wrapper = f"fn __interp__() {{ return {expr_text} }}"
    try:
        program = parse(wrapper, filename="<interp>", line=parent_span.line)
        # Extract the expression from the return statement
        if program.definitions:
            fn_def = program.definitions[0]
            if isinstance(fn_def, FnDef) and fn_def.body.stmts:
                stmt = fn_def.body.stmts[0]
                if isinstance(stmt, ReturnStmt) and stmt.value is not None:
                    return stmt.value
    except Exception:
        pass
    # Fallback: treat as identifier
    return Identifier(name=expr_text.strip(), span=parent_span)


def _parse_int_token(t: Token) -> int:
    s = str(t).replace("_", "")
    if t.type == "HEX_INT":
        return int(s, 16)
    if t.type == "BIN_INT":
        return int(s, 2)
    if t.type == "OCT_INT":
        return int(s, 8)
    return int(s)


# Tokens to filter out when processing children
_SKIP = frozenset(
    {
        "KW_FN",
        "KW_LET",
        "KW_AGENT",
        "KW_PIPE",
        "KW_STRUCT",
        "KW_ENUM",
        "KW_TYPE",
        "KW_IMPL",
        "KW_TRAIT",
        "KW_FOR",
        "KW_IF",
        "KW_ELSE",
        "KW_MATCH",
        "KW_FOR",
        "KW_WHILE",
        "KW_IN",
        "KW_RETURN",
        "KW_IMPORT",
        "KW_EXPORT",
        "KW_SPAWN",
        "KW_SYNC",
        "KW_SIGNAL",
        "KW_STREAM",
        "KW_INPUT",
        "KW_OUTPUT",
        "KW_TENSOR",
        "KW_WILDCARD",
        "KW_TRUE",
        "KW_FALSE",
        "KW_NONE",
        "LPAREN",
        "RPAREN",
        "LBRACE",
        "RBRACE",
        "LBRACKET",
        "RBRACKET",
        "COMMA",
        "COLON",
        "SEMICOLON",
        "ASSIGN",
        "ARROW",
        "FAT_ARROW",
        "PIPE_OP",
        "DOUBLE_COLON",
        "DOT",
        "QUESTION",
        "SEND",
        "PLUS_ASSIGN",
        "MINUS_ASSIGN",
        "STAR_ASSIGN",
        "SLASH_ASSIGN",
        "RANGE",
        "RANGE_INCL",
        "LT",
        "GT",
        "LE",
        "GE",
        "EQ",
        "NE",
        "AND",
        "OR",
        "PLUS",
        "MINUS",
        "STAR",
        "SLASH",
        "PERCENT",
        "BANG",
        "AT",
    }
)

# Tokens we keep: KW_PUB, KW_MUT, KW_SELF, NAME, literal tokens
_KEEP = frozenset(
    {
        "KW_PUB",
        "KW_MUT",
        "KW_SELF",
        "NAME",
        "DEC_INT",
        "HEX_INT",
        "BIN_INT",
        "OCT_INT",
        "FLOAT_LIT",
        "STRING_LIT",
        "CHAR_LIT",
        "DOC_COMMENT",
    }
)


def _filter(args: tuple[Any, ...] | list[Any]) -> list[Any]:
    """Keep NAME, KW_PUB, KW_MUT tokens and all non-token children."""
    return [a for a in args if not isinstance(a, Token) or a.type in _KEEP]


def _has_pub_prefix(children: list[Any]) -> bool:
    """Check if children start with KW_PUB or PLUS (+ pub prefix)."""
    for c in children:
        if isinstance(c, Token):
            if c.type in ("KW_PUB", "PLUS"):
                return True
            if c.type not in ("_NL", "SEMICOLON", "NEWLINE"):
                return False
    return False


class MapanareTransformer(Transformer):  # type: ignore[type-arg]
    """Transforms Lark parse tree into Mapanare AST nodes."""

    # ------------------------------------------------------------------
    # Program
    # ------------------------------------------------------------------

    def start(self, children: list[Any]) -> Program:
        definitions: list[Definition] = []
        top_level_stmts: list[Stmt] = []

        for child in children:
            if isinstance(child, Definition):
                definitions.append(child)
            elif isinstance(child, LetBinding) and not child.mutable:
                # Top-level immutable let → module constant
                type_name = ""
                if child.type_annotation is not None:
                    type_name = getattr(child.type_annotation, "name", "")
                definitions.append(
                    ModuleLetDef(
                        name=child.name,
                        type_name=type_name,
                        value=child.value,
                        span=child.span,
                    )
                )
            elif isinstance(child, LetBinding) and child.mutable:
                raise ParseError(
                    "E420: 'let mut' is block-scoped; "
                    f"use 'const {child.name} = ...' at module scope, "
                    "or wrap in fn main() for mutable state"
                )
            elif isinstance(child, Stmt):
                top_level_stmts.append(child)
            elif isinstance(child, Expr):
                top_level_stmts.append(ExprStmt(expr=child))

        has_main = any(isinstance(d, FnDef) and d.name == "main" for d in definitions)

        if top_level_stmts and has_main:
            raise ParseError("cannot mix top-level statements with explicit fn main()")

        if top_level_stmts and not has_main:
            synthetic_main = FnDef(
                name="main",
                public=False,
                type_params=[],
                params=[],
                return_type=None,
                body=Block(stmts=top_level_stmts),
                decorators=[],
            )
            definitions.append(synthetic_main)

        return Program(definitions=definitions, span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Literals
    # ------------------------------------------------------------------

    def int_lit(self, children: list[Any]) -> IntLiteral:
        t = children[0]
        return IntLiteral(value=_parse_int_token(t), span=_span_from_token(t))

    def float_lit(self, children: list[Any]) -> FloatLiteral:
        t = children[0]
        return FloatLiteral(value=float(str(t).replace("_", "")), span=_span_from_token(t))

    def string_lit(self, children: list[Any]) -> StringLiteral | InterpString:
        t = children[0]
        raw = str(t)
        # Triple-quoted strings: strip """ delimiters
        if raw.startswith('"""'):
            value = raw[3:-3]
        else:
            value = raw[1:-1]
        span = _span_from_token(t)
        # Check for interpolation: ${...}
        parts = _split_interp(value)
        if parts is None:
            # Process escape sequences (\n, \t, etc.) for the LLVM backend
            return StringLiteral(value=_unescape(value), span=span)
        # Build InterpString with mixed literal/expr parts
        interp_parts: list[Expr] = []
        for kind, text in parts:
            if kind == "lit":
                interp_parts.append(StringLiteral(value=text, span=span))
            else:
                # Parse the expression text using Mapanare parser
                expr_node = _parse_interp_expr(text, span)
                interp_parts.append(expr_node)
        return InterpString(parts=interp_parts, span=span)

    def char_lit(self, children: list[Any]) -> CharLiteral:
        t = children[0]
        return CharLiteral(value=str(t)[1:-1], span=_span_from_token(t))

    def bool_true(self, children: list[Any]) -> BoolLiteral:
        return BoolLiteral(value=True, span=_span_from_children(children))

    def bool_false(self, children: list[Any]) -> BoolLiteral:
        return BoolLiteral(value=False, span=_span_from_children(children))

    def none_lit(self, children: list[Any]) -> NoneLiteral:
        return NoneLiteral(span=_span_from_children(children))

    def ident(self, children: list[Any]) -> Identifier:
        t = children[0]
        return Identifier(name=str(t), span=_span_from_token(t))

    # ------------------------------------------------------------------
    # Type expressions
    # ------------------------------------------------------------------

    def named_type(self, children: list[Any]) -> NamedType:
        names = [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]
        return NamedType(
            name=names[-1],
            module_path=names[:-1],
            span=_span_from_children(children),
        )

    def generic_type(self, children: list[Any]) -> GenericType:
        names = [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]
        args = [a for a in children if isinstance(a, TypeExpr)]
        return GenericType(
            name=names[-1],
            module_path=names[:-1],
            args=args,
            span=_span_from_children(children),
        )

    def tensor_type(self, children: list[Any]) -> TensorType:
        items = _filter(children)
        elem = items[0]
        dims = [a for a in items[1:] if isinstance(a, Expr)]
        return TensorType(element_type=elem, shape=dims, span=_span_from_children(children))

    def fn_type(self, children: list[Any]) -> FnType:
        items = _filter(children)
        types = [a for a in items if isinstance(a, TypeExpr)]
        if not types:
            return FnType(span=_span_from_children(children))
        return FnType(
            param_types=types[:-1], return_type=types[-1], span=_span_from_children(children)
        )

    def type_params(self, children: list[Any]) -> list[TypeParam]:
        return [c for c in children if isinstance(c, TypeParam)]

    def type_param(self, children: list[Any]) -> TypeParam:
        items = _filter(children)
        name = str(items[0])
        bound: str | None = None
        if len(items) > 1 and isinstance(items[1], Token) and items[1].type == "NAME":
            bound = str(items[1])
        return TypeParam(name=name, bound=bound, span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Parameters
    # ------------------------------------------------------------------

    def param(self, children: list[Any]) -> Param:
        items = _filter(children)
        return Param(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    def param_list(self, children: list[Any]) -> list[Param]:
        result: list[Param] = []
        for c in children:
            if isinstance(c, Param):
                result.append(c)
            elif isinstance(c, Token) and c.type == "KW_SELF":
                result.append(Param(name="self"))
        return result

    def self_typed_param(self, children: list[Any]) -> Param:
        items = _filter(children)
        # items = [KW_SELF token, TypeExpr]
        type_ann = next((i for i in items if isinstance(i, TypeExpr)), None)
        return Param(name="self", type_annotation=type_ann, span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Block and statements
    # ------------------------------------------------------------------

    def block(self, children: list[Any]) -> Block:
        stmts: list[Stmt] = []
        for c in children:
            if isinstance(c, Expr):
                stmts.append(ExprStmt(expr=c))
            elif isinstance(c, Stmt):
                stmts.append(c)
        return Block(stmts=stmts, span=_span_from_children(children))

    def let_stmt(self, children: list[Any]) -> LetBinding:
        items = _filter(children)
        mutable = False
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_MUT":
            mutable = True
            idx += 1
        name = str(items[idx])
        idx += 1
        type_ann: TypeExpr | None = None
        if idx < len(items) - 1 and isinstance(items[idx], TypeExpr):
            type_ann = items[idx]
            idx += 1
        value = items[idx]
        return LetBinding(
            name=name,
            mutable=mutable,
            type_annotation=type_ann,
            value=value,
            span=_span_from_children(children),
        )

    # v5.20.0 Te.5.D: let destructuring.
    def let_dest_stmt(self, children: list[Any]) -> LetDestructure:
        items = _filter(children)
        mutable = False
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_MUT":
            mutable = True
            idx += 1
        pattern = items[idx]
        assert isinstance(pattern, StructPattern)
        idx += 1
        type_ann: TypeExpr | None = None
        if idx < len(items) - 1 and isinstance(items[idx], TypeExpr):
            type_ann = items[idx]
            idx += 1
        value = items[idx]
        return LetDestructure(
            pattern=pattern,
            mutable=mutable,
            type_annotation=type_ann,
            value=value,
            span=_span_from_children(children),
        )

    def struct_dest_pat(self, children: list[Any]) -> StructPattern:
        # NAME LBRACE field_dest_list? RBRACE
        # field_dest_list (when present) returns a tuple
        # (list[FieldPattern], has_rest: bool).
        items = _filter(children)
        name = str(items[0])
        fields: list[FieldPattern] = []
        has_rest = False
        for it in items[1:]:
            if isinstance(it, tuple):
                fields, has_rest = it
                break
        return StructPattern(
            name=name,
            fields=fields,
            has_rest=has_rest,
            span=_span_from_children(children),
        )

    def field_dest_list(self, children: list[Any]) -> tuple[list[FieldPattern], bool]:
        # Two productions:
        #   field_dest (COMMA field_dest)* (COMMA RANGE)? COMMA?
        #   RANGE COMMA?
        # RANGE is a Token (not in _KEEP) so _filter strips it; we
        # detect it by walking the raw children list.
        fields: list[FieldPattern] = []
        has_rest = False
        for c in children:
            if isinstance(c, Token):
                if c.type == "RANGE":
                    has_rest = True
            elif isinstance(c, FieldPattern):
                fields.append(c)
        return fields, has_rest

    def field_dest(self, children: list[Any]) -> FieldPattern:
        # KW_MUT? NAME (COLON struct_dest_pat)?
        items = _filter(children)
        mutable = False
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_MUT":
            mutable = True
            idx += 1
        name = str(items[idx])
        idx += 1
        sub: Pattern | None = None
        if idx < len(items) and isinstance(items[idx], Pattern):
            sub = items[idx]
            # `mut` on a nested-pattern field is meaningless — the
            # outer name isn't bound. Quietly discard the flag (or
            # we could error, but a quiet drop avoids surprising
            # users; spec is explicit in design D4).
            if sub is not None:
                mutable = False
        return FieldPattern(
            name=name,
            mutable=mutable,
            sub_pattern=sub,
            span=_span_from_children(children),
        )

    def const_def(self, children: list[Any]) -> ConstDef:
        """v4.55.0: ``const NAME: TYPE = EXPR`` — real const definition."""
        items = _filter(children)
        name = str(items[0])
        type_expr = items[1]  # full TypeExpr, not collapsed to .name
        value = items[2]
        return ConstDef(
            name=name,
            type_expr=type_expr,
            value=value,
            span=_span_from_children(children),
        )

    def return_stmt(self, children: list[Any]) -> ReturnStmt:
        items = _filter(children)
        value = items[0] if items else None
        return ReturnStmt(value=value, span=_span_from_children(children))

    def break_stmt(self, children: list[Any]) -> BreakStmt:
        return BreakStmt(span=_span_from_children(children))

    def continue_stmt(self, children: list[Any]) -> ContinueStmt:
        return ContinueStmt(span=_span_from_children(children))

    def pass_stmt(self, children: list[Any]) -> PassStmt:
        return PassStmt(span=_span_from_children(children))

    def assert_stmt(self, children: list[Any]) -> AssertStmt:
        items = _filter(children)
        condition = items[0]
        message = items[1] if len(items) > 1 else None
        return AssertStmt(condition=condition, message=message, span=_span_from_children(children))

    def di_stmt(self, children: list[Any]) -> Any:
        items = _filter(children)
        return PrintStmt(expr=items[0], span=_span_from_children(children))

    def for_stmt(self, children: list[Any]) -> ForLoop:
        items = _filter(children)
        name = str(items[0])
        iterable = items[1]
        body = items[2]
        return ForLoop(
            var_name=name, iterable=iterable, body=body, span=_span_from_children(children)
        )

    def for_await_stmt(self, children: list[Any]) -> ForAwaitLoop:
        items = _filter(children)
        name = str(items[0])
        iterable = items[1]
        body = items[2]
        return ForAwaitLoop(
            var_name=name, iterable=iterable, body=body, span=_span_from_children(children)
        )

    def while_stmt(self, children: list[Any]) -> WhileLoop:
        items = _filter(children)
        condition = items[0]
        body = items[1]
        return WhileLoop(condition=condition, body=body, span=_span_from_children(children))

    # v5.20.0 Te.5.E: `while let <pattern> = <scrutinee> { body }`.
    def while_let_stmt(self, children: list[Any]) -> WhileLetStmt:
        items = _filter(children)
        # Items: pattern, scrutinee, body
        pattern, scrutinee, body = items[0], items[1], items[2]
        return WhileLetStmt(
            pattern=pattern,
            scrutinee=scrutinee,
            body=body,
            span=_span_from_children(children),
        )

    # v5.20.0 Te.5.E: `let <pattern> = <scrutinee> else { ... }`.
    def let_else_stmt(self, children: list[Any]) -> LetElseStmt:
        items = _filter(children)
        # Items: pattern, scrutinee, else_block
        pattern, scrutinee, else_block = items[0], items[1], items[2]
        return LetElseStmt(
            pattern=pattern,
            scrutinee=scrutinee,
            else_block=else_block,
            span=_span_from_children(children),
        )

    def expr_stmt(self, children: list[Any]) -> ExprStmt:
        return ExprStmt(expr=children[0], span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Binary operators
    # ------------------------------------------------------------------

    def add_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="+", right=items[1], span=_span_from_children(children))

    def sub_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="-", right=items[1], span=_span_from_children(children))

    def mul_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="*", right=items[1], span=_span_from_children(children))

    def div_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="/", right=items[1], span=_span_from_children(children))

    def mod_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="%", right=items[1], span=_span_from_children(children))

    def matmul_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(left=items[0], op="@", right=items[1], span=_span_from_children(children))

    def cmp_tail(self, children: list[Any]) -> tuple[str, Expr]:
        # children = [op_token, pipe_expr] — keep the op Token verbatim;
        # _filter would drop it because cmp ops are not in _KEEP.
        op_tok = children[0]
        rhs = children[1]
        return (str(op_tok), rhs)

    def cmp_chain(self, children: list[Any]) -> Expr:
        # children = [first_operand, cmp_tail_tuple, cmp_tail_tuple, ...]
        first = children[0]
        tails = children[1:]
        # Single comparison: preserve legacy BinaryExpr shape (byte-identical IR).
        if len(tails) == 1:
            op_str, rhs = tails[0]
            return BinaryExpr(left=first, op=op_str, right=rhs, span=_span_from_children(children))
        # Chained: 2+ comparisons → ChainedCompare(operands, ops)
        operands: list[Expr] = [first]
        ops: list[str] = []
        for op_str, rhs in tails:
            ops.append(op_str)
            operands.append(rhs)
        return ChainedCompare(operands=operands, ops=ops, span=_span_from_children(children))

    def and_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(
            left=items[0], op="&&", right=items[1], span=_span_from_children(children)
        )

    def or_op(self, children: list[Any]) -> BinaryExpr:
        items = _filter(children)
        return BinaryExpr(
            left=items[0], op="||", right=items[1], span=_span_from_children(children)
        )

    def pipe_op(self, children: list[Any]) -> PipeExpr:
        items = _filter(children)
        return PipeExpr(left=items[0], right=items[1], span=_span_from_children(children))

    def range_op(self, children: list[Any]) -> RangeExpr:
        items = _filter(children)
        return RangeExpr(
            start=items[0], end=items[1], inclusive=False, span=_span_from_children(children)
        )

    def range_step_op(self, children: list[Any]) -> RangeExpr:
        # v5.45.0 Ts.3.A — `start..end:step`.
        items = _filter(children)
        return RangeExpr(
            start=items[0],
            end=items[1],
            inclusive=False,
            step=items[2],
            span=_span_from_children(children),
        )

    def range_incl_op(self, children: list[Any]) -> RangeExpr:
        items = _filter(children)
        return RangeExpr(
            start=items[0], end=items[1], inclusive=True, span=_span_from_children(children)
        )

    def range_incl_step_op(self, children: list[Any]) -> RangeExpr:
        # v5.45.0 Ts.3.A — `start..=end:step`.
        items = _filter(children)
        return RangeExpr(
            start=items[0],
            end=items[1],
            inclusive=True,
            step=items[2],
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Unary
    # ------------------------------------------------------------------

    def neg_op(self, children: list[Any]) -> UnaryExpr:
        items = _filter(children)
        return UnaryExpr(op="-", operand=items[0], span=_span_from_children(children))

    def not_op(self, children: list[Any]) -> UnaryExpr:
        items = _filter(children)
        return UnaryExpr(op="!", operand=items[0], span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Postfix
    # ------------------------------------------------------------------

    def call_expr(self, children: list[Any]) -> CallExpr:
        items = _filter(children)
        callee = items[0]
        call_args = self._flatten_args(items[1:])
        return CallExpr(callee=callee, args=call_args, span=_span_from_children(children))

    def method_call_expr(self, children: list[Any]) -> MethodCallExpr:
        items = _filter(children)
        obj = items[0]
        method = str(items[1])
        call_args = self._flatten_args(items[2:])
        return MethodCallExpr(
            object=obj, method=method, args=call_args, span=_span_from_children(children)
        )

    def generic_call_expr(self, children: list[Any]) -> CallExpr:
        items = _filter(children)
        name = str(items[0])
        type_args: list[TypeExpr] = []
        call_args: list[Expr] = []
        for item in items[1:]:
            if isinstance(item, TypeExpr):
                type_args.append(item)
            elif isinstance(item, list):
                call_args.extend(item)
            elif isinstance(item, Expr):
                call_args.append(item)
        return CallExpr(
            callee=Identifier(name=name, span=_span_from_children(children)),
            type_args=type_args,
            args=call_args,
            span=_span_from_children(children),
        )

    def field_access(self, children: list[Any]) -> FieldAccessExpr:
        items = _filter(children)
        return FieldAccessExpr(
            object=items[0], field_name=str(items[1]), span=_span_from_children(children)
        )

    def index_expr(self, children: list[Any]) -> IndexExpr:
        items = _filter(children)
        # items[0] is the object; items[1:] are Expr
        # v4.45.0: detect RangeExpr → IndexItem("range"), Identifier("_") → IndexItem("wildcard")
        idx_items: list[IndexItem] = []
        for c in items[1:]:
            if isinstance(c, RangeExpr):
                idx_items.append(
                    IndexItem(
                        kind="range",
                        start=c.start,
                        end=c.end,
                        step=c.step,
                        span=getattr(c, "span", Span()),
                    )
                )
            elif isinstance(c, Identifier) and c.name == "_":
                idx_items.append(IndexItem(kind="wildcard", span=getattr(c, "span", Span())))
            elif isinstance(c, Expr):
                idx_items.append(IndexItem(kind="scalar", expr=c, span=getattr(c, "span", Span())))
        return IndexExpr(object=items[0], indices=idx_items, span=_span_from_children(children))

    def error_prop(self, children: list[Any]) -> ErrorPropExpr:
        items = _filter(children)
        return ErrorPropExpr(expr=items[0], span=_span_from_children(children))

    def arg_list(self, children: list[Any]) -> list[Expr]:
        return [c for c in children if isinstance(c, Expr)]

    # ------------------------------------------------------------------
    # Assignment / Send
    # ------------------------------------------------------------------

    def assign(self, children: list[Any]) -> AssignExpr:
        items = _filter(children)
        return AssignExpr(
            target=items[0], op="=", value=items[1], span=_span_from_children(children)
        )

    def assign_add(self, children: list[Any]) -> AssignExpr:
        items = _filter(children)
        return AssignExpr(
            target=items[0], op="+=", value=items[1], span=_span_from_children(children)
        )

    def assign_sub(self, children: list[Any]) -> AssignExpr:
        items = _filter(children)
        return AssignExpr(
            target=items[0], op="-=", value=items[1], span=_span_from_children(children)
        )

    def assign_mul(self, children: list[Any]) -> AssignExpr:
        items = _filter(children)
        return AssignExpr(
            target=items[0], op="*=", value=items[1], span=_span_from_children(children)
        )

    def assign_div(self, children: list[Any]) -> AssignExpr:
        items = _filter(children)
        return AssignExpr(
            target=items[0], op="/=", value=items[1], span=_span_from_children(children)
        )

    def send_expr(self, children: list[Any]) -> SendExpr:
        items = _filter(children)
        return SendExpr(target=items[0], value=items[1], span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Namespace, list, paren
    # ------------------------------------------------------------------

    def namespace_access(self, children: list[Any]) -> NamespaceAccessExpr:
        names = [c for c in children if isinstance(c, Token) and c.type == "NAME"]
        return NamespaceAccessExpr(
            namespace=str(names[0]), member=str(names[1]), span=_span_from_children(children)
        )

    def list_lit(self, children: list[Any]) -> ListLiteral:
        return ListLiteral(
            elements=[c for c in children if isinstance(c, Expr)],
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Tensor literal (v4.42.0)
    # ------------------------------------------------------------------

    def tensor_literal(self, children: list[Any]) -> TensorLiteral:
        """Transform a tensor literal: Tensor<Type>[body].

        Walks the nested body tree, flattens elements to row-major order,
        infers shape from nesting depth + per-level counts, and detects
        jagged arrays (sibling sub-arrays with different lengths).
        """
        items = _filter(children)
        elem_type = items[0]  # TypeExpr from the <Type> part
        # items[1] is the tensor_body result — a list of Expr (1D) or list-of-lists (nD)
        body = items[1] if len(items) > 1 and isinstance(items[1], list) else []

        shape: list[int] = []
        flat: list[Expr] = []
        span = _span_from_children(children)

        def _walk(nodes: list[Any], depth: int) -> None:
            """Recursively walk tensor body, flattening and tracking shape."""
            if depth >= len(shape):
                shape.append(len(nodes))
            elif shape[depth] != len(nodes):
                raise ParseError(
                    f"tensor literal shape mismatch at depth {depth}: "
                    f"expected {shape[depth]} elements, got {len(nodes)}",
                    line=span.line,
                    column=span.column,
                )
            for node in nodes:
                if isinstance(node, list):
                    _walk(node, depth + 1)
                elif isinstance(node, Expr):
                    flat.append(node)
                # Skip Token/non-Expr items (commas, brackets)

        _walk(body, 0)
        return TensorLiteral(element_type=elem_type, shape=shape, elements=flat, span=span)

    def tensor_body(self, children: list[Any]) -> list[Any]:
        """Collect tensor body elements (mix of Expr and nested lists)."""
        return [c for c in children if isinstance(c, (Expr, list))]

    def tensor_nested(self, children: list[Any]) -> list[Any]:
        """A nested [tensor_body] returns the body's list."""
        for c in children:
            if isinstance(c, list):
                return c
        return []

    def tensor_neg(self, children: list[Any]) -> UnaryExpr:
        """Negated tensor element: -expr."""
        items = _filter(children)
        operand = items[0] if items else Expr()
        return UnaryExpr(op="-", operand=operand, span=_span_from_children(children))

    def map_lit(self, children: list[Any]) -> MapLiteral:
        return MapLiteral(
            entries=[c for c in children if isinstance(c, MapEntry)],
            span=_span_from_children(children),
        )

    def map_entry(self, children: list[Any]) -> MapEntry:
        exprs = [c for c in children if isinstance(c, Expr)]
        return MapEntry(key=exprs[0], value=exprs[1], span=_span_from_children(children))

    # ------------------------------------------------------------------
    # v5.15.0 Te.2.B/C — list + map comprehensions
    # ------------------------------------------------------------------

    def comp_clause(self, children: list[Any]) -> CompClause:
        names = [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]
        exprs = [c for c in children if isinstance(c, Expr)]
        target = names[0] if names else "_"
        # The first Expr is the iterable; remaining Exprs are if-conditions.
        iter_expr = exprs[0] if exprs else Expr()
        conditions = exprs[1:]
        return CompClause(
            target=target,
            iter=iter_expr,
            conditions=conditions,
            span=_span_from_children(children),
        )

    def list_comp(self, children: list[Any]) -> Comprehension:
        exprs = [c for c in children if isinstance(c, Expr)]
        clauses = [c for c in children if isinstance(c, CompClause)]
        element = exprs[0] if exprs else Expr()
        return Comprehension(
            kind="list",
            element=element,
            clauses=clauses,
            span=_span_from_children(children),
        )

    def map_comp(self, children: list[Any]) -> Comprehension:
        exprs = [c for c in children if isinstance(c, Expr)]
        clauses = [c for c in children if isinstance(c, CompClause)]
        key = exprs[0] if exprs else Expr()
        value = exprs[1] if len(exprs) > 1 else Expr()
        return Comprehension(
            kind="map",
            key=key,
            value=value,
            clauses=clauses,
            span=_span_from_children(children),
        )

    def construct_expr(self, children: list[Any]) -> "ConstructExpr | StructUpdate":
        # v5.20.0 Te.5.C: detect `..base` (RANGE token followed by an Expr).
        # If present, everything before RANGE is overrides; the Expr after
        # RANGE is the base. Otherwise it's a regular ConstructExpr.
        name: str | None = None
        overrides: list[FieldInit] = []
        base: Expr | None = None
        saw_range = False
        for c in children:
            if isinstance(c, Token):
                if c.type == "NAME" and name is None:
                    name = str(c)
                elif c.type == "RANGE":
                    saw_range = True
            elif isinstance(c, FieldInit):
                overrides.append(c)
            elif isinstance(c, Expr) and saw_range and base is None:
                base = c
        if saw_range and base is not None:
            return StructUpdate(
                name=name or "",
                overrides=overrides,
                base=base,
                span=_span_from_children(children),
            )
        return ConstructExpr(
            name=name or "",
            fields=overrides,
            span=_span_from_children(children),
        )

    def field_init(self, children: list[Any]) -> FieldInit:
        items = _filter(children)
        name = str(items[0])
        value = items[1] if len(items) > 1 else Identifier(name=name)
        return FieldInit(name=name, value=value, span=_span_from_children(children))

    def paren_expr(self, children: list[Any]) -> Expr:
        items = _filter(children)
        result: Expr = items[0]
        result.span = _span_from_children(children)
        return result

    def tuple_expr(self, children: list[Any]) -> ListLiteral:
        return ListLiteral(
            elements=[c for c in children if isinstance(c, Expr)],
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Spawn / Sync / Signal
    # ------------------------------------------------------------------

    def spawn_expr(self, children: list[Any]) -> SpawnExpr:
        items = _filter(children)
        name = str(items[0])
        call_args = self._flatten_args(items[1:])
        return SpawnExpr(
            callee=Identifier(name=name), args=call_args, span=_span_from_children(children)
        )

    def self_expr(self, children: list[Any]) -> Identifier:
        return Identifier(name="self", span=_span_from_children(children))

    def stream_expr(self, children: list[Any]) -> CallExpr:
        items = _filter(children)
        return CallExpr(
            callee=Identifier(name="stream"),
            args=[items[0]] if items else [],
            span=_span_from_children(children),
        )

    def decorated_def(self, children: list[Any]) -> Definition:
        items = _filter(children)
        decorators: list[Decorator] = []
        defn: Definition | None = None
        for item in items:
            if isinstance(item, Decorator):
                decorators.append(item)
            elif isinstance(item, Definition):
                defn = item
        if defn is None:
            result: Definition = items[-1]
            result.span = _span_from_children(children)
            return result
        # Attach decorators to the definition
        if isinstance(defn, (FnDef, AsyncFnDef, AgentDef)):
            defn.decorators = decorators
        defn.span = _span_from_children(children)
        return defn

    def doc_commented_def(self, children: list[Any]) -> Definition:
        items = _filter(children)
        doc_lines: list[str] = []
        defn: Definition | None = None
        for item in items:
            if isinstance(item, Token) and item.type == "DOC_COMMENT":
                # Strip the leading '///' and optional space
                line = str(item)
                if line.startswith("/// "):
                    doc_lines.append(line[4:])
                elif line.startswith("///"):
                    doc_lines.append(line[3:])
            elif isinstance(item, Definition):
                defn = item
        if defn is None:
            result: Definition = items[-1]
            result.span = _span_from_children(children)
            return result
        doc_text = "\n".join(doc_lines)
        doc = DocComment(text=doc_text, definition=defn, span=_span_from_children(children))
        doc.definition = defn
        return doc

    def decorator(self, children: list[Any]) -> Decorator:
        items = _filter(children)
        name = str(items[0])
        dec_args: list[Expr] = []
        for item in items[1:]:
            if isinstance(item, list):
                dec_args.extend(item)
            elif isinstance(item, Expr):
                dec_args.append(item)
        return Decorator(name=name, args=dec_args, span=_span_from_children(children))

    def sync_expr(self, children: list[Any]) -> SyncExpr:
        items = _filter(children)
        return SyncExpr(expr=items[0], span=_span_from_children(children))

    # v4.68.0: ``await_expr`` restored (Arc 8). See v4.67.0/DESIGN.md §3.2.
    def await_expr(self, children: list[Any]) -> AwaitExpr:
        items = _filter(children)
        return AwaitExpr(expr=items[0], span=_span_from_children(children))

    def signal_value(self, children: list[Any]) -> SignalExpr:
        items = _filter(children)
        return SignalExpr(value=items[0], is_computed=False, span=_span_from_children(children))

    def signal_computed(self, children: list[Any]) -> SignalExpr:
        items = _filter(children)
        return SignalExpr(value=items[0], is_computed=True, span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Lambda — parsed as `expr => expr`, converted here
    # ------------------------------------------------------------------

    def lambda_expr_rule(self, children: list[Any]) -> LambdaExpr:
        items = _filter(children)
        left = items[0]
        body = items[1]
        params = self._expr_to_params(left)
        return LambdaExpr(params=params, body=body, span=_span_from_children(children))

    # v5.15.0 Te.2.F: terse-lambda transformer. Grammar emits the BAR
    # tokens, zero-or-more NAME tokens, and the body Expr (commas are
    # stripped by _filter). The Expr in `body` is the only Expr child;
    # everything else is a Token/NAME.
    def lambda_terse(self, children: list[Any]) -> LambdaExpr:
        names = [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]
        body_exprs = [c for c in children if isinstance(c, Expr)]
        body = body_exprs[0] if body_exprs else Expr()
        params = [Param(name=n) for n in names]
        return LambdaExpr(params=params, body=body, span=_span_from_children(children))

    @staticmethod
    def _expr_to_params(expr: Any) -> list[Param]:
        if isinstance(expr, Identifier):
            return [Param(name=expr.name)]
        if isinstance(expr, ListLiteral):
            # tuple_expr was parsed as ListLiteral
            return [MapanareTransformer._single_to_param(e) for e in expr.elements]
        return [MapanareTransformer._single_to_param(expr)]

    @staticmethod
    def _single_to_param(expr: Any) -> Param:
        if isinstance(expr, Identifier):
            return Param(name=expr.name)
        raise ParseError(f"Invalid lambda parameter: {expr}")

    # ------------------------------------------------------------------
    # If / Match
    # ------------------------------------------------------------------

    def if_simple(self, children: list[Any]) -> IfExpr:
        items = _filter(children)
        cond = items[0]
        then = items[1]
        else_block = items[2] if len(items) > 2 else None
        return IfExpr(
            condition=cond,
            then_block=then,
            else_block=else_block,
            span=_span_from_children(children),
        )

    def if_elseif(self, children: list[Any]) -> IfExpr:
        items = _filter(children)
        return IfExpr(
            condition=items[0],
            then_block=items[1],
            else_block=items[2],
            span=_span_from_children(children),
        )

    # v5.20.0 Te.5.E: `if let <pattern> = <scrutinee> { ... } [else { ... }]`.
    def if_let_expr(self, children: list[Any]) -> IfLetExpr:
        items = _filter(children)
        # Items: pattern, scrutinee, then_block, else_block?
        pattern = items[0]
        scrutinee = items[1]
        then_block = items[2]
        else_block = items[3] if len(items) > 3 else None
        return IfLetExpr(
            pattern=pattern,
            scrutinee=scrutinee,
            then_block=then_block,
            else_block=else_block,
            span=_span_from_children(children),
        )

    def match_expr(self, children: list[Any]) -> MatchExpr:
        items = _filter(children)
        subject = items[0]
        arms = items[1] if len(items) > 1 and isinstance(items[1], list) else []
        return MatchExpr(subject=subject, arms=arms, span=_span_from_children(children))

    def match_arms(self, children: list[Any]) -> list[MatchArm]:
        return [c for c in children if isinstance(c, MatchArm)]

    def match_arm(self, children: list[Any]) -> MatchArm:
        items = _filter(children)
        if len(items) == 3:
            # pattern, guard_expr, body
            return MatchArm(
                pattern=items[0],
                body=items[2],
                guard=items[1],
                span=_span_from_children(children),
            )
        return MatchArm(pattern=items[0], body=items[1], span=_span_from_children(children))

    def guard(self, children: list[Any]) -> Any:
        items = _filter(children)
        return items[0]

    # ------------------------------------------------------------------
    # Patterns
    # ------------------------------------------------------------------

    def or_pattern(self, children: list[Any]) -> Any:
        items = _filter(children)
        if len(items) == 1:
            return items[0]
        return OrPattern(alternatives=items, span=_span_from_children(children))

    def wildcard_pattern(self, children: list[Any]) -> WildcardPattern:
        return WildcardPattern(span=_span_from_children(children))

    def constructor_pattern(self, children: list[Any]) -> ConstructorPattern:
        items = _filter(children)
        name = str(items[0])
        args = [a for a in items[1:] if not isinstance(a, Token)]
        return ConstructorPattern(name=name, args=args, span=_span_from_children(children))

    def literal_pattern(self, children: list[Any]) -> LiteralPattern:
        t = children[-1]
        s = "-" * (len(children) - 1) + str(t)
        sp = _span_from_children(children)
        if t.type == "DEC_INT":
            return LiteralPattern(value=IntLiteral(value=int(s.replace("_", ""))), span=sp)
        if t.type == "FLOAT_LIT":
            return LiteralPattern(value=FloatLiteral(value=float(s.replace("_", ""))), span=sp)
        if t.type == "STRING_LIT":
            return LiteralPattern(value=StringLiteral(value=_unescape(s[1:-1])), span=sp)
        if t.type == "KW_TRUE":
            return LiteralPattern(value=BoolLiteral(value=True), span=sp)
        if t.type == "KW_FALSE":
            return LiteralPattern(value=BoolLiteral(value=False), span=sp)
        return LiteralPattern(value=Identifier(name=s), span=sp)

    def ident_pattern(self, children: list[Any]) -> IdentPattern:
        return IdentPattern(name=str(children[0]), span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Function definition
    # ------------------------------------------------------------------

    def fn_def(self, children: list[Any]) -> FnDef:
        public = _has_pub_prefix(children)
        items = _filter(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        type_params: list[str] = []
        trait_bounds: dict[str, str] = {}
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and items[idx]
            and isinstance(items[idx][0], (str, TypeParam))
        ):
            raw_tps = items[idx]
            if raw_tps and isinstance(raw_tps[0], TypeParam):
                type_params = [tp.name for tp in raw_tps]
                trait_bounds = {tp.name: tp.bound for tp in raw_tps if tp.bound}
            else:
                type_params = raw_tps
            idx += 1
        params: list[Param] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and (not items[idx] or isinstance(items[idx][0], Param))
        ):
            params = items[idx]
            idx += 1
        return_type: TypeExpr | None = None
        if idx < len(items) and isinstance(items[idx], TypeExpr):
            return_type = items[idx]
            idx += 1
        body = items[idx] if idx < len(items) else Block()
        # v5.15.0 Te.2.D: implicit-return one-liner — `fn f(x) = expr`.
        # The grammar allows `(block | ASSIGN expr)`; when the parser
        # delivered an Expr instead of a Block, wrap it as the body of
        # a `return expr` so downstream lowering is unchanged.
        if isinstance(body, Expr) and not isinstance(body, Block):
            body_span: Span = body.span if body.span is not None else Span()
            body = Block(
                stmts=[ReturnStmt(value=body, span=body_span)],
                span=body_span,
            )
        return FnDef(
            name=name,
            public=public,
            type_params=type_params,
            params=params,
            return_type=return_type,
            body=body,
            trait_bounds=trait_bounds,
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Async function definition (v4.68.0, Arc 8)
    # ------------------------------------------------------------------

    def async_fn_def(self, children: list[Any]) -> AsyncFnDef:
        public = _has_pub_prefix(children)
        items = _filter(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        # Skip past KW_ASYNC (already consumed by grammar, filtered by _filter
        # only if it's in _SKIP — it won't be since it's a keyword token)
        if isinstance(items[idx], Token) and items[idx].type == "KW_ASYNC":
            idx += 1
        name = str(items[idx])
        idx += 1
        type_params: list[str] = []
        trait_bounds: dict[str, str] = {}
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and items[idx]
            and isinstance(items[idx][0], (str, TypeParam))
        ):
            raw_tps = items[idx]
            if raw_tps and isinstance(raw_tps[0], TypeParam):
                type_params = [tp.name for tp in raw_tps]
                trait_bounds = {tp.name: tp.bound for tp in raw_tps if tp.bound}
            else:
                type_params = raw_tps
            idx += 1
        params: list[Param] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and (not items[idx] or isinstance(items[idx][0], Param))
        ):
            params = items[idx]
            idx += 1
        return_type: TypeExpr | None = None
        if idx < len(items) and isinstance(items[idx], TypeExpr):
            return_type = items[idx]
            idx += 1
        body = items[idx] if idx < len(items) else Block()
        return AsyncFnDef(
            name=name,
            public=public,
            type_params=type_params,
            params=params,
            return_type=return_type,
            body=body,
            trait_bounds=trait_bounds,
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Extern function declaration (FFI)
    # ------------------------------------------------------------------

    def extern_fn_def(self, children: list[Any]) -> ExternFnDef:
        items = _filter(children)
        idx = 0
        # ABI string (e.g. "C", "Python")
        abi_raw = str(items[idx])
        abi = abi_raw.strip('"')
        idx += 1
        # Function name — possibly qualified as module::name for Python interop
        first_name = str(items[idx])
        idx += 1
        module: str | None = None
        # Check for a second NAME (module::name pattern)
        if idx < len(items) and isinstance(items[idx], Token) and items[idx].type == "NAME":
            module = first_name
            name = str(items[idx])
            idx += 1
        else:
            name = first_name
        # Optional parameter list
        params: list[Param] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and (not items[idx] or isinstance(items[idx][0], Param))
        ):
            params = items[idx]
            idx += 1
        # Optional return type
        return_type: TypeExpr | None = None
        if idx < len(items) and isinstance(items[idx], TypeExpr):
            return_type = items[idx]
            idx += 1
        return ExternFnDef(
            name=name,
            abi=abi,
            params=params,
            return_type=return_type,
            module=module,
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Agent definition
    # ------------------------------------------------------------------

    def agent_def(self, children: list[Any]) -> AgentDef:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        members = items[idx] if idx < len(items) and isinstance(items[idx], list) else []

        inputs: list[AgentInput] = []
        outputs: list[AgentOutput] = []
        state: list[LetBinding] = []
        methods: list[FnDef] = []
        for m in members:
            if isinstance(m, AgentInput):
                inputs.append(m)
            elif isinstance(m, AgentOutput):
                outputs.append(m)
            elif isinstance(m, LetBinding):
                state.append(m)
            elif isinstance(m, FnDef):
                methods.append(m)
        return AgentDef(
            name=name,
            public=public,
            inputs=inputs,
            outputs=outputs,
            state=state,
            methods=methods,
            span=_span_from_children(children),
        )

    def agent_body(self, children: list[Any]) -> list[Any]:
        return [c for c in children if c is not None and not isinstance(c, Token)]

    def agent_input(self, children: list[Any]) -> AgentInput:
        items = _filter(children)
        return AgentInput(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    def agent_output(self, children: list[Any]) -> AgentOutput:
        items = _filter(children)
        return AgentOutput(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    # v3.0.0: @Name { ... } agent syntax
    def at_agent_def(self, children: list[Any]) -> AgentDef:
        """Parse `@Name { ... }` — same as agent_def but without keyword."""
        items = _filter(children)
        name = str(items[0])
        members = items[1] if len(items) > 1 and isinstance(items[1], list) else []
        inputs: list[AgentInput] = []
        outputs: list[AgentOutput] = []
        state: list[LetBinding] = []
        methods: list[FnDef] = []
        for m in members:
            if isinstance(m, AgentInput):
                inputs.append(m)
            elif isinstance(m, AgentOutput):
                outputs.append(m)
            elif isinstance(m, LetBinding):
                state.append(m)
            elif isinstance(m, FnDef):
                methods.append(m)
        return AgentDef(
            name=name,
            public=False,
            inputs=inputs,
            outputs=outputs,
            state=state,
            methods=methods,
            span=_span_from_children(children),
        )

    # v3.0.0: -> / <- channel syntax in agents
    def agent_channel_in(self, children: list[Any]) -> AgentInput:
        """Parse `name -> Type` as input channel."""
        items = _filter(children)
        return AgentInput(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    def agent_channel_out(self, children: list[Any]) -> AgentOutput:
        """Parse `name <- Type` as output channel."""
        items = _filter(children)
        return AgentOutput(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    def agent_state(self, children: list[Any]) -> LetBinding:
        items = _filter(children)
        mutable = False
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_MUT":
            mutable = True
            idx += 1
        name = str(items[idx])
        idx += 1
        type_ann: TypeExpr | None = None
        if idx < len(items) - 1 and isinstance(items[idx], TypeExpr):
            type_ann = items[idx]
            idx += 1
        value = items[idx]
        return LetBinding(
            name=name,
            mutable=mutable,
            type_annotation=type_ann,
            value=value,
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Pipe definition
    # ------------------------------------------------------------------

    def pipe_def(self, children: list[Any]) -> PipeDef:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        stages = items[idx] if idx < len(items) else []
        return PipeDef(name=name, public=public, stages=stages, span=_span_from_children(children))

    def pipe_chain(self, children: list[Any]) -> list[Identifier]:
        names = [c for c in children if isinstance(c, Token) and c.type == "NAME"]
        return [Identifier(name=str(n)) for n in names]

    # ------------------------------------------------------------------
    # Struct definition
    # ------------------------------------------------------------------

    def struct_def(self, children: list[Any]) -> StructDef:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        type_params: list[str] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and items[idx]
            and isinstance(items[idx][0], (str, TypeParam))
        ):
            raw_tps = items[idx]
            if raw_tps and isinstance(raw_tps[0], TypeParam):
                type_params = [tp.name for tp in raw_tps]
            else:
                type_params = raw_tps
            idx += 1
        fields = items[idx] if idx < len(items) and isinstance(items[idx], list) else []
        return StructDef(
            name=name,
            public=public,
            type_params=type_params,
            fields=fields,
            span=_span_from_children(children),
        )

    def struct_fields(self, children: list[Any]) -> list[StructField]:
        return [c for c in children if isinstance(c, StructField)]

    def struct_field(self, children: list[Any]) -> StructField:
        items = _filter(children)
        return StructField(
            name=str(items[0]), type_annotation=items[1], span=_span_from_children(children)
        )

    # ------------------------------------------------------------------
    # Enum definition
    # ------------------------------------------------------------------

    def enum_def(self, children: list[Any]) -> EnumDef:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        type_params: list[str] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and items[idx]
            and isinstance(items[idx][0], (str, TypeParam))
        ):
            raw_tps = items[idx]
            if raw_tps and isinstance(raw_tps[0], TypeParam):
                type_params = [tp.name for tp in raw_tps]
            else:
                type_params = raw_tps
            idx += 1
        variants = items[idx] if idx < len(items) and isinstance(items[idx], list) else []
        return EnumDef(
            name=name,
            public=public,
            type_params=type_params,
            variants=variants,
            span=_span_from_children(children),
        )

    def enum_variants(self, children: list[Any]) -> list[EnumVariant]:
        return [c for c in children if isinstance(c, EnumVariant)]

    def enum_variant(self, children: list[Any]) -> EnumVariant:
        items = _filter(children)
        name = str(items[0])
        fields = items[1] if len(items) > 1 and isinstance(items[1], list) else []
        return EnumVariant(name=name, fields=fields, span=_span_from_children(children))

    def type_list(self, children: list[Any]) -> list[TypeExpr]:
        return [c for c in children if isinstance(c, TypeExpr)]

    # ------------------------------------------------------------------
    # Type alias
    # ------------------------------------------------------------------

    def type_alias(self, children: list[Any]) -> TypeAlias:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        return TypeAlias(
            name=str(items[idx]),
            public=public,
            type_expr=items[idx + 1],
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Trait definition
    # ------------------------------------------------------------------

    def trait_def(self, children: list[Any]) -> TraitDef:
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        methods = [m for m in items[idx + 1 :] if isinstance(m, TraitMethod)]
        return TraitDef(
            name=name, public=public, methods=methods, span=_span_from_children(children)
        )

    # ------------------------------------------------------------------
    # Tipo definition (v3.0.0 — unifies struct + enum)
    # ------------------------------------------------------------------

    def tipo_def(self, children: list[Any]) -> StructDef | EnumDef:
        """Parse a `tipo Name { ... }` definition.

        If the body contains `|`-prefixed variants → EnumDef.
        If it contains plain fields → StructDef.
        """
        items = _filter(children)
        public = _has_pub_prefix(children)
        idx = 0
        if isinstance(items[idx], Token) and items[idx].type == "KW_PUB":
            idx += 1
        name = str(items[idx])
        idx += 1
        type_params: list[str] = []
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and items[idx]
            and isinstance(items[idx][0], (str, TypeParam))
        ):
            raw_tps = items[idx]
            if raw_tps and isinstance(raw_tps[0], TypeParam):
                type_params = [tp.name for tp in raw_tps]
            else:
                type_params = raw_tps
            idx += 1
        # Collect remaining members
        members = items[idx:]
        fields: list[StructField] = []
        variants: list[EnumVariant] = []
        for m in members:
            if isinstance(m, StructField):
                fields.append(m)
            elif isinstance(m, EnumVariant):
                variants.append(m)
            elif isinstance(m, list):
                for item in m:
                    if isinstance(item, StructField):
                        fields.append(item)
                    elif isinstance(item, EnumVariant):
                        variants.append(item)
        span = _span_from_children(children)
        if variants:
            return EnumDef(
                name=name,
                public=public,
                type_params=type_params,
                variants=variants,
                span=span,
            )
        return StructDef(
            name=name,
            public=public,
            type_params=type_params,
            fields=fields,
            span=span,
        )

    def tipo_members(self, children: list[Any]) -> list[StructField | EnumVariant]:
        return [c for c in children if isinstance(c, (StructField, EnumVariant))]

    def tipo_field(self, children: list[Any]) -> StructField:
        items = _filter(children)
        return StructField(
            name=str(items[0]),
            type_annotation=items[1],
            span=_span_from_children(children),
        )

    def tipo_variant(self, children: list[Any]) -> EnumVariant:
        items = _filter(children)
        name = str(items[0])
        fields = items[1] if len(items) > 1 and isinstance(items[1], list) else []
        return EnumVariant(name=name, fields=fields, span=_span_from_children(children))

    # ------------------------------------------------------------------
    # Modo definition (v3.0.0 — alias for trait)
    # ------------------------------------------------------------------

    def modo_def(self, children: list[Any]) -> TraitDef:
        """Parse `modo Name { ... }` — identical to trait_def."""
        return self.trait_def(children)

    def trait_method(self, children: list[Any]) -> TraitMethod:
        items = _filter(children)
        name = str(items[0])
        has_self = False
        params: list[Param] = []
        return_type: TypeExpr | None = None
        for item in items[1:]:
            if isinstance(item, list):
                for p in item:
                    if isinstance(p, Param):
                        params.append(p)
                    elif isinstance(p, Token) and p.type == "KW_SELF":
                        has_self = True
            elif isinstance(item, TypeExpr):
                return_type = item
        return TraitMethod(
            name=name,
            params=params,
            has_self=has_self,
            return_type=return_type,
            span=_span_from_children(children),
        )

    def trait_param_list(self, children: list[Any]) -> list[Param | Token]:
        return [c for c in children if isinstance(c, (Param, Token))]

    # ------------------------------------------------------------------
    # Impl block
    # ------------------------------------------------------------------

    def impl_trait_def(self, children: list[Any]) -> ImplDef:
        items = _filter(children)
        trait_name = str(items[0])
        target = str(items[1])
        methods = [m for m in items[2:] if isinstance(m, FnDef)]
        return ImplDef(
            target=target,
            trait_name=trait_name,
            methods=methods,
            span=_span_from_children(children),
        )

    def impl_def(self, children: list[Any]) -> ImplDef:
        items = _filter(children)
        # Extract type params if present (impl<T> syntax)
        type_params: list[str] = []
        idx = 0
        if (
            idx < len(items)
            and isinstance(items[idx], list)
            and all(isinstance(tp, TypeParam) for tp in items[idx])
        ):
            type_params = [tp.name for tp in items[idx]]
            idx += 1
        name = str(items[idx]) if idx < len(items) else ""
        methods = [m for m in items[idx + 1 :] if isinstance(m, FnDef)]
        return ImplDef(
            target=name,
            methods=methods,
            type_params=type_params,
            span=_span_from_children(children),
        )

    # ------------------------------------------------------------------
    # Import / Export
    # ------------------------------------------------------------------

    def import_def(self, children: list[Any]) -> ImportDef:
        items = _filter(children)
        path = items[0] if isinstance(items[0], list) else [str(items[0])]
        item_names = items[1] if len(items) > 1 and isinstance(items[1], list) else []
        return ImportDef(path=path, items=item_names, span=_span_from_children(children))

    def import_path(self, children: list[Any]) -> list[str]:
        return [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]

    def import_items(self, children: list[Any]) -> list[str]:
        return [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]

    def export_def(self, children: list[Any]) -> ExportDef:
        items = _filter(children)
        sp = _span_from_children(children)
        if items and isinstance(items[0], Definition):
            return ExportDef(definition=items[0], span=sp)
        if items and isinstance(items[0], list):
            return ExportDef(names=items[0], span=sp)
        return ExportDef(span=sp)

    def export_names(self, children: list[Any]) -> list[str]:
        return [str(c) for c in children if isinstance(c, Token) and c.type == "NAME"]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _flatten_args(args: list[Any]) -> list[Expr]:
        result: list[Expr] = []
        for a in args:
            if isinstance(a, list):
                result.extend(a)
            elif isinstance(a, Expr):
                result.append(a)
        return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_GRAMMAR_PATH = Path(__file__).parent / "mapanare.lark"


class _JoinLines:
    """Drops line breaks inside ``( )``, ``[ ]``, ``#{ }`` and ``new Name { }``.

    Other braces hold statements or members, which line breaks separate.
    """

    always_accept = ("NEWLINE",)

    def process(self, stream: Iterator[Token]) -> Iterator[Token]:
        joined = [False]
        before = ("", "")
        for token in stream:
            if token.type == "NEWLINE" and joined[-1]:
                continue
            if token.type in ("LPAREN", "LBRACKET", "MAP_OPEN"):
                joined.append(True)
            elif token.type == "LBRACE":
                joined.append(before == ("KW_NEW", "NAME"))
            elif token.type in ("RPAREN", "RBRACKET", "RBRACE") and len(joined) > 1:
                joined.pop()
            before = (before[1], token.type)
            yield token


class _LazyParser:
    """Metadata commands can import the compiler without preparing a grammar."""

    @cached_property
    def engine(self) -> Lark:
        from mapanare._parser_cache import build_parser

        return build_parser(
            _GRAMMAR_PATH.read_text(encoding="utf-8"), MapanareTransformer(), _JoinLines()
        )

    def parse(self, source: str) -> Any:
        return self.engine.parse(source)


_parser = _LazyParser()


# v5.14.0 Te.1: openers whose colon-block body is comma-separated.
# When the preprocessor pushes a block whose opener line begins with
# one of these tokens, every content line at the inner indent gets
# a trailing comma appended (the grammar accepts trailing commas on
# struct fields, enum variants, and match arms — see mapanare.lark).
_COMMA_BODY_OPENERS = ("struct ", "enum ", "match ", "pub struct ", "pub enum ")

# Continuation keywords that re-open the previous block on the same
# logical line (``else``, ``sino``, ``else if``, ``sino si``).
_CONTINUATION_KW = ("else", "sino", "sino si", "else if")

# v5.48.0 Te.3.D.1: statement-block keywords that may appear as the
# head of a single-line colon block (``if x: stmt``, ``fn name(): stmt``).
# Excludes comma-body openers (``struct``, ``enum``, ``match``,
# ``tipo``, ``modo``, ``way``) and ``trait`` / ``impl`` / ``agent``,
# whose bodies need the multi-line block grammar.
_SINGLE_LINE_STMT_KWS = (
    "fn",
    "if",
    "si",
    "while",
    "mien",
    "for",
    "cada",
)
# Modifier prefixes that may appear before the keyword (``pub fn``,
# ``async fn``, ``extern fn``).
_SINGLE_LINE_PREFIXES = ("pub ", "async ", "extern ")
# Continuation heads that may also carry a single-line colon body
# (``else: stmt``, ``sino: stmt``, ``else if x: stmt``,
# ``sino si x: stmt``).
_SINGLE_LINE_CONTINUATIONS = ("else", "sino")

# v5.48.0 Te.3.D.2: statement keywords accepted as match-arm bodies
# without an enclosing brace (``Pat => return x``, ``Pat => break``).
# Including English + Spanish aliases. ``return`` / ``da`` may carry
# an expression; ``break`` / ``sal`` / ``continue`` / ``sigue`` /
# ``pass`` are bare statements.
_ARM_STMT_KEYWORDS = (
    "return",
    "da",
    "break",
    "sal",
    "continue",
    "sigue",
    "pass",
)


def _end_of_code(line: str) -> int:
    """Where the code of ``line`` ends, before a ``//`` comment and spaces."""
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif line.startswith("//", i):
            break
        i += 1
    return len(line[:i].rstrip())


def _with_comma(line: str) -> str:
    """``line`` with a comma after its code, unless it already has one."""
    end = _end_of_code(line)
    return line if line[:end].endswith(",") else line[:end] + "," + line[end:]


def _mask_strings_chars(line: str) -> str:
    """Return a copy of ``line`` with string and char literal contents
    (and ``//`` line comments) masked to spaces. Punctuation outside
    string/char/comment is preserved at original column positions.

    v5.48.1 Te.3.D.5.1: shared helper used by the preprocessor's
    ``'{' not in content`` guard so lines like
    ``if ch == "{": return X`` (with ``{`` inside a string literal)
    are still recognised as single-line colon shapes.
    """
    chars = list(line)
    in_str = False
    in_char = False
    n = len(line)
    i = 0
    while i < n:
        ch = line[i]
        if in_str:
            chars[i] = " "
            if ch == "\\" and i + 1 < n:
                chars[i + 1] = " "
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if in_char:
            chars[i] = " "
            if ch == "\\" and i + 1 < n:
                chars[i + 1] = " "
                i += 2
                continue
            if ch == "'":
                in_char = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            for j in range(i, n):
                chars[j] = " "
            break
        if ch == '"':
            chars[i] = " "
            in_str = True
            i += 1
            continue
        if ch == "'":
            chars[i] = " "
            in_char = True
            i += 1
            continue
        i += 1
    return "".join(chars)


def _split_inline_colon_body(content: str) -> tuple[str, str] | None:
    """Detect ``<head>: <body>`` shape on a single logical line.

    Returns ``(head, body)`` if a top-level (depth-0) ``:`` splits the
    line content into a non-empty head and a non-empty body that does
    not itself end with ``:``. Returns ``None`` otherwise.

    Skips colons inside parentheses / brackets / braces, string
    literals, and char literals. Bails out if a ``//`` line comment
    appears before the splitting ``:`` (line comments are line-tail
    decorations and not safe to recover after a single-line rewrite).

    Caller decides whether the returned ``head`` is a statement-block
    opener (see ``_is_single_line_stmt_head``) and whether to migrate.

    v5.48.0 Te.3.D.1.
    """
    depth = 0
    in_str = False
    in_char = False
    i = 0
    n = len(content)
    while i < n:
        ch = content[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if in_char:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                in_char = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch == "'":
            in_char = True
            i += 1
            continue
        if ch == "/" and i + 1 < n and content[i + 1] == "/":
            return None
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth > 0:
                depth -= 1
        elif ch == ":" and depth == 0:
            # v5.48.0 Te.3.D.1: skip ``::`` (namespace access) — it is
            # not a block-opener colon. Same goes for the rare ``:::``
            # (defensive). The skip is symmetric: a single colon
            # adjacent to another colon (either side) is part of an
            # operator, not a block opener.
            if i + 1 < n and content[i + 1] == ":":
                i += 2
                continue
            if i > 0 and content[i - 1] == ":":
                i += 1
                continue
            head = content[:i].rstrip()
            body = content[i + 1 :].lstrip()
            if not head or not body:
                return None
            # Disallow body-as-block-opener (caller would have to
            # recurse). The recursive rewrite happens explicitly via
            # ``_rewrite_inline_colon_body``.
            return head, body
        i += 1
    return None


def _is_single_line_stmt_head(head: str) -> bool:
    """Return True iff ``head`` is the head of a single-line statement
    block (``if x``, ``fn main()``, ``while ready()``) or a continuation
    (``else``, ``else if x``, ``sino si x``). Comma-body heads
    (``struct``, ``enum``, ``match``, ``tipo``, ``modo``, ``way``) and
    block-only heads (``trait``, ``impl``, ``agent``) return False —
    those bodies need the multi-line block grammar.

    v5.48.0 Te.3.D.1.
    """
    s = head.strip()
    # Strip a leading continuation closer ``} `` if present (continuation
    # form like ``} else if x``).
    if s.startswith("} "):
        s = s[2:].lstrip()
    # Strip optional modifier prefixes (``pub ``, ``async ``,
    # ``extern ``). Loop because they may stack (``pub async fn``).
    while True:
        for prefix in _SINGLE_LINE_PREFIXES:
            if s.startswith(prefix):
                s = s[len(prefix) :].lstrip()
                break
        else:
            break
    for kw in _SINGLE_LINE_STMT_KWS:
        if s == kw:
            return True
        if s.startswith(kw + " ") or s.startswith(kw + "(") or s.startswith(kw + "<"):
            return True
    for kw in _SINGLE_LINE_CONTINUATIONS:
        if s == kw or s.startswith(kw + " "):
            return True
    return False


def _rewrite_inline_colon_body(body: str) -> str:
    """If ``body`` is itself a single-line statement-block opener
    (``if y: stmt``), rewrite it recursively to brace form. Returns the
    body unchanged otherwise.

    Bounded recursion: each level strips one ``<head>:`` prefix.

    v5.48.0 Te.3.D.1.
    """
    nested = _split_inline_colon_body(body)
    if nested is None:
        return body
    nh, nb = nested
    if not _is_single_line_stmt_head(nh):
        return body
    nb_rewritten = _rewrite_inline_colon_body(nb)
    return f"{nh} {{ {nb_rewritten} }}"


def _normalize_fn_zero_arg_head(head: str) -> str:
    """Rewrite ``fn name`` to ``fn name()`` (zero-arg function), or
    ``fn name -> Ret`` to ``fn name() -> Ret``. Other heads pass through.

    Mirrors the in-line behavior of the existing multi-line block
    handler so single-line ``fn main(): stmt`` parses identically to
    the multi-line form.

    v5.48.0 Te.3.D.1.
    """
    if not head.startswith("fn "):
        return head
    if "(" in head:
        return head
    parts = head.split(None, 1)
    fn_name = parts[1] if len(parts) > 1 else ""
    if "->" in fn_name:
        name_part, ret_part = fn_name.split("->", 1)
        return f"fn {name_part.strip()}() -> {ret_part.strip()}"
    return f"fn {fn_name}()"


def _indent_to_braces(source: str) -> str:
    """The text of :func:`_expand_blocks`."""
    return _expand_blocks(source)[0]


def _expand_blocks(source: str) -> tuple[str, list[int]]:
    """Convert indentation-based syntax to brace-based syntax.

    Preprocessor for the v3.0.0 colon+indent syntax. Hardened in
    v5.14.0 (Te.1) to also handle struct/enum/match bodies (which
    require commas between members) and to be invoked from the error-
    recovery path (see ``parse_recovering``).

    - Lines ending with ``:`` open a block (replaced with ``{``)
    - Dedent closes blocks (``}`` inserted)
    - struct/enum/match bodies get trailing commas on each member line
    - Brace-style code passes through unchanged (mixed brace+colon
      in one file is legal; this function only rewrites the colon
      lines)

    Fast path: if no line ends with ``:``, return the source as-is.

    The second result has, for each line of the new text, the number of the
    source line that it comes from.
    """
    lines = source.split("\n")
    # v5.48.0 Te.3.D.1: also trigger the slow path for lines that may
    # carry a single-line colon block body (``if x: stmt``,
    # ``fn main(): stmt``). Type-annotated ``let x: Int = 5`` lines also
    # match this prefix check, but the slow path leaves them unchanged
    # because ``_is_single_line_stmt_head`` rejects ``let`` heads.
    _SINGLE_LINE_PREFIX_HINT = (
        "if ",
        "si ",
        "while ",
        "mien ",
        "for ",
        "cada ",
        "fn ",
        "pub ",
        "async ",
        "extern ",
        "else",
        "sino",
        "} else",
        "} sino",
    )
    has_colon_blocks = False
    for line in lines:
        s = line.strip()
        if not s or s.startswith(("#", "//")):
            continue
        if s.endswith(":"):
            has_colon_blocks = True
            break
        if ":" in s and any(s.startswith(p) for p in _SINGLE_LINE_PREFIX_HINT):
            has_colon_blocks = True
            break
    if not has_colon_blocks:
        return source, list(range(1, len(lines) + 1))

    out: list[str] = []
    origins: list[int] = []
    # Stack entries are (indent_level, needs_comma, prev_child_idx).
    # When a block is opened by a struct/enum/match line, ``needs_comma``
    # is True. ``prev_child_idx`` is the index in ``out`` of the previous
    # direct child of this block (or -1 if none yet); the next child
    # appends ``,`` to that previous line.  The last child never gets a
    # trailing comma (match grammar rejects it).
    indent_stack: list[list[Any]] = [[0, False, -1]]

    def _emit_content(prefix: str, content: str) -> None:
        """Format a non-block content line, inserting ``,`` between
        siblings if the current parent block is comma-separated.
        Appends to ``out`` and updates ``prev_child_idx`` of the
        innermost block."""
        top = indent_stack[-1]
        if top[1] and top[2] >= 0:
            # Add separator to the previous sibling
            out[top[2]] = _with_comma(out[top[2]])
        out.append(f"{prefix}{content}")
        # Track this line's position as the latest child of its block
        top[2] = len(out) - 1

    def _opener_needs_comma(body: str) -> bool:
        # ``match`` opener may be ``match expr`` — starts with ``match ``.
        # struct/enum may have generics: ``struct Box<T>`` — also starts
        # with the prefix.
        if any(body.startswith(prefix) for prefix in _COMMA_BODY_OPENERS):
            return True
        # A match may also be a value: ``let n = match o:``.
        words = _mask_strings_chars(body).split(" ")
        return any(
            word == "match" and before in ("=", "=>", "return", "da")
            for before, word in zip(words, words[1:])
        )

    i = 0
    while i < len(lines):
        origins.extend([i] * (len(out) - len(origins)))
        raw = lines[i]
        stripped = raw.rstrip()
        if not stripped:
            out.append(raw)
            i += 1
            continue

        spaces = len(raw) - len(raw.lstrip())
        level = spaces // 4

        # Comment-only lines: close blocks on dedent, then pass through
        if stripped.lstrip().startswith(("#", "//")):
            while level < indent_stack[-1][0]:
                indent_stack.pop()
                close_indent = "    " * indent_stack[-1][0]
                out.append(f"{close_indent}}}")
                indent_stack[-1][2] = len(out) - 1  # v5.50.0 Te.3.E.2
            out.append(raw)
            i += 1
            continue

        content = stripped.lstrip()

        # Continuation (else/sino) — must be detected before dedent
        is_continuation = False
        for kw in _CONTINUATION_KW:
            if content.startswith(kw) and (
                len(content) == len(kw) or content[len(kw)] in (" ", ":", "{")
            ):
                is_continuation = True
                break

        if is_continuation:
            # v5.17.0 Sh.A.1: pop nested blocks until indent_stack
            # matches this continuation's level. Each inner pop emits
            # a `}` close brace; the outermost popped block then gets
            # the `} CONTINUATION {` form. Without this, multi-level
            # dedent (e.g. ``else:`` at level 0 after content at level
            # 2) leaves intermediate blocks unclosed in the brace
            # output.
            while indent_stack[-1][0] > level + 1:
                indent_stack.pop()
                close_indent = "    " * indent_stack[-1][0]
                out.append(f"{close_indent}}}")
                indent_stack[-1][2] = len(out) - 1  # v5.50.0 Te.3.E.2
            if indent_stack[-1][0] > level:
                indent_stack.pop()
                prefix = "    " * level
                # v5.48.0 Te.3.D.1: single-line continuation body
                # (``else: stmt``, ``else if x: stmt``).
                if not stripped.endswith(":"):
                    single = _split_inline_colon_body(content)
                    if single is not None and _is_single_line_stmt_head(single[0]):
                        s_head, s_body = single
                        s_head = _normalize_fn_zero_arg_head(s_head)
                        s_body = _rewrite_inline_colon_body(s_body)
                        out.append(f"{prefix}}} {s_head} {{ {s_body} }}")
                        i += 1
                        continue
                if stripped.endswith(":"):
                    body = content[:-1].rstrip()
                    out.append(f"{prefix}}} {body} {{")
                    indent_stack.append([level + 1, False, -1])
                else:
                    out.append(f"{prefix}}} {content}")
            else:
                prefix = "    " * level
                _emit_content(prefix, content)
            i += 1
            continue

        # Close blocks for dedent
        while level < indent_stack[-1][0]:
            indent_stack.pop()
            close_indent = "    " * indent_stack[-1][0]
            out.append(f"{close_indent}}}")
            # v5.50.0 Te.3.E.2: a closer line is the new "last child" of
            # its parent block. Without this, when a multi-line arm body
            # (``Pat =>:`` ... dedent) closes inside a comma-body match,
            # the next sibling's comma would be appended to the OPENER
            # line (``Pat => {,``) instead of the closer (``},``).
            indent_stack[-1][2] = len(out) - 1

        if stripped.endswith(":"):
            body = content[:-1].rstrip()
            prefix = "    " * level

            # ``fn name:`` (zero-arg function, needs parens)
            if body.startswith("fn ") and "(" not in body:
                parts = body.split(None, 1)
                fn_name = parts[1] if len(parts) > 1 else ""
                if "->" in fn_name:
                    name_part, ret_part = fn_name.split("->", 1)
                    out.append(f"{prefix}fn {name_part.strip()}() -> {ret_part.strip()} {{")
                else:
                    out.append(f"{prefix}fn {fn_name}() {{")
            else:
                out.append(f"{prefix}{body} {{")

            # Sibling separator may be needed for this opener line too
            # if the parent block is comma-separated (e.g. nested struct
            # inside a match arm). Update parent's prev_child_idx.
            top = indent_stack[-1]
            if top[1] and top[2] >= 0:
                out[top[2]] = _with_comma(out[top[2]])
            top[2] = len(out) - 1

            indent_stack.append([level + 1, _opener_needs_comma(body), -1])
        else:
            # v5.48.0 Te.3.D.1: single-line colon block detection. If
            # the line is ``<head>: <body>`` where the head is a known
            # statement-block opener and the body is a single statement,
            # rewrite to ``<head> { <body> }`` inline (no indent_stack
            # push). Comma-body openers (``struct``, ``enum``, ``match``)
            # are excluded by ``_is_single_line_stmt_head`` because their
            # bodies require multi-line grammar.
            #
            # Lines containing ``{`` (outside string/char literals) are
            # skipped — they are brace-form (single- or multi-line
            # opener, struct literal, type generic with `:` as field
            # annotation like ``fn max<T: Ord>(...)``) and must not be
            # confused with the single-line colon-block shape.
            #
            # v5.48.1 Te.3.D.5.1: shadow-mask before checking. Lines
            # like ``if ch == "{": return X`` legitimately have ``{``
            # inside a string literal — those should still single-line-
            # migrate. Without masking, the lexer.mn line
            # ``if ch == "{": return new_token(...)`` was preserved as
            # colon form by the preprocessor, then rejected by the LALR
            # parser which only accepts brace-form ``if``.
            content_shadow = _mask_strings_chars(content)
            single = _split_inline_colon_body(content) if "{" not in content_shadow else None
            if single is not None and _is_single_line_stmt_head(single[0]):
                s_head, s_body = single
                s_head = _normalize_fn_zero_arg_head(s_head)
                s_body = _rewrite_inline_colon_body(s_body)
                prefix = "    " * level
                line_text = f"{prefix}{s_head} {{ {s_body} }}"
                # Sibling separator if parent is comma-body (rare for
                # single-line forms but kept for symmetry).
                top = indent_stack[-1]
                if top[1] and top[2] >= 0:
                    out[top[2]] = _with_comma(out[top[2]])
                out.append(line_text)
                top[2] = len(out) - 1
            else:
                prefix = "    " * level
                _emit_content(prefix, content)

        i += 1

    while len(indent_stack) > 1:
        indent_stack.pop()
        close_indent = "    " * indent_stack[-1][0]
        out.append(f"{close_indent}}}")

    origins.extend([i] * (len(out) - len(origins)))
    return "\n".join(out), origins


def _rewrite_arm_stmt_shorthand(source: str) -> str:
    """Rewrite ``Pat => <stmt_kw> ...`` match-arm bodies to brace form.

    v5.48.0 Te.3.D.2. Operates on the brace stream produced by
    ``_indent_to_braces`` (or on already-brace source). Each ``=>``
    whose body begins with one of ``return``, ``da``, ``break``, ``sal``,
    ``continue``, ``sigue``, ``pass`` is wrapped:

    ::

        IntLit(n) => return n,    ->  IntLit(n) => { return n },
        Pat => break              ->  Pat => { break }

    Body extent reaches the first depth-0 ``,`` or ``}`` or end-of-line.
    Strings, char literals, and ``//`` line comments are masked so the
    scanner does not mistake content inside them for an arm body. Arms
    already in brace form (``Pat => { ... }``) are skipped.
    """
    if "=>" not in source:
        return source
    out_lines: list[str] = []
    for line in source.split("\n"):
        out_lines.append(_rewrite_arm_stmts_in_line(line))
    return "\n".join(out_lines)


def _rewrite_arm_stmts_in_line(line: str) -> str:
    if "=>" not in line:
        return line
    # Build a shadow string with strings / chars / line comments masked
    # to spaces so the scanner sees only "code" characters at their
    # original column positions.
    shadow_chars = list(line)
    in_str = False
    in_char = False
    n = len(line)
    i = 0
    while i < n:
        ch = line[i]
        if in_str:
            shadow_chars[i] = " "
            if ch == "\\" and i + 1 < n:
                shadow_chars[i + 1] = " "
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if in_char:
            shadow_chars[i] = " "
            if ch == "\\" and i + 1 < n:
                shadow_chars[i + 1] = " "
                i += 2
                continue
            if ch == "'":
                in_char = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            for j in range(i, n):
                shadow_chars[j] = " "
            break
        if ch == '"':
            shadow_chars[i] = " "
            in_str = True
            i += 1
            continue
        if ch == "'":
            shadow_chars[i] = " "
            in_char = True
            i += 1
            continue
        i += 1

    shadow = "".join(shadow_chars)

    # Collect (body_start, body_end, body_text) replacements. Apply
    # right-to-left so earlier indices stay valid.
    replacements: list[tuple[int, int, str]] = []
    pos = 0
    while True:
        idx = shadow.find("=>", pos)
        if idx < 0:
            break
        pos = idx + 2
        # Skip whitespace after `=>` in the shadow.
        body_start = idx + 2
        while body_start < n and shadow[body_start] in (" ", "\t"):
            body_start += 1
        if body_start >= n:
            continue
        # Already brace form? Skip.
        if shadow[body_start] == "{":
            continue
        # Identify keyword at body_start in the shadow.
        word_end = body_start
        while word_end < n and (shadow[word_end].isalpha() or shadow[word_end] == "_"):
            word_end += 1
        word = shadow[body_start:word_end]
        # The next char after the keyword must be a word-boundary
        # (whitespace, comma, brace, paren, end-of-line). Reject if it
        # is a word continuation (``return_value``).
        if word_end < n and (shadow[word_end].isalnum() or shadow[word_end] == "_"):
            continue
        # v5.50.0 Te.3.E.1: walk the body and detect any depth-0 ``;``.
        # A multi-stmt body (``Pat => let X = []; return X``) is a
        # statement-arm regardless of first keyword and must be wrapped
        # in braces for the LALR parser. Single-stmt bodies still
        # require the first word to be in ``_ARM_STMT_KEYWORDS``
        # (``return``, ``break``, ...) — bare expressions like
        # ``Pat => 1 + 2`` remain expression-arms.
        depth = 0
        body_end = word_end
        in_b_str = False
        in_b_char = False
        has_semi_at_depth0 = False
        while body_end < n:
            bc = line[body_end]
            if in_b_str:
                if bc == "\\" and body_end + 1 < n:
                    body_end += 2
                    continue
                if bc == '"':
                    in_b_str = False
                body_end += 1
                continue
            if in_b_char:
                if bc == "\\" and body_end + 1 < n:
                    body_end += 2
                    continue
                if bc == "'":
                    in_b_char = False
                body_end += 1
                continue
            if bc == '"':
                in_b_str = True
                body_end += 1
                continue
            if bc == "'":
                in_b_char = True
                body_end += 1
                continue
            if bc == "/" and body_end + 1 < n and line[body_end + 1] == "/":
                break  # line comment ends the body
            if bc in "([{":
                depth += 1
            elif bc in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif bc == "," and depth == 0:
                break
            elif bc == ";" and depth == 0:
                has_semi_at_depth0 = True
            body_end += 1
        if word not in _ARM_STMT_KEYWORDS and not has_semi_at_depth0:
            continue
        body_text = line[body_start:body_end].rstrip()
        if not body_text:
            continue
        replacements.append((body_start, body_end, "{ " + body_text + " }"))

    if not replacements:
        return line
    result = line
    for s, e, nb in reversed(replacements):
        result = result[:s] + nb + result[e:]
    return result


_BLOCK_KEYWORDS = frozenset(
    {
        "fn",
        "if",
        "else",
        "while",
        "for",
        "match",
        "loop",
        "do",
        "try",
        "impl",
        "trait",
        "agent",
        "struct",
        "enum",
    }
)


def count_user_brace_block_openers(source: str) -> int:
    """Count user-written ``{`` block openers in ``source``.

    v5.19.0 Te.3.A; v5.23.2 Te.3.B.1 extended to catch single-line
    ``{...}`` shapes. Runs **before** ``_indent_to_braces`` so it sees
    the source as the user typed it.

    A ``{`` is counted as a user-written block opener iff (per line,
    with strings / chars / ``//`` comments masked to spaces, and
    skipping ``#{`` map openers + ``${`` interpolation openers):

    - Rule (a): the ``{`` is the last non-WS char on its line —
      catches multi-line ``fn main() {`` / ``struct Point {`` shapes.
    - Rule (b): a block keyword (``fn``, ``if``, ``else``, ``while``,
      ``for``, ``match``, ``loop``, ``do``, ``try``, ``impl``,
      ``trait``, ``agent``, ``struct``, ``enum``) appears on the same
      line before the ``{``, and there is no standalone ``=`` between
      the latest such keyword and the ``{``. The ``=`` filter excludes
      implicit-return shapes like ``fn make() -> Point = Point { x }``,
      which is an expression not a block.
    - Rule (c): the chars immediately before the ``{`` (after WS) are
      ``=>`` — catches match-arm and closure block bodies.

    Struct / map literals like ``Point { x: 1, y: 2 }`` on canonical
    colon-style lines do not match any rule (no block keyword on the
    line; not at line end; no ``=>``) so they are correctly NOT
    counted, even though they syntactically contain ``{``.

    False positives are bounded to multi-line struct literals
    (``let p = Point {`` on a line by itself), which are absent from
    the corpus and vanishingly rare in canonical style. Block
    comments (``/* ... */``) are not stripped.

    v5.50.0 Te.3.E.X — exclude non-deprecated forms that have no
    colon migration target:

    - Rule (b) refinement: single-line ``match X { ... }`` (kw is
      ``match`` AND the matching ``}`` is on the same line). Inline
      match expressions / statements have no single-line colon form;
      forcing ``match X:`` multi-line would lose density.
    - Rule (b) refinement: single-line chained ``if X { ... } else { ... }``
      (kw is ``if`` / ``else`` AND matching ``}`` is on the same line
      AND the chain extends past the close). Single-line
      ``if`` / ``else`` shorthand only handles a single tail; the
      chained form has no equivalent.
    - Rule (b) refinement: expression-context ``if`` (preceded by
      ``=`` / ``->`` / ``,`` / ``(`` / ``[`` / ``return`` / ``da``).
      Expression-position if-else requires braces.
    - Rule (c) refinement: ``Pat => {}`` empty arm body. No
      semantically equivalent colon form (``Pat =>:`` followed by what?).
    """
    count = 0
    in_str = False
    in_char = False

    for raw in source.split("\n"):
        # Mask strings / chars / line-comments to spaces so the
        # downstream rules see only "code" characters at their original
        # column positions.
        masked = list(raw)
        i = 0
        line_len = len(raw)
        while i < line_len:
            ch = raw[i]
            if in_str:
                masked[i] = " "
                if ch == "\\" and i + 1 < line_len:
                    masked[i + 1] = " "
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
                i += 1
                continue
            if in_char:
                masked[i] = " "
                if ch == "\\" and i + 1 < line_len:
                    masked[i + 1] = " "
                    i += 2
                    continue
                if ch == "'":
                    in_char = False
                i += 1
                continue
            if ch == "/" and i + 1 < line_len and raw[i + 1] == "/":
                # `//` line comment — mask through end of line.
                for j in range(i, line_len):
                    masked[j] = " "
                break
            if ch == '"':
                masked[i] = " "
                in_str = True
                i += 1
                continue
            if ch == "'":
                masked[i] = " "
                in_char = True
                i += 1
                continue
            i += 1

        line_code = "".join(masked)

        # Find each `{` in the masked line and apply the three rules.
        for idx in range(len(line_code)):
            if line_code[idx] != "{":
                continue
            # Skip `#{` (map literal) and `${` (string interpolation).
            if idx > 0 and line_code[idx - 1] in ("#", "$"):
                continue

            # Rule (a): last non-WS char on its line.
            tail = idx + 1
            while tail < len(line_code) and line_code[tail] in (" ", "\t", "\r"):
                tail += 1
            if tail >= len(line_code):
                count += 1
                continue

            prefix = line_code[:idx]

            # Rule (c): immediately preceded by `=>` (WS only between).
            rstripped = prefix.rstrip()
            if rstripped.endswith("=>"):
                # v5.50.0 Te.3.E.X: exclude ``Pat => {}`` empty arm
                # body — no colon form is semantically equivalent.
                if tail < len(line_code) and line_code[tail] == "}":
                    continue
                count += 1
                continue

            # Rule (b): block keyword on this line, no standalone `=`
            # between the latest such keyword and the `{`. Bound the
            # search at the most recent `{` / `}` / `;` so nested
            # constructs reset cleanly.
            scope_start = (
                max(
                    prefix.rfind("{"),
                    prefix.rfind("}"),
                    prefix.rfind(";"),
                )
                + 1
            )
            latest_kw_pos = -1
            j = scope_start
            while j < idx:
                ch = prefix[j]
                if ch.isalpha() or ch == "_":
                    word_start = j
                    while j < idx and (prefix[j].isalnum() or prefix[j] == "_"):
                        j += 1
                    word = prefix[word_start:j]
                    if word in _BLOCK_KEYWORDS:
                        latest_kw_pos = word_start
                else:
                    j += 1
            if latest_kw_pos < 0:
                continue
            # Standalone `=`: not part of `==` / `!=` / `<=` / `>=` /
            # `=>` / `+=` / `-=` / `*=` / `/=` / `%=`.
            tail_after_kw = prefix[latest_kw_pos:]
            k = 0
            saw_eq = False
            while k < len(tail_after_kw):
                if tail_after_kw[k] == "=":
                    prev_ch = tail_after_kw[k - 1] if k > 0 else " "
                    next_ch = tail_after_kw[k + 1] if k + 1 < len(tail_after_kw) else " "
                    if next_ch == "=":  # `==`
                        k += 2
                        continue
                    if next_ch == ">":  # `=>`
                        k += 2
                        continue
                    if prev_ch in ("=", "!", "<", ">", "+", "-", "*", "/", "%"):
                        k += 1
                        continue
                    saw_eq = True
                    break
                k += 1
            if not saw_eq:
                # v5.50.0 Te.3.E.X — counter refinements per audit §5.3.
                # Find the matching ``}`` at depth 0 on this same
                # line. Returns -1 if the close is on a later line.
                close_idx = -1
                d = 1
                jj = idx + 1
                while jj < len(line_code):
                    cc = line_code[jj]
                    if cc == "{":
                        d += 1
                    elif cc == "}":
                        d -= 1
                        if d == 0:
                            close_idx = jj
                            break
                    jj += 1

                # Re-extract the kw word — it lives at latest_kw_pos.
                kw_end = latest_kw_pos
                while kw_end < idx and (line_code[kw_end].isalnum() or line_code[kw_end] == "_"):
                    kw_end += 1
                kw = line_code[latest_kw_pos:kw_end]

                # Rule (b) refinement 1: single-line ``match X { ... }``.
                if kw == "match" and close_idx >= 0:
                    continue

                # Rule (b) refinement 2: single-line chained
                # ``if X { ... } else { ... }``. Triggers when (a) the
                # matching ``}`` is on this line, AND (b) the next
                # non-WS chars after the close are ``else``. The
                # ``else { ... }`` half is also excluded because it
                # too has its match on the same line and is part of
                # the chain.
                if kw in ("if", "else") and close_idx >= 0:
                    after = line_code[close_idx + 1 :].lstrip()
                    if after.startswith("else") or kw == "else":
                        continue

                # Rule (b) refinement 3: expression-context ``if``.
                # Look at chars before the kw position (after the
                # current scope_start). If the immediately-prior
                # non-WS token is ``=`` / ``->`` / ``,`` / ``(`` /
                # ``[`` / ``return`` / ``da``, this is an expr-position
                # ``if`` (e.g. ``let r = if c { 1 } else { 2 }``).
                if kw == "if":
                    before_kw = line_code[scope_start:latest_kw_pos].rstrip()
                    if (
                        before_kw.endswith(("=", "->", ",", "(", "[", "return", " da"))
                        or before_kw == "da"
                    ):
                        continue

                count += 1

    return count


def _emit_brace_deprecation_warning(filename: str, count: int) -> None:
    """Print one v5.19.0 brace-deprecation warning to stderr.

    Suppressed by ``MAPANARE_NO_BRACE_WARNING=1``. Wording is stable
    so downstream CI can grep for it.
    """
    if os.environ.get("MAPANARE_NO_BRACE_WARNING"):
        return
    plural = "occurrence" if count == 1 else "occurrences"
    print(
        f"warning: {filename}: uses deprecated {{}}-block syntax "
        f"({count} {plural}). Run `mnc fmt {filename}` to migrate. "
        f"Hard removal in v6.0.",
        file=sys.stderr,
    )


def _maybe_emit_brace_deprecation_warning(filename: str, source: str) -> None:
    """v5.49.0 — emit the brace-deprecation warning only when
    ``mnc fmt --to-terse`` would actually migrate something.

    Pre-fix, the warning fired for every brace, including shapes the
    v5.48.0 shorthand has no colon form for (``match_arm_open`` multi-
    line arm bodies, ``one_line_arm_other`` multi-stmt single-line
    arms — see v5.48.1 SESSION_REPORT). The warning told users to run
    a tool that's a no-op on those shapes, which generated noise
    (~700+ warnings across ``mapanare/self/*.mn`` post-v5.48.1 even
    after every migration mnc fmt could perform).

    Now: if ``to_terse`` is a fixed point on the source (every brace
    is in a non-migratable shape), skip the warning. The deprecation
    signal stays honest — it fires only when actionable. v6.0's hard-
    removal path will surface the residuals via the parser-level
    error, not via a noise-generating advisory.

    Conservative on formatter exceptions: if ``to_terse`` raises (e.g.
    a parse-shape it doesn't recognize), keep the legacy warning so
    real brace-form code isn't silently swallowed. Same fail-open the
    v5.19.0 path used.
    """
    brace_count = count_user_brace_block_openers(source)
    if brace_count == 0:
        return
    try:
        from mapanare.format import to_terse

        migrated = to_terse(source)
    except Exception:
        _emit_brace_deprecation_warning(filename, brace_count)
        return
    if migrated != source:
        _emit_brace_deprecation_warning(filename, brace_count)


def parse(source: str, *, filename: str = "<input>", line: int = 0) -> Program:
    """Parse Mapanare source code into an AST Program node.

    Args:
        source: The Mapanare source code to parse.
        filename: Filename used in error messages.
        line: If given, the line that all of the source is on.

    Returns:
        A Program AST node.

    Raises:
        ParseError: If the source has syntax errors.
    """
    # v5.23.2 Te.3.B.1: skip the warning for synthetic filenames
    # (``<interp>``, ``<input>``, etc.). ``_parse_interp_expr``
    # recursively calls ``parse(filename="<interp>")`` with a brace-
    # style synthesized wrapper — the warning would otherwise fire on
    # every interpolated expression in any user file. The native
    # bootstrap (``parser.mn::split_interp_parts``) routes through
    # ``parse_expr`` directly and never re-enters ``parse()``, so this
    # filter is Python-side only.
    if not (filename.startswith("<") and filename.endswith(">")):
        _maybe_emit_brace_deprecation_warning(filename, source)
    source, lines = _expand_blocks(source)
    source = _rewrite_arm_stmt_shorthand(source)
    return _parse_text(source, filename, [line] if line else lines)


def _parse_text(source: str, filename: str, lines: list[int]) -> Program:
    """Parse preprocessed text whose lines come from the source lines ``lines``."""
    previous = _source_lines.set(lines)
    try:
        result = _parser.parse(source)
        if isinstance(result, Program):
            return result
        return Program(definitions=[result] if isinstance(result, Definition) else [])
    except UnexpectedCharacters as exc:
        problem = f"Unexpected character: {exc.char!r}"
        at = (_source_line(exc.line), exc.column)
        raise ParseError(problem, line=at[0], column=at[1], filename=filename) from None
    except UnexpectedToken as exc:
        at = (_source_line(getattr(exc, "line", 0)), getattr(exc, "column", 0))
        problem = _friendly_token_error(exc)
        raise ParseError(problem, line=at[0], column=at[1], filename=filename) from None
    except ParseError as exc:
        raise ParseError(exc.message, exc.line, exc.column, filename) from None
    finally:
        _source_lines.reset(previous)


# Map raw Lark token types to user-friendly names
_TOKEN_NAMES: dict[str, str] = {
    "MAP_OPEN": "'#{'",
    "LBRACE": "'{'",
    "RBRACE": "'}'",
    "LPAREN": "'('",
    "RPAREN": "')'",
    "LBRACKET": "'['",
    "RBRACKET": "']'",
    "COMMA": "','",
    "COLON": "':'",
    "SEMICOLON": "';'",
    "ASSIGN": "'='",
    "ARROW": "'->'",
    "FAT_ARROW": "'=>'",
    "PIPE_OP": "'|>'",
    "NEWLINE": "newline",
    "NAME": "identifier",
    "DEC_INT": "integer",
    "FLOAT_LIT": "float",
    "STRING_LIT": "string",
    "KW_FN": "'fn'",
    "KW_LET": "'let'",
    "KW_IF": "'if'",
    "KW_ELSE": "'else'",
    "KW_FOR": "'for'",
    "KW_WHILE": "'while'",
    "KW_IN": "'in'",
    "KW_RETURN": "'return'",
    "KW_MATCH": "'match'",
    "KW_STRUCT": "'struct'",
    "KW_ENUM": "'enum'",
    "KW_TRAIT": "'trait'",
    "KW_IMPORT": "'import'",
    "KW_EXPORT": "'export'",
    "KW_AGENT": "'agent'",
    "KW_SPAWN": "'spawn'",
    "KW_SIGNAL": "'signal'",
    "KW_STREAM": "'stream'",
    "KW_TRUE": "'true'",
    "KW_FALSE": "'false'",
    "KW_NONE": "'none'",
    "KW_PASS": "'pass'",
    "$END": "end of file",
}


def _friendly_token_name(tok_type: str) -> str:
    """Convert a Lark token type to a user-friendly name."""
    return _TOKEN_NAMES.get(tok_type, tok_type.lower().replace("_", " "))


def _friendly_token_error(exc: UnexpectedToken) -> str:
    """Build a user-friendly parse error message from a Lark UnexpectedToken."""
    token = exc.token
    token_val = str(token).strip()

    # Describe what was found
    if hasattr(token, "type"):
        found = _friendly_token_name(token.type)
        if token_val and found != f"'{token_val}'":
            found = f"{found} ({token_val!r})"
    else:
        found = repr(token_val)

    # Describe what was expected (limit to avoid huge messages)
    expected_set: set[str] = getattr(exc, "expected", set())
    if expected_set:
        friendly = sorted({_friendly_token_name(e) for e in expected_set})
        if len(friendly) <= 5:
            expected_str = ", ".join(friendly)
        else:
            expected_str = ", ".join(friendly[:5]) + ", ..."
        return f"Unexpected {found} — expected {expected_str}"

    return f"Unexpected {found}"


# ---------------------------------------------------------------------------
# Statement-boundary tokens used for error recovery
# ---------------------------------------------------------------------------

_SYNC_KEYWORDS = frozenset(
    {"fn", "pub", "let", "struct", "enum", "agent", "pipe", "trait", "impl", "import", "export"}
)


import re as _re  # noqa: E402

_TOPLEVEL_RE = _re.compile(
    r"^(?:pub\s+)?(?:fn|struct|enum|agent|pipe|trait|impl|import|export|type|let)\b",
    _re.MULTILINE,
)


def _split_toplevel_chunks(source: str) -> list[tuple[str, int]]:
    """Split source into top-level chunks at definition/statement boundaries.

    Returns a list of (chunk_text, start_line_number) pairs.
    If there's only one chunk (no splits found), returns the full source.
    """
    matches = list(_TOPLEVEL_RE.finditer(source))
    if len(matches) <= 1:
        return [(source, 1)]

    chunks: list[tuple[str, int]] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(source)
        chunk = source[start:end]
        # Count lines before this chunk to get the line offset
        line_offset = source[:start].count("\n") + 1
        chunks.append((chunk.rstrip(), line_offset))

    return chunks


def parse_recovering(source: str, *, filename: str = "<input>") -> tuple[Program, list[ParseError]]:
    """Parse with error recovery: try the full source first, then fall back to
    per-chunk parsing to collect multiple errors.

    Returns:
        A tuple of (partial Program, list of ParseError).
        The Program may contain only successfully parsed definitions.
    """
    # v5.14.0 Te.1: apply colon-block preprocessor here so recovery
    # path sees the same syntax surface as ``parse()``.
    # v5.19.0 Te.3.A: detect user-written brace blocks before
    # preprocessing so the warning reflects what the user wrote.
    # v5.23.2 Te.3.B.1: skip the warning for synthetic filenames.
    if not (filename.startswith("<") and filename.endswith(">")):
        _maybe_emit_brace_deprecation_warning(filename, source)
    source, lines = _expand_blocks(source)
    source = _rewrite_arm_stmt_shorthand(source)
    # Try full parse first — fast path
    try:
        return _parse_text(source, filename, lines), []
    except ParseError as exc:
        whole = exc

    # Split into top-level chunks and parse each independently
    chunks = _split_toplevel_chunks(source)
    if len(chunks) <= 1:
        return Program(), [whole]

    all_defs: list[Definition] = []
    all_stmts: list[Stmt] = []
    errors: list[ParseError] = []

    for chunk, first_line in chunks:
        try:
            result = _parse_text(chunk, filename, lines[first_line - 1 :])
        except ParseError as exc:
            errors.append(exc)
            continue
        for d in result.definitions:
            # Don't include the synthetic main from chunk parsing
            if isinstance(d, FnDef) and d.name == "main" and d.body.stmts:
                # Check if this was a synthetic main (top-level stmts)
                # A real main has explicit fn keyword in the chunk
                if chunk.strip().startswith(("fn main", "pub fn main")):
                    all_defs.append(d)
                else:
                    all_stmts.extend(d.body.stmts)
            else:
                all_defs.append(d)

    # Build a partial program from what we managed to parse
    if all_stmts:
        synthetic_main = FnDef(
            name="main",
            public=False,
            type_params=[],
            params=[],
            return_type=None,
            body=Block(stmts=all_stmts),
            decorators=[],
        )
        all_defs.append(synthetic_main)

    program = Program(definitions=all_defs)
    return program, errors
