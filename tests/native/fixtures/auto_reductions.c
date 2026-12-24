/* The helpers return the next scalar index and must leave skipped work intact. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>

static void check_sums(void) {
    uint8_t bytes[73];
    MnList list = __mn_list_new(sizeof(int64_t));
    for (int64_t i = 0; i < 73; ++i) {
        bytes[i] = (uint8_t)(i * 73);
        int64_t value = i == 6 ? INT64_MAX : (i == 8 ? INT64_MIN : i - 17);
        __mn_list_push(&list, &value);
    }
    MnString text = {.data = (const char *)bytes, .len = sizeof(bytes)};
    MnList shared = __mn_list_clone(&list);
    assert(shared.data == list.data);

    /* Unaligned starts, exact thresholds, short tails, and a final byte at EOF.
     * Unsigned reference arithmetic gives the expected wrapping bit pattern. */
    const int64_t ends[] = {35, 36, 50, 68, 73};
    for (size_t k = 0; k < sizeof(ends) / sizeof(ends[0]); ++k) {
        int64_t end = ends[k];
        int64_t sum_bytes = INT64_MAX - 1, sum_ints = INT64_MAX - 2;
        uint64_t expected_bytes = (uint64_t)sum_bytes, expected_ints = (uint64_t)sum_ints;
        for (int64_t i = 3; i < end; ++i) {
            expected_bytes += bytes[i];
            expected_ints += (uint64_t)((int64_t *)list.data)[i];
        }
        assert(__mn_vec_sum_u8(&text, 3, end, &sum_bytes) == end);
        assert(__mn_vec_sum_i64(&shared, 3, end, &sum_ints) == end);
        assert((uint64_t)sum_bytes == expected_bytes);
        assert((uint64_t)sum_ints == expected_ints);
    }

    const int64_t skips[][2] = {{-1, 40}, {10, 9}, {3, 3}, {3, 34}, {3, 74}};
    int64_t acc = -57;
    for (size_t k = 0; k < sizeof(skips) / sizeof(skips[0]); ++k) {
        int64_t i = skips[k][0], end = skips[k][1];
        assert(__mn_vec_sum_u8(&text, i, end, &acc) == i && acc == -57);
        assert(__mn_vec_sum_i64(&shared, i, end, &acc) == i && acc == -57);
    }
    MnList bad = list;
    bad.elem_size = 4;
    assert(__mn_vec_sum_i64(&bad, 3, 72, &acc) == 3 && acc == -57);
    bad = list;
    bad.len = -1;
    assert(__mn_vec_sum_i64(&bad, 3, 72, &acc) == 3 && acc == -57);
    bad = list;
    bad.data = NULL;
    text.data = NULL;
    assert(__mn_vec_sum_i64(&bad, 3, 72, &acc) == 3 && acc == -57);
    assert(__mn_vec_sum_u8(&text, 3, 72, &acc) == 3 && acc == -57);
    __mn_list_free(&shared);
    __mn_list_free(&list);
}

static void check_histogram(void) {
    uint8_t bytes[2061];
    for (size_t i = 0; i < sizeof(bytes); ++i)
        bytes[i] = i < 1035 ? (uint8_t)i : 255;
    MnString text = {.data = (const char *)bytes, .len = sizeof(bytes)};
    MnList bins = __mn_list_new(sizeof(int64_t));
    uint64_t expected[257];
    for (int64_t j = 0; j < 257; ++j) {
        int64_t count = j == 255 ? INT64_MAX : j - 100;
        expected[j] = (uint64_t)count;
        __mn_list_push(&bins, &count);
    }

    /* Shared, unmanaged, short and wrongly typed destinations must fall back
     * without detaching or modifying even a single bin. */
    MnList alias = __mn_list_clone(&bins);
    assert(__mn_vec_hist_u8(&text, 11, 1035, &bins) == 11);
    assert(bins.data == alias.data && !memcmp(alias.data, expected, sizeof(expected)));
    __mn_list_free(&alias);
    MnList bad = bins;
    bad.managed = 0;
    assert(__mn_vec_hist_u8(&text, 11, 1035, &bad) == 11);
    bad = bins;
    bad.len = 255;
    assert(__mn_vec_hist_u8(&text, 11, 1035, &bad) == 11);
    bad = bins;
    bad.elem_size = 4;
    assert(__mn_vec_hist_u8(&text, 11, 1035, &bad) == 11);
    bad = bins;
    bad.data = NULL;
    assert(__mn_vec_hist_u8(&text, 11, 1035, &bad) == 11);
    assert(__mn_vec_hist_u8(&text, 11, 1034, &bins) == 11);
    assert(__mn_vec_hist_u8(&text, -1, 1035, &bins) == -1);
    assert(__mn_vec_hist_u8(&text, 11, 2062, &bins) == 11);
    assert(!memcmp(bins.data, expected, sizeof(expected)));

    /* Resume at the returned index, including a skewed second span with a
     * scalar tail. The sentinel beyond bin 255 must survive both calls. */
    int64_t start = 11;
    const int64_t ends[] = {1035, 2061};
    for (size_t k = 0; k < 2; ++k) {
        for (int64_t i = start; i < ends[k]; ++i) ++expected[bytes[i]];
        start = __mn_vec_hist_u8(&text, start, ends[k], &bins);
        assert(start == ends[k]);
        assert(!memcmp(bins.data, expected, sizeof(expected)));
    }
    __mn_list_free(&bins);
}

int main(void) {
    check_sums();
    check_histogram();
    return 0;
}
