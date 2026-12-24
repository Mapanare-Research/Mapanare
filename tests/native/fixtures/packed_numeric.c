/* Exercise packed kernels independently of the compiler and of SIMD width. */
#include "mapanare_core.h"
#include <assert.h>
#include <limits.h>
#include <stdint.h>
#include <string.h>

static void check_filter(void) {
    unsigned char buf[1 + 67 * 8];
    for (int i = 0; i < (int)sizeof buf; ++i) buf[i] = (unsigned char)(i * 197 + i / 3);
    for (int w = 1; w <= 67; ++w) {
        for (int h = 1; h <= 8; ++h) {
            MnString input = {(const char *)buf + 1, (uint64_t)(w * h), 0};
            MnString out = __mn_packed_blur3(input, w, h);
            assert(out.len == input.len && out.data != input.data && out.data[out.len] == 0);
            for (int i = 0; i < w * h; ++i) {
                int x = i % w, y = i / w;
                int expected = buf[1 + i];
                if (x && x + 1 < w && y && y + 1 < h) {
                    int sum = 0;
                    for (int j = -1; j <= 1; ++j)
                        for (int k = -1; k <= 1; ++k)
                            sum += buf[1 + i + j * w + k];
                    expected = sum / 9;
                }
                assert((unsigned char)out.data[i] == expected);
            }
            __mn_str_free_v(out);
        }
    }
    MnString malformed = {"abc", 3, 0};
    assert(!__mn_packed_blur3(malformed, INT64_MAX, 2).len);
    assert(!__mn_packed_blur3(malformed, 1, -1).len);
    assert(!__mn_packed_blur3(malformed, 2, 3).len);
}

int main(void) {
    check_filter();
    uint8_t storage[1 + 4 * 16391];
    for (int i = 0; i < (int)sizeof storage; ++i) storage[i] = (uint8_t)(i * 83 + i / 7);
    for (int q = 0; q <= 39; ++q) {
        int count = q < 32 ? q : 16352 + q;
        MnString a = {(const char *)storage + 1, 4u * count, 0};
        MnString b = __mn_packed_u32_fill(count, UINT32_MAX);
        MnString c = __mn_packed_u32_add(a, b);
        assert(b.len == a.len && c.len == a.len);
        int64_t sum = 0;
        for (int i = 0; i < count; ++i) {
            const uint8_t *p = storage + 1 + 4 * i;
            uint32_t v = 0;
            for (int j = 3; j >= 0; --j) v = v * 256 + p[j];
            assert(__mn_packed_u32_at(a, i) == v);
            assert(__mn_packed_u32_at(c, i) == (uint32_t)(v - 1));
            sum += v;
        }
        assert(__mn_packed_u32_sum(a) == sum);
        assert(__mn_packed_u32_at(a, count) == -1);
        __mn_str_free_v(b);
        __mn_str_free_v(c);
    }
    MnString bad = {"XYZ", 3, 0};
    assert(__mn_packed_u32_sum(bad) == -1);
    assert(__mn_packed_u32_at(bad, 0) == -1);
    assert(!__mn_packed_u32_add(bad, bad).len);
    assert(!__mn_packed_u32_fill(INT64_MAX, 1).len);
    assert(!__mn_packed_u32_fill(1, -1).len);
    MnString a = __mn_packed_u32_fill(2, 0);
    MnString b = __mn_packed_u32_with(a, 0, 0x12345678);
    assert(__mn_packed_u32_at(a, 0) == 0);
    assert(!memcmp(b.data, "\x78\x56\x34\x12", 4));
    assert(!__mn_packed_u32_with(a, INT64_MAX, 1).len);
    assert(!__mn_packed_u32_with(a, 0, INT64_MAX).len);
    __mn_str_free_v(a);
    __mn_str_free_v(b);
    return 0;
}
