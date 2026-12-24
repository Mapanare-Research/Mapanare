/* Differential checks include unsorted inputs and every possible tail. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>

int main(void) {
    MnList keys = __mn_list_new(8), targets = __mn_list_new(8), out = __mn_list_new(8);
    int64_t untouched = -1;
    for (int64_t i = 0; i < 130; ++i) {
        int64_t key = (i * 11 % 61) - 30, needle = (i * 7 % 81) - 40;
        if (i == 63) key = INT64_MIN;
        if (i == 73) key = INT64_MAX;
        if (i == 2) needle = INT64_MIN;
        if (i == 3) needle = INT64_MAX;
        __mn_list_push(&keys, &key);
        __mn_list_push(&targets, &needle);
        __mn_list_push(&out, &untouched);
    }
    MnList shared = __mn_list_clone(&out);
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 60, 0, 60));
    __mn_list_free(&shared);
    assert(!__mn_vec_lower_bounds_i64(&out, &targets, &out, 60, 0, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &out, &out, 60, 0, 60));
    MnList view = out;
    view.data += 8;
    view.len--;
    assert(!__mn_vec_lower_bounds_i64(&keys, &view, &out, 60, 0, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 131, 0, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 60, 71, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 60, -1, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 60, INT64_MAX, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 60, 0, 131));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, 0, 0, 60));
    assert(!__mn_vec_lower_bounds_i64(&keys, &targets, &out, -1, 0, 60));
    for (int i = 0; i < 130; ++i) assert(((int64_t *)out.data)[i] == untouched);

    for (int64_t n = 1; n <= 130; ++n) {
        for (int64_t end = 0; end < 99; ++end) {
            memset(out.data, 0xff, out.len * 8);
            int64_t next = __mn_vec_lower_bounds_i64(&keys, &targets, &out, n, 2, end);
            assert(next == (end ? (end - 1) / 32 * 32 : 0));
            for (int64_t i = 0; i < next; ++i) {
                int64_t lo = 0, hi = n;
                while (lo < hi) {
                    int64_t mid = lo + (hi - lo) / 2;
                    if (((int64_t *)keys.data)[mid] < ((int64_t *)targets.data)[i + 2])
                        lo = mid + 1;
                    else
                        hi = mid;
                }
                assert(((int64_t *)out.data)[i] == lo);
            }
            for (int64_t i = next; i < out.len; ++i)
                assert(((int64_t *)out.data)[i] == untouched);
        }
    }
    __mn_list_free(&out);
    __mn_list_free(&targets);
    __mn_list_free(&keys);
    return 0;
}
