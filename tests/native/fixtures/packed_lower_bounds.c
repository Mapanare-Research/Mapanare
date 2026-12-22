/* Exercise byte order, unaligned input, full batches and partial batches. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>

static void write_lane(uint8_t *out, uint32_t value) {
    for (int i = 0; i < 4; ++i) out[i] = (uint8_t)(value >> (8 * i));
}

int main(void) {
    const uint32_t sizes[] = {0, 1, 2, 3, 8, 17, 127, 128, 32767, 32768, 65539};
    const uint32_t counts[] = {0, 1, 31, 32, 33, 63, 64, 65};
    uint8_t raw[1 + 4 * 65];
    uint8_t *buf = malloc(1 + 4 * 65539);
    assert(buf);
    for (size_t s = 0; s < sizeof sizes / sizeof sizes[0]; ++s) {
        uint32_t n = sizes[s];
        for (uint32_t j = 0; j < n; ++j)
            write_lane(buf + 1 + j * 4, 0x80000000u + j / 3);
        MnString keys = {n ? (const char *)buf + 1 : NULL, 4u * n, 0};
        uint32_t expected[65];
        for (uint32_t j = 0; j < 65; ++j) {
            uint32_t v = (j * 65537u) % (n / 3 + 2);
            uint32_t q = j == 0 ? 0 : j == 1 ? UINT32_MAX : 0x80000000u + v;
            write_lane(raw + 1 + j * 4, q);
            uint32_t index = j == 0 ? 0 : j == 1 ? n : v * 3;
            expected[j] = index < n ? index : n;
        }
        for (size_t c = 0; c < sizeof counts / sizeof counts[0]; ++c) {
            MnString queries = {(const char *)raw + 1, 4u * counts[c], 0};
            MnString out = __mn_packed_u32_lower_bounds(keys, queries);
            assert(out.len == queries.len && out.data[out.len] == 0);
            for (uint32_t j = 0; j < counts[c]; ++j)
                assert(__mn_packed_u32_at(out, j) == expected[j]);
            __mn_str_free_v(out);
        }
    }
    free(buf);

    MnString one = {"abcd", 4, 0}, partial = {"abc", 3, 0};
    MnString missing = {NULL, 4, 0};
    MnString oversized = {"abcd", (uint64_t)UINT32_MAX * 4 + 4, 0};
    assert(!__mn_packed_u32_lower_bounds(partial, one).len);
    assert(!__mn_packed_u32_lower_bounds(one, partial).len);
    assert(!__mn_packed_u32_lower_bounds(missing, one).len);
    assert(!__mn_packed_u32_lower_bounds(one, missing).len);
    assert(!__mn_packed_u32_lower_bounds(oversized, one).len);
    return 0;
}
