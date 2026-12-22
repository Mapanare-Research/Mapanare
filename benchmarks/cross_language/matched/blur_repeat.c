/* Standalone comparison of the public 4K grayscale filter, including allocation. */
#define _POSIX_C_SOURCE 200809L
#include "mapanare_core.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static int64_t blur_time_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) exit(2);
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc != 2 || !__builtin_cpu_supports("avx2")) return 2;
    enum { W = 3840, H = 2160, N = W * H };
    uint8_t *input = malloc(N), *expected = malloc(N);
    if (!input || !expected) return 3;
    uint32_t state = (uint32_t)strtoul(argv[1], NULL, 10);
    for (int i = 0; i < N; ++i) {
        state = 1664525u * state + 1013904223u;
        input[i] = (uint8_t)(state >> 24);
    }

    /* Independent nine-sample average. Include the unchanged border in every check. */
    memcpy(expected, input, N);
    for (int y = 1; y < H - 1; ++y) {
        for (int x = 1; x < W - 1; ++x) {
            unsigned sum = 0;
            for (int j = y - 1; j <= y + 1; ++j)
                for (int i = x - 1; i <= x + 1; ++i)
                    sum += input[j * W + i];
            expected[y * W + x] = (uint8_t)(sum / 9);
        }
    }
    MnString pixels = {(const char *)input, N, 0};
    int64_t elapsed[10];
    for (int call = 0; call < 10; ++call) {
        int64_t start = blur_time_ns();
        MnString out = __mn_packed_blur3(pixels, W, H);
        elapsed[call] = blur_time_ns() - start;
        if (!out.is_heap || out.len != N || out.data == pixels.data ||
            out.data[N] != 0 || memcmp(out.data, expected, N) != 0) {
            fprintf(stderr, "Unexpected 4K pixels on call %d\n", call);
            return 4;
        }
        __mn_str_free_v(out);
    }
    for (int call = 0; call < 10; ++call)
        printf("%lld\n", (long long)elapsed[call]);
    free(expected);
    free(input);
    return 0;
}
