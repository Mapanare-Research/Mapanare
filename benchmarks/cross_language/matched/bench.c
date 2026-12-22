// Binary fixture I/O on little-endian Linux, plus the per-kernel clock.
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int64_t start_ns;

static int64_t monotonic_ns(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) exit(2);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int64_t bench_start(void) {
    start_ns = monotonic_ns();
    return 0;
}

int64_t bench_stop(void) {
    int64_t elapsed = monotonic_ns() - start_ns;
    fprintf(stderr, "ns=%lld\n", (long long)elapsed);
    return elapsed;
}

int64_t bench_read_u32(void) {
    uint32_t word;
    if (fread(&word, sizeof word, 1, stdin) != 1) exit(3);
    return word;
}

int64_t bench_write_u32(int64_t value) {
    uint32_t word = (uint32_t)value;
    if (fwrite(&word, sizeof word, 1, stdout) != 1) exit(4);
    return 0;
}

int64_t bench_write_u8(int64_t value) {
    if (putchar((unsigned char)value) == EOF) exit(4);
    return 0;
}
