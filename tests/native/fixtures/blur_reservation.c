/* Verify one-shot reservation, ownership, and overlapping callers. */
#include "mapanare_core.h"
#include <assert.h>
#include <pthread.h>
#include <string.h>

static _Thread_local unsigned allocations;
void *__real_realloc(void *, size_t);
void *__wrap_realloc(void *p, size_t n) {
    ++allocations;
    return __real_realloc(p, n);
}

static void *exercise_reservation(void *arg) {
    int width = *(int *)arg;
    char input[130 * 13];
    size_t n = (size_t)width * 13;
    memset(input, width, n);
    MnString pixels = {input, n, 0};
    for (int i = 0; i < 200; ++i) {
        assert(__mn_packed_blur3_reserve(width, 13));
        if (i % 3 == 0) assert(__mn_packed_blur3_reserve(0, 0));
        MnString result = __mn_packed_blur3(pixels, width, 13);
        assert(result.is_heap && result.len == n && result.data != input);
        assert(result.data[n] == 0 && memcmp(result.data, input, n) == 0);
        __mn_str_free_v(result);
    }
    return NULL;
}

int main(void) {
    MnString pixels = {"000090000", 9, 0};
    assert(!__mn_packed_blur3_reserve(-1, 2));
    assert(!__mn_packed_blur3_reserve(0, 1));
    assert(!__mn_packed_blur3_reserve(INT64_MAX, 1));
    assert(!__mn_packed_blur3_reserve(INT64_MAX, 2));
    assert(!__mn_packed_blur3_reserve(8192, 8193));
    assert(__mn_packed_blur3_reserve(4, 7));
    assert(__mn_packed_blur3_reserve(3, 3));
    assert(!__mn_packed_blur3(pixels, 4, 2).len);
    allocations = 0;
    MnString first = __mn_packed_blur3(pixels, 3, 3);
    assert(!allocations && first.len == 9 && first.data[4] == '1');
    MnString second = __mn_packed_blur3(pixels, 3, 3);
    assert(allocations == 1 && first.data != second.data);
    __mn_str_free_v(second);
    assert(__mn_packed_blur3_reserve(1, 1));
    __mn_str_free_v(__mn_packed_blur3(pixels, 3, 3));
    assert(allocations == 2);
    assert(__mn_packed_blur3_reserve(3, 3));
    assert(__mn_packed_blur3_reserve(0, 0));
    __mn_str_free_v(__mn_packed_blur3(pixels, 3, 3));
    assert(allocations == 3);

    pthread_t workers[4];
    int widths[] = {1, 34, 99, 130};
    for (int i = 0; i < 4; ++i)
        assert(!pthread_create(&workers[i], NULL, exercise_reservation, widths + i));
    for (int i = 0; i < 4; ++i) assert(!pthread_join(workers[i], NULL));
    assert(!memcmp(first.data, "000010000", 9));
    __mn_str_free_v(first);
    assert(__mn_packed_blur3_reserve(99, 13)); /* release at process exit */
    return 0;
}
