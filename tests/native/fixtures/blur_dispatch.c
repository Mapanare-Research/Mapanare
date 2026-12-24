/* Check all dispatch modes with exact-size, unaligned row buffers. */
#include "mapanare_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>

static void check_blur_rows(size_t w, size_t h, int uniform) {
    size_t n = w * h;
    uint8_t *storage = malloc(n + 1);
    assert(storage);
    uint8_t *src = storage + 1;
    for (size_t i = 0; i < n; ++i)
        src[i] = uniform ? 255 : (uint8_t)(i * 47 + i / 7 + (i / w) * 73);
    MnString pixels = {(const char *)src, n, 0};
    MnString filtered = __mn_packed_blur3(pixels, (int64_t)w, (int64_t)h);
    assert(filtered.len == n && filtered.is_heap && filtered.data != pixels.data);
    assert(filtered.data[n] == 0);
    for (size_t y = 0; y < h; ++y) {
        for (size_t x = 0; x < w; ++x) {
            unsigned expected = src[y*w+x];
            if (x > 0 && x + 1 < w && y > 0 && y + 1 < h) {
                unsigned sum = 0;
                for (size_t j = y - 1; j <= y + 1; ++j)
                    for (size_t i = x - 1; i <= x + 1; ++i)
                        sum += src[j*w+i];
                expected = sum / 9;
            }
            assert((uint8_t)filtered.data[y*w+x] == expected);
        }
    }
    __mn_str_free_v(filtered);
    free(storage);
}

int main(void) {
    for (size_t w = 32; w <= 100; ++w)
        for (size_t h = 3; h <= 14; ++h)
            check_blur_rows(w, h, 0);
    check_blur_rows(127, 33, 1);
    check_blur_rows(3840, 17, 0);
    return 0;
}
