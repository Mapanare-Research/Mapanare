# Summing, counting, searching and sorting integers

Both LLVM compilers recognize sums, byte histograms, batches of
binary searches and stable merge passes. The optimization is automatic. Rebuild the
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
limit can prevent a match.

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

## Independent binary searches

Starting in 5.61.0, both compilers can batch searches over ordinary
`List<Int>` values. For sorted keys the following function finds the
first index whose value is at least the query, or the key count if
every value is smaller.

```mapanare
fn positions(keys: List<Int>, queries: List<Int>) -> List<Int>:
    let n: Int = len(keys)
    let count: Int = len(queries)
    let mut result: List<Int> = []
    for i in 0..count:
        result.push(0)
    for q in 0..count:
        let needle: Int = queries[q]
        let mut lo: Int = 0
        let mut hi: Int = n
        while lo < hi:
            let mid: Int = lo + (hi - lo) / 2
            if keys[mid] < needle:
                lo = mid + 1
            else:
                hi = mid
        result[q] = lo
    return result
```

Use a zero-based exclusive range and a preallocated result list. Queries
can also follow the keys in one list, with `keys[n + q]` as the needle.
The runtime interleaves 32 searches at a time while preserving each
query's signed comparisons and exact midpoint sequence. The original
loop handles the final 1 to 32 queries. An empty key set, invalid span,
shared result buffer or overlapping input and output keeps the original
loop for the entire range. Extra writes, a different comparison or a
different midpoint expression can prevent the match.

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

## Automatic merge passes

Starting with 5.62.0, the two LLVM compilers can accelerate the inner work
of bottom-up merge sort without an import. See `merge_runs` in the
[complete example](../../benchmarks/cross_language/matched/tasks.mn).
Each pass starts at zero, takes two adjacent runs of the same width,
clamps the middle and end to the element count, and writes to a separate
list. Equal signed integers come from the left run first. An incomplete
last pair is allowed. The outer loop still chooses the width and swaps
the buffers between passes.

Use two `List<Int>` buffers with room for the requested count. The fast
path needs a positive width, safe index arithmetic, nonoverlapping data
and a unique destination. If any check fails, the original loop runs
with its usual copy-on-write and bounds checks. A different comparison,
extra work inside the loop or reuse of a surrounding local can prevent
the optimization. To inspect the result, look for a call to
`@__mn_vec_merge_i64` in the emitted LLVM.
