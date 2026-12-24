# Reusing LLVM for unchanged programs

Use [incremental_llvm.py](../../scripts/incremental_llvm.py) when a tool or
script emits LLVM for the same standalone program repeatedly. The first
invocation runs the compiler and caches its module. An identical request
can write the saved LLVM directly, even when the output file is gone.
This is opt-in and covers the whole module. Clang compilation and linking
still run separately.

From a Mapanare source checkout, run either command twice. The first uses
the self-hosted binary. The second uses the checkout's Python compiler.

```bash
python3 -S scripts/incremental_llvm.py tests/golden/01_hello.mn \
    --mnc mapanare/self/mnc-stage1 -O0 -o hello.ll
python3 scripts/incremental_llvm.py tests/golden/01_hello.mn -O0 -o hello.ll
```

The native wrapper only needs the Python standard library. Bootstrap needs
the project's Python dependencies. The driver reports `incremental: hit`,
`incremental: miss` or `incremental: bypass` on standard error and replays
compiler warnings on hits.

- Editing the input, changing optimization settings or switching compiler
  builds changes the cache key. A miss includes time to save the output.
  A comment-only edit counts as a change.
- The bootstrap compiler accepts `--target`. Self-hosted `emit-llvm` uses
  the host target and its normal MIR settings.
- Files containing `import` or `usa`, even in comments, and files inside
  a project with `mapanare.toml` bypass reuse. A failed compilation leaves
  the previous output intact.
- The default cache lives under `~/.mapanare/llvm-v1`. Use `--cache-dir`
  for a different private directory. Each entry is limited to 32 MiB.
  There is no automatic eviction. Removing the directory only removes
  generated artifacts when it is dedicated to this tool.

See [the repeat-build experiment](../../benchmarks/cross_language/matched/README.md)
for measurements of normal compilation, unchanged input and edited input.
