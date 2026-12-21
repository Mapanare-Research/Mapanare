#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
src=demos/vela-shell
out=build/vela-shell
mkdir -p "$out"
for target in wasm32 x86_64-windows-gnu x86_64-linux-gnu; do
    MAPANARE_RELEASE=1 MAPANARE_FORCE_PYTHON=1 PYTHONDONTWRITEBYTECODE=1 \
        .venv/bin/python -m mapanare emit-llvm --target "$target" "$src/desktop.mn" -o "$out/$target.ll"
    flags=()
    if [[ "$target" == x86_64-linux-gnu ]]; then flags=(-fPIC); fi
    clang-18 --target="$target" "${flags[@]}" -O2 -c "$out/$target.ll" -o "$out/$target.o"
done
if ! linker=$(command -v wasm-ld); then
    rustc=$(command -v rustc || printf '%s' "$HOME/.cargo/bin/rustc")
    linker=$(find "$("$rustc" --print sysroot)/lib/rustlib" -name wasm-ld -type f -print -quit)
fi
printf '%s\n' element sail editor read_slot write_slot open_url app_surface describe_app > "$out/imports.txt"
"$linker" --no-entry --allow-undefined-file="$out/imports.txt" --export-memory \
    --export=vela_start --export=vela_action --export=vela_draw "$out/wasm32.o" -o "$out/desktop.wasm"
python3 - "$src/browser.html" "$out/desktop.wasm" "$out/Vela.html" <<'PY'
import base64, pathlib, sys
template, module, output = map(pathlib.Path, sys.argv[1:])
output.write_text(template.read_text().replace("__MODULE__", base64.b64encode(module.read_bytes()).decode()), encoding="utf-8")
PY
cp "$src/clock.html" "$out/vela-clock.html"
if [[ -d demos/faro-web/build/vela/desk/assets ]]; then
    cp "$out/Vela.html" demos/faro-web/build/vela/desk/assets/vela-shell.html
fi
clang-18 -fPIC -c "$src/native-strings.ll" -o "$out/linux-strings.o"
clang-18 -std=c11 -O2 -fPIC -shared -Wl,-z,defs "$src/linux/host.c" "$out/linux-strings.o" \
    "$out/x86_64-linux-gnu.o" -o "$out/libvela-desktop.so"
clang-18 --target=x86_64-w64-windows-gnu -c "$src/native-strings.ll" -o "$out/native-strings.o"
if ! cc=$(command -v x86_64-w64-mingw32-gcc); then
    candidates=(.tmp-llvm-mingw/*/bin/x86_64-w64-mingw32-clang.exe)
    cc=${VELA_MINGW_CC:-${candidates[0]}}
fi
"$cc" -std=c11 -O2 -Wall -Wextra -Werror "$src/windows.c" "$out/native-strings.o" \
    "$out/x86_64-windows-gnu.o" -mwindows -municode -lgdi32 -luser32 -lshell32 -o "$out/Vela.exe"
