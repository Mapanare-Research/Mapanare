# Optimized compiler cross-check

These are additional results from the original algorithms in run.py.
They use the same 5.59.0 source as the main report. Rebuild the compiler
with MNC_BUILD_OPT=-O2 in the reproduction instructions, point the runner
at the resulting mnc-stage1 binary and choose a new output path.
The self-hosted compiler produced byte-identical LLVM for tasks.mn with
both development and release settings compared with the main run.
All 384 timed outputs matched the reference hashes again.

The optimized compiler build had finished before these timings. This run
took place separately, so differences can also reflect changes in machine
load. Times are medians in milliseconds for eight runs on logical CPU 8.
The dev row measures a complete development build. The blur and lookup
rows use the original loops. See the main report for the packed library.

| Workload | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| dev | 224.99 | 668.59 | 298.81 | 20.62 | 246.37 | 164.16 |
| csv | 16.14 | 18.43 | 17.98 | 15.33 | 18.59 | 18.19 |
| sort | 79.10 | 87.55 | 76.86 | 70.00 | 64.07 | 66.92 |
| sorted | 21.27 | 33.49 | 19.74 | 15.46 | 12.93 | 13.52 |
| lookup16K | 26.65 | 12.63 | 21.92 | 22.28 | 23.19 | 20.49 |
| lookup64M | 435.23 | 641.50 | 302.48 | 337.10 | 253.92 | 243.67 |
| blur | 32.38 | 41.58 | 1.67 | 1.92 | 1.20 | 1.35 |
| hist | 16.53 | 17.69 | 25.61 | 16.78 | 20.17 | 16.93 |
| histSkew | 29.49 | 31.72 | 81.75 | 87.59 | 85.63 | 87.55 |

The optimized compiler passed the IR and hello timing limits. Its stripped
binary measured 31,177,968 bytes, above the 10 MiB budget in bench_compile.sh.
