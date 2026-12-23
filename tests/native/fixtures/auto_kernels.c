/* The fast paths must agree with the loops even on unsorted runs,
 * partial rows of SIMD lanes and outputs with unrelated border values. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static void check_merge(void) {
    enum { SIZE = 142 };
    MnList src = __mn_list_new(8), dst = __mn_list_new(8);
    int64_t untouched = INT64_MIN + 1;
    for (int64_t k = 0; k < SIZE; ++k) {
        __mn_list_push(&src, &k);
        __mn_list_push(&dst, &untouched);
    }
    int64_t *in = (int64_t *)src.data;
    int64_t *out = (int64_t *)dst.data;
    for (int kind = 0; kind < 3; ++kind) {
        for (int i = 0; i < SIZE; ++i)
            in[i] = kind == 0 ? (i * 31 % 59) - 30 : i / 3;
        if (!kind) in[9] = INT64_MIN;
        if (kind != 1) in[119] = INT64_MAX;
        for (int n = 1; n < SIZE; ++n) {
            for (int width = 1; width <= n + 2; ++width) {
                for (int i = 0; i < SIZE; ++i) out[i] = untouched;
                assert(__mn_vec_merge_i64(&src, &dst, n, width) == n);
                for (int base = 0; base < n; base += 2*width) {
                    int split = base + width, end = split + width;
                    if (split > n) split = n;
                    if (end > n) end = n;
                    int i = base, j = split;
                    for (int pos = base; pos < end; ++pos) {
                        int take_left = j == end || (i < split && in[i] <= in[j]);
                        int64_t expected = take_left ? in[i++] : in[j++];
                        assert(out[pos] == expected);
                    }
                }
                for (int i = n; i < SIZE; ++i) assert(out[i] == untouched);
            }
        }
    }
    __mn_list_free(&src);
    __mn_list_free(&dst);
}

static void check_blur(int w, int h, int offset) {
    int size = w * h;
    unsigned char *file = malloc((size_t)(size + offset));
    assert(file);
    for (int i = 0; i < size + offset; ++i)
        file[i] = (unsigned char)(i * 89 + i / w * 7 + i / 5);
    if (w == 37) memset(file, 255, (size_t)(size + offset));
    MnString bytes = {(const char *)file, size + offset, 0};
    MnList dst = __mn_list_new(8);
    int64_t sentinel = -414;
    for (int i = 0; i <= size; ++i) __mn_list_push(&dst, &sentinel);
    assert(__mn_vec_blur_i64(&bytes, &dst, w, h, offset) == h - 1);
    int64_t *out = (int64_t *)dst.data;
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            int pos = y*w + x;
            int64_t expect = sentinel;
            if (x > 0 && x < w - 1 && y > 0 && y < h - 1) {
                int total = 0;
                for (int dy = -1; dy <= 1; ++dy)
                    for (int dx = -1; dx <= 1; ++dx)
                        total += file[offset + pos + dy*w + dx];
                expect = total / 9;
            }
            assert(out[pos] == expect);
        }
    }
    assert(out[size] == sentinel);
    __mn_list_free(&dst);
    free(file);
}

static void check_guards(void) {
    MnList src = __mn_list_new(8), dst = __mn_list_new(8);
    int64_t sentinel = -42;
    for (int64_t i = 0; i < 16; ++i) {
        __mn_list_push(&src, &i);
        __mn_list_push(&dst, &sentinel);
    }
    MnString bytes = {"0123456789", 10, 0};
    MnList shared = __mn_list_clone(&dst);
    assert(!__mn_vec_merge_i64(&src, &dst, 10, 3));
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, 3, 1) == 1);
    __mn_list_free(&shared);
    assert(!__mn_vec_merge_i64(&dst, &dst, 10, 2));
    assert(!__mn_vec_merge_i64(&src, &dst, 17, 1));
    assert(!__mn_vec_merge_i64(&src, &dst, 10, 0));
    assert(!__mn_vec_merge_i64(&src, &dst, 10, -1));
    assert(!__mn_vec_merge_i64(&src, &dst, 10, INT64_MAX / 2));
    assert(!__mn_vec_merge_i64(&src, &dst, INT64_MAX, 2));
    assert(!__mn_vec_merge_i64(&src, &dst, INT64_MIN, 2));
    MnList view = dst;
    view.data += 8;
    --view.len;
    view.managed = 0;
    assert(!__mn_vec_merge_i64(&view, &dst, 10, 2));
    assert(!__mn_vec_merge_i64(&src, &view, 10, 2));
    MnString overlap = {dst.data + 7, 12, 0};
    assert(__mn_vec_blur_i64(&overlap, &dst, 3, 3, 1) == 1);
    assert(__mn_vec_blur_i64(&bytes, &view, 3, 3, 0) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, 3, -1) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, 3, 2) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 2, 5, 0) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 5, 2, 0) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, INT64_MAX, 3, 0) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, INT64_MAX, 1) == 1);
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, 3, INT64_MAX) == 1);
    dst.len = 8;
    assert(__mn_vec_blur_i64(&bytes, &dst, 3, 3, 1) == 1);
    assert(!__mn_vec_merge_i64(&src, &dst, 10, 2));
    dst.len = 16;
    for (int i = 0; i < 16; ++i) assert(((int64_t *)dst.data)[i] == sentinel);
    __mn_list_free(&dst);
    __mn_list_free(&src);
}

int main(void) {
    check_guards();
    check_merge();
    for (int w = 3; w <= 104; ++w)
        for (int h = 3; h <= 11; ++h) check_blur(w, h, (w + h) % 17);
    check_blur(1027, 257, 7);
    return 0;
}
