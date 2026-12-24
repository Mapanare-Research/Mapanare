/* Two threads that each own one share of a list may both change it. */
#include <pthread.h>
#include <stdio.h>
#include "mapanare_core.h"

#define ROUNDS 3000
static MnList shares[2];
static pthread_barrier_t line;

static void *change(void *arg) {
    int me = (int)(intptr_t)arg;
    for (int round = 0; round < ROUNDS; ++round) {
        pthread_barrier_wait(&line);
        int64_t value = me + 1, got = 0;
        __mn_list_set(&shares[me], 0, &value);
        for (int64_t i = 0; i < shares[me].len; ++i) got += *(int64_t *)__mn_list_get(&shares[me], i);
        if (got != value + shares[me].len - 1) return (void *)1;
        __mn_list_free(&shares[me]);
        pthread_barrier_wait(&line);
    }
    return NULL;
}

int main(void) {
    pthread_t threads[2];
    pthread_barrier_init(&line, NULL, 3);
    for (int i = 0; i < 2; ++i) pthread_create(&threads[i], NULL, change, (void *)(intptr_t)i);
    for (int round = 0; round < ROUNDS; ++round) {
        int64_t one = 1;
        shares[0] = __mn_list_new(8);
        for (int i = 0; i < 64; ++i) __mn_list_push(&shares[0], &one);
        shares[1] = __mn_list_clone(&shares[0]);
        pthread_barrier_wait(&line);
        pthread_barrier_wait(&line);
    }
    int bad = 0;
    for (int i = 0; i < 2; ++i) {
        void *result;
        pthread_join(threads[i], &result);
        bad |= result != NULL;
    }
    puts(bad ? "wrong" : "ok");
    return bad;
}
