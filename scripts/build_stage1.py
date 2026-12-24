#!/usr/bin/env python3
"""Build the Stage 1 self-hosted compiler binary (mnc-stage1).

Pipeline:
    1. Compile the C runtime and the main wrapper
    2. Build the seed compiler from its checked-in LLVM IR (bootstrap/seed)
    3. Use the seed to compile mapanare/self/*.mn -> mapanare/self/main.ll
    4. Compile that IR and link it with the runtime -> mnc-stage1

Options:
    --python         emit the IR in step 3 with the Python compiler instead.
                     Useful for debugging that compiler; it is not how
                     releases are built.
    --use-committed  skip step 3 and build the main.ll already on disk
    --asan           instrument the runtime with AddressSanitizer
    --profile-mem    enable allocation profiling in the runtime

MNC_BUILD_OPT sets the clang level for the compiler itself (default -Oz).
"""

from __future__ import annotations

import gzip
import hashlib
import os
import pathlib
import re
import shutil as _shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable

# Use the same compiler for C runtime and IR to avoid ABI mismatches.
# On macOS, `gcc` is Apple Clang while LLVM IR is compiled with Homebrew
# clang-18 — different ABIs cause struct layout corruption at runtime.
#
# Prefer gcc on Windows: system LLVM clang there defaults to the
# x86_64-pc-windows-msvc target, where MSVC's UCRT marks fopen and
# strncpy as deprecated and -Werror blows up. w64devkit's MinGW gcc
# has clean headers. On macOS / Linux keep clang first to avoid the
# Apple-Clang vs Homebrew-clang ABI mismatch documented above.
if sys.platform == "win32":
    CC = os.environ.get("CC", _shutil.which("gcc") or _shutil.which("clang") or "gcc")
else:
    CC = os.environ.get("CC", _shutil.which("clang") or "gcc")

ROOT = pathlib.Path(__file__).resolve().parent.parent
SELF_DIR = ROOT / "mapanare" / "self"
NATIVE_DIR = ROOT / "runtime" / "native"
VERSION_FILE = ROOT / "VERSION"
SEED_DIR = ROOT / "bootstrap" / "seed"


def read_seed() -> bytes:
    """Return the checked-in compiler IR for this platform, after checking its hash."""
    name = "mnc-win64.ll.gz" if sys.platform == "win32" else "mnc-sysv.ll.gz"
    packed = (SEED_DIR / name).read_bytes()
    sums = dict(
        reversed(line.split()) for line in (SEED_DIR / "SHA256SUMS").read_text("utf-8").splitlines()
    )
    if hashlib.sha256(packed).hexdigest() != sums.get(name):
        raise RuntimeError(f"{SEED_DIR / name} does not match SHA256SUMS")
    return gzip.decompress(packed)


def compile_ir(ir_path: pathlib.Path, obj_path: pathlib.Path, opt: str | None = None) -> None:
    clang_bin = _shutil.which("clang")
    if not clang_bin:
        raise RuntimeError("clang not found. Install LLVM/clang to compile IR to object code.")
    # Optimize the compiler for size. This does not set the flags of user programs.
    opt = opt or os.environ.get("MNC_BUILD_OPT", "-Oz")
    compile_input = ir_path
    if opt != "-O0":
        # Use the same record lowering as the Python-free seed build. Preserve
        # the emitted IR for audits and fixed-point comparisons.
        suffix = ".exe" if sys.platform == "win32" else ""
        compact = obj_path.with_name(f"compact{suffix}")
        compile_input = obj_path.with_suffix(".compact.ll")
        if not compact.exists():
            tool = str(ROOT / "scripts/compact_records.c")
            subprocess.run([CC, "-O2", tool, "-o", str(compact)], check=True)
        subprocess.run([str(compact), str(ir_path), str(compile_input)], check=True)
    # The IR names the generic 64-bit Unix target; clang retargets it to
    # this machine (Apple Silicon included) and would warn about that.
    # v5.6.13: compiler functions allocate multi-megabyte stack frames.
    # Disable the red zone so the ABI does not place outgoing arguments in the
    # 128-byte area below rsp when such a function calls another one.
    flags = [opt, "-Wno-override-module", "-mno-red-zone"]
    if sys.platform == "win32":
        # Disable stack probing on Windows. Clang normally emits ``__chkstk``
        # calls for functions with large stack frames; that symbol is only
        # provided by MSVC's CRT, not by MinGW's libgcc, which instead
        # supplies ``___chkstk_ms``. We already reserve a 64 MB linker stack
        # (``-Wl,--stack,67108864``), so the probes are redundant and
        # skipping them lets MinGW's ld link the IR object cleanly.
        flags.append("-mno-stack-arg-probe")
    subprocess.run([clang_bin, "-c", *flags, str(compile_input), "-o", str(obj_path)], check=True)
    print(f"  Object: {obj_path.stat().st_size} bytes -> {obj_path} (clang {opt})")


def emit_with_python() -> str:
    from mapanare.modules import ModuleResolver
    from mapanare.multi_module import compile_multi_module_mir
    from mapanare.pkg_discovery import PackageDiscoveryError, build_resolver_for_source

    root_file = SELF_DIR / "main.mn"
    # v5.44.1 Ps.11.A: construct a package-aware resolver so a
    # `mapanare.toml` + `mn_modules/` checkout of self-host sources
    # resolves identically to `mnc build`. A malformed lockfile must not
    # break the bootstrap loop.
    try:
        resolver = build_resolver_for_source(str(root_file))
    except PackageDiscoveryError:
        resolver = ModuleResolver()
    ir = compile_multi_module_mir(
        root_source=root_file.read_text(encoding="utf-8"),
        root_file=str(root_file),
        opt_level=int(os.environ.get("MNC_MIR_OPT", "2")),
        skip_check=True,
        resolver=resolver,
    )
    # Remove 'internal' linkage: with sret calling conventions LLVM -O2
    # sometimes strips functions this emitter's output does call. Match whole
    # definition lines only: the compiler embeds IR templates as byte-counted
    # string literals.
    return re.sub(r"^define internal ", "define ", ir, flags=re.MULTILINE)


def emit_with_seed(
    build_tmp: pathlib.Path, link: Callable[[pathlib.Path, pathlib.Path], None]
) -> str:
    from concat_self import concat

    seed_ir = build_tmp / "seed.ll"
    seed_ir.write_bytes(read_seed())
    # The seed runs once, so spend no time optimizing it.
    # The seed runs once, so spend no time optimizing it.
    compile_ir(seed_ir, build_tmp / "seed.o", "-O0")
    seed = build_tmp / ("mnc-seed.exe" if sys.platform == "win32" else "mnc-seed")
    link(build_tmp / "seed.o", seed)

    source = build_tmp / "mnc_all.mn"
    concat(str(source))
    emitted = build_tmp / "main.ll"
    result = subprocess.run(
        [str(seed), "emit-llvm", str(source), "-o", str(emitted)],
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"},
        capture_output=True,
        text=True,
    )
    if result.returncode or not emitted.is_file() or not emitted.stat().st_size:
        raise RuntimeError(
            f"the seed compiler could not compile mapanare/self (exit {result.returncode}):\n"
            f"{result.stdout[-2000:]}{result.stderr[-2000:]}\n"
            "If the source now needs a feature the seed lacks, land that feature first and "
            "refresh the seed with scripts/verify_fixed_point.py --update-seed."
        )
    return emitted.read_text(encoding="utf-8")


def build() -> pathlib.Path:
    """Build mnc-stage1 and return its path."""
    print("=== Stage 1: Building self-hosted compiler ===")
    ir_path = SELF_DIR / "main.ll"
    # v5.6.13: keep intermediate object files on a fast local filesystem
    # (WSL /tmp or the platform temp directory). Writing large objects to a
    # Windows-mounted workspace directory is an order of magnitude slower.
    build_tmp = pathlib.Path(tempfile.mkdtemp(prefix="mnc_stage1_"))

    # 1. Compile C runtime
    # v4.29.0: ``mapanare_db.c`` (1,130 lines, SQLite/Postgres/Redis +
    # extended filesystem) and ``mapanare_html.c`` (812 lines, HTML parser
    # + time/env/URL helpers) are now compiled and linked into every
    # mnc-stage1 build. Previously they were orphaned — 1,942 lines of
    # runtime code that no CI job touched (v4.26.0 panel: Anaconda HIGH).
    print("[1/4] Compiling C runtime and main wrapper ...")
    # Core modules needed by the native compiler on all platforms
    runtime_sources: list[tuple[pathlib.Path, pathlib.Path]] = [
        (NATIVE_DIR / "mapanare_core.c", build_tmp / "mapanare_core.o"),
        (NATIVE_DIR / "mapanare_runtime.c", build_tmp / "mapanare_runtime.o"),
        (NATIVE_DIR / "mapanare_gpu.c", build_tmp / "mapanare_gpu.o"),
        (NATIVE_DIR / "mapanare_gpu_builtins.c", build_tmp / "mapanare_gpu_builtins.o"),
    ]
    # These modules use POSIX-only APIs (opendir, dlopen, etc.) — skip on Windows
    if sys.platform != "win32":
        runtime_sources += [
            (NATIVE_DIR / "mapanare_io.c", build_tmp / "mapanare_io.o"),
            (NATIVE_DIR / "mapanare_db.c", build_tmp / "mapanare_db.o"),
            (NATIVE_DIR / "mapanare_html.c", build_tmp / "mapanare_html.o"),
        ]
    # macOS: compile Metal backend (Objective-C, provides GPU symbols)
    if sys.platform == "darwin":
        metal_src = NATIVE_DIR / "mapanare_metal.m"
        metal_obj = build_tmp / "mapanare_metal.o"
        if metal_src.exists():
            runtime_sources.append((metal_src, metal_obj))
    asan_flags = ["-fsanitize=address", "-fno-omit-frame-pointer"] if "--asan" in sys.argv else []
    profile_flags = ["-DMN_PROFILE_MEM"] if "--profile-mem" in sys.argv else []
    # v4.31.0: propagate the VERSION file contents into a compile-time
    # ``MAPANARE_VERSION`` macro. ``mapanare_io.c`` uses this to build
    # the User-Agent string for ``__mn_http_get``; prior to v4.31.0
    # the string was hardcoded as ``Mapanare/3.42`` and five minors
    # stale (Mamba, v4.26.0 panel).
    version_str = VERSION_FILE.read_text(encoding="utf-8").strip()
    version_flags = [f'-DMAPANARE_VERSION="{version_str}"']
    # v5.8.x: ``-fPIC`` is rejected by clang targeting
    # ``x86_64-pc-windows-msvc`` (Windows PE/COFF code is position-
    # independent by default). Omit it on win32 builds.
    pic_flag = [] if sys.platform == "win32" else ["-fPIC"]
    # When clang targets MSVC's UCRT, standard C functions such as
    # ``fopen`` and ``strncpy`` are marked deprecated.  ``-Werror``
    # turns those deprecation warnings into hard errors, so silence
    # them explicitly for the C runtime build.
    crt_secure_flag = (
        ["-D_CRT_SECURE_NO_WARNINGS"] if sys.platform == "win32" and "clang" in CC.lower() else []
    )
    c_base_flags = [
        CC,
        "-c",
        "-O2",
        "-g",
        *pic_flag,
        *crt_secure_flag,
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(NATIVE_DIR),
    ] + version_flags
    for src, obj in runtime_sources:
        extra = profile_flags if src.name == "mapanare_core.c" else []
        if src.suffix == ".m":
            extra = extra + ["-fobjc-arc"]
        subprocess.run(
            c_base_flags + asan_flags + extra + [str(src), "-o", str(obj)],
            check=True,
        )
    print(f"  Runtime: {', '.join(str(o) for _, o in runtime_sources)}")

    main_c = SELF_DIR / "mnc_main.c"
    main_o = build_tmp / "mnc_main.o"
    subprocess.run(
        [CC, "-c", "-O2", "-g"] + crt_secure_flag + asan_flags + [str(main_c), "-o", str(main_o)],
        check=True,
    )

    binary_name = "mnc-stage1.exe" if sys.platform == "win32" else "mnc-stage1"
    binary_tmp = build_tmp / binary_name
    binary = SELF_DIR / binary_name
    if sys.platform == "win32":
        link_flags = [
            "-lm",
            "-Wl,--stack,67108864",  # 64MB stack for deep recursion on Windows
            # Alias __chkstk (emitted by clang for large stack frames) to
            # MinGW's ___chkstk_ms. Without this the linker fails with
            # "undefined reference to __chkstk" because clang targets the
            # MSVC probe name but MinGW's libgcc only provides the _ms
            # variant. Both have the same calling convention (size in rax).
            "-Wl,--defsym=__chkstk=___chkstk_ms",
        ]
    elif sys.platform == "darwin":
        link_flags = [
            "-lm",
            "-lpthread",
            "-framework",
            "Metal",
            "-framework",
            "Foundation",
            "-fobjc-arc",
            "-Wl,-stack_size,0x4000000",  # 64MB stack for deep recursion on macOS
        ]
    else:
        link_flags = [
            "-no-pie",
            "-rdynamic",
            "-lm",
            "-lpthread",
            "-ldl",
            "-Wl,-z,stacksize=67108864",  # 64MB stack for deep recursion on Linux
        ]

    def link(compiler_obj: pathlib.Path, output: pathlib.Path) -> None:
        objects = [main_o, compiler_obj, *(obj for _, obj in runtime_sources)]
        command = [CC, "-o", str(output), *map(str, objects), *link_flags, *asan_flags]
        subprocess.run(command, check=True)

    # 2-3. Emit the compiler's IR
    if "--use-committed" in sys.argv:
        print(f"[2/4] Using the IR on disk: {ir_path}")
    else:
        if "--python" in sys.argv:
            print("[2/4] Emitting mapanare/self with the Python compiler ...")
            ir = emit_with_python()
        else:
            print("[2/4] Building the seed and compiling mapanare/self with it ...")
            ir = emit_with_seed(build_tmp, link)
        ir_path.write_text(ir, encoding="utf-8", newline="\n")
        print(f"  IR: {ir.count(chr(10))} lines -> {ir_path}")

    print("[3/4] Compiling LLVM IR -> object code ...")
    obj_path = build_tmp / "main.o"
    compile_ir(ir_path, obj_path)

    # 4. Link
    print("[4/4] Linking mnc-stage1 ...")
    link(obj_path, binary_tmp)
    unstripped_size = binary_tmp.stat().st_size
    print(f"  Binary: {binary_tmp} ({unstripped_size} bytes)")

    # v4.33.0 Phase 4.2 (Mamba): strip the binary to reduce size.
    # Default on; set STRIP=0 to keep debug symbols for development.
    if os.environ.get("STRIP", "1") != "0":
        strip_bin = _shutil.which("strip")
        if strip_bin:
            subprocess.run([strip_bin, str(binary_tmp)], check=True, capture_output=True)
            stripped_size = binary_tmp.stat().st_size
            pct = 100.0 * (1.0 - stripped_size / unstripped_size) if unstripped_size else 0
            print(f"  Stripped: {stripped_size} bytes ({pct:.0f}% reduction)")

    # Move the final binary into place and clean up the fast temp directory.
    _shutil.move(str(binary_tmp), str(binary))
    print(f"  Installed: {binary} ({binary.stat().st_size} bytes)")
    _shutil.rmtree(str(build_tmp))

    return binary


if __name__ == "__main__":
    try:
        binary = build()
        print(f"\n=== Success: {binary} ===")
    except Exception as e:
        print(f"\n=== Build failed: {e} ===", file=sys.stderr)
        sys.exit(1)
