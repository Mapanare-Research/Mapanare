#!/usr/bin/env bash
# Put the files that the native `mnc` needs next to it, or check that they work.
#
#   native-bundle.sh stage BUNDLE [RUNTIME_ARCHIVE]
#   native-bundle.sh check BUNDLE
#
# `mnc` looks beside itself for stdlib/ and lib/mapanare/libmapanare_rt.a.
# Without them it falls back to the source tree in the current folder, so a
# check that runs inside a checkout passes even when a download is broken.
set -euo pipefail

command="${1:?usage: native-bundle.sh stage|check BUNDLE [RUNTIME_ARCHIVE]}"
bundle="$(cd "${2:?missing BUNDLE}" && pwd)"

stage() {
    local archive="${1:-}" root file
    root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    while IFS= read -r file; do
        mkdir -p "$bundle/$(dirname "$file")"
        cp "$root/$file" "$bundle/$file"
    done < <(git -C "$root" ls-files 'stdlib/*.mn' | grep -v '/tests/')
    test -s "$bundle/stdlib/math.mn"
    if [ -n "$archive" ]; then
        mkdir -p "$bundle/lib/mapanare"
        cp "$archive" "$bundle/lib/mapanare/libmapanare_rt.a"
    fi
}

check() {
    local out
    # Not local: the exit trap runs after this function returns.
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    # packaging/install.sh puts links to the programs on PATH.
    ln -s "$bundle/mnc" "$work/mnc"
    cd "$work"
    printf 'import math\n\nfn main():\n    print("root ${mn_sqrt(16.0)}")\n' > hello.mn
    out="$(./mnc run hello.mn)"
    echo "mnc run: $out"
    test "$out" = "root 4"
    ./mnc build hello.mn -o hello
    out="$(./hello)"
    echo "mnc build: $out"
    test "$out" = "root 4"
}

case "$command" in
    stage) stage "${3:-}" ;;
    check) check ;;
    *) echo "unknown command: $command" >&2; exit 2 ;;
esac
