# Packed numbers and grayscale images

Both LLVM compilers can use [packed.mn](../../stdlib/packed.mn) with the
5.62.0 native runtime. Rebuild the runtime with `make build-rt` after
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
| `u32_lower_bounds(keys, queries)` | One packed insertion index per query | Empty buffer for partial elements or more than 4,294,967,295 keys |
| `blur3_u8(pixels, width, height)` | Grayscale bytes in row order | Empty buffer for nonpositive dimensions or a byte length different from width × height |
| `blur3_reserve(width, height)` | 1 if output storage was prepared or released | 0 on allocation failure, an invalid shape or more than 64 MiB of pixels |

## Search sorted keys

Supply keys in ascending unsigned order. The runtime trusts the order and
does not scan the keys to validate it. Each result points to the first key
greater than or equal to the query. A result equal to the number of keys
means every key was smaller. Duplicates resolve to the first occurrence.
The query order is preserved.

```mn
import packed {u32_fill, u32_with, u32_at, u32_lower_bounds}

fn main():
    let keys: String = u32_with(u32_fill(3, 7), 2, 12)
    let queries: String = u32_with(u32_fill(2, 7), 1, 10)
    let positions: String = u32_lower_bounds(keys, queries)
    print(u32_at(positions, 0))  // 0
    print(u32_at(positions, 1))  // 2
```

The runtime interleaves up to 32 independent searches so the CPU can
fetch several keys at once. It allocates a new packed result. Empty keys
produce one zero for every query.

## Filter grayscale pixels

As of 5.62.0 both compilers also recognize an ordinary nested loop like
`blur_pixels` in the [benchmark](../../benchmarks/cross_language/matched/tasks.mn).
The loop reads nine unsigned bytes with `byte_at`, sums each row, then
divides the total by nine using integer division. A constant prefix of
header bytes is allowed. The destination is a separate `List<Int>` with
one 64-bit slot per pixel. Only the interior changes, so initialize the
border before running the loop.

Look for a call to `@__mn_vec_blur_i64` in the emitted LLVM. The runtime
checks dimensions, byte range, list length, overlap and exclusive write
access before writing. A failed check resumes the original loop. The
packed API below uses one byte per pixel and copies the input border.

The filter averages each interior pixel and its eight neighbors, rounding
down and preserving the outer border. Images smaller than three pixels
in either direction are copied unchanged. On supported x86 builds, the
runtime checks for AVX2 before using the four-row filter for widths of at
least 34 pixels. Other targets use the SSE2 or scalar implementation.

For a latency-sensitive frame, call `blur3_reserve(width, height)` ahead of
time. It allocates the output and touches each page. The next valid
`blur3_u8` takes that storage if the byte count matches. Otherwise it
discards the reservation and allocates normally. The returned string owns
the result in either case. Each reservation is good for one call.

The process shares one slot across threads. A successful reservation
replaces the previous one. Any thread can consume it, so concurrent callers
can still incur allocation time. Pass `(0, 0)` to release unused storage.
Larger images can use `blur3_u8` directly. See the
[measurements](../../benchmarks/cross_language/matched/README.md) for
timings and details of where allocation is counted.
