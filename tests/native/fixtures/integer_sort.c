/* Compare signed integer sort against the C library and exercise COW aliases. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static int compare(const void *left, const void *right) {
    int64_t a = *(const int64_t *)left, b = *(const int64_t *)right;
    return (a > b) - (a < b);
}

static void check(const int64_t *input, size_t n) {
    MnList src = __mn_list_new(sizeof(int64_t));
    for (size_t i = 0; i < n; ++i) __mn_list_push(&src, input + i);
    MnList alias = __mn_list_clone(&src);
    MnList result = __mn_sort_ints(&src);
    assert(result.len == (int64_t)n && result.elem_size == sizeof(int64_t));
    if (n > 0) {
        assert(result.data != src.data && result.data != alias.data);
        int64_t *expected = malloc(n * sizeof(int64_t));
        assert(expected);
        memcpy(expected, input, n * sizeof(int64_t));
        qsort(expected, n, sizeof(int64_t), compare);
        assert(!memcmp(result.data, expected, n * sizeof(int64_t)));
        int64_t replacement = 123;
        __mn_list_set(&result, 0, &replacement);
        assert(!memcmp(src.data, input, n * sizeof(int64_t)));
        assert(!memcmp(alias.data, input, n * sizeof(int64_t)));
        /* The first radix pass reads borrowed input directly. A host can
         * supply a valid list whose backing bytes are not 8-byte aligned. */
        size_t bytes = n * sizeof(int64_t);
        char *raw = malloc(bytes + 1);
        assert(raw);
        memcpy(raw + 1, input, bytes);
        MnList view = {raw + 1, (int64_t)n, (int64_t)n, sizeof(int64_t), 0};
        MnList ordered = __mn_sort_ints(&view);
        assert(ordered.len == (int64_t)n && ordered.managed);
        assert(!memcmp(ordered.data, expected, bytes));
        assert(!memcmp(view.data, input, bytes));
        __mn_list_free(&ordered);
        free(raw);
        free(expected);
    }
    __mn_list_free(&src);
    __mn_list_free(&alias);
    __mn_list_free(&result);
}

int main(void) {
    int64_t values[4099];
    const int64_t extremes[] = {INT64_MIN, 0, INT64_MAX, -1, 42, INT64_MIN, INT64_MAX};
    check(extremes, sizeof(extremes) / sizeof(extremes[0]));
    const size_t lengths[] = {0, 1, 2, 31, 32, 33, 255, 256, 257, 4099};
    uint64_t state = 1;
    for (size_t s = 0; s < sizeof(lengths) / sizeof(lengths[0]); ++s) {
        size_t n = lengths[s];
        for (size_t i = 0; i < n; ++i) values[i] = (int64_t)i - 20;
        check(values, n);
        for (size_t i = 0; i < n; ++i) values[i] = -(int64_t)i;
        check(values, n);
        for (size_t i = 0; i < n; ++i) values[i] = 0;
        check(values, n);
        /* An odd number of nonconstant digits, with gaps between them. */
        for (size_t i = 0; i < n; ++i) values[i] = (int64_t)(i % 13) * INT64_C(0x100010001);
        check(values, n);
        for (size_t i = 0; i < n; ++i) {
            state = state * UINT64_C(6364136223846793005) + 1;
            memcpy(&values[i], &state, sizeof(state));
        }
        if (n >= 2) {
            values[0] = INT64_MAX;
            values[n - 1] = INT64_MIN;
        }
        check(values, n);
    }
    /* Exercise odd and even byte counts, the exact 32-bit range limit
     * and the first wider span, including offsets near signed limits. */
    const int64_t spans[] = {255, 256, 65535, 65536, 16777215, 16777216,
                             UINT32_MAX, INT64_C(4294967296)};
    for (size_t j = 0; j < sizeof(spans) / sizeof(spans[0]); ++j) {
        int64_t span = spans[j];
        const int64_t bases[] = {INT64_MIN, -span / 2, INT64_MAX - span};
        for (size_t b = 0; b < sizeof(bases) / sizeof(bases[0]); ++b) {
            for (size_t i = 0; i < 4099; ++i) {
                state = state * UINT64_C(6364136223846793005) + 1;
                values[i] = bases[b] + (int64_t)(state % (uint64_t)(span + 1));
            }
            values[0] = values[1] = bases[b] + span;
            values[2] = bases[b];
            check(values, 4099);
        }
    }
    /* Only the sign byte varies, so no scratch buffer is needed. */
    for (size_t i = 0; i < 4099; ++i)
        values[i] = i % 2 ? INT64_MIN : 0;
    check(values, 4099);
    assert(__mn_sort_ints(NULL).len == 0);
    MnList invalid = {(char *)values, 1, 1, 4, 0};
    assert(__mn_sort_ints(&invalid).len == 0);
    invalid.elem_size = 8;
    invalid.len = invalid.cap = INT64_MAX;
    assert(__mn_sort_ints(&invalid).len == 0);
    return 0;
}
