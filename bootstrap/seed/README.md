# Bootstrap seed

The Mapanare compiler is written in Mapanare, so building it needs a compiler
that already works. That compiler is the seed. It is stored as LLVM IR, not as
an executable, which means one file serves every Unix machine and the contents
can be read and compared.

| File | Used on | Target |
|------|---------|--------|
| `mnc-sysv.ll.gz` | Linux and macOS (clang retargets it) | `x86_64-unknown-linux-gnu` |
| `mnc-win64.ll.gz` | Windows | `x86_64-w64-windows-gnu` |
| `SHA256SUMS` | checked before every use | |
| `manifest.json` | what the seed was built from and how it was checked | |

The macOS route compiles, but has not been run on a Mac yet.

## Building from the seed

```bash
bash scripts/build_from_seed.sh      # Linux and macOS, no Python; writes ./mnc
python scripts/build_stage1.py       # any platform; writes mapanare/self/mnc-stage1
```

Both compile the seed, link it with the C runtime in the same checkout, and use
the result to compile `mapanare/self`. They need `clang` and a C compiler.

## Refreshing the seed

```bash
python scripts/build_stage1.py
python scripts/verify_fixed_point.py --update-seed    # Linux or WSL
```

`verify_fixed_point.py` writes the seed only after:

1. the compiler under test handles every program in `tests/golden` and the
   recorded outputs match;
2. the compiler it builds does the same; and
3. that second compiler reproduces its own IR byte for byte.

The *Update Bootstrap Seed* workflow runs the same commands and opens a pull
request. Commit all four files together.

Refresh the seed when

- `mapanare/self` is about to use a language feature that the seed lacks. Add
  the feature first, refresh, then use it; or
- a C runtime function that the seed calls changes its signature. The seed is
  linked with the current runtime, so the two have to agree.

Otherwise leave it alone. An older seed produces the same compiler, one
generation later.

## The old binary

`linux-x86_64/mnc` is the v5.51.0 executable that served as the seed before.
Nothing uses it.
