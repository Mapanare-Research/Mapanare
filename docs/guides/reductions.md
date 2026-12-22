# Summing, counting and sorting integers

Mapanare 5.58.0 recognizes three counted loops in the bootstrap and
self-hosted LLVM compilers. The optimization is automatic. Rebuild the
runtime with `make build-rt` when using a source checkout.

## Sums and byte histograms

```mapanare
fn sum_values(values: List<Int>) -> Int:
    let mut total: Int = 0
    let mut i: Int = 0
    while i < len(values):
        total = total + values[i]
        i = i + 1
    return total

fn count_bytes(data: String) -> List<Int>:
    let mut counts: List<Int> = []
    for k in 0..256:
        counts.push(0)
    let mut i: Int = 0
    let end: Int = len(data)
    while i < end:
        let key: Int = data.byte_at(i)
        counts[key] = counts[key] + 1
        i = i + 1
    return counts
```

For a sum of unsigned bytes, use `total = total + data.byte_at(i)`
in the first loop with a `String` input. The operation counts encoded bytes.
An initial total, existing bin counts and a nonzero starting index are allowed.

Both compilers look for a unit step and a fixed upper bound, either an
independent integer variable or the built-in length of the input. Keep the
histogram key local. Other indexing expressions, extra work or a changing
limit can prevent a match. These patterns do not cover general nested
loops, image filters or binary search.

The runtime checks the span before reading the buffer. It handles sums
of at least 32 elements and histograms of at least 1,024 bytes. A histogram
also needs a unique managed list of at least 256 integer bins. A failed
check leaves the counter and destination untouched. The original loop
then runs with the usual bounds checks and copy-on-write behavior.

The x86 SSE2 path sums multiple elements at once. A histogram distributes
increments across four tables so repeated bytes can update independent
counters. It combines adjacent bins using SSE2 where available. Remaining
elements are handled individually. A portable scalar implementation covers
other targets. Define `MN_PACKED_SCALAR=1` when compiling the core to
disable the explicit SSE2 paths. The C compiler can still auto-vectorize.

## Stable sort

Copy [sort.mn](../../stdlib/sort.mn) alongside the program for a local
import. Link with the matching native runtime.

```mapanare
import sort {sort_ints}

fn main():
    let xs: List<Int> = [4, -2, 7, 4]
    let ordered: List<Int> = sort_ints(xs)
    print(ordered[0])
    print(xs[0])
```

This prints `-2` and `4`. The return value is a fresh list in ascending
signed 64-bit order. The input stays unchanged. Already ordered data
requires a check and a copy. Unordered lists of up to 32 elements use
insertion sort. Larger lists use a stable radix sort.

In 5.60.0, both compilers use a compact sort when the list has at least
256 elements and both the length and the difference between the largest
and smallest values fit in 32 unsigned bits. The runtime subtracts the
minimum value, sorts the offsets in two halves of the result buffer,
then restores the original 64-bit values. This works across zero and
avoids a separate scratch allocation. The full-width path skips byte
positions that are identical across the input.

The [benchmark](../../benchmarks/cross_language/matched/README.md)
reports this library call separately from hand-written merge sort.
