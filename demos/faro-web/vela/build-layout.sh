#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.."
out="$here/../build/vela"
mkdir -p "$out"
MAPANARE_RELEASE=1 MAPANARE_FORCE_PYTHON=1 PYTHONDONTWRITEBYTECODE=1 \
    .venv/bin/python -m mapanare emit-llvm --target wasm32 "$here/layout.mn" -o "$out/layout.ll"
clang-18 --target=wasm32 -O2 -c "$out/layout.ll" -o "$out/layout.o"
if ! linker=$(command -v wasm-ld); then
    rust_compiler=$(command -v rustc || printf '%s' "$HOME/.cargo/bin/rustc")
    linker=$(find "$("$rust_compiler" --print sysroot)/lib/rustlib" -name wasm-ld -type f -print -quit)
fi
"$linker" --no-entry --gc-sections --export=left_width --export=right_width --export=right_x \
    --export=pane_height "$out/layout.o" -o "$out/layout.wasm"
MAPANARE_RELEASE=1 MAPANARE_FORCE_PYTHON=1 PYTHONDONTWRITEBYTECODE=1 \
    .venv/bin/python -m mapanare emit-llvm --target wasm32 "$here/shell.mn" -o "$out/shell.ll"
clang-18 --target=wasm32 -O2 -c "$out/shell.ll" -o "$out/shell.o"
printf '%s\n' menu_command theme_value > "$out/shell-imports.txt"
"$linker" --no-entry --allow-undefined-file="$out/shell-imports.txt" --gc-sections --export-memory \
    --export=window_chrome --export=faro_menu --export=file_action --export=desktop_appearance \
    "$out/shell.o" -o "$out/shell.wasm"

MAPANARE_RELEASE=1 MAPANARE_FORCE_PYTHON=1 PYTHONDONTWRITEBYTECODE=1 \
    .venv/bin/python -m mapanare emit-llvm --target wasm32 "$here/file-pane.mn" -o "$out/file-pane.ll"
clang-18 --target=wasm32 -O2 -c "$out/file-pane.ll" -o "$out/file-pane.o"
printf '%s\n' hidden_entry matches_filter include_entry cell select_index > "$out/file-pane-imports.txt"
"$linker" --no-entry --allow-undefined-file="$out/file-pane-imports.txt" --gc-sections --export-memory \
    --export=list_files --export=order_files --export=draw_file_row --export=click_selection \
    --export=move_cursor --export=key_selection --export=open_entry "$out/file-pane.o" -o "$out/file-pane.wasm"
