"""Compiles one Mapanare program to WebAssembly text, inside the playground.

The playground's worker runs this file in Pyodide. The bundling script starts
from its imports to find the compiler modules that the site needs.
"""

from __future__ import annotations

import os

from mapanare.emit_wasm import WasmEmitter, WasmOptions
from mapanare.lower import lower
from mapanare.mir_opt import MIROptLevel, optimize_module
from mapanare.parser import ParseError, ParseErrors, parse
from mapanare.semantic import SemanticErrors, check_or_raise

# The playground cannot run `mnc fmt`, so the advice to run it does not help.
os.environ["MAPANARE_NO_BRACE_WARNING"] = "1"

FILENAME = "playground.mn"

# 64 KiB each: a program can use up to 256 MiB.
MAX_MEMORY_PAGES = 4096


def compile_program(source: str) -> dict[str, str]:
    """Return ``{"wat": ...}``, or ``{"error": ...}`` when the program is wrong."""
    try:
        program = parse(source, filename=FILENAME)
        check_or_raise(program, filename=FILENAME)
        module, _ = optimize_module(lower(program), MIROptLevel.O2)
        if all(function.name != "main" for function in module.functions):
            return {"error": "the program has no main function to run"}
        options = WasmOptions(max_memory_pages=MAX_MEMORY_PAGES)
        return {"wat": WasmEmitter(options).emit(module)}
    except (ParseError, ParseErrors, SemanticErrors, ValueError) as error:
        return {"error": str(error)}
