# Packed numbers and grayscale images

Both LLVM compilers can use [packed.mn](../../stdlib/packed.mn) with the
5.57.0 native runtime. Rebuild the runtime with `make build-rt` after
updating a source checkout. Copy `stdlib/packed.mn` beside the program
so that both compilers resolve the same module.

```mn
import packed {u32_fill, u32_add, u32_at, u32_sum}

fn main():
    let a: String = u32_fill(7, 4294967295)
    let b: String = u32_fill(7, 1)
    let zeroes: String = u32_add(a, b)
    print(len(a))           // 28 bytes
    print(u32_at(a, 1))     // 4294967295
    print(u32_sum(zeroes))  // 0
```

Each value occupies four little-endian bytes. A buffer is an immutable
`String` that can contain zero bytes and invalid UTF-8. Use byte operations
and binary I/O. Ordinary `Int` values and list elements retain their existing
layout. Indexes count elements starting at zero.

| Operation | Result | Invalid input |
| --- | --- | --- |
| `u32_fill(count, value)` | Copies of a value from 0 through 4,294,967,295 | Empty buffer for an invalid count or value |
| `u32_at(data, index)` | One unsigned value as an `Int` | -1 for a partial element or out-of-range index |
| `u32_with(data, index, value)` | A full copy with one element replaced | Empty buffer |
| `u32_add(a, b)` | Pairwise addition modulo 2³² | Empty buffer for unequal lengths or partial elements |
| `u32_sum(data)` | Sum as a signed 64-bit `Int` | -1 for a partial element or overflow |
| `blur3_u8(pixels, width, height)` | Grayscale bytes in row order | Empty buffer for nonpositive dimensions or a byte length different from width × height |

The filter averages each interior pixel and its eight neighbors, rounding
down and preserving the outer border. Images smaller than three pixels
in either direction are copied unchanged. The runtime uses SSE2 when
available for addition, summation and blur, with scalar handling for tails
and other targets. Per-element access is scalar. For a workload dominated
by small random lookups, check the [measurements](../../benchmarks/cross_language/matched/README.md)
before choosing a representation.
