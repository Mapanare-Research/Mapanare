/**
 * mapanare_core.c — Core runtime implementation for Mapanare self-hosting.
 *
 * Provides string, list, file I/O, and memory operations that native-compiled
 * Mapanare programs link against.
 */

/* Enable POSIX + platform extensions even with -std=c11 or -Werror.
 * macOS: _DARWIN_C_SOURCE enables BSD types + POSIX + everything.
 * Linux: _POSIX_C_SOURCE + _DEFAULT_SOURCE for getline, realpath, etc.
 * Windows: no POSIX defines (would hide Win32 API in MinGW). */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#elif !defined(_WIN32)
#if !defined(_POSIX_C_SOURCE) || _POSIX_C_SOURCE < 200809L
#undef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE 1
#endif
#endif

#include "mapanare_core.h"
#include "mapanare_platform.h"

#ifdef _WIN32
#include <windows.h>
#include <io.h>      /* _access */
#include <direct.h>  /* _mkdir, _rmdir */
#endif

#ifdef __APPLE__
#include <mach-o/dyld.h>  /* _NSGetExecutablePath for __mn_executable_dir */
#endif

#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#ifndef _WIN32
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <dirent.h>
#endif
#ifndef _WIN32
#include <sys/wait.h>
#endif

/* -----------------------------------------------------------------------
 * Reference counts
 * ----------------------------------------------------------------------- */

static inline void mn_refs_add(int64_t *refs) {
    __atomic_fetch_add(refs, 1, __ATOMIC_RELAXED);
}

/* Give up one reference. Returns whether it was the last. */
static inline int mn_refs_drop(int64_t *refs) {
    return __atomic_fetch_sub(refs, 1, __ATOMIC_ACQ_REL) <= 1;
}

/* -----------------------------------------------------------------------
 * Memory helpers
 * ----------------------------------------------------------------------- */

/* --- Memory profiling counters (compile with -DMN_PROFILE_MEM to enable) --- */
#ifdef MN_PROFILE_MEM
static _Atomic int64_t mn_alloc_count = 0;
static _Atomic int64_t mn_alloc_bytes = 0;
static _Atomic int64_t mn_alloc_peak  = 0;   /* high-water mark of live bytes */
static _Atomic int64_t mn_alloc_live  = 0;   /* current live bytes (alloc - free) */
static _Atomic int64_t mn_concat_count = 0;
static _Atomic int64_t mn_concat_bytes = 0;
static _Atomic int64_t mn_clone_count = 0;
static _Atomic int64_t mn_grow_count  = 0;
static _Atomic int64_t mn_listbuf_count = 0;
static _Atomic int64_t mn_listbuf_bytes = 0;

static void mn_profile_report(void) {
    fprintf(stderr, "\n=== MN MEMORY PROFILE ===\n");
    fprintf(stderr, "alloc:    %lld calls, %lld MB total\n",
            (long long)atomic_load(&mn_alloc_count), (long long)(atomic_load(&mn_alloc_bytes) / (1024*1024)));
    fprintf(stderr, "peak:     %lld MB live\n",
            (long long)(atomic_load(&mn_alloc_peak) / (1024*1024)));
    fprintf(stderr, "listbuf:  %lld calls, %lld MB total\n",
            (long long)atomic_load(&mn_listbuf_count), (long long)(atomic_load(&mn_listbuf_bytes) / (1024*1024)));
    fprintf(stderr, "grow:     %lld calls\n", (long long)atomic_load(&mn_grow_count));
    fprintf(stderr, "clone:    %lld calls\n", (long long)atomic_load(&mn_clone_count));
    fprintf(stderr, "detach:   (see cow_detaches counter)\n");
    fprintf(stderr, "concat:   %lld calls, %lld MB total\n",
            (long long)atomic_load(&mn_concat_count), (long long)(atomic_load(&mn_concat_bytes) / (1024*1024)));
    fprintf(stderr, "=========================\n");
}
static int mn_profile_init_done = 0;
static void mn_profile_init(void) {
    if (!mn_profile_init_done) {
        mn_profile_init_done = 1;
        atexit(mn_profile_report);
    }
}
#define MN_PROFILE_ALLOC(sz) do { \
    mn_profile_init(); \
    atomic_fetch_add_explicit(&mn_alloc_count, 1, memory_order_relaxed); \
    atomic_fetch_add_explicit(&mn_alloc_bytes, (int64_t)(sz), memory_order_relaxed); \
    int64_t _live = atomic_fetch_add_explicit(&mn_alloc_live, (int64_t)(sz), memory_order_relaxed) + (int64_t)(sz); \
    int64_t _peak = atomic_load_explicit(&mn_alloc_peak, memory_order_relaxed); \
    while (_live > _peak && !atomic_compare_exchange_weak_explicit(&mn_alloc_peak, &_peak, _live, memory_order_relaxed, memory_order_relaxed)) {} \
} while(0)
#define MN_PROFILE_FREE(sz) do { \
    atomic_fetch_sub_explicit(&mn_alloc_live, (int64_t)(sz), memory_order_relaxed); \
} while(0)
#else
#define MN_PROFILE_ALLOC(sz) ((void)0)
#define MN_PROFILE_FREE(sz)  ((void)0)
#endif

MN_EXPORT void *__mn_alloc(int64_t size) {
    if (size < 0) return NULL;
    MN_PROFILE_ALLOC(size);
    void *ptr = calloc(1, (size_t)size);
    if (!ptr && size > 0) {
        fprintf(stderr, "mapanare: out of memory (requested %lld bytes)\n",
                (long long)size);
        exit(1);
    }
    return ptr;
}

MN_EXPORT void *__mn_realloc(void *ptr, int64_t new_size) {
    if (new_size < 0) return NULL;
    void *p = realloc(ptr, (size_t)new_size);
    if (!p && new_size > 0) {
        fprintf(stderr, "mapanare: realloc failed (%lld bytes)\n",
                (long long)new_size);
        exit(1);
    }
    return p;
}

MN_EXPORT void __mn_free(void *ptr) {
    /* v4.34.0: wire MN_PROFILE_FREE so mn_alloc_live tracks currently-live
     * bytes instead of growing monotonically.  We don't know the exact size
     * of the allocation here (libc doesn't expose it portably), so we pass 0.
     * To get accurate live tracking, callers should use __mn_free_sized. */
    (void)ptr;  /* suppress unused-when-profiling-disabled warning */
    free(ptr);
}

MN_EXPORT void __mn_free_sized(void *ptr, int64_t size) {
    MN_PROFILE_FREE(size);
    (void)size;  /* suppress warning when profiling disabled */
    free(ptr);
}

/* -----------------------------------------------------------------------
 * Checked arithmetic — abort on integer overflow instead of wrapping.
 * ----------------------------------------------------------------------- */

int64_t mn_checked_mul(int64_t a, int64_t b) {
    if (a > 0 && b > 0 && a > INT64_MAX / b) {
        fprintf(stderr, "mapanare: integer overflow in %lld * %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    if (a > 0 && b < 0 && b < INT64_MIN / a) {
        fprintf(stderr, "mapanare: integer overflow in %lld * %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    if (a < 0 && b > 0 && a < INT64_MIN / b) {
        fprintf(stderr, "mapanare: integer overflow in %lld * %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    if (a < 0 && b < 0 && a < INT64_MAX / b) {
        fprintf(stderr, "mapanare: integer overflow in %lld * %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    return a * b;
}

int64_t mn_checked_add(int64_t a, int64_t b) {
    if (b > 0 && a > INT64_MAX - b) {
        fprintf(stderr, "mapanare: integer overflow in %lld + %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    if (b < 0 && a < INT64_MIN - b) {
        fprintf(stderr, "mapanare: integer overflow in %lld + %lld\n",
                (long long)a, (long long)b);
        exit(1);
    }
    return a + b;
}

/* -----------------------------------------------------------------------
 * v4.100.0: the tagged-pointer scheme has been removed. The heap flag
 * now lives in the ``is_heap`` bitfield on MnString (see mapanare_core.h).
 *
 * ``mn_untag`` used to mask bit 0 off the data pointer; it now trivially
 * returns the pointer unchanged, but is kept as a macro so the mechanical
 * diff across this file is small. The construction helpers (``mn_tag_heap``
 * and ``mn_is_heap``) are gone — callers set ``s.is_heap = 1`` / check
 * ``s.is_heap`` directly.
 * ----------------------------------------------------------------------- */

#define mn_untag(ptr) (ptr)

/* v5.8.3 Wb.1: internal C-side MnString-by-value free. The exported
 * `__mn_str_free` switched to decomposed (data, len_with_heap_bit) args
 * for Win64-ABI compatibility (see commentary at the export site).
 * Internal callers in this file pass a whole MnString, so they go
 * through this static helper. Defined here near the top so it's in
 * scope for every caller below. */
/* Heap strings are immutable and reference counted. The count lives in a
 * 16-byte header before the character data, so MnString keeps its layout and
 * copying a string is a retain: same pointer, same length word. Strings with
 * is_heap == 0 are static and are never counted or freed. Every heap string
 * must come from mn_str_alloc; nothing may pass string data to free(). */
typedef struct MnStrHeader {
    int64_t refs;
    int64_t capacity; /* bytes after the header, or 0 when not recorded */
} MnStrHeader;

static char *mn_str_alloc(int64_t bytes) {
    MnStrHeader *header = __mn_alloc(
        mn_checked_add(bytes, (int64_t)sizeof(MnStrHeader)));
    header->refs = 1;
    return (char *)(header + 1);
}

/* For callers that write every byte themselves: skips zeroing the buffer. */
static char *mn_str_alloc_uninit(int64_t bytes) {
    MnStrHeader *header = __mn_realloc(
        NULL, mn_checked_add(bytes, (int64_t)sizeof(MnStrHeader)));
    header->refs = 1;
    header->capacity = 0;
    return (char *)(header + 1);
}

static char *mn_str_realloc(char *data, int64_t bytes) {
    MnStrHeader *header = __mn_realloc(
        ((MnStrHeader *)data) - 1,
        mn_checked_add(bytes, (int64_t)sizeof(MnStrHeader)));
    return (char *)(header + 1);
}

static inline void mn_str_release_data(const char *data) {
    MnStrHeader *header = ((MnStrHeader *)data) - 1;
    /* A sole owner needs no read-modify-write. */
    if (__atomic_load_n(&header->refs, __ATOMIC_ACQUIRE) == 1 || mn_refs_drop(&header->refs)) {
        __mn_free(header);
    }
}

static inline void mn_str_retain_data(const char *data) {
    MnStrHeader *header = ((MnStrHeader *)data) - 1;
    mn_refs_add(&header->refs);
}

static inline void mn_str_free_value(MnString s) {
    if (s.data && s.is_heap) mn_str_release_data(s.data);
}

/* -----------------------------------------------------------------------
 * Arena Allocator
 * ----------------------------------------------------------------------- */

static MnArenaBlock *mn_arena_block_new(int64_t size) {
    MnArenaBlock *blk = (MnArenaBlock *)malloc(
        sizeof(MnArenaBlock) + (size_t)size);
    if (!blk) {
        fprintf(stderr, "mapanare: arena block alloc failed (%lld bytes)\n",
                (long long)size);
        exit(1);
    }
    blk->next = NULL;
    blk->size = size;
    blk->used = 0;
    memset(blk->data, 0, (size_t)size);
    return blk;
}

MN_EXPORT MnArena *mn_arena_create(int64_t block_size) {
    if (block_size <= 0) block_size = MAPANARE_DEFAULT_ARENA_BLOCK;
    MnArena *arena = (MnArena *)malloc(sizeof(MnArena));
    if (!arena) {
        fprintf(stderr, "mapanare: arena create failed\n");
        exit(1);
    }
    arena->default_block_size = block_size;
    arena->head = mn_arena_block_new(block_size);
    arena->lock = 0;
    return arena;
}

/* v4.34.0: spinlock for thread-safe arena allocation */
static inline void arena_lock(MnArena *arena) {
    while (__sync_lock_test_and_set(&arena->lock, 1)) {
        /* spin — arenas are fast, contention is rare */
    }
}
static inline void arena_unlock(MnArena *arena) {
    __sync_lock_release(&arena->lock);
}

MN_EXPORT void *mn_arena_alloc(MnArena *arena, int64_t size) {
    if (size <= 0) return NULL;
    /* Align to 8 bytes */
    size = (size + 7) & ~(int64_t)7;

    arena_lock(arena);
    MnArenaBlock *blk = arena->head;
    if (blk->used + size > blk->size) {
        /* Need a new block — at least big enough for this allocation */
        int64_t new_size = arena->default_block_size;
        if (size > new_size) new_size = size;
        MnArenaBlock *new_blk = mn_arena_block_new(new_size);
        new_blk->next = blk;
        arena->head = new_blk;
        blk = new_blk;
    }
    void *ptr = blk->data + blk->used;
    blk->used += size;
    arena_unlock(arena);
    return ptr;
}

MN_EXPORT void mn_arena_destroy(MnArena *arena) {
    if (!arena) return;
    MnArenaBlock *blk = arena->head;
    while (blk) {
        MnArenaBlock *next = blk->next;
        free(blk);
        blk = next;
    }
    free(arena);
}

/* -----------------------------------------------------------------------
 * String Interning — hash-set-based deduplication pool
 *
 * Uses open addressing with linear probing.  Key = MnString content,
 * stored as a heap-allocated copy.  When the table reaches its cap,
 * new strings are returned without inserting (no eviction).
 * ----------------------------------------------------------------------- */

typedef struct {
    MnString str;      /* interned string (heap-allocated data) */
    uint64_t hash;     /* cached hash of str                    */
    int      occupied; /* 1 = slot in use                       */
} MnInternEntry;

static MnInternEntry *s_intern_table  = NULL;
static size_t         s_intern_cap    = 0;    /* max entries (set from platform default) */
static size_t         s_intern_count  = 0;    /* current entry count                     */
static size_t         s_intern_bytes  = 0;    /* total bytes of interned string values   */
static size_t         s_intern_tbl_sz = 0;    /* hash table slot count (>= cap * 2)      */
static int            s_intern_sealed = 0;    /* 1 after first use — cap is locked        */

/* Thread safety for the intern table */
#ifdef _WIN32
/*
 * v4.28.0: swapped the ``InterlockedCompareExchange`` double-check pattern
 * for ``InitOnceExecuteOnce`` (same fix as ``mn_signal_mutex`` above).
 * The CAS pattern was flagged by Cobra #5 in the v4.26.0 panel — the
 * Windows memory model does not guarantee the ``InitializeCriticalSection``
 * write is visible to a thread that observed the flag transition.
 */
static CRITICAL_SECTION s_intern_cs;
static INIT_ONCE s_intern_cs_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK s_intern_cs_init_cb(PINIT_ONCE once, PVOID param, PVOID *ctx) {
    (void)once; (void)param; (void)ctx;
    InitializeCriticalSection(&s_intern_cs);
    return TRUE;
}
static void intern_lock(void) {
    InitOnceExecuteOnce(&s_intern_cs_once, s_intern_cs_init_cb, NULL, NULL);
    EnterCriticalSection(&s_intern_cs);
}
static void intern_unlock(void) { LeaveCriticalSection(&s_intern_cs); }
#else
#include <pthread.h>
static pthread_mutex_t s_intern_mutex = PTHREAD_MUTEX_INITIALIZER;
static void intern_lock(void)   { pthread_mutex_lock(&s_intern_mutex); }
static void intern_unlock(void) { pthread_mutex_unlock(&s_intern_mutex); }
#endif

static uint64_t intern_hash(const char *data, int64_t len) {
    /* FNV-1a 64-bit */
    uint64_t h = 14695981039346656037ULL;
    for (int64_t i = 0; i < len; i++) {
        h ^= (uint64_t)(unsigned char)data[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static void intern_ensure_table(void) {
    if (s_intern_table) return;
    if (s_intern_cap == 0) s_intern_cap = MAPANARE_DEFAULT_INTERN_CAP;
    /* Table size = 2x cap for ~50% load factor, rounded to power of 2 */
    size_t tbl = s_intern_cap * 2;
    /* next power of two */
    size_t v = tbl;
    v--; v |= v >> 1; v |= v >> 2; v |= v >> 4;
    v |= v >> 8; v |= v >> 16; v |= v >> 32; v++;
    s_intern_tbl_sz = v;
    s_intern_table = (MnInternEntry *)calloc(v, sizeof(MnInternEntry));
    s_intern_sealed = 1;
}

MN_EXPORT void __mn_intern_set_cap(size_t cap) {
    if (s_intern_sealed) return;  /* too late */
    if (cap > 0) s_intern_cap = cap;
}

MN_EXPORT MnString __mn_str_intern(MnString s) {
    if (s.len <= 0 || !s.data) return __mn_str_copy(s);

    intern_lock();
    intern_ensure_table();
    if (!s_intern_table) { intern_unlock(); return __mn_str_copy(s); }

    const char *raw = s.data;
    uint64_t h = intern_hash(raw, s.len);
    size_t mask = s_intern_tbl_sz - 1;
    size_t idx = (size_t)(h & mask);

    /* Probe for existing entry */
    for (size_t i = 0; i < s_intern_tbl_sz; i++) {
        size_t pos = (idx + i) & mask;
        MnInternEntry *e = &s_intern_table[pos];
        if (!e->occupied) break;
        if (e->hash == h && e->str.len == s.len) {
            const char *eraw = e->str.data;
            if (memcmp(eraw, raw, (size_t)s.len) == 0) {
                MnString shared = __mn_str_copy(e->str);
                intern_unlock();
                return shared;  /* deduplicated */
            }
        }
    }

    /* Not found — insert if under cap */
    if (s_intern_count >= s_intern_cap) {
        intern_unlock();
        /* Cap reached — return a plain heap copy, no dedup */
        return __mn_str_from_parts(raw, s.len);
    }

    /* Insert new entry */
    for (size_t i = 0; i < s_intern_tbl_sz; i++) {
        size_t pos = (idx + i) & mask;
        MnInternEntry *e = &s_intern_table[pos];
        if (!e->occupied) {
            MnString copy = __mn_str_from_parts(raw, s.len);
            e->str = copy;
            e->hash = h;
            e->occupied = 1;
            s_intern_count++;
            s_intern_bytes += (size_t)s.len;
            copy = __mn_str_copy(copy);  /* the table keeps its own share */
            intern_unlock();
            return copy;
        }
    }

    intern_unlock();
    /* Table completely full (should not happen with 2x sizing) */
    return __mn_str_from_parts(raw, s.len);
}

MN_EXPORT void __mn_intern_stats(size_t *count, size_t *bytes) {
    if (count) *count = s_intern_count;
    if (bytes) *bytes = s_intern_bytes;
}

MN_EXPORT void __mn_intern_destroy(void) {
    if (!s_intern_table) return;
    for (size_t i = 0; i < s_intern_tbl_sz; i++) {
        if (s_intern_table[i].occupied) {
            mn_str_free_value(s_intern_table[i].str);
        }
    }
    free(s_intern_table);
    s_intern_table  = NULL;
    s_intern_count  = 0;
    s_intern_bytes  = 0;
    s_intern_tbl_sz = 0;
    s_intern_sealed = 0;
}

/* -----------------------------------------------------------------------
 * MnString
 * ----------------------------------------------------------------------- */

MN_EXPORT MnString __mn_str_from_cstr(const char *cstr) {
    MnString s;
    if (!cstr) {
        s.data = "";
        s.len = 0;
        s.is_heap = 0;
        return s;
    }
    int64_t len = (int64_t)strlen(cstr);
    char *buf = mn_str_alloc(len + 1);
    memcpy(buf, cstr, (size_t)len);
    buf[len] = '\0';
    s.data = buf;
    s.len = (uint64_t)len;
    s.is_heap = 1;
    return s;
}

MN_EXPORT MnString __mn_str_from_parts(const char *data, int64_t len) {
    MnString s;
    if (!data || len <= 0) {
        s.data = "";
        s.len = 0;
        s.is_heap = 0;
        return s;
    }
    char *buf = mn_str_alloc(len + 1);
    memcpy(buf, data, (size_t)len);
    buf[len] = '\0';
    s.data = buf;
    s.len = (uint64_t)len;
    s.is_heap = 1;
    return s;
}

MN_EXPORT MnString __mn_str_empty(void) {
    MnString s;
    s.data = "";
    s.len = 0;
    s.is_heap = 0;
    return s;
}

/* Packed byte arrays use MnString ownership and may contain embedded NULs.
 * Use byte loads/stores in the fallback so sliced and unaligned inputs work
 * on hosts of either byte order. No raw address is exposed to Mapanare. */
#if !defined(MN_PACKED_SCALAR) && (defined(__SSE2__) || defined(_M_X64))
#include <emmintrin.h>
#define MN_PACKED_SSE2 1
#else
#define MN_PACKED_SSE2 0
#endif

static uint32_t mn_load_u32le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void mn_store_u32le(uint8_t *p, uint32_t value) {
    p[0] = (uint8_t)value;
    p[1] = (uint8_t)(value >> 8);
    p[2] = (uint8_t)(value >> 16);
    p[3] = (uint8_t)(value >> 24);
}

/* Leave room for the trailing NUL on both 32- and 64-bit targets. */
static int mn_packed_size_ok(uint64_t size) {
    return size > 0 && size < INT64_MAX && size < SIZE_MAX;
}

static MnString mn_packed_alloc(size_t size) {
    MnString result;
    result.data = mn_str_alloc((int64_t)size + 1);
    result.len = size;
    result.is_heap = 1;
    return result;
}

MN_EXPORT MnString __mn_packed_u32_fill(int64_t count, int64_t value) {
    if (count <= 0 || (uint64_t)count > (uint64_t)INT64_MAX / 4 ||
        (uint64_t)value > UINT32_MAX || !mn_packed_size_ok((uint64_t)count * 4))
        return __mn_str_empty();
    MnString result = mn_packed_alloc((size_t)count * 4);
    if (value != 0) {
        for (size_t i = 0; i < result.len; i += 4)
            mn_store_u32le((uint8_t *)result.data + i, (uint32_t)value);
    }
    return result;
}

MN_EXPORT int64_t __mn_packed_u32_at(MnString bytes, int64_t index) {
    if (!bytes.data || (bytes.len & 3) || (uint64_t)index >= bytes.len / 4) return -1;
    return mn_load_u32le((const uint8_t *)bytes.data + 4 * (size_t)index);
}

MN_EXPORT MnString __mn_packed_u32_with(MnString bytes, int64_t index, int64_t value) {
    if ((uint64_t)value > UINT32_MAX || !mn_packed_size_ok(bytes.len) ||
        __mn_packed_u32_at(bytes, index) < 0) return __mn_str_empty();
    MnString result = __mn_str_from_parts(bytes.data, (int64_t)bytes.len);
    mn_store_u32le((uint8_t *)result.data + 4 * (size_t)index, (uint32_t)value);
    return result;
}

MN_EXPORT MnString __mn_packed_u32_add(MnString a, MnString b) {
    if (!a.data || !b.data || a.len != b.len || (a.len & 3) ||
        !mn_packed_size_ok(a.len)) return __mn_str_empty();
    MnString result = mn_packed_alloc((size_t)a.len);
    const uint8_t *x = (const uint8_t *)a.data, *y = (const uint8_t *)b.data;
    uint8_t *dst = (uint8_t *)result.data;
    size_t i = 0, n = (size_t)a.len;
#if MN_PACKED_SSE2
    for (; n - i >= 16; i += 16) {
        __m128i vx = _mm_loadu_si128((const __m128i *)(x + i));
        __m128i vy = _mm_loadu_si128((const __m128i *)(y + i));
        _mm_storeu_si128((__m128i *)(dst + i), _mm_add_epi32(vx, vy));
    }
#endif
    for (; i < n; i += 4)
        mn_store_u32le(dst + i, mn_load_u32le(x + i) + mn_load_u32le(y + i));
    return result;
}

/* Search independent queries at the same depth together. A cache miss for
 * one lane can overlap the probes for the others. For each lane the answer
 * lies in [base, base + span]. Halving span rounds down, and moving by
 * span - half on a strict comparison preserves that invariant even when
 * the two candidate ranges overlap by one index. */
MN_EXPORT MnString __mn_packed_u32_lower_bounds(MnString keys, MnString queries) {
    if ((keys.len & 3) || (queries.len & 3) || keys.len / 4 > UINT32_MAX ||
        (keys.len && (!keys.data || !mn_packed_size_ok(keys.len))) ||
        !queries.data || !mn_packed_size_ok(queries.len)) return __mn_str_empty();

    MnString result = mn_packed_alloc((size_t)queries.len);
    if (!keys.len) return result;  /* All insertion indices are zero. */
    const uint8_t *data = (const uint8_t *)keys.data;
    const uint8_t *input = (const uint8_t *)queries.data;
    uint8_t *out = (uint8_t *)result.data;
    const size_t count = (size_t)queries.len / 4;
    const uint32_t n = (uint32_t)(keys.len / 4);
    enum { BATCH = 32 };
    for (size_t offset = 0; offset < count; offset += BATCH) {
        uint32_t base[BATCH] = {0}, target[BATCH];
        size_t lanes = count - offset < BATCH ? count - offset : BATCH;
        for (size_t j = 0; j < lanes; ++j)
            target[j] = mn_load_u32le(input + 4 * (offset + j));
        for (uint32_t span = n; span; span >>= 1) {
            uint32_t half = span >> 1;
            for (size_t j = 0; j < lanes; ++j) {
                size_t probe = base[j] + half;
                uint32_t key = mn_load_u32le(data + 4 * probe);
                base[j] += (0u - (uint32_t)(key < target[j])) & (span - half);
#if defined(__GNUC__) || defined(__clang__)
                /* The next probe is a valid key if half > 0. Skip hints
                 * when the keys fit in cache or the next read is nearby. */
                if (n >= 32768 && half >= 16) {
                    size_t next = base[j] + (half >> 1);
                    __builtin_prefetch(data + 4 * next, 0, 1);
                }
#endif
            }
        }
        for (size_t j = 0; j < lanes; ++j)
            mn_store_u32le(out + 4 * (offset + j), base[j]);
    }
    return result;
}

MN_EXPORT int64_t __mn_packed_u32_sum(MnString bytes) {
    if ((bytes.len & 3) || (!bytes.data && bytes.len)) return -1;
    const uint8_t *p = (const uint8_t *)bytes.data;
    size_t i = 0, n = (size_t)bytes.len;
    uint64_t total = 0;
#if MN_PACKED_SSE2
    const __m128i zero = _mm_setzero_si128();
    /* Fold partial sums at bounded intervals to check signed overflow. */
    while (n - i >= 16) {
        size_t chunk = n - i > 65536 ? 65536 : (n - i) & ~(size_t)15;
        size_t end = i + chunk;
        __m128i sum = zero;
        for (; i < end; i += 16) {
            __m128i v = _mm_loadu_si128((const __m128i *)(p + i));
            sum = _mm_add_epi64(sum, _mm_unpacklo_epi32(v, zero));
            sum = _mm_add_epi64(sum, _mm_unpackhi_epi32(v, zero));
        }
        uint64_t partial[2];
        _mm_storeu_si128((__m128i *)partial, sum);
        total += partial[0] + partial[1];
        if (total > INT64_MAX) return -1;
    }
#endif
    for (; i < n; i += 4) {
        total += mn_load_u32le(p + i);
        if (total > INT64_MAX) return -1;
    }
    return (int64_t)total;
}

#if MN_PACKED_SSE2 && (defined(__GNUC__) || defined(__clang__)) && \
    (defined(__i386__) || defined(__x86_64__)) && !defined(MN_PACKED_NO_AVX2)
#include <immintrin.h>
#define MN_BLUR_AVX2 1

/* Split neighboring output pixels into even and odd 16-bit lanes.
 * For four input bytes a,b,c,d the two outputs share b+c. A byte
 * multiply-add with unit weights computes all 16 shared sums at once.
 * Its signed saturation is unreachable because b+c is at most 510. */
typedef struct { __m256i even, odd; } MnBlurPairs;

__attribute__((target("avx2")))
static inline MnBlurPairs mn_blur_horizontal(const uint8_t *p) {
    const __m256i mask = _mm256_set1_epi16(255);
    __m256i ab = _mm256_loadu_si256((const __m256i *)p);
    __m256i bc = _mm256_loadu_si256((const __m256i *)(p + 1));
    __m256i cd = _mm256_loadu_si256((const __m256i *)(p + 2));
    __m256i mid = _mm256_maddubs_epi16(bc, _mm256_set1_epi8(1));
    MnBlurPairs sums;
    sums.even = _mm256_add_epi16(mid, _mm256_and_si256(ab, mask));
    sums.odd = _mm256_add_epi16(mid, _mm256_srli_epi16(cd, 8));
    return sums;
}

__attribute__((target("avx2")))
static inline void mn_blur_store(uint8_t *dst, MnBlurPairs a, MnBlurPairs b, MnBlurPairs c) {
    /* ceil(2^16/9) gives exact floor division for sums in 0..2295. */
    const __m256i reciprocal = _mm256_set1_epi16(7282);
    __m256i even = _mm256_add_epi16(_mm256_add_epi16(a.even, b.even), c.even);
    __m256i odd = _mm256_add_epi16(_mm256_add_epi16(a.odd, b.odd), c.odd);
    even = _mm256_mulhi_epu16(even, reciprocal);
    odd = _mm256_mulhi_epu16(odd, reciprocal);
    _mm256_storeu_si256((__m256i *)dst, _mm256_or_si256(even, _mm256_slli_epi16(odd, 8)));
}

/* Process four output rows together so each horizontal sum feeds up
 * to three rows without a temporary image. Overlap the final vector
 * when necessary, keeping its reads entirely inside the source row. */
__attribute__((target("avx2")))
static void mn_blur_avx2(const uint8_t *src, uint8_t *dst, size_t w, size_t h) {
    size_t y = 1;
    for (; h - 1 - y >= 4; y += 4) {
        /* Finish each group here to avoid revisiting cold rows for the borders. */
        for (size_t k = y; k < y + 4; ++k) {
            dst[k*w] = src[k*w];
            dst[k*w + w - 1] = src[k*w + w - 1];
        }
        for (size_t x = 1;;) {
            const uint8_t *p = src + (y - 1) * w + x - 1;
            uint8_t *out = dst + y * w + x;
            MnBlurPairs a = mn_blur_horizontal(p);
            MnBlurPairs b = mn_blur_horizontal(p + w);
            MnBlurPairs c = mn_blur_horizontal(p + 2*w);
            mn_blur_store(out, a, b, c);
            a = mn_blur_horizontal(p + 3*w);
            mn_blur_store(out + w, b, c, a);
            b = mn_blur_horizontal(p + 4*w);
            mn_blur_store(out + 2*w, c, a, b);
            c = mn_blur_horizontal(p + 5*w);
            mn_blur_store(out + 3*w, a, b, c);
            if (x == w - 33) break;
            x = w - 33 - x < 32 ? w - 33 : x + 32;
        }
    }
    for (; y < h - 1; ++y) {
        dst[y*w] = src[y*w];
        dst[y*w + w - 1] = src[y*w + w - 1];
        for (size_t x = 1;;) {
            const uint8_t *p = src + (y - 1) * w + x - 1;
            mn_blur_store(dst + y*w + x, mn_blur_horizontal(p),
                          mn_blur_horizontal(p + w), mn_blur_horizontal(p + 2*w));
            if (x == w - 33) break;
            x = w - 33 - x < 32 ? w - 33 : x + 32;
        }
    }
}
#else
#define MN_BLUR_AVX2 0
#endif

/* One optional output reservation per process. Exchange transfers exclusive
 * ownership of both the descriptor and its data. A race can cost a caller
 * its reservation but can never expose a writable alias to a String. */
static _Atomic(MnString *) mn_blur_reserved = NULL;

static void mn_blur_discard(MnString *slot) {
    if (!slot) return;
    mn_str_free_value(*slot);
    free(slot);
}

static void mn_blur_release(void) {
    mn_blur_discard(atomic_exchange(&mn_blur_reserved, NULL));
}

MN_EXPORT int64_t __mn_packed_blur3_reserve(int64_t width, int64_t height) {
    if (width == 0 && height == 0) {
        mn_blur_release();
        return 1;
    }
    /* The optional slot holds at most 64 MiB of grayscale pixels. Larger
     * images can still use the ordinary allocating filter. */
    if (width < 1 || height < 1 || width > (64 * 1024 * 1024) / height ||
        !mn_packed_size_ok((uint64_t)(width * height))) return 0;

    static atomic_flag registered = ATOMIC_FLAG_INIT;
    if (!atomic_flag_test_and_set(&registered) && atexit(mn_blur_release) != 0) {
        atomic_flag_clear(&registered);
        return 0;
    }
    size_t size = (size_t)(width * height);
    MnString *slot = malloc(sizeof *slot);
    if (!slot) return 0;
    /* Reserving is optional, so running out of memory here is not fatal. */
    MnStrHeader *header = malloc(sizeof *header + size + 1);
    if (!header) {
        free(slot);
        return 0;
    }
    MN_PROFILE_ALLOC(sizeof *header + size + 1);
    *header = (MnStrHeader){1, 0};
    char *data = (char *)(header + 1);
    /* Fault in writable storage before a latency-sensitive call. Include the
     * last page even when the buffer does not start on a page boundary. */
    for (size_t i = 0; i < size; i += 4096)
        ((volatile char *)data)[i] = 0;
    data[size] = 0;
    *slot = (MnString){data, size, 1};
    mn_blur_discard(atomic_exchange(&mn_blur_reserved, slot));
    return 1;
}

static MnString mn_blur_output(size_t size) {
    MnString *slot = atomic_exchange(&mn_blur_reserved, NULL);
    if (slot && slot->len == size) {
        MnString result = *slot;
        free(slot);
        return result;
    }
    mn_blur_discard(slot);
    /* All pixels are written by the filter. Skip zero initialization. */
    int64_t bytes = (int64_t)size + 1;
    MN_PROFILE_ALLOC(bytes + (int64_t)sizeof(MnStrHeader));
    char *data = mn_str_alloc_uninit(bytes);
    data[size] = 0;
    return (MnString){data, size, 1};
}

/* A 3x3 grayscale box filter. Preserve border pixels and round down, as in
 * a direct nine-sample average. SIMD loads stay within each row. */
MN_EXPORT MnString __mn_packed_blur3(MnString pixels, int64_t width, int64_t height) {
    if (!pixels.data || width < 1 || height < 1 || width > INT64_MAX / height ||
        (uint64_t)(width * height) != pixels.len || !mn_packed_size_ok(pixels.len))
        return __mn_str_empty();
    const uint8_t *src = (const uint8_t *)pixels.data;
    const size_t w = (size_t)width, h = (size_t)height;
    MnString result = mn_blur_output((size_t)pixels.len);
    uint8_t *dst = (uint8_t *)result.data;
    if (w < 3 || h < 3) {
        memcpy(dst, src, (size_t)pixels.len);
        return result;
    }
    memcpy(dst, src, w);
    memcpy(dst + (h - 1) * w, src + (h - 1) * w, w);
#if MN_BLUR_AVX2
    if (w >= 34 && __builtin_cpu_supports("avx2")) {
        mn_blur_avx2(src, dst, w, h);
        return result;
    }
#endif
    for (size_t y = 1; y < h - 1; ++y) {
        size_t row = y * w, x = 1;
        dst[row] = src[row];
        dst[row + w - 1] = src[row + w - 1];
#if MN_PACKED_SSE2
        /* SSE2 has no byte multiply-add. Use two overlapping loads per row
         * and share the middle two samples between adjacent outputs. */
        const __m128i mask = _mm_set1_epi16(255);
        const __m128i reciprocal = _mm_set1_epi16(7282);
        for (; w - 1 - x >= 16; x += 16) {
            __m128i even = _mm_setzero_si128(), odd = _mm_setzero_si128();
            for (size_t j = 0; j < 3; ++j) {
                const uint8_t *p = src + row - w + j * w + x - 1;
                __m128i ab = _mm_loadu_si128((const __m128i *)p);
                __m128i cd = _mm_loadu_si128((const __m128i *)(p + 2));
                __m128i mid = _mm_add_epi16(_mm_srli_epi16(ab, 8), _mm_and_si128(cd, mask));
                even = _mm_add_epi16(even, _mm_add_epi16(mid, _mm_and_si128(ab, mask)));
                odd = _mm_add_epi16(odd, _mm_add_epi16(mid, _mm_srli_epi16(cd, 8)));
            }
            /* ceil(2^16/9) gives exact floor division for sums in 0..2295. */
            even = _mm_mulhi_epu16(even, reciprocal);
            odd = _mm_mulhi_epu16(odd, reciprocal);
            _mm_storeu_si128((__m128i *)(dst + row + x),
                             _mm_or_si128(even, _mm_slli_epi16(odd, 8)));
        }
#endif
        for (; x < w - 1; ++x) {
            const uint8_t *p = src + row - w + x - 1;
            unsigned sum = 0;
            for (size_t j = 0; j < 3; ++j)
                sum += p[j * w] + p[j * w + 1] + p[j * w + 2];
            dst[row + x] = (uint8_t)(sum / 9);
        }
    }
    return result;
}

MN_EXPORT MnString __mn_str_concat(MnString a, MnString b) {
    if (a.len <= 0 && b.len <= 0) return __mn_str_empty();
    if (a.len <= 0) return __mn_str_copy(b);
    if (b.len <= 0) return __mn_str_copy(a);
    const char *a_data = a.data;
    const char *b_data = b.data;
    int64_t total = mn_checked_add((int64_t)a.len, (int64_t)b.len);
#ifdef MN_PROFILE_MEM
    atomic_fetch_add_explicit(&mn_concat_count, 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&mn_concat_bytes, (int64_t)(total + 1), memory_order_relaxed);
#endif
    char *buf = mn_str_alloc_uninit(total + 1);
    if (a.len > 0) memcpy(buf, a_data, (size_t)a.len);
    if (b.len > 0) memcpy(buf + a.len, b_data, (size_t)b.len);
    buf[total] = '\0';
    MnString s;
    s.data = buf;
    s.len = (uint64_t)total;
    s.is_heap = 1;
    return s;
}

MN_EXPORT void __mn_str_append(MnString *s, MnString piece) {
    if (piece.len == 0) return;
    int64_t old = (int64_t)s->len;
    int64_t total = mn_checked_add(old, (int64_t)piece.len);
    int64_t needed = mn_checked_add(total, 1);
    MnStrHeader *header = s->is_heap ? ((MnStrHeader *)s->data) - 1 : NULL;
    if (!header || __atomic_load_n(&header->refs, __ATOMIC_ACQUIRE) != 1) {
        /* Constant or shared: only this owner sees the change. */
        MnString joined = __mn_str_concat(*s, piece);
        mn_str_free_value(*s);
        *s = joined;
        return;
    }
    char *data = (char *)s->data;
    if (needed > header->capacity) {
        /* `piece` can be part of the buffer that moves. */
        ptrdiff_t inside = piece.data >= data && piece.data <= data + old ? piece.data - data : -1;
        int64_t room = old > INT64_MAX / 4 ? needed : 2 * old;
        if (room < needed) room = needed;
        data = mn_str_realloc(data, room);
        (((MnStrHeader *)data) - 1)->capacity = room;
        s->data = data;
        if (inside >= 0) piece.data = data + inside;
    }
    memcpy(data + old, piece.data, (size_t)piece.len);
    data[total] = '\0';
    s->len = (uint64_t)total;
}

/* =======================================================================
 * StringBuilder (v4.95.0) — amortized O(1) string append
 *
 * Replaces the O(n^2) pattern of repeated __mn_str_concat in loops.
 * Exponential growth (2x) with initial capacity 64 bytes.
 * ======================================================================= */

/* MnStringBuilder is defined in mapanare_core.h */

MN_EXPORT MnStringBuilder __mn_sb_create(int64_t initial_cap) {
    MnStringBuilder sb;
    sb.cap = initial_cap > 0 ? initial_cap : 64;
    sb.buf = mn_str_alloc(sb.cap);
    sb.buf[0] = '\0';
    sb.len = 0;
    return sb;
}

static void mn_sb_grow(MnStringBuilder *sb, int64_t needed) {
    int64_t new_cap = sb->cap;
    while (new_cap < needed) {
        new_cap = new_cap * 2;
        if (new_cap < 0) new_cap = needed; /* overflow guard */
    }
    /* v4.148.0 (E4): use realloc instead of calloc+memcpy+free.
     * realloc can extend in-place (zero copies) and never zero-initializes.
     * The old path used __mn_alloc (calloc), which zeroed the entire new
     * buffer before immediately overwriting it with memcpy — accounting for
     * ~2× wasted memory bandwidth on every growth event. */
    sb->buf = mn_str_realloc(sb->buf, new_cap);
    sb->cap = new_cap;
}

MN_EXPORT void __mn_sb_append(MnStringBuilder *sb, MnString s) {
    if (s.len <= 0) return;
    const char *data = mn_untag(s.data);
    int64_t needed = sb->len + s.len + 1;
    if (needed > sb->cap) {
        mn_sb_grow(sb, needed);
    }
    memcpy(sb->buf + sb->len, data, (size_t)s.len);
    sb->len += s.len;
    sb->buf[sb->len] = '\0';
}

MN_EXPORT void __mn_sb_append_char(MnStringBuilder *sb, char c) {
    int64_t needed = sb->len + 2;
    if (needed > sb->cap) {
        mn_sb_grow(sb, needed);
    }
    sb->buf[sb->len] = c;
    sb->len++;
    sb->buf[sb->len] = '\0';
}

MN_EXPORT MnString __mn_sb_to_string(MnStringBuilder *sb) {
    /* Transfer ownership: the buffer becomes the string's data.
     * The StringBuilder is consumed (zeroed out). */
    MnString s;
    if (sb->len == 0) {
        mn_str_release_data(sb->buf);
        s = __mn_str_empty();
    } else {
        /* v4.148.0 (E4): use realloc for shrink-to-fit instead of
         * calloc+memcpy+free. realloc may shrink in-place (zero copy). */
        if (sb->cap > sb->len * 2 + 1) {
            sb->buf = mn_str_realloc(sb->buf, sb->len + 1);
        }
        s.data = sb->buf;
        s.len = (uint64_t)sb->len;
        s.is_heap = 1;
    }
    sb->buf = NULL;
    sb->len = 0;
    sb->cap = 0;
    return s;
}

MN_EXPORT void __mn_sb_destroy(MnStringBuilder *sb) {
    if (sb->buf) mn_str_release_data(sb->buf);
    sb->buf = NULL;
    sb->len = 0;
    sb->cap = 0;
}

/* v4.108.0: pointer-based API.
 * `__mn_sb_new` allocates both the struct and the initial buffer on the
 * heap so that subsequent calls work with a single scalar pointer
 * (simpler ABI for the MIR emitter). `__mn_sb_finish` consumes the
 * builder — transfers ownership of the buffer to the returned
 * `MnString` and frees the struct. */
MN_EXPORT MnStringBuilder *__mn_sb_new(int64_t initial_cap) {
    MnStringBuilder *sb = (MnStringBuilder *)malloc(sizeof(MnStringBuilder));
    if (!sb) return NULL;
    sb->cap = initial_cap > 0 ? initial_cap : 64;
    sb->buf = mn_str_alloc(sb->cap);
    sb->buf[0] = '\0';
    sb->len = 0;
    return sb;
}

MN_EXPORT MnString __mn_sb_finish(MnStringBuilder *sb) {
    MnString s = __mn_sb_to_string(sb);  /* zeros out sb, transfers buf */
    free(sb);                            /* free the struct itself */
    return s;
}

/* String functions compare int64_t indices against uint64_t len (63-bit
 * bitfield). The comparison is safe because len ≤ INT64_MAX, but Apple Clang
 * flags it with -Wsign-compare under -Wextra -Werror. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wsign-compare"

MN_EXPORT MnString __mn_str_char_at(MnString s, int64_t i) {
    if (i < 0 || i >= s.len) {
        return __mn_str_empty();
    }
    const char *data = mn_untag(s.data);
    return __mn_str_from_parts(data + i, 1);
}

MN_EXPORT int64_t __mn_str_byte_at(MnString s, int64_t i) {
    if (i < 0 || i >= s.len) {
        return -1;
    }
    const char *data = mn_untag(s.data);
    return (int64_t)(unsigned char)data[i];
}

MN_EXPORT int64_t __mn_str_len(MnString s) {
    return s.len;
}

MN_EXPORT int64_t __mn_str_eq(MnString a, MnString b) {
    /* Empty strings are equal whether or not they point at a buffer. */
    if (a.len != b.len) return 0;
    if (a.len == 0) return 1;
    if (a.data == NULL || b.data == NULL) return a.data == b.data ? 1 : 0;
    return memcmp(mn_untag(a.data), mn_untag(b.data), (size_t)a.len) == 0 ? 1 : 0;
}

MN_EXPORT int64_t __mn_str_cmp(MnString a, MnString b) {
    const char *a_data = mn_untag(a.data);
    const char *b_data = mn_untag(b.data);
    int64_t min_len = a.len < b.len ? a.len : b.len;
    if (min_len > 0) {
        int cmp = memcmp(a_data, b_data, (size_t)min_len);
        if (cmp != 0) return (int64_t)cmp;
    }
    if (a.len < b.len) return -1;
    if (a.len > b.len) return 1;
    return 0;
}

MN_EXPORT MnString __mn_str_substr(MnString s, int64_t start, int64_t count) {
    if (start < 0) start = 0;
    if (start >= s.len) return __mn_str_empty();
    int64_t end = start + count;
    if (end > s.len) end = s.len;
    if (start >= end) return __mn_str_empty();
    const char *data = mn_untag(s.data);
    return __mn_str_from_parts(data + start, end - start);
}

MN_EXPORT int64_t __mn_str_starts_with(MnString s, MnString prefix) {
    if (prefix.len > s.len) return 0;
    if (prefix.len == 0) return 1;
    return memcmp(mn_untag(s.data), mn_untag(prefix.data), (size_t)prefix.len) == 0 ? 1 : 0;
}

MN_EXPORT int64_t __mn_str_ends_with(MnString s, MnString suffix) {
    if (suffix.len > s.len) return 0;
    if (suffix.len == 0) return 1;
    const char *s_data = mn_untag(s.data);
    const char *suf_data = mn_untag(suffix.data);
    return memcmp(s_data + s.len - suffix.len, suf_data,
                  (size_t)suffix.len) == 0 ? 1 : 0;
}

MN_EXPORT int64_t __mn_str_find(MnString haystack, MnString needle) {
    if (needle.len == 0) return 0;
    if (needle.len > haystack.len) return -1;
    const char *h_data = mn_untag(haystack.data);
    const char *n_data = mn_untag(needle.data);
    for (int64_t i = 0; i <= haystack.len - needle.len; i++) {
        if (memcmp(h_data + i, n_data, (size_t)needle.len) == 0) {
            return i;
        }
    }
    return -1;
}

MN_EXPORT int64_t __mn_str_contains(MnString haystack, MnString needle) {
    return __mn_str_find(haystack, needle) >= 0 ? 1 : 0;
}

/* Append a String this function owns to an owned List<String>. */
static void mn_list_str_push_take(MnList *list, MnString s) {
    __mn_list_push(list, &s);
    mn_str_free_value(s);
}

MN_EXPORT MnList __mn_str_split(MnString s, MnString delim) {
    MnList result = __mn_list_str_new_owned();
    const char *s_data = s.len > 0 ? mn_untag(s.data) : "";

    if (delim.len == 0) {
        /* Split into individual characters. */
        for (int64_t i = 0; i < s.len; i++) {
            MnString ch = __mn_str_from_parts(s_data + i, 1);
            mn_list_str_push_take(&result, ch);
        }
        return result;
    }

    const char *d_data = mn_untag(delim.data);
    int64_t start = 0;
    /* len is unsigned, so subtract as int64_t: s may be the shorter one. */
    const int64_t last = (int64_t)s.len - (int64_t)delim.len;
    for (int64_t i = 0; i <= last; i++) {
        if (memcmp(s_data + i, d_data, (size_t)delim.len) == 0) {
            MnString part = __mn_str_from_parts(s_data + start, i - start);
            mn_list_str_push_take(&result, part);
            i += delim.len - 1; /* -1 because the loop increments */
            start = i + 1;
        }
    }
    /* Push the remainder. */
    MnString tail = __mn_str_from_parts(s_data + start, s.len - start);
    mn_list_str_push_take(&result, tail);
    return result;
}

MN_EXPORT MnString __mn_str_trim(MnString s) {
    const char *data = mn_untag(s.data);
    int64_t start = 0;
    int64_t end = s.len;
    while (start < end && (data[start] == ' ' || data[start] == '\t' ||
           data[start] == '\n' || data[start] == '\r')) {
        start++;
    }
    while (end > start && (data[end - 1] == ' ' || data[end - 1] == '\t' ||
           data[end - 1] == '\n' || data[end - 1] == '\r')) {
        end--;
    }
    if (start == 0 && end == s.len) {
        return __mn_str_copy(s);
    }
    return __mn_str_from_parts(data + start, end - start);
}

MN_EXPORT MnString __mn_str_trim_start(MnString s) {
    const char *data = mn_untag(s.data);
    int64_t start = 0;
    while (start < s.len && (data[start] == ' ' || data[start] == '\t' ||
           data[start] == '\n' || data[start] == '\r')) {
        start++;
    }
    if (start == 0) return __mn_str_copy(s);
    return __mn_str_from_parts(data + start, s.len - start);
}

MN_EXPORT MnString __mn_str_trim_end(MnString s) {
    const char *data = mn_untag(s.data);
    int64_t end = s.len;
    while (end > 0 && (data[end - 1] == ' ' || data[end - 1] == '\t' ||
           data[end - 1] == '\n' || data[end - 1] == '\r')) {
        end--;
    }
    if (end == s.len) return __mn_str_copy(s);
    return __mn_str_from_parts(data, end);
}

MN_EXPORT MnString __mn_str_to_upper(MnString s) {
    if (s.len == 0) return __mn_str_empty();
    const char *data = mn_untag(s.data);
    char *buf = mn_str_alloc(s.len + 1);
    for (int64_t i = 0; i < s.len; i++) {
        char c = data[i];
        buf[i] = (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
    }
    buf[s.len] = '\0';
    MnString r;
    r.data = buf;
    r.len = s.len;
    r.is_heap = 1;
    return r;
}

MN_EXPORT MnString __mn_str_to_lower(MnString s) {
    if (s.len == 0) return __mn_str_empty();
    const char *data = s.data;
    char *buf = mn_str_alloc(s.len + 1);
    for (int64_t i = 0; i < s.len; i++) {
        char c = data[i];
        buf[i] = (c >= 'A' && c <= 'Z') ? (char)(c + 32) : c;
    }
    buf[s.len] = '\0';
    MnString r;
    r.data = buf;
    r.len = s.len;
    r.is_heap = 1;
    return r;
}

MN_EXPORT MnString __mn_str_replace(MnString s, MnString old_s, MnString new_s) {
    /* Materialize signed lengths before subtraction. MnString.len is an
     * unsigned 63-bit field; GCC can wrap a shrinking replacement delta
     * within that width, turning -1 into INT64_MAX. Also avoid unsigned
     * underflow when the needle is longer than the source. */
    const int64_t s_len = (int64_t)s.len;
    const int64_t old_len = (int64_t)old_s.len;
    const int64_t new_size = (int64_t)new_s.len;
    if (old_len == 0 || old_len > s_len || s_len == 0) {
        return __mn_str_copy(s);
    }

    const char *s_data = mn_untag(s.data);
    const char *old_data = mn_untag(old_s.data);
    const char *new_data = mn_untag(new_s.data);

    /* Count occurrences to pre-allocate. */
    int64_t count = 0;
    for (int64_t i = 0; i <= s_len - old_len; i++) {
        if (memcmp(s_data + i, old_data, (size_t)old_len) == 0) {
            count++;
            i += old_len - 1;
        }
    }

    if (count == 0) {
        return __mn_str_copy(s);
    }

    int64_t new_len = mn_checked_add(s_len, mn_checked_mul(count, new_size - old_len));
    char *buf = mn_str_alloc(mn_checked_add(new_len, 1));
    int64_t out = 0;
    int64_t i = 0;
    while (i < s_len) {
        if (i <= s_len - old_len &&
            memcmp(s_data + i, old_data, (size_t)old_len) == 0) {
            if (new_size > 0) {
                memcpy(buf + out, new_data, (size_t)new_size);
            }
            out += new_size;
            i += old_len;
        } else {
            buf[out++] = s_data[i++];
        }
    }
    buf[new_len] = '\0';

    MnString r;
    r.data = buf;
    r.len = (uint64_t)new_len;
    r.is_heap = 1;
    return r;
}

#pragma GCC diagnostic pop

/* str(true) / str(false) — return non-heap constants (never freed). */
static const char s_true[]  = "true";
static const char s_false[] = "false";

MN_EXPORT MnString __mn_str_from_bool(int64_t value) {
    MnString s;
    if (value) { s.data = s_true;  s.len = 4; }
    else       { s.data = s_false; s.len = 5; }
    s.is_heap = 0;  /* static storage — drop glue must not free */
    return s;
}

/* str(N) for -128..127 — pre-initialized cache (zero allocation). */
#define SMALL_INT_MIN (-128)
#define SMALL_INT_MAX  127
#define SMALL_INT_RANGE (SMALL_INT_MAX - SMALL_INT_MIN + 1)

static char   s_int_bufs[SMALL_INT_RANGE][8]; /* max "-128\0" = 5 chars */
static MnString s_int_cache[SMALL_INT_RANGE];

/*
 * v4.28.0: same pattern as ``mn_init_tag_strings`` — the ``int init`` flag
 * was racy. Switched to the canonical once-init primitive for each platform.
 */
#ifdef _WIN32
static INIT_ONCE s_int_cache_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK init_small_int_cache_cb(PINIT_ONCE once, PVOID param, PVOID *ctx) {
    (void)once; (void)param; (void)ctx;
    for (int i = 0; i < SMALL_INT_RANGE; i++) {
        int val = SMALL_INT_MIN + i;
        int n = snprintf(s_int_bufs[i], sizeof(s_int_bufs[i]), "%d", val);
        s_int_cache[i].data    = s_int_bufs[i]; /* static storage */
        s_int_cache[i].len     = (uint64_t)n;
        s_int_cache[i].is_heap = 0;
    }
    return TRUE;
}
static void init_small_int_cache(void) {
    InitOnceExecuteOnce(&s_int_cache_once, init_small_int_cache_cb, NULL, NULL);
}
#else
static pthread_once_t s_int_cache_once = PTHREAD_ONCE_INIT;
static void init_small_int_cache_impl(void) {
    for (int i = 0; i < SMALL_INT_RANGE; i++) {
        int val = SMALL_INT_MIN + i;
        int n = snprintf(s_int_bufs[i], sizeof(s_int_bufs[i]), "%d", val);
        s_int_cache[i].data    = s_int_bufs[i]; /* static storage */
        s_int_cache[i].len     = (uint64_t)n;
        s_int_cache[i].is_heap = 0;
    }
}
static void init_small_int_cache(void) {
    pthread_once(&s_int_cache_once, init_small_int_cache_impl);
}
#endif

MN_EXPORT MnString __mn_str_from_int(int64_t value) {
    if (value >= SMALL_INT_MIN && value <= SMALL_INT_MAX) {
        init_small_int_cache();
        return s_int_cache[(int)(value - SMALL_INT_MIN)];
    }
    char buf[32];
    int n = snprintf(buf, sizeof(buf), "%lld", (long long)value);
    return __mn_str_from_parts(buf, (int64_t)n);
}

MN_EXPORT MnString __mn_str_from_float(double value) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%g", value);
    return __mn_str_from_parts(buf, (int64_t)n);
}

/* Strings carry no terminator, so numbers are read from a copy. Every byte
 * counts: leading zeros or spaces can push the digits, and trailing digits
 * the exponent, arbitrarily far. Short text stays on the stack. */
#define MN_NUMBER_TEXT 128

static char *mn_number_text(MnString s, char *small) {
    int64_t n = s.len > 0 ? s.len : 0;
    char *out = n < MN_NUMBER_TEXT ? small : (char *)__mn_alloc(n + 1);
    if (n > 0) memcpy(out, mn_untag(s.data), (size_t)n);
    out[n] = '\0';
    return out;
}

MN_EXPORT int64_t __mn_str_to_int(MnString s) {
    char small[MN_NUMBER_TEXT];
    char *text = mn_number_text(s, small);
    const char *digits = text;
    int base = 10;
    /* Handle 0x, 0b, 0o prefixes */
    if (text[0] == '0') {
        if (text[1] == 'x' || text[1] == 'X') base = 16;
        if (text[1] == 'b' || text[1] == 'B') base = 2;
        if (text[1] == 'o' || text[1] == 'O') base = 8;
        if (base == 2 || base == 8) digits = text + 2;
    }
    int64_t value = strtoll(digits, NULL, base);
    if (text != small) __mn_free(text);
    return value;
}

MN_EXPORT double __mn_str_to_float(MnString s) {
    char small[MN_NUMBER_TEXT];
    char *text = mn_number_text(s, small);
    double value = strtod(text, NULL);
    if (text != small) __mn_free(text);
    return value;
}

/* v5.8.3 Wb.1: __mn_str_free takes decomposed (data, len_with_heap_bit)
 * instead of MnString by value. Win64 ABI passes 16-byte structs by
 * hidden pointer in %rcx, but LLVM lowers IR-level `{ptr, i64}`
 * aggregate args by decomposing into two registers — same shape as
 * SysV. The mismatch made every drop-glue free crash on Windows.
 * Decomposed args match what LLVM's aggregate lowering produces on
 * both ABIs (rdi+rsi on SysV, rcx+rdx on Win64). The internal-C-caller
 * convenience is preserved via the static `mn_str_free_value` helper
 * (forward-declared earlier in this file). */
MN_EXPORT void __mn_str_free(const char *data, int64_t len_with_heap_bit) {
    if (data && (len_with_heap_bit & MN_STR_HEAP_BIT)) {
        mn_str_release_data(data);
    }
}

/* Take one more share of a string. Decomposed like __mn_str_free; static
 * strings are ignored. The caller keeps using the same two words. */
MN_EXPORT void __mn_str_retain(const char *data, int64_t len_with_heap_bit) {
    if (data && (len_with_heap_bit & MN_STR_HEAP_BIT)) {
        mn_str_retain_data(data);
    }
}

MN_EXPORT void __mn_str_clear_matching_owners(const char *data, MnString **slots) {
    if (!data || !slots) return;
    for (MnString **it = slots; *it; ++it) {
        MnString *slot = *it;
        if (slot->data == data) {
            slot->data = NULL;
            slot->len = 0;
            slot->is_heap = 0;
        }
    }
}

MN_EXPORT void __mn_str_print(MnString s) {
    if (s.len > 0) {
        fwrite(s.data, 1, (size_t)s.len, stdout);
    }
}

MN_EXPORT void __mn_str_println(MnString s) {
    __mn_str_print(s);
    fputc('\n', stdout);
}

MN_EXPORT void __mn_str_eprintln(MnString s) {
    if (s.len > 0) {
        fwrite(mn_untag(s.data), 1, (size_t)s.len, stderr);
    }
    fputc('\n', stderr);
}

MN_EXPORT void __mn_str_eprint(MnString s) {
    if (s.len > 0) {
        fwrite(mn_untag(s.data), 1, (size_t)s.len, stderr);
    }
}

MN_EXPORT int64_t __mn_str_ord(MnString s) {
    if (s.len <= 0) return -1;
    return (int64_t)(unsigned char)mn_untag(s.data)[0];
}

MN_EXPORT MnString __mn_str_chr(int64_t code) {
    /* v5.43.0 Da.2: extend range from 0..127 to 0..255. Mapanare
     * strings are byte arrays (per the file-header note), not UTF-8;
     * the original 0..127 bound was defensive code that confused the
     * two. This unblocks binary protocol implementation in pure
     * Mapanare (Da.2 frame encoding builds the on-the-wire byte
     * stream from u32 BE length-prefix + u8 version + u8 msg_type
     * etc., all of which routinely produce bytes >= 128). The
     * pre-existing latent bug in stdlib/net/websocket.mn (where
     * `str(byte0)` is decimal stringification of a header byte
     * rather than byte-string emission) is structurally adjacent
     * but tracked separately as a v5.44+ candidate; v5.43.0 fixes
     * the runtime primitive that any pure-Mapanare binary protocol
     * needs, and Da.2 uses __mn_str_chr correctly via __mn_str_from_parts
     * under the covers. */
    if (code < 0 || code > 255) {
        return __mn_str_empty();
    }
    /* __mn_str_from_cstr would walk to the NUL terminator and
     * truncate when code == 0. Use __mn_str_from_parts with an
     * explicit length so the byte 0x00 is preserved. */
    char buf[1] = { (char)code };
    return __mn_str_from_parts(buf, 1);
}

MN_EXPORT MnString __mn_str_join(MnString sep, MnList *parts) {
    if (parts->len == 0) return __mn_str_empty();

    /* Calculate total length. */
    const char *sep_data = mn_untag(sep.data);
    int64_t total = 0;
    for (int64_t i = 0; i < parts->len; i++) {
        MnString *s = (MnString *)(parts->data + i * parts->elem_size);
        total += s->len;
    }
    total += sep.len * (parts->len - 1);

    char *buf = mn_str_alloc(total + 1);
    int64_t pos = 0;
    for (int64_t i = 0; i < parts->len; i++) {
        if (i > 0 && sep.len > 0) {
            memcpy(buf + pos, sep_data, (size_t)sep.len);
            pos += sep.len;
        }
        MnString *s = (MnString *)(parts->data + i * parts->elem_size);
        if (s->len > 0) {
            memcpy(buf + pos, mn_untag(s->data), (size_t)s->len);
            pos += s->len;
        }
    }
    buf[total] = '\0';

    MnString r;
    r.data = buf;
    r.len = (uint64_t)total;
    r.is_heap = 1;
    return r;
}

/* -----------------------------------------------------------------------
 * MnList — Copy-On-Write (COW) Implementation
 *
 * Layout: the refcount is stored in a header BEFORE the data pointer.
 *   Allocation: [8 bytes refcount][element data...]
 *   list.data points to element data (after the header).
 *   Refcount is at ((int64_t *)list.data)[-1].
 *
 * This keeps MnList at 32 bytes {data, len, cap, elem_size} — no layout change.
 * Clone is O(1): copy header, increment refcount.
 * Mutation (push/set/pop) detaches if refcount > 1: allocate new buffer, copy.
 * ----------------------------------------------------------------------- */

#define MN_LIST_INITIAL_CAP 8
#define MN_LIST_HEADER_SIZE 16  /* [magic: i64][refcount: i64] */
#define MN_COW_MAGIC ((int64_t)0x434F574C495354LL)  /* "COWLIST" in ASCII */

/* Owned lists are opt-in and keep MnList's ABI unchanged. Raw lists retain
 * their original 16-byte header and semantics. The tag prevents interpreting
 * a legacy allocation as an owned header. Empty owned lists keep a buffer so
 * clear/pop never lose the element policy. */
#define MN_LIST_OWNED 2
/* MnElementOps.field_count when fields is NULL: the callbacks only adjust
 * reference counts, so an append may share a published prefix. */
#define MN_OPS_SHARED_PREFIX 1
typedef struct MnOwnedListHeader {
    /* A string buffer may have several live, immutable prefix views.
     * Keep magic/refs immediately before the aligned element storage. */
    int64_t initialized;
    _Alignas(max_align_t) MnElementOps ops;
    int64_t magic;
    int64_t refs;
} MnOwnedListHeader;

static MnOwnedListHeader *mn_owned_header(const MnList *list) {
    return ((MnOwnedListHeader *)list->data) - 1;
}

static void mn_owned_element_copy(const MnElementOps *ops, void *dest,
                                  const void *source, int64_t elem_size) {
    if (!ops->fields) {
        ops->copy(dest, source);
        return;
    }
    memcpy(dest, source, (size_t)elem_size);
    for (int64_t i = 0; i < ops->field_count; ++i) {
        const MnOwnedField field = ops->fields[i];
        char *dst = (char *)dest + field.offset;
        if (field.kind == 1) {
            MnString value;
            memcpy(&value, dst, sizeof(value));
            value = __mn_str_copy(value);
            memcpy(dst, &value, sizeof(value));
        } else if (field.kind == 2) {
            MnList value;
            memcpy(&value, dst, sizeof(value));
            value = __mn_list_clone(&value);
            memcpy(dst, &value, sizeof(value));
        } else if (field.kind == 3) {
            MnMap *value;
            memcpy(&value, dst, sizeof(value));
            __mn_map_retain(value);
        }
    }
}

static void mn_owned_element_drop(const MnElementOps *ops, void *value) {
    if (!ops->fields) {
        ops->drop(value);
        return;
    }
    for (int64_t i = 0; i < ops->field_count; ++i) {
        const MnOwnedField field = ops->fields[i];
        char *at = (char *)value + field.offset;
        if (field.kind == 1) {
            MnString str;
            memcpy(&str, at, sizeof(str));
            mn_str_free_value(str);
        } else if (field.kind == 2) {
            MnList list;
            memcpy(&list, at, sizeof(list));
            __mn_list_free(&list);
        } else if (field.kind == 3) {
            MnMap *map;
            memcpy(&map, at, sizeof(map));
            __mn_map_free_deep(map);
        }
    }
}

static char *mn_owned_alloc(int64_t cap, int64_t elem_size, MnElementOps ops) {
    int64_t bytes = mn_checked_add(sizeof(MnOwnedListHeader), mn_checked_mul(cap, elem_size));
    MnOwnedListHeader *header = __mn_alloc(bytes);
    header->initialized = 0;
    header->ops = ops;
    if (ops.fields) {
        int64_t field_bytes = mn_checked_mul(ops.field_count, (int64_t)sizeof(MnOwnedField));
        MnOwnedField *copied = __mn_alloc(field_bytes);
        memcpy(copied, ops.fields, (size_t)field_bytes);
        header->ops.fields = copied;
    }
    header->magic = MN_COW_MAGIC;
    header->refs = 1;
#ifdef MN_PROFILE_MEM
    atomic_fetch_add_explicit(&mn_listbuf_count, 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&mn_listbuf_bytes, bytes, memory_order_relaxed);
#endif
    return (char *)(header + 1);
}

static void mn_owned_release(MnList *list) {
    MnOwnedListHeader *header = mn_owned_header(list);
    if (mn_refs_drop(&header->refs)) {
        /* The last handle need not be the longest view. */
        for (int64_t i = 0; i < header->initialized; ++i)
            mn_owned_element_drop(&header->ops, list->data + i * list->elem_size);
        if (header->ops.fields) __mn_free((void *)header->ops.fields);
        __mn_free(header);
    }
}

static void mn_owned_detach(MnList *list) {
    MnOwnedListHeader *header = mn_owned_header(list);
    if (__atomic_load_n(&header->refs, __ATOMIC_ACQUIRE) == 1) {
        /* A longer view may already have been released. */
        for (int64_t i = list->len; i < header->initialized; ++i)
            mn_owned_element_drop(&header->ops, list->data + i * list->elem_size);
        header->initialized = list->len;
        return;
    }
    MnList copy = *list;
    copy.data = mn_owned_alloc(list->cap, list->elem_size, header->ops);
    for (int64_t i = 0; i < list->len; ++i)
        mn_owned_element_copy(&header->ops, copy.data + i * list->elem_size,
                              list->data + i * list->elem_size, list->elem_size);
    mn_owned_header(&copy)->initialized = copy.len;
    /* Keep the original reference alive until every source element is copied. */
    mn_owned_release(list);
    *list = copy;
}

static void mn_owned_string_copy(void *dest, const void *source);

static void mn_owned_write(MnList *list, int64_t index, const void *value, int append) {
    MnElementOps ops = mn_owned_header(list)->ops;
    /* The input may point inside this buffer. Copy before detach, grow, or drop. */
    _Alignas(max_align_t) char local[256];
    void *copy = list->elem_size <= (int64_t)sizeof(local) ? local : __mn_alloc(list->elem_size);
    mn_owned_element_copy(&ops, copy, value, list->elem_size);
    /* Returning a growing List<String> by value (e.g. the compiler's
     * output lines) must not copy the entire prefix on every append.
     * Reserve only the first unused slot. Published prefixes never change.
     * A competing append to the same prefix detaches, as do replacements,
     * growth, and operations on the initial small buffer. Only policies
     * marked MN_OPS_SHARED_PREFIX may defer drops this way. */
    int64_t expected = list->len;
    if (append && !ops.fields && ops.field_count == MN_OPS_SHARED_PREFIX &&
        list->len >= MN_LIST_INITIAL_CAP && list->len < list->cap &&
        __atomic_compare_exchange_n(&mn_owned_header(list)->initialized, &expected,
                                    list->len + 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        memcpy(list->data + index * list->elem_size, copy, (size_t)list->elem_size);
        ++list->len;
        if (copy != local) __mn_free(copy);
        return;
    }
    mn_owned_detach(list);
    ops = mn_owned_header(list)->ops;
    if (append && list->len == list->cap) {
        int64_t cap = mn_checked_mul(list->cap, 2);
        int64_t bytes = mn_checked_add(sizeof(MnOwnedListHeader), mn_checked_mul(cap, list->elem_size));
        MnOwnedListHeader *header = __mn_realloc(mn_owned_header(list), bytes);
        list->data = (char *)(header + 1);
        list->cap = cap;
    }
    char *dest = list->data + index * list->elem_size;
    if (!append) mn_owned_element_drop(&ops, dest);
    memcpy(dest, copy, (size_t)list->elem_size); /* transfer the temporary */
    if (copy != local) __mn_free(copy);
    if (append) mn_owned_header(list)->initialized = ++list->len;
}

MN_EXPORT MnList __mn_list_new_owned(int64_t elem_size, const MnElementOps *ops) {
    if (elem_size <= 0 || !ops ||
        ((!ops->copy || !ops->drop) && (!ops->fields || ops->field_count <= 0))) {
        fprintf(stderr, "mapanare: owned list requires a size and copy/drop operations\n");
        abort();
    }
    MnList list = {mn_owned_alloc(MN_LIST_INITIAL_CAP, elem_size, *ops),
                   0, MN_LIST_INITIAL_CAP, elem_size, MN_LIST_OWNED};
    return list;
}

MN_EXPORT MnList __mn_list_struct_new_owned(int64_t elem_size,
                                           const MnOwnedField *fields,
                                           int64_t field_count) {
    if (!fields || field_count <= 0) {
        fprintf(stderr, "mapanare: owned struct list requires fields\n");
        abort();
    }
    const MnElementOps ops = {NULL, NULL, fields, field_count};
    return __mn_list_new_owned(elem_size, &ops);
}

static void mn_owned_string_copy(void *dest, const void *source) {
    MnString value;
    memcpy(&value, source, sizeof(value));
    value = __mn_str_copy(value);
    memcpy(dest, &value, sizeof(value));
}

static void mn_owned_string_drop(void *value) {
    MnString str;
    memcpy(&str, value, sizeof(str));
    mn_str_free_value(str);
}

MN_EXPORT MnList __mn_list_str_new_owned(void) {
    const MnElementOps ops = {
        .copy = mn_owned_string_copy,
        .drop = mn_owned_string_drop,
        .fields = NULL,
        .field_count = MN_OPS_SHARED_PREFIX,
    };
    return __mn_list_new_owned(sizeof(MnString), &ops);
}

/* Nested lists: copy retains the inner buffer (COW), drop releases it.
 * The inner buffer carries its own element policy, so destruction cascades
 * correctly for List<List<String>> and similar shapes. */
static void mn_owned_list_copy(void *dest, const void *source) {
    MnList inner;
    memcpy(&inner, source, sizeof(inner));
    MnList copied = __mn_list_clone(&inner);
    memcpy(dest, &copied, sizeof(copied));
}

static void mn_owned_list_drop(void *value) {
    MnList inner;
    memcpy(&inner, value, sizeof(inner));
    __mn_list_free(&inner);
}

MN_EXPORT MnList __mn_list_list_new_owned(void) {
    const MnElementOps ops = {
        .copy = mn_owned_list_copy,
        .drop = mn_owned_list_drop,
        .fields = NULL,
        .field_count = MN_OPS_SHARED_PREFIX,
    };
    return __mn_list_new_owned(sizeof(MnList), &ops);
}

/* Element policies shared by compiled code and the runtime, so that lists
 * built on either side can be concatenated. */
MN_EXPORT const MnElementOps __mn_string_element_ops = {
    mn_owned_string_copy, mn_owned_string_drop, NULL, MN_OPS_SHARED_PREFIX};
MN_EXPORT const MnElementOps __mn_list_element_ops = {
    mn_owned_list_copy, mn_owned_list_drop, NULL, MN_OPS_SHARED_PREFIX};

/* Access the refcount for a list's data buffer */
static int64_t *mn_list_rc(MnList *list) {
    if (!list->data || !list->managed) return NULL;
    int64_t *header = ((int64_t *)list->data) - 2;
    if (header[0] != MN_COW_MAGIC) return NULL;  /* corrupted — don't touch */
    return &header[1];
}

/* Check if the buffer has a valid COW magic header.
 * Uses the `managed` field instead of probing memory with write(2). */
static int mn_list_has_magic(MnList *list) {
    return list->managed && list->data != NULL;
}

/* Allocate a new COW buffer: [magic][refcount=1][cap * elem_size] */
static char *mn_list_alloc_buf(int64_t cap, int64_t elem_size) {
    int64_t data_bytes = mn_checked_mul(cap, elem_size);
#ifdef MN_PROFILE_MEM
    atomic_fetch_add_explicit(&mn_listbuf_count, 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&mn_listbuf_bytes, (int64_t)(MN_LIST_HEADER_SIZE + data_bytes), memory_order_relaxed);
#endif
    char *raw = (char *)__mn_alloc(mn_checked_add(MN_LIST_HEADER_SIZE, data_bytes));
    int64_t *header = (int64_t *)raw;
    header[0] = MN_COW_MAGIC;  /* magic */
    header[1] = 1;             /* refcount = 1 */
    return raw + MN_LIST_HEADER_SIZE;  /* data pointer past the header */
}

static int mn_list_is_managed(MnList *list);
static _Atomic int64_t cow_shares = 0;
static _Atomic int64_t cow_fallbacks = 0;
static _Atomic int64_t cow_detaches = 0;
/* Statistics only, so losing a count to another thread is fine. */
#define MN_COUNT(n) atomic_store_explicit( \
    &(n), atomic_load_explicit(&(n), memory_order_relaxed) + 1, memory_order_relaxed)

/* Detach: if refcount > 1, allocate a private copy of the data.
 * Also handles lists that were zero-initialized (data == NULL). */
static void mn_list_detach(MnList *list) {
    if (!list->data) {
        /* Zero-initialized list — allocate a fresh buffer */
        int64_t cap = list->cap > 0 ? list->cap : MN_LIST_INITIAL_CAP;
        list->data = mn_list_alloc_buf(cap, list->elem_size > 0 ? list->elem_size : 8);
        list->cap = cap;
        list->managed = 1;
        return;
    }
    if (!mn_list_is_managed(list)) return;  /* unmanaged buffer — nothing to detach */
    int64_t *rc = mn_list_rc(list);
    if (!rc) return;  /* corrupted magic — treat as sole owner */
    if (__atomic_load_n(rc, __ATOMIC_ACQUIRE) <= 1) return;  /* sole owner, no detach needed */
    MN_COUNT(cow_detaches);
    /* Shared: make a private copy. Keep our reference until it is made, or
     * another thread could free the buffer, or change it as its last owner. */
    int64_t cap = list->cap > 0 ? list->cap : MN_LIST_INITIAL_CAP;
    char *new_data = mn_list_alloc_buf(cap, list->elem_size);
    if (list->len > 0) {
        memcpy(new_data, list->data, (size_t)(list->len * list->elem_size));
    }
    if (mn_refs_drop(rc)) __mn_free(list->data - MN_LIST_HEADER_SIZE);
    list->data = new_data;
    list->cap = cap;
}

MN_EXPORT MnList __mn_list_new(int64_t elem_size) {
    MnList list;
    list.elem_size = elem_size;
    list.len = 0;
    list.cap = 0;
    list.data = NULL;  /* Lazy allocation: first push allocates */
    list.managed = 0;  /* No COW header until first allocation */
    return list;
}

/* A borrowed list can use an external, byte-aligned buffer. */
static inline int64_t mn_sort_key(const char *input, size_t i) {
    int64_t key;
    memcpy(&key, input + i * sizeof(key), sizeof(key));
    return key;
}

/* Offsets from the minimum preserve signed ordering, including across zero.
 * Only use this path if both the count and the largest offset fit in 32 bits.
 * The two 32-bit buffers share one allocation for the 64-bit result. */
static void mn_radix_offsets(char *out, const char *input, size_t count,
                             int64_t base, uint32_t span) {
    unsigned passes = 1;
    for (uint32_t rest = span >> 8; rest; rest >>= 8) ++passes;
    uint32_t hist[4][256] = {{0}};
    uint32_t *low = (uint32_t *)out;
    uint32_t *high = low + count;
    /* Choose the first buffer so the final scatter always ends in low. */
    uint32_t *src = (passes & 1) ? high : low;
    uint32_t *dst = (passes & 1) ? low : high;
    for (size_t i = 0; i < count; ++i) {
        uint32_t key = (uint32_t)(mn_sort_key(input, i) - base);
        src[i] = key;
        ++hist[0][key & 255];
        ++hist[1][(key >> 8) & 255];
        ++hist[2][(key >> 16) & 255];
        ++hist[3][key >> 24];
    }
    for (unsigned pass = 0; pass < passes; ++pass) {
        uint32_t *positions = hist[pass];
        uint32_t start = 0;
        for (size_t k = 0; k < 256; ++k) {
            uint32_t frequency = positions[k];
            positions[k] = start;
            start += frequency;
        }
        unsigned shift = pass * 8;
        for (size_t i = 0; i < count; ++i) {
            uint32_t key = src[i];
            dst[positions[(key >> shift) & 255]++] = key;
        }
        uint32_t *swap = src;
        src = dst;
        dst = swap;
    }
    /* Widen backwards so writes never cover unread offsets. */
    for (size_t i = count; i-- > 0;) {
        int64_t value = base + (int64_t)low[i];
        memcpy(out + i * sizeof(value), &value, sizeof(value));
    }
}

static void mn_radix_sort_ints(int64_t *data, const char *input, size_t count) {
    const size_t bytes = count * sizeof(*data);
    size_t first = 1;
    while (first < count && mn_sort_key(input, first - 1) <= mn_sort_key(input, first))
        ++first;
    if (first == count || count <= 32) {
        memcpy(data, input, bytes);
        /* Keep the ordered prefix and avoid allocating a second buffer. */
        for (size_t i = first; i < count; ++i) {
            int64_t key = data[i];
            size_t j = i;
            while (j && data[j - 1] > key) {
                data[j] = data[j - 1];
                --j;
            }
            data[j] = key;
        }
        return;
    }

    const int64_t initial = mn_sort_key(input, 0);
    int64_t base = initial, top = initial;
    uint64_t varying = 0;
    for (size_t i = 1; i < count; ++i) {
        int64_t key = mn_sort_key(input, i);
        varying |= (uint64_t)key ^ (uint64_t)initial;
        if (key < base) base = key;
        if (key > top) top = key;
    }
    /* Unsigned subtraction handles even the entire INT64_MIN..INT64_MAX span.
     * For small arrays a single histogram per pass costs less to initialize. */
    uint64_t span = (uint64_t)top - (uint64_t)base;
    if (count >= 256 && count <= UINT32_MAX && span <= UINT32_MAX) {
        mn_radix_offsets((char *)data, input, count, base, (uint32_t)span);
        return;
    }

    /* Read directly from the borrowed list on the first pass. An odd
     * number of varying digits starts and finishes in the result. */
    unsigned passes = 0;
    for (unsigned shift = 0; shift < 64; shift += 8)
        if ((varying >> shift) & 255) ++passes;
    int64_t *scratch = passes > 1 ? (int64_t *)__mn_alloc((int64_t)bytes) : NULL;
    int64_t *dst = (passes & 1) ? data : scratch;
    const char *src = input;
    for (unsigned shift = 0; shift < 64; shift += 8) {
        if (((varying >> shift) & 255) == 0) continue;
        const unsigned flip = shift == 56 ? 128 : 0;
        size_t positions[256] = {0};
        for (size_t i = 0; i < count; ++i) {
            unsigned digit = ((uint64_t)mn_sort_key(src, i) >> shift) & 255;
            ++positions[digit ^ flip];
        }
        size_t start = 0;
        for (size_t k = 0; k < 256; ++k) {
            size_t frequency = positions[k];
            positions[k] = start;
            start += frequency;
        }
        /* Forward scatter preserves the order of previously sorted digits. */
        for (size_t i = 0; i < count; ++i) {
            int64_t key = mn_sort_key(src, i);
            unsigned digit = ((uint64_t)key >> shift) & 255;
            dst[positions[digit ^ flip]++] = key;
        }
        src = (const char *)dst;
        dst = dst == data ? scratch : data;
    }
    __mn_free(scratch);
}

MN_EXPORT MnList __mn_sort_ints(const MnList *values) {
    MnList sorted = __mn_list_new(sizeof(int64_t));
    if (!values || !values->data || values->elem_size != sizeof(int64_t) ||
        values->len <= 0 || values->len > values->cap ||
        (uint64_t)values->len > (SIZE_MAX - MN_LIST_HEADER_SIZE) / sizeof(int64_t) ||
        values->len > (INT64_MAX - MN_LIST_HEADER_SIZE) / (int64_t)sizeof(int64_t))
        return sorted;

    sorted.len = sorted.cap = values->len;
    sorted.data = mn_list_alloc_buf(sorted.cap, sorted.elem_size);
    sorted.managed = 1;
    size_t count = (size_t)sorted.len;
    mn_radix_sort_ints((int64_t *)sorted.data, values->data, count);
    return sorted;
}

static void mn_list_grow(MnList *list) {
#ifdef MN_PROFILE_MEM
    atomic_fetch_add_explicit(&mn_grow_count, 1, memory_order_relaxed);
#endif
    int64_t new_cap = list->cap > 0 ? list->cap * 2 : MN_LIST_INITIAL_CAP;
    int64_t new_bytes = mn_checked_mul(new_cap, list->elem_size);
    char *old_data = list->data;
    int old_managed = list->managed;

    /* E7-L2 (v4.151.0): realloc for value-type lists (elem_size <= 8).
     * Post-Sh.2 (v4.131.0) ownership-transfer guarantees mean value-type
     * elements have no pointer aliasing concern on grow.  mn_list_detach
     * is called before grow, so refcount is always 1 here.  realloc lets
     * the allocator extend in-place when possible, saving a memcpy.
     * Pointer-element lists (elem_size > 8, e.g. String/struct) keep the
     * original fresh-alloc + memcpy + free path. */
    if (old_managed && list->elem_size <= 8 && old_data) {
        char *base = old_data - MN_LIST_HEADER_SIZE;
        char *new_base = (char *)__mn_realloc(base,
            mn_checked_add(MN_LIST_HEADER_SIZE, new_bytes));
        list->data = new_base + MN_LIST_HEADER_SIZE;
        list->cap = new_cap;
        return;
    }

    /* Fresh-alloc path: struct copies may share the same data pointer
     * (bitwise copy without refcount).  realloc would free the old
     * pointer, invalidating the alias.  New + memcpy is safe: if sole
     * owner we free old; if shared the alias keeps valid data. */
    char *new_data = mn_list_alloc_buf(new_cap, list->elem_size);
    if (old_data && list->len > 0) {
        memcpy(new_data, old_data, (size_t)(list->len * list->elem_size));
    }
    list->data = new_data;
    list->managed = 1;
    list->cap = new_cap;
    /* Free the old buffer if we're the sole owner. */
    if (old_data && old_managed) {
        int64_t *rc = ((int64_t *)old_data) - 2;
        if (rc[0] == MN_COW_MAGIC) {
            if (mn_refs_drop(&rc[1])) __mn_free(((char *)old_data) - MN_LIST_HEADER_SIZE);
        }
    }
}

MN_EXPORT void __mn_list_push(MnList *list, const void *elem_ptr) {
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_write(list, list->len, elem_ptr, 1);
        return;
    }
    /* E7-L3 (v4.151.0): fast path — valid sole-owner list with capacity.
     * The common case in a hot loop: data is non-NULL, len < cap, managed
     * buffer with refcount 1 (sole owner after prior detach or fresh alloc).
     * Skip validation, COW detach, and grow. */
    if (__builtin_expect(list->data != NULL && list->len < list->cap
                         && list->elem_size > 0, 1)) {
        /* Inline sole-owner check: if managed and shared, fall to slow path */
        if (list->managed) {
            int64_t *hdr = ((int64_t *)list->data) - 2;
            if (hdr[0] == MN_COW_MAGIC
                && __atomic_load_n(&hdr[1], __ATOMIC_ACQUIRE) > 1) {
                goto slow_path;
            }
        }
        memcpy(list->data + list->len * list->elem_size,
               elem_ptr, (size_t)list->elem_size);
        list->len++;
        return;
    }

slow_path:
    /* Full validation + first-push init + COW detach + grow */
    if (!list->data || list->cap <= 0 || list->elem_size <= 0
        || list->elem_size > 65536 || list->cap > 100000000
        || list->len < 0 || list->len > list->cap) {
        if (list->data) {
            fprintf(stderr, "FATAL: __mn_list_push received corrupted list "
                    "(data=%p len=%lld cap=%lld esz=%lld)\n",
                    (void *)list->data, (long long)list->len,
                    (long long)list->cap, (long long)list->elem_size);
            abort();
        }
        /* Ge.1r (v5.1.1): when elem_size is invalid, use 256 as a safe upper
         * bound instead of 8.  LLVM -O2 can propagate zeroinitializer through
         * struct fields when promoting allocas to SSA, zeroing the elem_size
         * of lists inside large value-typed structs (LowerState, MIRModule).
         * The old fallback of 8 caused 80-byte (16+8*8) buffer allocations
         * that were too small for struct-typed list elements, producing heap
         * overreads in register_mir_struct.  256 accommodates any Mapanare
         * struct without wasting memory (initial alloc = 16+8*256 = 2064). */
        if (list->elem_size <= 0 || list->elem_size > 65536) list->elem_size = 256;
        list->data = mn_list_alloc_buf(MN_LIST_INITIAL_CAP, list->elem_size);
        list->cap = MN_LIST_INITIAL_CAP;
        list->len = 0;
        list->managed = 1;
    } else {
        mn_list_detach(list);  /* COW: ensure sole ownership */
    }
    if (list->len >= list->cap) {
        /* Growing moves the buffer, and the element can live inside it
         * (`xs.push(xs[0])`), so copy it out first. */
        const char *src = (const char *)elem_ptr;
        size_t size = (size_t)list->elem_size;
        if (src >= list->data && src < list->data + list->cap * list->elem_size) {
            char *held = __mn_alloc(list->elem_size);
            memcpy(held, src, size);
            mn_list_grow(list);
            memcpy(list->data + list->len * list->elem_size, held, size);
            __mn_free(held);
            list->len++;
            return;
        }
        mn_list_grow(list);
    }
    memcpy(list->data + list->len * list->elem_size,
           elem_ptr, (size_t)list->elem_size);
    list->len++;
}

/* Append to a list whose element type the compiler knows. An empty literal
 * stays unallocated until its first append, which also gives the buffer its
 * element size and ownership policy (ops is NULL for plain elements). */
MN_EXPORT void __mn_list_push_typed(MnList *list, const void *elem_ptr,
                                    int64_t elem_size, const MnElementOps *ops) {
    if (!list->data) {
        if (ops) {
            *list = __mn_list_new_owned(elem_size, ops);
        } else {
            *list = __mn_list_new(elem_size);
        }
    } else if (list->elem_size != elem_size) {
        fprintf(stderr, "mapanare: list element size mismatch (%lld, expected %lld)\n",
                (long long)list->elem_size, (long long)elem_size);
        abort();
    }
    __mn_list_push(list, elem_ptr);
}

/* Make a list the sole owner of its buffer before an in-place write. */
MN_EXPORT void __mn_list_detach(MnList *list) {
    if (!list->data) return;
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_detach(list);
    } else {
        mn_list_detach(list);
    }
}

/* Reference-counted boxes for Option and enum payloads. Each box records how
 * to drop its contents, so releasing one needs no static payload type. */
typedef struct MnBoxHeader {
    int64_t refs;
    void (*drop)(void *);
    _Alignas(16) char payload[];
} MnBoxHeader;

static MnBoxHeader *mn_box_header(void *payload) {
    return (MnBoxHeader *)((char *)payload - offsetof(MnBoxHeader, payload));
}

MN_EXPORT void *__mn_box_new(int64_t size, void (*drop)(void *)) {
    MnBoxHeader *box = __mn_alloc(
        mn_checked_add(size, (int64_t)offsetof(MnBoxHeader, payload)));
    box->refs = 1;
    box->drop = drop;
    return box->payload;
}

MN_EXPORT void __mn_box_retain(void *payload) {
    if (payload) mn_refs_add(&mn_box_header(payload)->refs);
}

MN_EXPORT void __mn_box_release(void *payload) {
    if (!payload) return;
    MnBoxHeader *box = mn_box_header(payload);
    if (!mn_refs_drop(&box->refs)) return;
    if (box->drop) box->drop(payload);
    __mn_free(box);
}

/* v4.31.0: the old ``__mn_list_oob_buf`` 4KB thread-local
 * zero-buffer workaround was removed. It papered over a Python
 * lowerer bug where ``break`` inside ``if`` inside ``for`` was
 * silently dropped, letting loops walk past ``list->len`` and
 * read stale memory. That bug was fixed in v4.14.0
 * (``tests/llvm/test_break_nested.py::test_break_in_if_in_for``
 * is the regression gate), but the workaround and its comment
 * survived two cleanup passes — Mamba flagged it in the v4.26.0
 * panel.
 *
 * v4.32.0: when v4.31.0 removed the workaround, __mn_list_get
 * began returning NULL on OOB — but the Python emitter at
 * ``emit_llvm_text.py:3101-3108`` unconditionally dereferences
 * the returned pointer. Viper V2 (arc-end panel) flagged this
 * as a segfault window: any program path that used to silently
 * read zeros now segfaults at a non-deterministic location.
 * The fix is to abort loudly AT THE RUNTIME CALL SITE — a
 * predictable crash with a diagnostic message, instead of a
 * pointer-deref segfault in emitted code. Silent zero reads
 * were a bug; NULL-deref segfaults were a worse bug; abort()
 * with a clear message is the right answer. */
MN_EXPORT void *__mn_list_get(MnList *list, int64_t i) {
    if (i < 0 || i >= list->len) {
        fprintf(stderr,
                "mapanare: list index %ld out of bounds (len=%ld)\n",
                (long)i, (long)list->len);
        abort();
    }
    void *result = list->data + i * list->elem_size;
    return result;
}

MN_EXPORT void __mn_list_set(MnList *list, int64_t i, const void *elem_ptr) {
    if (i < 0 || i >= list->len) {
        fprintf(stderr,
                "mapanare: list index %ld out of bounds (len=%ld)\n",
                (long)i, (long)list->len);
        abort();
    }
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_write(list, i, elem_ptr, 0);
        return;
    }
    mn_list_detach(list);  /* COW: ensure sole ownership */
    /* `xs[0] = xs[0]` hands in the slot itself. */
    memmove(list->data + i * list->elem_size,
            elem_ptr, (size_t)list->elem_size);
}

MN_EXPORT void __mn_debug_i64(int64_t val) {
    fprintf(stderr, "[DEBUG] i64=%ld\n", (long)val);
}

MN_EXPORT void __mn_debug_str(MnString s) {
    if (s.data && s.len > 0) {
        fprintf(stderr, "[DEBUG] str='%.*s' len=%ld\n", (int)s.len, mn_untag(s.data), (long)s.len);
    } else {
        fprintf(stderr, "[DEBUG] str=<empty> len=%ld data=%p\n", (long)s.len, (void*)s.data);
    }
}

MN_EXPORT void __mn_debug_list(MnList list) {
    fprintf(stderr, "[DEBUG] list data=%p len=%ld cap=%ld esz=%ld\n",
            (void*)list.data, (long)list.len, (long)list.cap, (long)list.elem_size);
}

/* Auto-vectorized reductions. Each helper returns the first unprocessed
 * index. A rejected span leaves every output untouched so the existing
 * loop executes with its original bounds checks and ownership semantics. */
static int mn_vector_span(int64_t i, int64_t end, uint64_t len) {
    return i >= 0 && end >= i && end - i >= 32 && (uint64_t)end <= len;
}

MN_EXPORT int64_t __mn_vec_sum_u8(const MnString *s, int64_t i, int64_t end, int64_t *acc) {
    if (!s->data || !mn_vector_span(i, end, s->len)) return i;
    const uint8_t *p = (const uint8_t *)s->data;
    uint64_t sum = (uint64_t)*acc;
#if MN_PACKED_SSE2
    __m128i lanes = _mm_setzero_si128();
    for (; end - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(p + i));
        lanes = _mm_add_epi64(lanes, _mm_sad_epu8(v, _mm_setzero_si128()));
    }
    uint64_t pair[2];
    _mm_storeu_si128((__m128i *)pair, lanes);
    sum += pair[0] + pair[1];
#endif
    for (; i < end; ++i) sum += p[i];
    memcpy(acc, &sum, sizeof(sum));
    return end;
}

MN_EXPORT int64_t __mn_vec_sum_i64(const MnList *xs, int64_t i, int64_t end, int64_t *acc) {
    if (!xs->data || xs->elem_size != 8 || xs->len < 0 ||
        !mn_vector_span(i, end, (uint64_t)xs->len)) return i;
    const char *p = xs->data;
    uint64_t sum = (uint64_t)*acc;
#if MN_PACKED_SSE2
    __m128i lanes = _mm_setzero_si128();
    for (; end - i >= 2; i += 2)
        lanes = _mm_add_epi64(lanes, _mm_loadu_si128((const __m128i *)(p + i * 8)));
    uint64_t pair[2];
    _mm_storeu_si128((__m128i *)pair, lanes);
    sum += pair[0] + pair[1];
#endif
    for (; i < end; ++i) {
        uint64_t value;
        memcpy(&value, p + i * 8, sizeof(value));
        sum += value;
    }
    memcpy(acc, &sum, sizeof(sum));
    return end;
}

MN_EXPORT int64_t __mn_vec_hist_u8(const MnString *s, int64_t i, int64_t end, MnList *bins) {
    if (!s->data || !mn_vector_span(i, end, s->len) || end - i < 1024 ||
        bins->len < 256 || bins->elem_size != 8 || bins->managed != 1) return i;
    int64_t *rc = mn_list_rc(bins);
    if (!rc || __atomic_load_n(rc, __ATOMIC_ACQUIRE) != 1) return i;

    /* Independent tables break dependencies on repeated bytes. Fold
     * adjacent bins in parallel, preserving the user's initial counts. */
    const uint8_t *p = (const uint8_t *)s->data;
    uint64_t local[4][256] = {{0}};
    for (; end - i >= 4; i += 4) {
        ++local[0][p[i]];
        ++local[1][p[i + 1]];
        ++local[2][p[i + 2]];
        ++local[3][p[i + 3]];
    }
    for (; i < end; ++i) ++local[0][p[i]];
#if MN_PACKED_SSE2
    for (int j = 0; j < 256; j += 2) {
        __m128i *dst = (__m128i *)(bins->data + j * 8);
        __m128i total = _mm_loadu_si128(dst);
        for (int k = 0; k < 4; ++k)
            total = _mm_add_epi64(total, _mm_loadu_si128((const __m128i *)&local[k][j]));
        _mm_storeu_si128(dst, total);
    }
#else
    for (int j = 0; j < 256; ++j) {
        uint64_t total;
        memcpy(&total, bins->data + j * 8, sizeof(total));
        for (int k = 0; k < 4; ++k) total += local[k][j];
        memcpy(bins->data + j * 8, &total, sizeof(total));
    }
#endif
    return end;
}

/* Reject overlapping storage, including a borrowed subspan of the output.
 * Subtract addresses in increasing order rather than forming an end pointer
 * for a malformed length. */
static int mn_search_input(const MnList *xs, int64_t count, const MnList *out, int64_t end) {
    if (!xs || !xs->data || xs->elem_size != 8 || count > xs->len ||
        (uint64_t)count > SIZE_MAX / 8) return 0;
    uintptr_t src = (uintptr_t)xs->data, dst = (uintptr_t)out->data;
    return src < dst ? dst - src >= (size_t)count * 8 : src - dst >= (size_t)end * 8;
}

/* Run independent signed searches at the same depth together. Reproduce
 * every source midpoint, including for unsorted keys. Unlike the packed
 * library this loop has no sorted-input precondition. Leave a scalar tail
 * so that any observable final index and loop temporaries are preserved. */
MN_EXPORT int64_t __mn_vec_lower_bounds_i64(const MnList *keys, const MnList *queries, MnList *out,
                                            int64_t n, int64_t offset, int64_t end) {
    enum { LANES = 32 };
    if (end <= LANES || n <= 0 || offset < 0 || offset > INT64_MAX - end ||
        (uint64_t)end > SIZE_MAX / 8 || !out || !out->data || out->len < end ||
        out->elem_size != 8 || out->managed != 1 ||
        !mn_search_input(keys, n, out, end) ||
        !mn_search_input(queries, offset + end, out, end)) return 0;
    int64_t *rc = mn_list_rc(out);
    if (!rc || __atomic_load_n(rc, __ATOMIC_ACQUIRE) != 1) return 0;

    int64_t i = 0;
    for (; end - i > LANES; i += LANES) {
        size_t lo[LANES] = {0}, width[LANES];
        int64_t target[LANES];
        memcpy(target, queries->data + (size_t)(offset + i) * 8, sizeof(target));
        for (size_t j = 0; j < LANES; ++j) width[j] = (size_t)n;
        /* The shortest remaining span is floor((span-1)/2). Once
         * it hits zero, the longest remaining span is at most one. */
        for (size_t span = (size_t)n; span; span = (span - 1) / 2) {
            for (size_t j = 0; j < LANES; ++j) {
                size_t half = width[j] / 2;
                int64_t key;
                memcpy(&key, keys->data + (lo[j] + half) * 8, 8);
                size_t right = (size_t)(key < target[j]);
                lo[j] += (half + 1) & ((size_t)0 - right);
                width[j] = (width[j] - right) / 2;
#if defined(__GNUC__) || defined(__clang__)
                if (n >= 32768 && span >= 32)
                    __builtin_prefetch(keys->data + (lo[j] + width[j] / 2) * 8, 0, 1);
#endif
            }
        }
        for (size_t j = 0; j < LANES; ++j) {
            int64_t result = (int64_t)lo[j];
            if (width[j]) {
                int64_t key;
                memcpy(&key, keys->data + lo[j] * 8, 8);
                result += key < target[j];
            }
            memcpy(out->data + ((size_t)i + j) * 8, &result, 8);
        }
    }
    return i;
}

/* Complete an ordinary signed merge pass or image loop only when direct
 * writes have the same effect as list stores. Leave shared COW buffers,
 * owned element types and invalid spans to the scalar code. */
static int mn_kernel_output(MnList *dst, int64_t count) {
    if (!dst || !dst->data || ((uintptr_t)dst->data & 7) ||
        dst->elem_size != 8 || dst->managed != 1 ||
        count <= 0 || count > dst->len || (uint64_t)count > SIZE_MAX / 8) return 0;
    int64_t *rc = mn_list_rc(dst);
    return rc && __atomic_load_n(rc, __ATOMIC_ACQUIRE) == 1;
}

#if MN_BLUR_AVX2
/* Only bypass the comparisons after proving every adjacent pair ordered.
 * Comparing just the run endpoints is wrong on unsorted inputs. Copy as
 * we check. If any comparison fails the full merge rewrites this prefix. */
__attribute__((target("avx2")))
static int mn_ordered_i64_avx2(const int64_t *src, int64_t *dst, size_t n) {
    size_t i = 1;
    dst[0] = src[0];
    for (; n - i >= 4; i += 4) {
        __m256i prior = _mm256_loadu_si256((const __m256i *)(src + i - 1));
        __m256i next = _mm256_loadu_si256((const __m256i *)(src + i));
        if (_mm256_movemask_epi8(_mm256_cmpgt_epi64(prior, next))) return 0;
        _mm256_storeu_si256((__m256i *)(dst + i), next);
    }
    for (; i < n; ++i) {
        if (src[i-1] > src[i]) return 0;
        dst[i] = src[i];
    }
    return 1;
}
#endif

/* Stable merge, taking the left head on ties. Neither input run has to
 * be sorted: preserve the comparison sequence of the original loop. */
static inline void mn_merge_pair(const int64_t *src, int64_t *dst, size_t left,
                                 size_t n, size_t i, size_t j) {
    size_t pos = i + j - left;
    while (i < left && j < n) {
        int64_t a = src[i], b = src[j];
        int take = a <= b;
        dst[pos++] = take ? a : b;
        i += take;
        j += !take;
    }
    memcpy(dst + pos, src + (i < left ? i : j), (n - pos) * 8);
}

MN_EXPORT int64_t __mn_vec_merge_i64(const MnList *src, MnList *dst,
                                     int64_t count, int64_t width) {
    if (count <= 0 || width <= 0 || width > (INT64_MAX - count) / 2 ||
        !mn_kernel_output(dst, count) || !mn_search_input(src, count, dst, count) ||
        ((uintptr_t)src->data & 7)) return 0;

    const size_t n = (size_t)count;
    const size_t w = (size_t)(width < count ? width : count);
    const int64_t *in = (const int64_t *)src->data;
    int64_t *out = (int64_t *)dst->data;
#if MN_BLUR_AVX2
    if (n >= 64 && __builtin_cpu_supports("avx2") && mn_ordered_i64_avx2(in, out, n)) {
        return count;
    }
#endif
    if (w == 1) {
        size_t i = 0;
        for (; n - i >= 2; i += 2) {
            int64_t a = in[i], b = in[i+1];
            out[i] = a <= b ? a : b;
            out[i+1] = a <= b ? b : a;
        }
        if (i < n) out[i] = in[i];
    } else {
        size_t base = 0;
        const size_t span = 2*w;
        /* Interleave two independent pairs to overlap dependent loads. Once
         * either pair runs out of one side, finish them separately. */
        for (; n - base >= 2*span; base += 2*span) {
            const int64_t *a = in + base, *b = a + span;
            int64_t *x = out + base, *y = x + span;
            size_t i = 0, j = w, u = 0, v = w, k = 0;
            while (i < w && j < span && u < w && v < span) {
                int64_t ai = a[i], aj = a[j], bu = b[u], bv = b[v];
                x[k] = ai <= aj ? ai : aj;
                y[k] = bu <= bv ? bu : bv;
                i += ai <= aj;
                j += ai > aj;
                u += bu <= bv;
                v += bu > bv;
                ++k;
            }
            mn_merge_pair(a, x, w, span, i, j);
            mn_merge_pair(b, y, w, span, u, v);
        }
        for (; base < n; base += span) {
            size_t count_here = n - base < span ? n - base : span;
            if (count_here <= w) memcpy(out + base, in + base, count_here * 8);
            else mn_merge_pair(in + base, out + base, w, count_here, 0, w);
        }
    }
    return count;
}

static inline int64_t mn_blur_i64_pixel(const uint8_t *p, size_t w) {
    unsigned sum = 0;
    for (size_t row = 0; row < 3; ++row)
        sum += p[row*w] + p[row*w+1] + p[row*w+2];
    return sum / 9;
}

#if MN_BLUR_AVX2
/* Reuse the packed filter's exact division and widen each group of four
 * result bytes into the ordinary List<Int> slots. The border belongs to
 * the caller, so neither read nor fill it as part of the destination. */
__attribute__((target("avx2")))
static void mn_blur_i64_avx2(const uint8_t *src, int64_t *dst, size_t w, size_t h) {
    /* Large output images can evict the entire input from cache. Use
     * streaming stores where a complete aligned vector fits. */
    const int stream = w * h >= 262144;
    for (size_t y = 1; y < h - 1; ++y) {
        const uint8_t *input = src + (y-1)*w;
        int64_t *output = dst + y*w;
        size_t x = 1;
        for (; x < w-1 && ((uintptr_t)(output+x) & 31); ++x)
            output[x] = mn_blur_i64_pixel(input + x - 1, w);
        for (; w - 1 - x >= 32; x += 32) {
            const uint8_t *p = input + x - 1;
            uint8_t row[32];
            mn_blur_store(row, mn_blur_horizontal(p), mn_blur_horizontal(p+w),
                          mn_blur_horizontal(p+2*w));
            for (size_t j = 0; j < 32; j += 4) {
                int32_t bytes;
                memcpy(&bytes, row + j, 4);
                __m256i lanes = _mm256_cvtepu8_epi64(_mm_cvtsi32_si128(bytes));
                __m256i *q = (__m256i *)(output + x + j);
                if (stream) _mm256_stream_si256(q, lanes);
                else _mm256_store_si256(q, lanes);
            }
        }
        for (; x < w - 1; ++x) output[x] = mn_blur_i64_pixel(input + x - 1, w);
    }
    if (stream) _mm_sfence();
}
#endif

MN_EXPORT int64_t __mn_vec_blur_i64(const MnString *file, MnList *pixels, int64_t w,
                                    int64_t h, int64_t byte_offset) {
    if (!file || !file->data || w < 3 || h < 3 || byte_offset < 0 ||
        w > (INT64_MAX - byte_offset) / h || (uint64_t)(byte_offset + w*h) > SIZE_MAX ||
        (uint64_t)(byte_offset + w*h) > file->len || !mn_kernel_output(pixels, w*h))
        return 1;
    const uint8_t *src = (const uint8_t *)file->data + byte_offset;
    int64_t *dst = (int64_t *)pixels->data;
    uintptr_t a = (uintptr_t)src, b = (uintptr_t)dst;
    size_t count = (size_t)(w*h);
    if (a < b ? b - a < count : a - b < count * 8) return 1;
#if MN_BLUR_AVX2
    if (w >= 34 && __builtin_cpu_supports("avx2")) {
        mn_blur_i64_avx2(src, dst, (size_t)w, (size_t)h);
        return h - 1;
    }
#endif
    for (int64_t y = 1; y < h - 1; ++y)
        for (int64_t x = 1; x < w - 1; ++x)
            dst[y*w + x] = mn_blur_i64_pixel(src + (y-1)*w + x - 1, (size_t)w);
    return h - 1;
}

MN_EXPORT int64_t __mn_list_len(MnList *list) {
    return list->len;
}

MN_EXPORT int64_t __mn_list_pop(MnList *list, void *out_ptr) {
    if (list->len <= 0) return -1;
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_detach(list);
        mn_owned_header(list)->initialized = --list->len;
        char *last = list->data + list->len * list->elem_size;
        memcpy(out_ptr, last, (size_t)list->elem_size);
        memset(last, 0, (size_t)list->elem_size);
        return 0;
    }
    mn_list_detach(list);  /* COW */
    list->len--;
    memcpy(out_ptr, list->data + list->len * list->elem_size,
           (size_t)list->elem_size);
    return 0;
}

MN_EXPORT void __mn_list_clear(MnList *list) {
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_detach(list);
        MnElementOps ops = mn_owned_header(list)->ops;
        for (int64_t i = 0; i < list->len; ++i)
            mn_owned_element_drop(&ops, list->data + i * list->elem_size);
        mn_owned_header(list)->initialized = 0;
        list->len = 0;
        return;
    }
    mn_list_detach(list);  /* COW */
    list->len = 0;
}

MN_EXPORT void __mn_list_free(MnList *list) {
    if (list->managed == MN_LIST_OWNED) {
        mn_owned_release(list);
        list->data = NULL;
        list->len = list->cap = list->managed = 0;
        return;
    }
    if (list->data && list->managed) {
        int64_t *rc = mn_list_rc(list);
        if (rc && mn_refs_drop(rc)) __mn_free(((char *)list->data) - MN_LIST_HEADER_SIZE);
        list->data = NULL;
    }
    list->len = 0;
    list->cap = 0;
    list->managed = 0;
}

/* Unvisited branches leave zeroed slots. Their storage dies with the frame,
 * so do not write back empty descriptors or call into the allocator for them.
 * Release live owners in exactly the same order as individual drops. */
MN_EXPORT void __mn_drop_many_lists(MnList *slots, int64_t count) {
    if (!slots) return;
    for (int64_t i = 0; i < count; ++i) {
        if (slots[i].data) __mn_list_free(&slots[i]);
    }
}

/* Check if a list looks like it was properly allocated with a COW header */
static int mn_list_is_managed(MnList *list) {
    if (!list->data) return 0;
    /* The magic number check is the ONLY way to know if data[-16..-8] is valid.
     * Without it, reading data[-8] on a non-COW buffer is undefined behavior. */
    return mn_list_has_magic(list);
}

MN_EXPORT void __mn_cow_stats(void) {
    fprintf(stderr, "[COW] shares=%ld fallbacks=%ld detaches=%ld\n",
            (long)cow_shares, (long)cow_fallbacks, (long)cow_detaches);
}

/* Retain one share of a list buffer (NULL/unmanaged-safe). Both the COW
 * header refcount and the owned-list header refcount are covered. */
MN_EXPORT void __mn_list_retain(MnList *list) {
    if (!list || !list->data) return;
    if (list->managed == MN_LIST_OWNED) {
        mn_refs_add(&mn_owned_header(list)->refs);
        return;
    }
    int64_t *rc = mn_list_rc(list);
    if (rc) mn_refs_add(rc);
}

MN_EXPORT MnList __mn_list_clone(MnList *src) {
    if (src->managed == MN_LIST_OWNED) {
        MnList copy = *src;
        mn_refs_add(&mn_owned_header(src)->refs);
        return copy;
    }
#ifdef MN_PROFILE_MEM
    atomic_fetch_add_explicit(&mn_clone_count, 1, memory_order_relaxed);
#endif
    /* If the buffer is a managed COW buffer, share it (O(1)).
     * Otherwise, just copy the header (no allocation). */
    MnList dst;
    dst.elem_size = src->elem_size;
    dst.len = src->len;

    /* Validate ALL fields before touching data. Uninitialised struct fields
     * from lambda/recursive state passing can have garbage in every field. */
    if (!src->data || src->elem_size <= 0 || src->elem_size > 65536
        || src->cap <= 0 || src->cap > INT64_MAX / src->elem_size
        || src->len < 0 || src->len > src->cap) {
        /* Garbage or empty — just copy the raw header */
        dst.cap = src->cap;
        dst.data = src->data;
        dst.managed = src->managed;
        MN_COUNT(cow_fallbacks);
        return dst;
    }
    if (mn_list_has_magic(src)) {
        int64_t *rc = mn_list_rc(src);
        int64_t rc_val = rc ? __atomic_load_n(rc, __ATOMIC_ACQUIRE) : 0;
        if (rc && rc_val > 0) {
            dst.cap = src->cap;
            dst.data = src->data;
            dst.managed = 1;
            mn_refs_add(rc);
            MN_COUNT(cow_shares);
            return dst;
        }
    }

    /* Not managed by COW — do a full memcpy clone for safety.
     * Extra size check: cap*elem_size must be reasonable (< 256MB). */
    {
        int64_t total = src->cap * src->elem_size;
        if (total <= 0 || total > 256 * 1024 * 1024) {
            /* Unreasonable size — just copy header */
            dst.cap = src->cap;
            dst.data = src->data;
            dst.managed = src->managed;
            MN_COUNT(cow_fallbacks);
            return dst;
        }
        dst.cap = src->cap;
        dst.data = mn_list_alloc_buf(dst.cap, src->elem_size);
        dst.managed = 1;
        if (src->len > 0) {
            memcpy(dst.data, src->data, (size_t)(src->len * src->elem_size));
        }
    }
    MN_COUNT(cow_fallbacks);
    return dst;
}

MN_EXPORT MnList __mn_list_deep_clone(MnList *src, const int64_t *list_offsets, int64_t num_offsets) {
    /* The owned policy already handles nested fields when the buffer detaches. */
    if (src->managed == MN_LIST_OWNED) {
        MnList copy = __mn_list_clone(src);
        mn_owned_detach(&copy);
        return copy;
    }
    MnList dst = __mn_list_clone(src);
    if (num_offsets <= 0 || list_offsets == NULL || dst.len <= 0) return dst;
    /* Detach first — we're about to modify element data (nested list headers) */
    mn_list_detach(&dst);
    /* After detaching, recursively clone any nested MnList fields
     * at the given byte offsets within each element. */
    for (int64_t i = 0; i < dst.len; i++) {
        char *elem = dst.data + i * dst.elem_size;
        for (int64_t j = 0; j < num_offsets; j++) {
            MnList *nested = (MnList *)(elem + list_offsets[j]);
            /* clear/pop can leave an empty list owning its allocated buffer.
             * Retain that buffer too: both outer copies now own a nested
             * handle, regardless of the current number of elements. */
            if (nested->data) {
                *nested = __mn_list_clone(nested);
            }
        }
    }
    return dst;
}

MN_EXPORT MnList __mn_list_concat(MnList *a, MnList *b) {
    /* An unallocated empty list has no element policy of its own yet. */
    if (!a->data) return __mn_list_clone(b);
    if (!b->data) return __mn_list_clone(a);
    if (a->managed == MN_LIST_OWNED || b->managed == MN_LIST_OWNED) {
        if (a->managed != MN_LIST_OWNED || b->managed != MN_LIST_OWNED ||
            a->elem_size != b->elem_size ||
            mn_owned_header(a)->ops.copy != mn_owned_header(b)->ops.copy ||
            mn_owned_header(a)->ops.drop != mn_owned_header(b)->ops.drop ||
            mn_owned_header(a)->ops.field_count != mn_owned_header(b)->ops.field_count ||
            (mn_owned_header(a)->ops.fields &&
             memcmp(mn_owned_header(a)->ops.fields, mn_owned_header(b)->ops.fields,
                    (size_t)mn_owned_header(a)->ops.field_count * sizeof(MnOwnedField)) != 0)) {
            fprintf(stderr, "mapanare: incompatible owned list concat policies\n");
            abort();
        }
        MnElementOps ops = mn_owned_header(a)->ops;
        MnList result = __mn_list_new_owned(a->elem_size, &ops);
        for (int64_t i = 0; i < a->len; ++i)
            __mn_list_push(&result, a->data + i * a->elem_size);
        for (int64_t i = 0; i < b->len; ++i)
            __mn_list_push(&result, b->data + i * b->elem_size);
        return result;
    }
    int64_t es = a->elem_size;
    MnList result = __mn_list_new(es);
    int64_t total = mn_checked_add(a->len, b->len);
    if (total > result.cap) {
        if (result.data == NULL) {
            /* Fresh allocation — __mn_list_new returns data=NULL */
            result.data = mn_list_alloc_buf(total, es);
            result.managed = 1;
        }
        result.cap = total;
    }
    if (a->len > 0) {
        memcpy(result.data, a->data, (size_t)(a->len * es));
    }
    if (b->len > 0) {
        memcpy(result.data + a->len * es, b->data, (size_t)(b->len * es));
    }
    result.len = total;
    return result;
}

/* -----------------------------------------------------------------------
 * Convenience: MnList of MnString
 * ----------------------------------------------------------------------- */

MN_EXPORT void __mn_list_drop(void *list) {
    __mn_list_free(list);
}

MN_EXPORT void __mn_list_free_strings(MnList *list) {
    if (!list || !list->data) return;
    if (list->managed == MN_LIST_OWNED) {
        __mn_list_free(list);
        return;
    }
    /* Free each contained MnString before freeing the list buffer. */
    for (int64_t i = 0; i < list->len; i++) {
        MnString *sp = (MnString *)(list->data + i * list->elem_size);
        mn_str_free_value(*sp);
    }
    __mn_list_free(list);
}

MN_EXPORT MnList __mn_list_str_new(void) {
    return __mn_list_new(sizeof(MnString));
}

MN_EXPORT void __mn_list_str_push(MnList *list, MnString s) {
    __mn_list_push(list, &s);
}

MN_EXPORT MnString __mn_list_str_get(MnList *list, int64_t i) {
    void *ptr = __mn_list_get(list, i);
    if (!ptr) return __mn_str_empty();
    MnString s;
    memcpy(&s, ptr, sizeof(MnString));
    return s;
}

/* -----------------------------------------------------------------------
 * File I/O — cross-platform
 * Portable stdio (fopen/fread/...) works on both Windows and POSIX.
 * Stat/access/mkdir/rmdir/realpath/opendir have per-platform branches.
 * ----------------------------------------------------------------------- */

/* Helper: MnString → null-terminated C string (caller must __mn_free) */
static char *mn_to_cstr(MnString s) {
    char *c = (char *)__mn_alloc(s.len + 1);
    memcpy(c, mn_untag(s.data), (size_t)s.len);
    c[s.len] = '\0';
    return c;
}

MN_EXPORT MnString __mn_file_read(MnString path, int64_t *ok) {
    *ok = 0;
    const char *path_data = mn_untag(path.data);
    char *cpath = (char *)__mn_alloc(path.len + 1);
    memcpy(cpath, path_data, (size_t)path.len);
    cpath[path.len] = '\0';

    FILE *f = fopen(cpath, "rb");
    __mn_free(cpath);
    if (!f) {
        return __mn_str_empty();
    }

    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);

    if (size <= 0) {
        fclose(f);
        *ok = 1;
        return __mn_str_empty();
    }

    char *buf = mn_str_alloc(size + 1);
    size_t read = fread(buf, 1, (size_t)size, f);
    fclose(f);
    buf[read] = '\0';

    MnString s;
    s.data = buf;
    s.len = (uint64_t)read;
    s.is_heap = 1;
    *ok = 1;
    return s;
}

MN_EXPORT int64_t __mn_file_write(MnString path, MnString content) {
    char *cpath = mn_to_cstr(path);
    FILE *f = fopen(cpath, "wb");
    __mn_free(cpath);
    if (!f) return -1;

    if (content.len > 0) {
        size_t written = fwrite(mn_untag(content.data), 1, (size_t)content.len, f);
        fclose(f);
        return written == (size_t)content.len ? 0 : -1;
    }
    fclose(f);
    return 0;
}

MN_EXPORT int64_t __mn_file_exists(MnString path) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    int exists = _access(cpath, 0) == 0;
#else
    int exists = access(cpath, F_OK) == 0;
#endif
    __mn_free(cpath);
    return exists ? 1 : 0;
}

MN_EXPORT int64_t __mn_file_remove(MnString path) {
    char *cpath = mn_to_cstr(path);
    int rc = remove(cpath);
    __mn_free(cpath);
    return rc == 0 ? 0 : -1;
}

MN_EXPORT int64_t __mn_file_size(MnString path) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    WIN32_FILE_ATTRIBUTE_DATA info;
    int ok = GetFileAttributesExA(cpath, GetFileExInfoStandard, &info);
    __mn_free(cpath);
    if (!ok) return -1;
    ULARGE_INTEGER sz;
    sz.LowPart = info.nFileSizeLow;
    sz.HighPart = info.nFileSizeHigh;
    return (int64_t)sz.QuadPart;
#else
    struct stat st;
    int rc = stat(cpath, &st);
    __mn_free(cpath);
    return rc == 0 ? (int64_t)st.st_size : -1;
#endif
}

MN_EXPORT int64_t __mn_file_mtime(MnString path) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    WIN32_FILE_ATTRIBUTE_DATA info;
    int ok = GetFileAttributesExA(cpath, GetFileExInfoStandard, &info);
    __mn_free(cpath);
    if (!ok) return -1;
    /* FILETIME is 100ns intervals since 1601-01-01;
     * Unix epoch 1970-01-01 is 116444736000000000 in those units. */
    ULARGE_INTEGER ull;
    ull.LowPart = info.ftLastWriteTime.dwLowDateTime;
    ull.HighPart = info.ftLastWriteTime.dwHighDateTime;
    return (int64_t)((ull.QuadPart - 116444736000000000ULL) / 10000000ULL);
#else
    struct stat st;
    int rc = stat(cpath, &st);
    __mn_free(cpath);
    return rc == 0 ? (int64_t)st.st_mtime : -1;
#endif
}

MN_EXPORT MnString __mn_realpath(MnString path) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    char resolved[MAX_PATH];
    char *rp = _fullpath(resolved, cpath, MAX_PATH);
#else
    char resolved[4096];
    char *rp = realpath(cpath, resolved);
#endif
    __mn_free(cpath);
    if (!rp) return __mn_str_empty();
    return __mn_str_from_cstr(rp);
}

MN_EXPORT int64_t __mn_dir_create(MnString path, int64_t recursive) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    int rc = _mkdir(cpath);
#else
    int rc = mkdir(cpath, 0755);
#endif
    __mn_free(cpath);
    (void)recursive; /* TODO: recursive mkdir */
    return rc == 0 ? 0 : -1;
}

MN_EXPORT int64_t __mn_dir_remove(MnString path) {
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    int rc = _rmdir(cpath);
#else
    int rc = rmdir(cpath);
#endif
    __mn_free(cpath);
    return rc == 0 ? 0 : -1;
}

/* v5.9.0 DX.4: recursive helpers for the native cache-stats / cache-clean
 * surface in mapanare/self/main.mn. Pre-v5.9.0 those subcommands shelled
 * out to ``rm -rf`` / ``find ... | wc -l`` / ``du -sh`` — POSIX-only and
 * silently broken on Windows where __mn_system invokes cmd.exe. The
 * ``-d was unexpected at this time`` error reported by Windows users at
 * v5.8.7 was cmd.exe's reaction to bash's ``[ -d ... ]`` test. These
 * three exports make the code path platform-agnostic.
 *
 * v5.23.1 Mb.4 (V.6 — 3rd cycle): add a recursion depth parameter capped
 * at MN_DIR_WALK_MAX_DEPTH (4096). Bounds the C stack against pathological
 * directory trees (cycles via symlinks, deeply nested junctions). The
 * Mapanare cache directory is rarely deeper than 5 levels in practice;
 * the cap is a defensive ceiling, not an active throttle.
 *
 * v5.23.1 Mb.5 (V.7 — 3rd cycle): on Windows, skip entries with
 * FILE_ATTRIBUTE_REPARSE_POINT (junctions / mount points / symlinks).
 * Without this skip, descending into a junction that points back into
 * the tree creates an infinite recursion loop. POSIX uses lstat() in
 * the recursive-remove path (already correct — does not follow symlinks)
 * and stat() in the count/size paths (follows symlinks but doesn't
 * recurse on non-directories). Adding lstat() to the count/size paths
 * matches Windows reparse-point skip behavior.
 */
#define MN_DIR_WALK_MAX_DEPTH 4096

static int64_t mn_dir_walk_size_(const char *cpath, int depth) {
    int64_t total = 0;
    if (depth >= MN_DIR_WALK_MAX_DEPTH) return total;
#ifdef _WIN32
    size_t plen = strlen(cpath);
    char *pattern = (char *)__mn_alloc(plen + 3);
    memcpy(pattern, cpath, plen);
    pattern[plen] = '\\';
    pattern[plen + 1] = '*';
    pattern[plen + 2] = '\0';
    WIN32_FIND_DATAA ffd;
    HANDLE h = FindFirstFileA(pattern, &ffd);
    __mn_free(pattern);
    if (h == INVALID_HANDLE_VALUE) return total;
    do {
        const char *n = ffd.cFileName;
        if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
        /* v5.23.1 Mb.5: skip junctions / symlinks / mount points. */
        if (ffd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) continue;
        size_t nlen = strlen(n);
        char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
        memcpy(child, cpath, plen);
        child[plen] = '\\';
        memcpy(child + plen + 1, n, nlen);
        child[plen + 1 + nlen] = '\0';
        if (ffd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            total += mn_dir_walk_size_(child, depth + 1);
        } else {
            ULARGE_INTEGER sz;
            sz.LowPart = ffd.nFileSizeLow;
            sz.HighPart = ffd.nFileSizeHigh;
            total += (int64_t)sz.QuadPart;
        }
        __mn_free(child);
    } while (FindNextFileA(h, &ffd));
    FindClose(h);
#else
    DIR *d = opendir(cpath);
    if (!d) return total;
    size_t plen = strlen(cpath);
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        const char *n = ent->d_name;
        if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
        size_t nlen = strlen(n);
        char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
        memcpy(child, cpath, plen);
        child[plen] = '/';
        memcpy(child + plen + 1, n, nlen);
        child[plen + 1 + nlen] = '\0';
        struct stat st;
        /* v5.23.1 Mb.5: lstat instead of stat — don't follow symlinks. */
        if (lstat(child, &st) == 0) {
            if (S_ISDIR(st.st_mode)) {
                total += mn_dir_walk_size_(child, depth + 1);
            } else if (S_ISREG(st.st_mode)) {
                total += (int64_t)st.st_size;
            }
        }
        __mn_free(child);
    }
    closedir(d);
#endif
    return total;
}

static int64_t mn_dir_walk_count_(const char *cpath, int depth) {
    int64_t count = 0;
    if (depth >= MN_DIR_WALK_MAX_DEPTH) return count;
#ifdef _WIN32
    size_t plen = strlen(cpath);
    char *pattern = (char *)__mn_alloc(plen + 3);
    memcpy(pattern, cpath, plen);
    pattern[plen] = '\\';
    pattern[plen + 1] = '*';
    pattern[plen + 2] = '\0';
    WIN32_FIND_DATAA ffd;
    HANDLE h = FindFirstFileA(pattern, &ffd);
    __mn_free(pattern);
    if (h == INVALID_HANDLE_VALUE) return count;
    do {
        const char *n = ffd.cFileName;
        if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
        /* v5.23.1 Mb.5: skip junctions / symlinks / mount points. */
        if (ffd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) continue;
        size_t nlen = strlen(n);
        char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
        memcpy(child, cpath, plen);
        child[plen] = '\\';
        memcpy(child + plen + 1, n, nlen);
        child[plen + 1 + nlen] = '\0';
        if (ffd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            count += mn_dir_walk_count_(child, depth + 1);
        } else {
            count += 1;
        }
        __mn_free(child);
    } while (FindNextFileA(h, &ffd));
    FindClose(h);
#else
    DIR *d = opendir(cpath);
    if (!d) return count;
    size_t plen = strlen(cpath);
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        const char *n = ent->d_name;
        if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
        size_t nlen = strlen(n);
        char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
        memcpy(child, cpath, plen);
        child[plen] = '/';
        memcpy(child + plen + 1, n, nlen);
        child[plen + 1 + nlen] = '\0';
        struct stat st;
        /* v5.23.1 Mb.5: lstat instead of stat — don't follow symlinks. */
        if (lstat(child, &st) == 0) {
            if (S_ISDIR(st.st_mode)) {
                count += mn_dir_walk_count_(child, depth + 1);
            } else if (S_ISREG(st.st_mode)) {
                count += 1;
            }
        }
        __mn_free(child);
    }
    closedir(d);
#endif
    return count;
}

static int mn_dir_remove_recursive_(const char *cpath, int depth) {
    if (depth >= MN_DIR_WALK_MAX_DEPTH) return -1;
#ifdef _WIN32
    size_t plen = strlen(cpath);
    char *pattern = (char *)__mn_alloc(plen + 3);
    memcpy(pattern, cpath, plen);
    pattern[plen] = '\\';
    pattern[plen + 1] = '*';
    pattern[plen + 2] = '\0';
    WIN32_FIND_DATAA ffd;
    HANDLE h = FindFirstFileA(pattern, &ffd);
    __mn_free(pattern);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            const char *n = ffd.cFileName;
            if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
            /* v5.23.1 Mb.5: skip junctions / symlinks / mount points. */
            if (ffd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) continue;
            size_t nlen = strlen(n);
            char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
            memcpy(child, cpath, plen);
            child[plen] = '\\';
            memcpy(child + plen + 1, n, nlen);
            child[plen + 1 + nlen] = '\0';
            if (ffd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                mn_dir_remove_recursive_(child, depth + 1);
            } else {
                remove(child);
            }
            __mn_free(child);
        } while (FindNextFileA(h, &ffd));
        FindClose(h);
    }
    return _rmdir(cpath);
#else
    DIR *d = opendir(cpath);
    if (d) {
        size_t plen = strlen(cpath);
        struct dirent *ent;
        while ((ent = readdir(d)) != NULL) {
            const char *n = ent->d_name;
            if (n[0] == '.' && (n[1] == '\0' || (n[1] == '.' && n[2] == '\0'))) continue;
            size_t nlen = strlen(n);
            char *child = (char *)__mn_alloc(plen + 1 + nlen + 1);
            memcpy(child, cpath, plen);
            child[plen] = '/';
            memcpy(child + plen + 1, n, nlen);
            child[plen + 1 + nlen] = '\0';
            struct stat st;
            if (lstat(child, &st) == 0) {
                if (S_ISDIR(st.st_mode)) {
                    mn_dir_remove_recursive_(child, depth + 1);
                } else {
                    remove(child);
                }
            }
            __mn_free(child);
        }
        closedir(d);
    }
    return rmdir(cpath);
#endif
}

MN_EXPORT int64_t __mn_dir_remove_recursive(MnString path) {
    char *cpath = mn_to_cstr(path);
    int rc = mn_dir_remove_recursive_(cpath, 0);
    __mn_free(cpath);
    return rc == 0 ? 0 : -1;
}

MN_EXPORT int64_t __mn_dir_count_files(MnString path) {
    char *cpath = mn_to_cstr(path);
    int64_t r = mn_dir_walk_count_(cpath, 0);
    __mn_free(cpath);
    return r;
}

MN_EXPORT int64_t __mn_dir_total_size(MnString path) {
    char *cpath = mn_to_cstr(path);
    int64_t r = mn_dir_walk_size_(cpath, 0);
    __mn_free(cpath);
    return r;
}

/* v5.9.0 DX.4: dev-null redirect string for use in __mn_system command
 * concatenation. cmd.exe rejects ``2>/dev/null`` with "The system cannot
 * find the path specified" — every existing ``2>/dev/null`` in main.mn
 * pre-v5.9.0 was a latent Windows breakage. */
MN_EXPORT MnString __mn_dev_null_redirect(void) {
#ifdef _WIN32
    return __mn_str_from_cstr(" 2>NUL");
#else
    return __mn_str_from_cstr(" 2>/dev/null");
#endif
}

/* v5.9.0 DX.3: platform-portable temp path for capturing clang stderr.
 * The ``run`` / ``build`` / ``test`` / ``compile`` paths in main.mn used
 * to swallow clang stderr via ``2>/dev/null``; on a clang failure the
 * user got bare ``error: clang failed`` with no diagnostic. The new
 * surface redirects to this path and reprints contents on non-zero
 * exit. ``/tmp`` doesn't exist on Windows, so resolve %TEMP% there. */
MN_EXPORT MnString __mn_clang_err_path(void) {
    MnString name = {"mnc_clang_err.txt", 17, 0};
    return __mn_temp_path(name);
}

/* v5.50.x: platform-portable temp path for compile/run/build/test
 * artifacts (.ll / .o / output binaries). Pre-fix main.mn hardcoded
 * "/tmp/mnc_*.ll" everywhere; ``/tmp`` doesn't exist on Windows so
 * post-v5.49.0 (when the v5.49.0 Wn.* find_clang ABI bug was unblocked)
 * the next surface to fail was clang complaining "no such file or
 * directory: '/tmp/mnc_run.ll'". The Windows publish.yml ``build-cli``
 * smoke at line 604 is the falsifiability anchor.
 *
 * Returns a process-specific path on Linux/macOS and Windows
 * (mirroring __mn_clang_err_path). The ``name`` arg is the
 * leaf filename (e.g. ``"mnc_run.ll"``); caller is responsible for
 * not embedding path separators. Result lives in a per-call thread-
 * unsafe static buffer — caller must use immediately and not stash. */
typedef struct MnCompilerTempPath {
    char *path;
    struct MnCompilerTempPath *next;
} MnCompilerTempPath;

static MnCompilerTempPath *mn_compiler_temp_paths = NULL;

static void mn_remove_compiler_temp_paths(void) {
    while (mn_compiler_temp_paths) {
        MnCompilerTempPath *entry = mn_compiler_temp_paths;
        mn_compiler_temp_paths = entry->next;
        remove(entry->path);
        free(entry->path);
        free(entry);
    }
}

/* Like the driver temp-path API itself, registration is single-threaded. */
static void mn_register_compiler_temp_path(const char *path) {
    static int registered = 0;
    if (!registered) {
        if (atexit(mn_remove_compiler_temp_paths) != 0) return;
        registered = 1;
    }
    for (MnCompilerTempPath *p = mn_compiler_temp_paths; p; p = p->next)
        if (strcmp(p->path, path) == 0) return;
    MnCompilerTempPath *entry = malloc(sizeof(*entry));
    if (!entry) return;
    entry->path = malloc(strlen(path) + 1);
    if (!entry->path) { free(entry); return; }
    strcpy(entry->path, path);
    entry->next = mn_compiler_temp_paths;
    mn_compiler_temp_paths = entry;
}

MN_EXPORT MnString __mn_temp_path(MnString name) {
    static char buf[2048];
    char *cname = mn_to_cstr(name);
#ifdef _WIN32
    const char *t = getenv("TEMP");
    if (!t || !*t) t = getenv("TMP");
    if (!t || !*t) t = "C:\\Windows\\Temp";
    snprintf(buf, sizeof(buf), "%s\\mnc-%lu-%s", t, (unsigned long)GetCurrentProcessId(), cname);
#else
    snprintf(buf, sizeof(buf), "/tmp/mnc-%ld-%s", (long)getpid(), cname);
#endif
    __mn_free(cname);
    mn_register_compiler_temp_path(buf);
    return __mn_str_from_cstr(buf);
}

/* v5.10.0 Win.1b.D: directory containing the running binary. find_clang()
 * in main.mn uses this to prefer a bundled LLVM toolchain at
 * `<exe_dir>/llvm/clang(.exe)` over PATH clang. Returns an empty string
 * if the lookup fails — the caller falls through to PATH. Result is
 * cached after the first call (deterministic per process). */
MN_EXPORT MnString __mn_executable_dir(void) {
    static char path[4096];
    static int initialized = 0;
    if (initialized) return __mn_str_from_cstr(path);
    initialized = 1;

#ifdef _WIN32
    DWORD n = GetModuleFileNameA(NULL, path, sizeof(path));
    if (n == 0 || n >= sizeof(path)) {
        path[0] = '\0';
        return __mn_str_empty();
    }
#elif defined(__APPLE__)
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0) {
        path[0] = '\0';
        return __mn_str_empty();
    }
    /* The installer puts a link on PATH. Follow it, as /proc/self/exe does. */
    char real[PATH_MAX];
    if (realpath(path, real) && strlen(real) < sizeof(path)) strcpy(path, real);
#else
    ssize_t n = readlink("/proc/self/exe", path, sizeof(path) - 1);
    if (n <= 0) {
        path[0] = '\0';
        return __mn_str_empty();
    }
    path[n] = '\0';
#endif

    /* Strip the trailing basename to get the directory. */
    char *slash = strrchr(path, '/');
#ifdef _WIN32
    char *bslash = strrchr(path, '\\');
    if (bslash > slash) slash = bslash;
#endif
    if (slash) *slash = '\0';
    return __mn_str_from_cstr(path);
}

MN_EXPORT int64_t __mn_file_rename(MnString old_path, MnString new_path) {
    char *cold = mn_to_cstr(old_path);
    char *cnew = mn_to_cstr(new_path);
    int rc = rename(cold, cnew);
    __mn_free(cold);
    __mn_free(cnew);
    return rc == 0 ? 0 : -1;
}

/* Build object cache. The hash selects a slot; the complete key is compared
 * before a hit, so hash collisions cannot return a different program. A
 * per-slot mkdir lock protects readers and writers. Contention, unwritable
 * caches and interrupted writers degrade to a normal compile, never a hit.
 * Kept in core so the native Windows compiler needs no crypto/Python library. */
static int mn_build_cache_mkdir(const char *path) {
#ifdef _WIN32
    return _mkdir(path);
#else
    return mkdir(path, 0755);
#endif
}

static void mn_build_cache_unlock(const char *path) {
#ifdef _WIN32
    _rmdir(path);
#else
    rmdir(path);
#endif
}

static void mn_build_cache_paths(MnString key, char *base, char *lock) {
    uint64_t hash = UINT64_C(14695981039346656037);
    for (uint64_t i = 0; i < key.len; ++i) {
        hash ^= (unsigned char)key.data[i];
        hash *= UINT64_C(1099511628211);
    }
    snprintf(base, 96, ".mnc_cache/objects/%016llx", (unsigned long long)hash);
    snprintf(lock, 104, "%s.lock", base);
}

static int mn_build_cache_copy(const char *src, const char *dst) {
    FILE *in = fopen(src, "rb");
    if (!in) return 0;
    FILE *out = fopen(dst, "wb");
    if (!out) { fclose(in); return 0; }
    char buf[16384];
    size_t count;
    int ok = 1;
    while ((count = fread(buf, 1, sizeof(buf), in)) != 0) {
        if (fwrite(buf, 1, count, out) != count) { ok = 0; break; }
    }
    if (ferror(in)) ok = 0;
    if (fclose(in) != 0) ok = 0;
    if (fclose(out) != 0) ok = 0;
    if (!ok) remove(dst);
    return ok;
}

MN_EXPORT MnString __mn_tool_identity(MnString program) {
#ifndef __linux__
    (void)program;
    return __mn_str_empty();
#else
    char *name = mn_to_cstr(program);
    char candidate[4096], real[PATH_MAX], text[PATH_MAX + 96];
    int64_t written = 0;
    /* A name with a slash is a path; PATH has the directories of others. */
    const char *dirs = strchr(name, '/') ? "" : getenv("PATH");
    while (dirs && !written) {
        const char *end = strchr(dirs, ':');
        int size = (int)(end ? (size_t)(end - dirs) : strlen(dirs));
        int n = snprintf(candidate, sizeof(candidate), "%.*s%s%s", size, dirs,
                         size ? "/" : "", name);
        struct stat info;
        if (n > 0 && n < (int)sizeof(candidate) && access(candidate, X_OK) == 0 &&
            realpath(candidate, real) && stat(real, &info) == 0 && S_ISREG(info.st_mode)) {
            char magic[4] = {0};
            FILE *file = fopen(real, "rb");
            size_t got = file ? fread(magic, 1, 4, file) : 0;
            if (file) fclose(file);
            if (got != 4 || memcmp(magic, "\177ELF", 4) != 0) break;
            written = snprintf(text, sizeof(text), "%s\n%lld %lld.%09ld %lld\n", real,
                               (long long)info.st_size, (long long)info.st_mtim.tv_sec,
                               info.st_mtim.tv_nsec, (long long)info.st_ino);
        }
        dirs = end ? end + 1 : NULL;
    }
    __mn_free(name);
    return written > 0 ? __mn_str_from_parts(text, written) : __mn_str_empty();
#endif
}

MN_EXPORT int64_t __mn_build_cache_lookup(MnString key, MnString output) {
    char base[96], lock[104], meta[104], object[104];
    mn_build_cache_paths(key, base, lock);
    if (mn_build_cache_mkdir(lock) != 0) return 0;
    snprintf(meta, sizeof(meta), "%s.key", base);
    snprintf(object, sizeof(object), "%s.o", base);
    FILE *file = fopen(meta, "rb");
    int matches = file != NULL;
    uint64_t offset = 0;
    char buf[16384];
    while (matches && offset < key.len) {
        size_t n = (size_t)(key.len - offset);
        if (n > sizeof(buf)) n = sizeof(buf);
        if (fread(buf, 1, n, file) != n || memcmp(buf, key.data + offset, n) != 0)
            matches = 0;
        offset += n;
    }
    if (file) {
        if (fgetc(file) != EOF || ferror(file)) matches = 0;
        fclose(file);
    }
    int hit = 0;
    if (matches) {
        char *dst = mn_to_cstr(output);
        hit = mn_build_cache_copy(object, dst);
        __mn_free(dst);
    }
    mn_build_cache_unlock(lock);
    return hit;
}

MN_EXPORT int64_t __mn_build_cache_store(MnString key, MnString object_path) {
    mn_build_cache_mkdir(".mnc_cache");
    mn_build_cache_mkdir(".mnc_cache/objects");
    char base[96], lock[104], meta[104], object[104];
    mn_build_cache_paths(key, base, lock);
    if (mn_build_cache_mkdir(lock) != 0) return 0;
    snprintf(meta, sizeof(meta), "%s.key", base);
    snprintf(object, sizeof(object), "%s.o", base);
    /* Invalidate first. Publish the exact key only after the object is closed. */
    remove(meta);
    char *src = mn_to_cstr(object_path);
    int ok = mn_build_cache_copy(src, object);
    __mn_free(src);
    if (ok) {
        FILE *file = fopen(meta, "wb");
        if (!file) ok = 0;
        else {
            if (fwrite(key.data, 1, (size_t)key.len, file) != key.len) ok = 0;
            if (fclose(file) != 0) ok = 0;
        }
    }
    if (!ok) { remove(meta); remove(object); }
    mn_build_cache_unlock(lock);
    return ok;
}

MN_EXPORT int64_t __mn_file_copy(MnString src, MnString dst) {
    char *csrc = mn_to_cstr(src);
    char *cdst = mn_to_cstr(dst);
    FILE *fin = fopen(csrc, "rb");
    __mn_free(csrc);
    if (!fin) { __mn_free(cdst); return -1; }
    FILE *fout = fopen(cdst, "wb");
    __mn_free(cdst);
    if (!fout) { fclose(fin); return -1; }
    char buf[8192];
    size_t n;
    int err = 0;
    while ((n = fread(buf, 1, sizeof(buf), fin)) > 0) {
        size_t w = fwrite(buf, 1, n, fout);
        if (w < n) { err = 1; break; }
    }
    fclose(fin);
    fclose(fout);
    return err ? -1 : 0;
}

MN_EXPORT MnString __mn_tmpfile_path(void) {
#ifdef _WIN32
    /* GetTempPathA writes up to MAX_PATH bytes including NUL. Append a 13-byte
     * suffix; allocate enough room so gcc's -Wformat-truncation is satisfied. */
    char tmpdir[MAX_PATH];
    DWORD n = GetTempPathA(MAX_PATH, tmpdir);
    if (n == 0 || n > MAX_PATH) return __mn_str_from_cstr("mn_tmp_XXXXXX");
    char full[MAX_PATH + 16];
    snprintf(full, sizeof(full), "%smn_tmp_XXXXXX", tmpdir);
    return __mn_str_from_cstr(full);
#else
    return __mn_str_from_cstr("/tmp/mn_tmp_XXXXXX");
#endif
}

MN_EXPORT MnString __mn_read_line(void) {
    /* v4.34.0: use getline(3) on POSIX for arbitrarily long lines instead
     * of the old 4KB fgets buffer that silently truncated long input. */
#if defined(_POSIX_C_SOURCE) || defined(__linux__) || defined(__APPLE__)
    char *line = NULL;
    size_t cap = 0;
    ssize_t n = getline(&line, &cap, stdin);
    if (n < 0) { free(line); return __mn_str_empty(); }
    /* Strip trailing newline/carriage-return */
    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) n--;
    line[n] = '\0';
    MnString result = __mn_str_from_cstr(line);
    free(line);
    return result;
#else
    /* Windows fallback: loop fgets until we read a full line */
    size_t cap = 4096, len = 0;
    char *buf = (char *)malloc(cap);
    if (!buf) return __mn_str_empty();
    while (fgets(buf + len, (int)(cap - len), stdin)) {
        len += strlen(buf + len);
        if (len > 0 && buf[len - 1] == '\n') break;
        cap *= 2;
        char *tmp = (char *)realloc(buf, cap);
        if (!tmp) break;
        buf = tmp;
    }
    if (len == 0) { free(buf); return __mn_str_empty(); }
    if (len > 0 && buf[len - 1] == '\n') buf[--len] = '\0';
    if (len > 0 && buf[len - 1] == '\r') buf[--len] = '\0';
    MnString result = __mn_str_from_cstr(buf);
    free(buf);
    return result;
#endif
}

MN_EXPORT int64_t __mn_file_append(MnString path, MnString content) {
    char *cpath = mn_to_cstr(path);
    FILE *f = fopen(cpath, "ab");
    __mn_free(cpath);
    if (!f) return -1;
    if (content.len > 0) {
        size_t written = fwrite(mn_untag(content.data), 1, (size_t)content.len, f);
        fclose(f);
        return written == (size_t)content.len ? 0 : -1;
    }
    fclose(f);
    return 0;
}

MN_EXPORT MnList __mn_dir_list_strings(MnString path) {
    MnList list = __mn_list_str_new_owned();
    char *cpath = mn_to_cstr(path);
#ifdef _WIN32
    /* Append "\*" for FindFirstFile glob */
    size_t plen = strlen(cpath);
    char *pattern = (char *)__mn_alloc(plen + 3);
    memcpy(pattern, cpath, plen);
    pattern[plen] = '\\';
    pattern[plen + 1] = '*';
    pattern[plen + 2] = '\0';
    __mn_free(cpath);

    WIN32_FIND_DATAA ffd;
    HANDLE h = FindFirstFileA(pattern, &ffd);
    __mn_free(pattern);
    if (h == INVALID_HANDLE_VALUE) return list;
    do {
        const char *n = ffd.cFileName;
        if (n[0] == '.' &&
            (n[1] == '\0' || (n[1] == '.' && n[2] == '\0')))
            continue;
        mn_list_str_push_take(&list, __mn_str_from_cstr(n));
    } while (FindNextFileA(h, &ffd));
    FindClose(h);
#else
    DIR *d = opendir(cpath);
    __mn_free(cpath);
    if (!d) return list;
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        if (ent->d_name[0] == '.' &&
            (ent->d_name[1] == '\0' ||
             (ent->d_name[1] == '.' && ent->d_name[2] == '\0')))
            continue;
        mn_list_str_push_take(&list, __mn_str_from_cstr(ent->d_name));
    }
    closedir(d);
#endif
    return list;
}

/* -----------------------------------------------------------------------
 * MnMap — Robin Hood open-addressing hash table
 * ----------------------------------------------------------------------- */

#define MN_MAP_INITIAL_CAP 16
#define MN_MAP_LOAD_FACTOR_NUM 3
#define MN_MAP_LOAD_FACTOR_DEN 4  /* 0.75 */

/* Bucket status bytes */
#define MN_BUCKET_EMPTY     0
#define MN_BUCKET_OCCUPIED  1
#define MN_BUCKET_TOMBSTONE 2

struct MnMap {
    int64_t  refs;        /* Handle owners. Atomic; the contents are not. */
    int64_t  deep_free;   /* Preserve a legacy deep-release request until last owner. */
    char    *buckets;     /* Array of (status:1 + psl:1 + key:key_size + val:val_size) */
    int64_t  len;         /* Live entry count */
    int64_t  cap;         /* Number of buckets (power of 2) */
    int64_t  key_size;
    int64_t  val_size;
    int64_t  bucket_size; /* 2 + key_size + val_size (status + psl + key + val) */
    int64_t  key_type;    /* MN_MAP_KEY_INT / STR / FLOAT */
    int64_t  val_type;    /* MN_MAP_VAL_OPAQUE / STR */
    int64_t  owned;       /* Explicit policies; legacy maps remain byte-copying. */
    int64_t  key_offset, val_offset;
    MnElementOps key_ops, val_ops;
};

struct MnMapIter {
    MnMap  *map;
    int64_t index;
};

/* --- Hash functions (FNV-1a) --- */

MN_EXPORT uint64_t __mn_hash_int(const void *key) {
    /* Legacy map buckets are packed; callers may pass unaligned keys. */
    int64_t v;
    memcpy(&v, key, sizeof(v));
    /* Splitmix64-style finalizer */
    uint64_t x = (uint64_t)v;
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebULL;
    x ^= x >> 31;
    return x;
}

MN_EXPORT uint64_t __mn_hash_str(const void *key) {
    MnString s;
    memcpy(&s, key, sizeof(s));
    const char *data = mn_untag(s.data);
    int64_t len = s.len;
    /* FNV-1a */
    uint64_t h = 14695981039346656037ULL;
    for (int64_t i = 0; i < len; i++) {
        h ^= (uint64_t)(unsigned char)data[i];
        h *= 1099511628211ULL;
    }
    return h;
}

MN_EXPORT uint64_t __mn_hash_float(const void *key) {
    double v;
    memcpy(&v, key, sizeof(v));
    /* Handle -0.0 == 0.0 */
    if (v == 0.0) v = 0.0;
    uint64_t bits;
    memcpy(&bits, &v, sizeof(bits));
    /* Splitmix64-style finalizer */
    bits ^= bits >> 30;
    bits *= 0xbf58476d1ce4e5b9ULL;
    bits ^= bits >> 27;
    bits *= 0x94d049bb133111ebULL;
    bits ^= bits >> 31;
    return bits;
}

/* --- Internal equality functions --- */

static int64_t mn_eq_int(const void *a, const void *b) {
    int64_t lhs, rhs;
    memcpy(&lhs, a, sizeof(lhs));
    memcpy(&rhs, b, sizeof(rhs));
    return lhs == rhs ? 1 : 0;
}

static int64_t mn_eq_str(const void *a, const void *b) {
    MnString lhs, rhs;
    memcpy(&lhs, a, sizeof(lhs));
    memcpy(&rhs, b, sizeof(rhs));
    return __mn_str_eq(lhs, rhs);
}

static int64_t mn_eq_float(const void *a, const void *b) {
    double lhs, rhs;
    memcpy(&lhs, a, sizeof(lhs));
    memcpy(&rhs, b, sizeof(rhs));
    return lhs == rhs ? 1 : 0;
}

/* --- Internal helpers --- */

typedef uint64_t (*mn_hash_fn)(const void *);
typedef int64_t  (*mn_eq_fn)(const void *, const void *);

static mn_hash_fn mn_map_hash_fn(int64_t key_type) {
    switch (key_type) {
        case MN_MAP_KEY_STR:   return __mn_hash_str;
        case MN_MAP_KEY_FLOAT: return __mn_hash_float;
        default:               return __mn_hash_int;
    }
}

static mn_eq_fn mn_map_eq_fn(int64_t key_type) {
    switch (key_type) {
        case MN_MAP_KEY_STR:   return mn_eq_str;
        case MN_MAP_KEY_FLOAT: return mn_eq_float;
        default:               return mn_eq_int;
    }
}

static inline char *mn_bucket_at(MnMap *map, int64_t i) {
    return map->buckets + i * map->bucket_size;
}

static inline uint8_t mn_bucket_status(const char *bucket) {
    return (uint8_t)bucket[0];
}

static inline uint8_t mn_bucket_psl(const char *bucket) {
    return (uint8_t)bucket[1];
}

static inline void *mn_bucket_key(char *bucket) {
    return bucket + 2;
}

static inline void *mn_bucket_val(char *bucket, int64_t key_size) {
    return bucket + 2 + key_size;
}

static void mn_map_grow(MnMap *map);

/* Owned maps use aligned buckets and bounded linear probing. Tombstones must
 * not hide equal keys further along a probe chain. Rehash transfers entries
 * without invoking copy/drop; borrowed inputs are copied before any mutation. */
static int64_t mn_map_align(int64_t size) {
    int64_t alignment = _Alignof(max_align_t);
    return mn_checked_mul(mn_checked_add(size, alignment - 1) / alignment, alignment);
}

static MnElementOps mn_map_policy(const MnElementOps *ops) {
    if (ops && (!ops->copy || !ops->drop)) {
        fprintf(stderr, "mapanare: owned map policy requires copy/drop operations\n");
        abort();
    }
    return ops ? *ops : (MnElementOps){0};
}

MN_EXPORT MnMap *__mn_map_new_owned(int64_t key_size, int64_t val_size,
                                    int64_t key_type, const MnElementOps *key_ops,
                                    const MnElementOps *val_ops) {
    int64_t expected = key_type == MN_MAP_KEY_STR ? (int64_t)sizeof(MnString)
        : key_type == MN_MAP_KEY_INT ? (int64_t)sizeof(int64_t)
        : key_type == MN_MAP_KEY_FLOAT ? (int64_t)sizeof(double) : 0;
    if (!expected || key_size != expected || val_size <= 0 ||
        (key_type == MN_MAP_KEY_STR && !key_ops)) {
        fprintf(stderr, "mapanare: invalid owned map sizes, key type, or String key policy\n");
        abort();
    }
    MnElementOps keys = mn_map_policy(key_ops), vals = mn_map_policy(val_ops);
    MnMap *map = (MnMap *)__mn_alloc(sizeof(MnMap));
    map->refs = 1;
    map->owned = 1;
    map->key_size = key_size;
    map->val_size = val_size;
    map->key_type = key_type;
    map->key_ops = keys;
    map->val_ops = vals;
    map->key_offset = mn_map_align(1);
    map->val_offset = mn_checked_add(map->key_offset, mn_map_align(key_size));
    map->bucket_size = mn_checked_add(map->val_offset, mn_map_align(val_size));
    map->cap = MN_MAP_INITIAL_CAP;
    map->buckets = (char *)__mn_alloc(mn_checked_mul(map->cap, map->bucket_size));
    return map;
}

MN_EXPORT MnMap *__mn_map_str_str_new_owned(void) {
    MnElementOps strings = {
        .copy = mn_owned_string_copy,
        .drop = mn_owned_string_drop,
        .fields = NULL,
        .field_count = MN_OPS_SHARED_PREFIX,
    };
    return __mn_map_new_owned(sizeof(MnString), sizeof(MnString), MN_MAP_KEY_STR,
                              &strings, &strings);
}

MN_EXPORT MnMap *__mn_map_new_copying(int64_t key_size, int64_t val_size,
                                     int64_t key_type, int64_t value_type) {
    if ((value_type != 0 && value_type != 1) ||
        (value_type == 1 && val_size != (int64_t)sizeof(MnString))) {
        fprintf(stderr, "mapanare: invalid copy-in map value policy\n");
        abort();
    }
    const MnElementOps strings = {
        .copy = mn_owned_string_copy,
        .drop = mn_owned_string_drop,
        .fields = NULL,
        .field_count = MN_OPS_SHARED_PREFIX,
    };
    return __mn_map_new_owned(key_size, val_size, key_type,
                              key_type == MN_MAP_KEY_STR ? &strings : NULL,
                              value_type == 1 ? &strings : NULL);
}

MN_EXPORT MnString __mn_str_copy(MnString value) {
    if (!value.data) return __mn_str_empty();
    if (value.is_heap) mn_str_retain_data(value.data);
    return value;
}

MN_EXPORT void __mn_str_drop(void *payload) {
    mn_str_free_value(*(MnString *)payload);
}

MN_EXPORT void *__mn_str_box(const MnString *value) {
    MnString *box = (MnString *)__mn_box_new((int64_t)sizeof(MnString), __mn_str_drop);
    *box = __mn_str_copy(*value);
    return box;
}

/* Return the matching entry, or NULL, and optionally the first reusable slot.
 * Search past tombstones for an existing key before reusing any of them. */
static char *mn_owned_map_find(MnMap *map, const void *key, char **vacant) {
    mn_hash_fn hash = mn_map_hash_fn(map->key_type);
    mn_eq_fn eq = mn_map_eq_fn(map->key_type);
    int64_t mask = map->cap - 1;
    int64_t index = (int64_t)(hash(key) & (uint64_t)mask);
    if (vacant) *vacant = NULL;
    for (int64_t seen = 0; seen < map->cap; ++seen) {
        char *bucket = mn_bucket_at(map, index);
        if (bucket[0] != MN_BUCKET_OCCUPIED) {
            if (vacant && !*vacant) *vacant = bucket;
            if (bucket[0] == MN_BUCKET_EMPTY) return NULL;
        } else if (eq(bucket + map->key_offset, key)) {
            return bucket;
        }
        index = (index + 1) & mask;
    }
    return NULL;
}

static void mn_owned_map_grow(MnMap *map) {
    int64_t old_cap = map->cap;
    char *old = map->buckets;
    map->cap = mn_checked_mul(old_cap, 2);
    map->buckets = (char *)__mn_alloc(mn_checked_mul(map->cap, map->bucket_size));
    mn_hash_fn hash = mn_map_hash_fn(map->key_type);
    int64_t mask = map->cap - 1;
    for (int64_t i = 0; i < old_cap; ++i) {
        char *entry = old + i * map->bucket_size;
        if (entry[0] != MN_BUCKET_OCCUPIED) continue;
        int64_t index = (int64_t)(hash(entry + map->key_offset) & (uint64_t)mask);
        while (mn_bucket_at(map, index)[0] == MN_BUCKET_OCCUPIED)
            index = (index + 1) & mask;
        memcpy(mn_bucket_at(map, index), entry, (size_t)map->bucket_size);
    }
    __mn_free(old);
}

static void mn_owned_map_copy(void *dest, const void *src, int64_t size,
                              MnElementOps ops) {
    if (ops.copy) ops.copy(dest, src);
    else memcpy(dest, src, (size_t)size);
}

static void mn_owned_map_drop(MnMap *map, char *entry) {
    if (map->key_ops.drop) map->key_ops.drop(entry + map->key_offset);
    if (map->val_ops.drop) map->val_ops.drop(entry + map->val_offset);
}

static void mn_owned_map_set(MnMap *map, const void *key, const void *val) {
    _Alignas(max_align_t) char local[512];
    char *copy = map->bucket_size <= (int64_t)sizeof(local)
        ? local : (char *)__mn_alloc(map->bucket_size);
    void *new_key = copy + map->key_offset, *new_val = copy + map->val_offset;
    mn_owned_map_copy(new_key, key, map->key_size, map->key_ops);
    mn_owned_map_copy(new_val, val, map->val_size, map->val_ops);
    char *vacant;
    char *existing = mn_owned_map_find(map, new_key, &vacant);
    if (existing) {
        if (map->key_ops.drop) map->key_ops.drop(new_key);
        if (map->val_ops.drop) map->val_ops.drop(existing + map->val_offset);
        memcpy(existing + map->val_offset, new_val, (size_t)map->val_size);
    } else {
        /* cap is a power of two >= 16; division avoids load-check overflow. */
        if (!vacant || map->len >= map->cap - map->cap / 4) {
            mn_owned_map_grow(map);
            mn_owned_map_find(map, new_key, &vacant);
        }
        vacant[0] = MN_BUCKET_OCCUPIED;
        memcpy(vacant + map->key_offset, new_key, (size_t)map->key_size);
        memcpy(vacant + map->val_offset, new_val, (size_t)map->val_size);
        ++map->len;
    }
    if (copy != local) __mn_free(copy); /* constructed values transferred */
}

MN_EXPORT MnMap *__mn_map_new(int64_t key_size, int64_t val_size, int64_t key_type, int64_t val_type) {
    MnMap *map = (MnMap *)__mn_alloc(sizeof(MnMap));
    map->refs = 1;
    map->key_size = key_size;
    map->val_size = val_size;
    map->key_type = key_type;
    /* Backward compat: old callers pass only 3 args (val_type is garbage).
       Accept 0 (OPAQUE) and 1 (STR) explicitly; anything else falls back to
       the size heuristic so pre-v3.34 compiled code still works. */
    if (val_type == MN_MAP_VAL_OPAQUE || val_type == MN_MAP_VAL_STR) {
        map->val_type = val_type;
    } else {
        map->val_type = (val_size == (int64_t)sizeof(MnString))
            ? MN_MAP_VAL_STR : MN_MAP_VAL_OPAQUE;
    }
    map->bucket_size = 2 + key_size + val_size;  /* status + psl + key + val */
    map->len = 0;
    map->cap = MN_MAP_INITIAL_CAP;
    map->buckets = (char *)__mn_alloc(mn_checked_mul(map->cap, map->bucket_size));
    /* calloc zeros → all status bytes are MN_BUCKET_EMPTY (0) */
    return map;
}

MN_EXPORT void __mn_map_set(MnMap *map, const void *key, const void *val) {
    if (map->owned) { mn_owned_map_set(map, key, val); return; }
    /* Grow if load factor exceeded */
    if (map->len * MN_MAP_LOAD_FACTOR_DEN >= map->cap * MN_MAP_LOAD_FACTOR_NUM) {
        mn_map_grow(map);
    }

    mn_hash_fn hash = mn_map_hash_fn(map->key_type);
    mn_eq_fn   eq   = mn_map_eq_fn(map->key_type);
    uint64_t h = hash(key);
    int64_t mask = map->cap - 1;
    int64_t idx = (int64_t)(h & (uint64_t)mask);
    uint8_t psl = 0;

    /* Stack buffer for Robin Hood swaps (avoids malloc per insert).
     * Falls back to heap for very large keys+values (> 512 bytes). */
    char stack_buf[512];
    int64_t entry_size = map->key_size + map->val_size;
    char *temp = (entry_size <= (int64_t)sizeof(stack_buf))
        ? stack_buf
        : (char *)__mn_alloc(entry_size);
    memcpy(temp, key, (size_t)map->key_size);
    memcpy(temp + map->key_size, val, (size_t)map->val_size);

    for (;;) {
        char *bucket = mn_bucket_at(map, idx);
        uint8_t status = mn_bucket_status(bucket);

        if (status == MN_BUCKET_EMPTY || status == MN_BUCKET_TOMBSTONE) {
            /* Insert here */
            bucket[0] = MN_BUCKET_OCCUPIED;
            bucket[1] = (char)psl;
            memcpy(mn_bucket_key(bucket), temp, (size_t)map->key_size);
            memcpy(mn_bucket_val(bucket, map->key_size),
                   temp + map->key_size, (size_t)map->val_size);
            map->len++;
            if (temp != stack_buf) __mn_free(temp);
            return;
        }

        /* Check if key already exists → update value */
        if (status == MN_BUCKET_OCCUPIED && eq(mn_bucket_key(bucket), temp)) {
            memcpy(mn_bucket_val(bucket, map->key_size),
                   temp + map->key_size, (size_t)map->val_size);
            if (temp != stack_buf) __mn_free(temp);
            return;
        }

        /* Robin Hood: if our PSL > existing PSL, swap and continue */
        if (status == MN_BUCKET_OCCUPIED && psl > mn_bucket_psl(bucket)) {
            /* Swap current entry with bucket contents */
            uint8_t old_psl = mn_bucket_psl(bucket);
            char *old_key = mn_bucket_key(bucket);
            char *old_val = mn_bucket_val(bucket, map->key_size);

            /* Save old bucket data into temp via in-place swap.
             * We reuse the same temp buffer — no extra allocation needed. */
            char swap_buf[512];
            char *swap = (entry_size <= (int64_t)sizeof(swap_buf))
                ? swap_buf
                : (char *)__mn_alloc(entry_size);
            memcpy(swap, old_key, (size_t)map->key_size);
            memcpy(swap + map->key_size, old_val, (size_t)map->val_size);

            /* Write new data into bucket */
            bucket[1] = (char)psl;
            memcpy(old_key, temp, (size_t)map->key_size);
            memcpy(old_val, temp + map->key_size, (size_t)map->val_size);

            /* Continue inserting displaced entry */
            memcpy(temp, swap, (size_t)entry_size);
            psl = old_psl;
            if (swap != swap_buf) __mn_free(swap);
        }

        psl++;
        if (psl == 255) {
            /* PSL overflow — map is pathologically full. Force a grow to
             * redistribute entries and keep PSL values bounded. */
            if (temp != stack_buf) __mn_free(temp);
            mn_map_grow(map);
            /* Retry the insert from scratch after rehash */
            __mn_map_set(map, key, val);
            return;
        }
        idx = (idx + 1) & mask;
    }
}

MN_EXPORT void *__mn_map_get(MnMap *map, const void *key) {
    if (map->owned) {
        char *entry = mn_owned_map_find(map, key, NULL);
        return entry ? entry + map->val_offset : NULL;
    }
    mn_hash_fn hash = mn_map_hash_fn(map->key_type);
    mn_eq_fn   eq   = mn_map_eq_fn(map->key_type);
    uint64_t h = hash(key);
    int64_t mask = map->cap - 1;
    int64_t idx = (int64_t)(h & (uint64_t)mask);
    uint8_t psl = 0;

    for (;;) {
        char *bucket = mn_bucket_at(map, idx);
        uint8_t status = mn_bucket_status(bucket);

        if (status == MN_BUCKET_EMPTY) return NULL;

        if (status == MN_BUCKET_OCCUPIED) {
            if (psl > mn_bucket_psl(bucket)) return NULL;  /* Robin Hood early exit */
            if (eq(mn_bucket_key(bucket), key)) {
                return mn_bucket_val(bucket, map->key_size);
            }
        }

        psl++;
        idx = (idx + 1) & mask;
    }
}

MN_EXPORT void *__mn_map_found(void *value) {
    if (!value) {
        fputs("mapanare panic: map key not found\n", stderr);
        fflush(stdout);
        exit(1);
    }
    return value;
}

MN_EXPORT int64_t __mn_map_del(MnMap *map, const void *key) {
    if (map->owned) {
        char *entry = mn_owned_map_find(map, key, NULL);
        if (!entry) return 0;
        mn_owned_map_drop(map, entry);
        memset(entry, 0, (size_t)map->bucket_size);
        entry[0] = MN_BUCKET_TOMBSTONE;
        --map->len;
        return 1;
    }
    mn_hash_fn hash = mn_map_hash_fn(map->key_type);
    mn_eq_fn   eq   = mn_map_eq_fn(map->key_type);
    uint64_t h = hash(key);
    int64_t mask = map->cap - 1;
    int64_t idx = (int64_t)(h & (uint64_t)mask);
    uint8_t psl = 0;

    for (;;) {
        char *bucket = mn_bucket_at(map, idx);
        uint8_t status = mn_bucket_status(bucket);

        if (status == MN_BUCKET_EMPTY) return 0;

        if (status == MN_BUCKET_OCCUPIED) {
            if (psl > mn_bucket_psl(bucket)) return 0;
            if (eq(mn_bucket_key(bucket), key)) {
                bucket[0] = MN_BUCKET_TOMBSTONE;
                map->len--;
                return 1;
            }
        }

        psl++;
        idx = (idx + 1) & mask;
    }
}

MN_EXPORT int64_t __mn_map_len(MnMap *map) {
    return map->len;
}

MN_EXPORT int64_t __mn_map_contains(MnMap *map, const void *key) {
    return __mn_map_get(map, key) != NULL ? 1 : 0;
}

static void mn_map_grow(MnMap *map) {
    int64_t old_cap = map->cap;
    char *old_buckets = map->buckets;
    int64_t old_bucket_size = map->bucket_size;

    map->cap = old_cap * 2;
    map->buckets = (char *)__mn_alloc(mn_checked_mul(map->cap, map->bucket_size));
    map->len = 0;

    /* Re-insert all occupied entries */
    for (int64_t i = 0; i < old_cap; i++) {
        char *bucket = old_buckets + i * old_bucket_size;
        if (mn_bucket_status(bucket) == MN_BUCKET_OCCUPIED) {
            __mn_map_set(map, mn_bucket_key(bucket),
                         mn_bucket_val(bucket, map->key_size));
        }
    }
    __mn_free(old_buckets);
}

/* --- Iterator --- */

MN_EXPORT MnMapIter *__mn_map_iter_new(MnMap *map) {
    MnMapIter *iter = (MnMapIter *)__mn_alloc(sizeof(MnMapIter));
    iter->map = __mn_map_retain(map);
    iter->index = 0;
    return iter;
}

MN_EXPORT int64_t __mn_map_iter_next(MnMapIter *iter, void **key_out, void **val_out) {
    MnMap *map = iter->map;
    while (iter->index < map->cap) {
        char *bucket = mn_bucket_at(map, iter->index);
        iter->index++;
        if (mn_bucket_status(bucket) == MN_BUCKET_OCCUPIED) {
            *key_out = map->owned ? bucket + map->key_offset : mn_bucket_key(bucket);
            *val_out = map->owned ? bucket + map->val_offset : mn_bucket_val(bucket, map->key_size);
            return 1;
        }
    }
    return 0;
}

MN_EXPORT void __mn_map_iter_free(MnMapIter *iter) {
    if (!iter) return;
    __mn_map_free(iter->map);
    __mn_free(iter);
}

MN_EXPORT MnList __mn_map_keys(MnMap *map) {
    if (map && map->owned) {
        MnList keys = map->key_ops.copy
            ? __mn_list_new_owned(map->key_size, &map->key_ops)
            : __mn_list_new(map->key_size);
        for (int64_t i = 0; i < map->cap; ++i) {
            char *entry = mn_bucket_at(map, i);
            if (entry[0] == MN_BUCKET_OCCUPIED)
                __mn_list_push(&keys, entry + map->key_offset);
        }
        return keys;
    }
    if (!map) return __mn_list_new(sizeof(MnString));
    MnList lst = map->key_type == MN_MAP_KEY_STR
        ? __mn_list_str_new_owned()
        : __mn_list_new(map->key_size);
    MnMapIter *iter = __mn_map_iter_new(map);
    void *key_out, *val_out;
    while (__mn_map_iter_next(iter, &key_out, &val_out)) {
        /* key_out points to the stored key; for string maps, that's an MnString */
        __mn_list_push(&lst, key_out);
    }
    __mn_map_iter_free(iter);
    return lst;
}

MN_EXPORT MnMap *__mn_map_retain(MnMap *map) {
    if (map) mn_refs_add(&map->refs);
    return map;
}

static void mn_map_destroy(MnMap *map) {
    if (map->buckets) {
        for (int64_t i = 0; (map->owned || map->deep_free) && i < map->cap; i++) {
            char *bucket = mn_bucket_at(map, i);
            if ((uint8_t)bucket[0] != MN_BUCKET_OCCUPIED) continue;
            if (map->owned) {
                mn_owned_map_drop(map, bucket);
                continue;
            }
            if (!map->deep_free) continue;
            /* Free string keys */
            if (map->key_type == MN_MAP_KEY_STR) {
                MnString key;
                memcpy(&key, bucket + 2, sizeof(key));
                mn_str_free_value(key);
            }
            /* Free string values using explicit val_type tag */
            if (map->val_type == MN_MAP_VAL_STR) {
                MnString val;
                memcpy(&val, bucket + 2 + map->key_size, sizeof(val));
                mn_str_free_value(val);
            }
        }
        __mn_free(map->buckets);
    }
    __mn_free(map);
}

MN_EXPORT void __mn_map_free(MnMap *map) {
    if (!map || !mn_refs_drop(&map->refs)) return;
    mn_map_destroy(map);
}

MN_EXPORT void __mn_map_free_deep(MnMap *map) {
    if (!map) return;
    map->deep_free = 1;
    __mn_map_free(map);
}

/* -----------------------------------------------------------------------
 * MnSignal — reactive signal with dependency graph
 * ----------------------------------------------------------------------- */

#define MN_SIGNAL_INITIAL_SUBS  4
#define MN_SIGNAL_MAX_PENDING  256
#define MN_SIGNAL_MAX_CB        8

/** Internal callback entry. */
typedef struct {
    MnSignalCallback fn;
    void            *user_data;
} MnSignalCbEntry;

struct MnSignal {
    void       *value;         /* Heap-allocated value buffer */
    int64_t     val_size;      /* Size of value in bytes */

    /* Optional destructor for value cleanup (NULL = no-op) */
    void      (*dtor)(void *value);

    /* Subscriber list (dependent signals notified on change) */
    MnSignal  **subscribers;
    int64_t     sub_len;
    int64_t     sub_cap;

    /* Callback list (user-registered on_change callbacks) */
    MnSignalCbEntry *callbacks;
    int64_t          cb_len;
    int64_t          cb_cap;

    /* Computed signal support */
    MnSignalComputeFn  compute_fn;
    void              *compute_user_data;
    MnSignal         **dependencies;   /* Signals this computed signal reads */
    int64_t            dep_len;
    int64_t            dirty;          /* 1 if needs recomputation */
};

/* --- Batching state (global, mutex-protected for thread safety) --- */

static int64_t    mn_signal_batch_depth = 0;
static MnSignal  *mn_signal_batch_pending[MN_SIGNAL_MAX_PENDING];
static int64_t    mn_signal_batch_pending_len = 0;

/* --- Mutex protection for global signal state --- */

#ifdef _WIN32
#include <windows.h>
/*
 * v4.28.0: replaced the prior ``InterlockedCompareExchange`` /
 * ``volatile LONG`` double-checked-locking pattern (flagged by Cobra #5 in
 * the v4.26.0 panel — the Windows memory model does not guarantee that the
 * ``InitializeCriticalSection`` write is visible to a thread that observed
 * the flag transition) with ``InitOnceExecuteOnce``, which is the
 * canonical Windows one-shot initializer and provides the right release /
 * acquire barriers on flag + payload. Do not reintroduce the CAS pattern
 * here: the panel explicitly called it out.
 */
static CRITICAL_SECTION mn_signal_mutex;
static INIT_ONCE mn_signal_mutex_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK mn_signal_mutex_init_cb(PINIT_ONCE once, PVOID param, PVOID *ctx) {
    (void)once; (void)param; (void)ctx;
    InitializeCriticalSection(&mn_signal_mutex);
    return TRUE;
}
static inline void mn_signal_ensure_mutex(void) {
    InitOnceExecuteOnce(&mn_signal_mutex_once, mn_signal_mutex_init_cb, NULL, NULL);
}
static inline void mn_signal_lock(void)   { mn_signal_ensure_mutex(); EnterCriticalSection(&mn_signal_mutex); }
static inline void mn_signal_unlock(void) { LeaveCriticalSection(&mn_signal_mutex); }
#else
#include <pthread.h>
/* v4.32.0 Phase 2.5 (Viper M2): the signal mutex must be RECURSIVE because
 * mn_signal_recompute now acquires the lock, and compute_fn may call
 * __mn_signal_get → __mn_signal_subscribe → mn_signal_lock again (a
 * standard reactive-graph pattern: reading a dependency while evaluating
 * a computed signal). Windows CRITICAL_SECTION is always recursive; on
 * POSIX we must explicitly set PTHREAD_MUTEX_RECURSIVE.
 *
 * Lock ordering: topological / depth-first. mn_signal_propagate holds
 * the lock for a snapshot, releases it, then recomputes each subscriber
 * (which re-acquires). Because recompute may call __mn_signal_get on
 * dependency signals that are already evaluated (not dirty), the
 * recursive mutex handles the nesting without deadlock. */
static pthread_mutex_t mn_signal_mutex;
static pthread_once_t mn_signal_mutex_once_flag = PTHREAD_ONCE_INIT;
static void mn_signal_mutex_init(void) {
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&mn_signal_mutex, &attr);
    pthread_mutexattr_destroy(&attr);
}
static inline void mn_signal_lock(void)   {
    pthread_once(&mn_signal_mutex_once_flag, mn_signal_mutex_init);
    pthread_mutex_lock(&mn_signal_mutex);
}
static inline void mn_signal_unlock(void) { pthread_mutex_unlock(&mn_signal_mutex); }
#endif

/* --- Dependency tracking context (for auto-tracking) --- */

static _Thread_local MnSignal *mn_signal_tracking_context = NULL;

/* --- Forward declarations --- */

static void mn_signal_propagate(MnSignal *signal);
static void mn_signal_recompute(MnSignal *signal);

/* --- Creation --- */

MN_EXPORT MnSignal *__mn_signal_new(const void *initial_value, int64_t val_size) {
    MnSignal *sig = (MnSignal *)__mn_alloc(sizeof(MnSignal));
    sig->val_size = val_size;
    sig->value = __mn_alloc(val_size > 0 ? val_size : 8);
    if (initial_value && val_size > 0) {
        memcpy(sig->value, initial_value, (size_t)val_size);
    }

    sig->subscribers = (MnSignal **)__mn_alloc(
        MN_SIGNAL_INITIAL_SUBS * (int64_t)sizeof(MnSignal *));
    sig->sub_len = 0;
    sig->sub_cap = MN_SIGNAL_INITIAL_SUBS;

    sig->callbacks = (MnSignalCbEntry *)__mn_alloc(
        MN_SIGNAL_MAX_CB * (int64_t)sizeof(MnSignalCbEntry));
    sig->cb_len = 0;
    sig->cb_cap = MN_SIGNAL_MAX_CB;

    sig->dtor = NULL;
    sig->compute_fn = NULL;
    sig->compute_user_data = NULL;
    sig->dependencies = NULL;
    sig->dep_len = 0;
    sig->dirty = 0;
    return sig;
}

/* --- Get --- */

MN_EXPORT void *__mn_signal_get(MnSignal *signal) {
    /* Auto-register dependency if inside a computed signal evaluation */
    if (mn_signal_tracking_context != NULL && mn_signal_tracking_context != signal) {
        __mn_signal_subscribe(signal, mn_signal_tracking_context);
    }

    /* Recompute if dirty (lazy evaluation for computed signals) */
    if (signal->compute_fn != NULL && signal->dirty) {
        mn_signal_recompute(signal);
    }

    return signal->value;
}

/* --- Set --- */

MN_EXPORT void __mn_signal_set(MnSignal *signal, const void *value) {
    /* The compiler refuses the writes it can see. One that reaches a computed
     * signal through a field, parameter or branch must not vanish. */
    if (signal->compute_fn != NULL) {
        fflush(stdout);
        fprintf(stderr, "mapanare: cannot assign to a computed signal\n");
        exit(1);
    }

    /*
     * v4.28.0: the memcmp / dtor / memcpy trio used to run OUTSIDE the lock,
     * racing any concurrent ``__mn_signal_set`` on the same signal (v4.26.0
     * panel: Viper H5, Mamba H1). Now the entire value-mutation critical
     * section runs under ``mn_signal_mutex``: readers that hold the lock
     * observe either the full old value or the full new value, never a
     * torn intermediate. Propagation is still called outside the lock so
     * that callbacks that call back into ``__mn_signal_set`` (a common
     * reactive pattern) do not deadlock.
     */
    mn_signal_lock();

    /* Check if value actually changed (memcmp) */
    int changed = 1;
    if (signal->val_size > 0
        && memcmp(signal->value, value, (size_t)signal->val_size) == 0) {
        changed = 0;
    }

    if (!changed) {
        mn_signal_unlock();
        return;  /* No change, skip propagation */
    }

    /* Call destructor on old value before overwriting — still under lock
     * because the destructor reads ``signal->value`` and a concurrent set
     * could otherwise free the same pointer twice. */
    if (signal->dtor) signal->dtor(signal->value);
    memcpy(signal->value, value, (size_t)signal->val_size);

    if (mn_signal_batch_depth > 0) {
        /* Defer propagation: add to pending list */
        if (mn_signal_batch_pending_len >= MN_SIGNAL_MAX_PENDING) {
            /* Overflow: flush the batch immediately, then restart */
            int64_t count = mn_signal_batch_pending_len;
            mn_signal_batch_pending_len = 0;
            mn_signal_unlock();
            for (int64_t i = 0; i < count; i++) {
                mn_signal_propagate(mn_signal_batch_pending[i]);
            }
            mn_signal_lock();
        }
        /* Avoid duplicates */
        int64_t found = 0;
        for (int64_t i = 0; i < mn_signal_batch_pending_len; i++) {
            if (mn_signal_batch_pending[i] == signal) { found = 1; break; }
        }
        if (!found) {
            mn_signal_batch_pending[mn_signal_batch_pending_len++] = signal;
        }
        mn_signal_unlock();
    } else {
        mn_signal_unlock();
        mn_signal_propagate(signal);
    }
}

/* --- Computed signals --- */

MN_EXPORT MnSignal *__mn_signal_computed(
    MnSignalComputeFn compute_fn,
    void *user_data,
    MnSignal **deps,
    int64_t n_deps,
    int64_t val_size
) {
    MnSignal *sig = __mn_signal_new(NULL, val_size);
    sig->compute_fn = compute_fn;
    sig->compute_user_data = user_data;
    sig->dirty = 1;

    /* Store dependencies and subscribe to each */
    if (n_deps > 0 && deps != NULL) {
        sig->dependencies = (MnSignal **)__mn_alloc(n_deps * (int64_t)sizeof(MnSignal *));
        sig->dep_len = n_deps;
        for (int64_t i = 0; i < n_deps; i++) {
            sig->dependencies[i] = deps[i];
            __mn_signal_subscribe(deps[i], sig);
        }
    }

    /* Initial evaluation */
    mn_signal_recompute(sig);
    return sig;
}

/* v4.32.0 Phase 2.5 (Viper M2): mn_signal_recompute now runs under
 * the signal mutex. This closes the race where a reader on another
 * thread sees a half-written ``signal->value`` during a concurrent
 * propagation-triggered recompute. The lock is recursive so
 * compute_fn can safely call __mn_signal_get (which acquires the
 * same mutex via mn_signal_lock). */
static void mn_signal_recompute(MnSignal *signal) {
    if (signal->compute_fn == NULL) return;

    mn_signal_lock();

    /* Push tracking context */
    MnSignal *prev_context = mn_signal_tracking_context;
    mn_signal_tracking_context = signal;

    signal->compute_fn(signal->value, signal->compute_user_data);
    signal->dirty = 0;

    /* Pop tracking context */
    mn_signal_tracking_context = prev_context;

    mn_signal_unlock();
}

/* --- Subscribe / Unsubscribe --- */

MN_EXPORT void __mn_signal_subscribe(MnSignal *signal, MnSignal *subscriber) {
    mn_signal_lock();
    /* Check for duplicates */
    for (int64_t i = 0; i < signal->sub_len; i++) {
        if (signal->subscribers[i] == subscriber) { mn_signal_unlock(); return; }
    }
    /* Grow if needed */
    if (signal->sub_len >= signal->sub_cap) {
        int64_t new_cap = signal->sub_cap * 2;
        signal->subscribers = (MnSignal **)__mn_realloc(
            signal->subscribers, new_cap * (int64_t)sizeof(MnSignal *));
        signal->sub_cap = new_cap;
    }
    signal->subscribers[signal->sub_len++] = subscriber;
    mn_signal_unlock();
}

MN_EXPORT void __mn_signal_unsubscribe(MnSignal *signal, MnSignal *subscriber) {
    mn_signal_lock();
    for (int64_t i = 0; i < signal->sub_len; i++) {
        if (signal->subscribers[i] == subscriber) {
            /* Shift remaining elements */
            for (int64_t j = i; j < signal->sub_len - 1; j++) {
                signal->subscribers[j] = signal->subscribers[j + 1];
            }
            signal->sub_len--;
            /* Null out the vacated slot to prevent dangling references */
            signal->subscribers[signal->sub_len] = NULL;
            mn_signal_unlock();
            return;
        }
    }
    mn_signal_unlock();
}

/* --- Callbacks --- */

MN_EXPORT void __mn_signal_on_change(MnSignal *signal, MnSignalCallback cb, void *user_data) {
    mn_signal_lock();
    if (signal->cb_len >= signal->cb_cap) { mn_signal_unlock(); return; }
    signal->callbacks[signal->cb_len].fn = cb;
    signal->callbacks[signal->cb_len].user_data = user_data;
    signal->cb_len++;
    mn_signal_unlock();
}

/* --- Propagation (topological, depth-first) --- */

/* v4.33.0 Phase 4.1 (Viper, 8th cycle): depth limit for the recursive
 * propagation DFS. A pathological computed-signal chain overflows the
 * stack without a bound. 1024 is generous — real-world reactive graphs
 * are typically < 20 deep. */
#define MN_SIGNAL_PROPAGATE_MAX_DEPTH 1024
static _Thread_local int64_t mn_signal_propagate_depth = 0;

static void mn_signal_propagate(MnSignal *signal) {
    if (mn_signal_propagate_depth >= MN_SIGNAL_PROPAGATE_MAX_DEPTH) {
        fprintf(stderr,
                "mapanare: signal propagation depth %ld exceeds max %d "
                "— likely a cycle in the computed-signal graph\n",
                (long)mn_signal_propagate_depth,
                MN_SIGNAL_PROPAGATE_MAX_DEPTH);
        abort();
    }
    mn_signal_propagate_depth++;

    /* Snapshot subscriber list under the lock so realloc in subscribe
     * cannot invalidate our iteration pointer. */
    mn_signal_lock();
    int64_t n = signal->sub_len;
    MnSignal **snap = NULL;
    if (n > 0) {
        snap = (MnSignal **)__mn_alloc(n * (int64_t)sizeof(MnSignal *));
        memcpy(snap, signal->subscribers, (size_t)(n * (int64_t)sizeof(MnSignal *)));
    }
    mn_signal_unlock();

    /* 1. Mark all subscribers dirty */
    for (int64_t i = 0; i < n; i++) {
        snap[i]->dirty = 1;
    }

    /* 2. Re-evaluate computed subscribers and propagate recursively.
     *    This is a depth-first topological traversal: each computed signal
     *    is recomputed before its own subscribers are notified. */
    for (int64_t i = 0; i < n; i++) {
        MnSignal *sub = snap[i];
        if (sub->compute_fn != NULL && sub->dirty) {
            mn_signal_recompute(sub);
            mn_signal_propagate(sub);
        }
    }

    if (snap) __mn_free(snap);

    /* 3. Fire callbacks on this signal */
    for (int64_t i = 0; i < signal->cb_len; i++) {
        signal->callbacks[i].fn(signal->value, signal->callbacks[i].user_data);
    }

    mn_signal_propagate_depth--;
}

/* --- Batching --- */

MN_EXPORT void __mn_signal_batch_begin(void) {
    mn_signal_lock();
    mn_signal_batch_depth++;
    mn_signal_unlock();
}

MN_EXPORT void __mn_signal_batch_end(void) {
    mn_signal_lock();
    if (mn_signal_batch_depth <= 0) {
        mn_signal_unlock();
        return;
    }
    mn_signal_batch_depth--;
    if (mn_signal_batch_depth == 0) {
        /* Snapshot and clear pending list under the lock */
        int64_t count = mn_signal_batch_pending_len;
        MnSignal *local_pending[MN_SIGNAL_MAX_PENDING];
        for (int64_t i = 0; i < count; i++) {
            local_pending[i] = mn_signal_batch_pending[i];
        }
        mn_signal_batch_pending_len = 0;
        mn_signal_unlock();
        /* Propagate outside the lock to avoid deadlock */
        for (int64_t i = 0; i < count; i++) {
            mn_signal_propagate(local_pending[i]);
        }
    } else {
        mn_signal_unlock();
    }
}

/* --- Free --- */

MN_EXPORT void __mn_signal_free(MnSignal *signal) {
    if (!signal) return;

    /* Acquire lock, detach arrays, release lock. Then free outside lock
     * to avoid holding the mutex during deallocation. */
    MnSignal **deps = NULL;
    int64_t dep_len = 0;
    MnSignal **subs = NULL;
    MnSignal **cbs = NULL;

    mn_signal_lock();
    /* Unsubscribe from dependencies while holding the lock. */
    deps = signal->dependencies;
    dep_len = signal->dep_len;
    for (int64_t i = 0; i < dep_len; i++) {
        __mn_signal_unsubscribe(deps[i], signal);
    }
    signal->dependencies = NULL;
    signal->dep_len = 0;

    subs = signal->subscribers;
    signal->subscribers = NULL;
    signal->sub_len = 0;

    cbs = (MnSignal **)signal->callbacks;
    signal->callbacks = NULL;
    signal->cb_len = 0;
    mn_signal_unlock();

    /* Free arrays outside the lock. */
    if (deps) __mn_free(deps);
    if (subs) __mn_free(subs);
    if (cbs) __mn_free(cbs);

    if (signal->value) {
        if (signal->dtor) signal->dtor(signal->value);
        __mn_free(signal->value);
    }
    signal->value = NULL;
    __mn_free(signal);
}

/* -----------------------------------------------------------------------
 * Process
 * ----------------------------------------------------------------------- */

/* -----------------------------------------------------------------------
 * Agent-Scoped Arenas
 * ----------------------------------------------------------------------- */

MN_EXPORT MnArena *mn_agent_arena_create(void) {
    /* Agents get a larger default block (64KB) since they may run longer */
    return mn_arena_create(65536);
}

MN_EXPORT void mn_agent_arena_destroy(MnArena *arena) {
    mn_arena_destroy(arena);
}

/* -----------------------------------------------------------------------
 * MnStream — lazy, composable stream (iterator-based)
 * ----------------------------------------------------------------------- */

/** Stream node kind tags. */
#define MN_STREAM_FROM_LIST 0
#define MN_STREAM_MAP       1
#define MN_STREAM_FILTER    2
#define MN_STREAM_TAKE      3
#define MN_STREAM_SKIP      4
#define MN_STREAM_BOUNDED   5

struct MnStream {
    int64_t kind;          /* MN_STREAM_* tag */
    int64_t elem_size;     /* byte size of elements this stream yields */
    MnStream *source;      /* upstream stream (NULL for source nodes) */
    void    *state;        /* kind-specific state */
    void    *fn;           /* function pointer (map_fn, filter_fn, etc.) */
    void    *user_data;    /* closure context for fn */
};

/* --- FROM_LIST state --- */
typedef struct {
    MnList *list;
    int64_t index;
} MnStreamListState;

static int64_t _stream_list_next(MnStream *s, void *out) {
    MnStreamListState *st = (MnStreamListState *)s->state;
    if (st->index >= st->list->len) return 0;
    void *elem = st->list->data + st->index * s->elem_size;
    memcpy(out, elem, (size_t)s->elem_size);
    st->index++;
    return 1;
}

MN_EXPORT MnStream *__mn_stream_from_list(MnList *list, int64_t elem_size) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_FROM_LIST;
    s->elem_size = elem_size;
    s->source = NULL;
    MnStreamListState *st = (MnStreamListState *)__mn_alloc(sizeof(MnStreamListState));
    st->list = list;
    st->index = 0;
    s->state = st;
    s->fn = NULL;
    s->user_data = NULL;
    return s;
}

/* --- MAP --- */
typedef struct {
    int64_t in_elem_size;
} MnStreamMapState;

static int64_t _stream_map_next(MnStream *s, void *out) {
    MnStreamMapState *st = (MnStreamMapState *)s->state;
    char buf[256]; /* temp buffer for input element */
    void *in_buf = (st->in_elem_size <= 256) ? buf : __mn_alloc(st->in_elem_size);
    int64_t ok = __mn_stream_next(s->source, in_buf);
    if (ok) {
        MnStreamMapFn map_fn = (MnStreamMapFn)s->fn;
        map_fn(out, in_buf, s->user_data);
    }
    if (st->in_elem_size > 256) __mn_free(in_buf);
    return ok;
}

MN_EXPORT MnStream *__mn_stream_map(MnStream *source, MnStreamMapFn map_fn,
                                     void *user_data, int64_t out_elem_size) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_MAP;
    s->elem_size = out_elem_size;
    s->source = source;
    MnStreamMapState *st = (MnStreamMapState *)__mn_alloc(sizeof(MnStreamMapState));
    st->in_elem_size = source->elem_size;
    s->state = st;
    s->fn = (void *)map_fn;
    s->user_data = user_data;
    return s;
}

/* --- FILTER --- */

static int64_t _stream_filter_next(MnStream *s, void *out) {
    MnStreamFilterFn pred = (MnStreamFilterFn)s->fn;
    while (__mn_stream_next(s->source, out)) {
        if (pred(out, s->user_data)) return 1;
    }
    return 0;
}

MN_EXPORT MnStream *__mn_stream_filter(MnStream *source, MnStreamFilterFn pred_fn,
                                        void *user_data) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_FILTER;
    s->elem_size = source->elem_size;
    s->source = source;
    s->state = NULL;
    s->fn = (void *)pred_fn;
    s->user_data = user_data;
    return s;
}

/* --- TAKE --- */
typedef struct {
    int64_t remaining;
} MnStreamTakeState;

static int64_t _stream_take_next(MnStream *s, void *out) {
    MnStreamTakeState *st = (MnStreamTakeState *)s->state;
    if (st->remaining <= 0) return 0;
    int64_t ok = __mn_stream_next(s->source, out);
    if (ok) st->remaining--;
    return ok;
}

MN_EXPORT MnStream *__mn_stream_take(MnStream *source, int64_t n) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_TAKE;
    s->elem_size = source->elem_size;
    s->source = source;
    MnStreamTakeState *st = (MnStreamTakeState *)__mn_alloc(sizeof(MnStreamTakeState));
    st->remaining = n;
    s->state = st;
    s->fn = NULL;
    s->user_data = NULL;
    return s;
}

/* --- SKIP --- */
typedef struct {
    int64_t to_skip;
    int64_t skipped;
} MnStreamSkipState;

static int64_t _stream_skip_next(MnStream *s, void *out) {
    MnStreamSkipState *st = (MnStreamSkipState *)s->state;
    /* Skip initial elements on first calls */
    while (st->skipped < st->to_skip) {
        char buf[256];
        void *skip_buf = (s->elem_size <= 256) ? buf : __mn_alloc(s->elem_size);
        int64_t ok = __mn_stream_next(s->source, skip_buf);
        if (s->elem_size > 256) __mn_free(skip_buf);
        if (!ok) return 0;
        st->skipped++;
    }
    return __mn_stream_next(s->source, out);
}

MN_EXPORT MnStream *__mn_stream_skip(MnStream *source, int64_t n) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_SKIP;
    s->elem_size = source->elem_size;
    s->source = source;
    MnStreamSkipState *st = (MnStreamSkipState *)__mn_alloc(sizeof(MnStreamSkipState));
    st->to_skip = n;
    st->skipped = 0;
    s->state = st;
    s->fn = NULL;
    s->user_data = NULL;
    return s;
}

/* --- BOUNDED (backpressure via pre-allocated buffer) --- */
typedef struct {
    char   *buffer;     /* circular buffer */
    int64_t capacity;
    int64_t head;       /* next read position */
    int64_t tail;       /* next write position */
    int64_t count;      /* current items in buffer */
    int64_t source_done;
} MnStreamBoundedState;

static int64_t _stream_bounded_next(MnStream *s, void *out) {
    MnStreamBoundedState *st = (MnStreamBoundedState *)s->state;
    /* Refill buffer from source up to capacity */
    while (!st->source_done && st->count < st->capacity) {
        void *slot = st->buffer + (st->tail % st->capacity) * s->elem_size;
        if (__mn_stream_next(s->source, slot)) {
            st->tail++;
            st->count++;
        } else {
            st->source_done = 1;
        }
    }
    if (st->count == 0) return 0;
    void *slot = st->buffer + (st->head % st->capacity) * s->elem_size;
    memcpy(out, slot, (size_t)s->elem_size);
    st->head++;
    st->count--;
    return 1;
}

MN_EXPORT MnStream *__mn_stream_bounded(MnStream *source, int64_t capacity,
                                         int64_t elem_size) {
    MnStream *s = (MnStream *)__mn_alloc(sizeof(MnStream));
    s->kind = MN_STREAM_BOUNDED;
    s->elem_size = elem_size;
    s->source = source;
    MnStreamBoundedState *st = (MnStreamBoundedState *)__mn_alloc(sizeof(MnStreamBoundedState));
    st->buffer = (char *)__mn_alloc(capacity * elem_size);
    st->capacity = capacity;
    st->head = 0;
    st->tail = 0;
    st->count = 0;
    st->source_done = 0;
    s->state = st;
    s->fn = NULL;
    s->user_data = NULL;
    return s;
}

/* --- NEXT (unified dispatch) --- */

MN_EXPORT int64_t __mn_stream_next(MnStream *stream, void *out_ptr) {
    switch (stream->kind) {
        case MN_STREAM_FROM_LIST: return _stream_list_next(stream, out_ptr);
        case MN_STREAM_MAP:       return _stream_map_next(stream, out_ptr);
        case MN_STREAM_FILTER:    return _stream_filter_next(stream, out_ptr);
        case MN_STREAM_TAKE:      return _stream_take_next(stream, out_ptr);
        case MN_STREAM_SKIP:      return _stream_skip_next(stream, out_ptr);
        case MN_STREAM_BOUNDED:   return _stream_bounded_next(stream, out_ptr);
        default: return 0;
    }
}

/* --- COLLECT (terminal) --- */

MN_EXPORT MnList __mn_stream_collect(MnStream *stream, int64_t elem_size) {
    MnList list = __mn_list_new(elem_size);
    char buf[256];
    void *elem_buf = (elem_size <= 256) ? buf : __mn_alloc(elem_size);
    while (__mn_stream_next(stream, elem_buf)) {
        __mn_list_push(&list, elem_buf);
    }
    if (elem_size > 256) __mn_free(elem_buf);
    return list;
}

/* --- FOLD (terminal) --- */

MN_EXPORT void __mn_stream_fold(MnStream *stream, void *init_ptr, int64_t acc_size,
                                 MnStreamFoldFn fold_fn, void *user_data, void *out_ptr) {
    memcpy(out_ptr, init_ptr, (size_t)acc_size);
    int64_t elem_size = stream->elem_size;
    char buf[256];
    void *elem_buf = (elem_size <= 256) ? buf : __mn_alloc(elem_size);
    while (__mn_stream_next(stream, elem_buf)) {
        fold_fn(out_ptr, elem_buf, user_data);
    }
    if (elem_size > 256) __mn_free(elem_buf);
}

/* --- FREE --- */

MN_EXPORT void __mn_stream_free(MnStream *stream) {
    if (!stream) return;
    if (stream->kind == MN_STREAM_BOUNDED) {
        MnStreamBoundedState *st = (MnStreamBoundedState *)stream->state;
        if (st) {
            __mn_free(st->buffer);
            __mn_free(st);
        }
    } else if (stream->state) {
        __mn_free(stream->state);
    }
    /* Free closure environment if present (v4.3.0). */
    if (stream->user_data) {
        __mn_free(stream->user_data);
    }
    __mn_free(stream);
}

MN_EXPORT void __mn_stream_free_chain(MnStream *stream) {
    while (stream) {
        MnStream *source = stream->source;
        __mn_stream_free(stream);
        stream = source;
    }
}

/* -----------------------------------------------------------------------
 * Process + CLI arguments
 * ----------------------------------------------------------------------- */

/* Saved by __mn_argv_init() (called from mnc_main.c or a Mapanare main). */
static int    g_argc = 0;
static char **g_argv = NULL;

MN_EXPORT void __mn_argv_init(int argc, char **argv) {
    g_argc = argc;
    g_argv = argv;
}

MN_EXPORT int64_t __mn_argc(void) {
    return (int64_t)g_argc;
}

MN_EXPORT MnString __mn_argv(int64_t index) {
    if (index < 0 || index >= g_argc || !g_argv) {
        return __mn_str_empty();
    }
    return __mn_str_from_cstr(g_argv[index]);
}

/** Read a file, returning its content. Returns empty string on error. */
MN_EXPORT MnString __mn_file_read_or_empty(MnString path) {
    int64_t ok = 0;
    MnString result = __mn_file_read(path, &ok);
    if (!ok) {
        return __mn_str_empty();
    }
    return result;
}

MN_EXPORT void __mn_exit(int64_t code) {
    exit((int)code);
}

MN_EXPORT int64_t __mn_system(MnString command) {
    char *cmd = mn_to_cstr(command);
#if (defined(__APPLE__) && defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE) || \
    (defined(__APPLE__) && defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__))
    /* system() is unavailable on iOS */
    __mn_free(cmd);
    return -1;
#elif defined(_WIN32)
    /* cmd.exe removes the first and the last quote of a command that has
     * more than two, so it gets an extra pair around all of it. */
    size_t len = strlen(cmd);
    char *wrapped = (char *)__mn_alloc((int64_t)len + 3);
    wrapped[0] = '"';
    memcpy(wrapped + 1, cmd, len);
    wrapped[len + 1] = '"';
    wrapped[len + 2] = '\0';
    int ret = system(wrapped);
    __mn_free(wrapped);
    __mn_free(cmd);
    return (int64_t)ret;
#else
    int ret = system(cmd);
    __mn_free(cmd);
    if (ret == -1) return -1;
    if (WIFEXITED(ret)) return (int64_t)WEXITSTATUS(ret);
    return -1;
#endif
}

MN_EXPORT void __mn_panic(MnString message) {
    fprintf(stderr, "mapanare panic: ");
    if (message.len > 0) {
        fwrite(mn_untag(message.data), 1, (size_t)message.len, stderr);
    }
    fputc('\n', stderr);
    exit(1);
}

/* v5.13.1 At.2: assertion-failure runtime entry point. The self-hosted
 * lower.mn emits `call void @__mn_assert_fail(...)` for every `assert`
 * statement (lower.mn::lower_assert), but no extern declaration was
 * being emitted in the IR prelude AND the C side never defined the
 * symbol — `mnc test` died at clang's IR-parse stage with "use of
 * undefined value '@__mn_assert_fail'". Defined here so the resulting
 * binary actually links and exits with code 1 on assertion failure. */
MN_EXPORT void __mn_assert_fail(MnString message) {
    fprintf(stderr, "assertion failed");
    if (message.len > 0) {
        fputs(": ", stderr);
        fwrite(mn_untag(message.data), 1, (size_t)message.len, stderr);
    }
    fputc('\n', stderr);
    exit(1);
}

/* v5.8.4 Wb.2: Host detection for self-hosted ABI classifier.
 * Originally returned "is Win64" but actually reads `_WIN32`, which
 * is defined for *both* 32-bit and 64-bit Windows builds. v5.8.6
 * We.1 closes that latent gap by introducing __mn_host_is_windows
 * + __mn_host_arch_bits below; this export is preserved unchanged
 * for source-compat with v5.8.4–v5.8.5 stage1 binaries that look
 * for the symbol by its old name during self-compile. */
MN_EXPORT int64_t __mn_host_is_win64(void) {
#ifdef _WIN32
    return 1;
#else
    return 0;
#endif
}

/* v5.8.6 We.1: returns 1 on any Windows host (Win32 or Win64), 0
 * elsewhere. Replaces the misleading-named __mn_host_is_win64 for
 * the (is_windows, arch_bits) pair the v5.8.6+ self-hosted emitter
 * uses to disambiguate Win64 sret/sarg from i686 cdecl sret/byval.
 * `_WIN32` is the canonical "any Windows" macro per Microsoft and
 * MinGW conventions — defined for both i686-w64-mingw32 and
 * x86_64-w64-mingw32. */
MN_EXPORT int64_t __mn_host_is_windows(void) {
#ifdef _WIN32
    return 1;
#else
    return 0;
#endif
}

/* v5.8.6 We.1: returns 32 on ILP32 hosts (i686, armv7, etc.) and
 * 64 on LP64/LLP64 hosts (x86_64, aarch64, Win64). Default 64 on
 * unknown architectures so non-Windows callers still see a sane
 * value. Used by the self-hosted ABI classifier to choose between
 * Win64 (arch_bits == 64 && is_windows), i686 cdecl (arch_bits ==
 * 32 && is_windows), and SysV / AAPCS64 (! is_windows). */
MN_EXPORT int64_t __mn_host_arch_bits(void) {
#if defined(_WIN64) || defined(__x86_64__) || defined(__aarch64__) || defined(__powerpc64__)
    return 64;
#elif defined(__i386__) || defined(_M_IX86) || defined(__arm__)
    return 32;
#else
    return 64;
#endif
}

/* v5.9.0 DX.2: build-time-baked version constant. The build pipeline
 * passes -DMAPANARE_VERSION="\"X.Y.Z\"" sourced from the top-level
 * VERSION file when compiling this TU. Replaces the __MN_VERSION__
 * source-tree placeholder + scripts/build_stage1.py:_substitute_version()
 * dance that produced two known stale-version bugs across project
 * history (v4.28.0 forensics, v5.8.7 Windows install). Mirrors v5.8.6
 * We.1's host detection pattern. */
#ifndef MAPANARE_VERSION
#define MAPANARE_VERSION "unknown"
#endif

MN_EXPORT MnString __mn_version_string(void) {
    return __mn_str_from_cstr(MAPANARE_VERSION);
}

/* -----------------------------------------------------------------------
 * Range Iterator
 *
 * Used by `for i in start..end` loops.  The iterator is a heap-allocated
 * struct holding bounds and inclusive/exhausted flags. Values are returned
 * as i8* (inttoptr) so the LLVM IR can ptrtoint them back to i64.
 * ----------------------------------------------------------------------- */

typedef struct {
    int64_t current;
    int64_t end;
    int8_t inclusive;
    int8_t exhausted;
} MnRangeIter;

MN_EXPORT void *__mn_range(int64_t start, int64_t end) {
    MnRangeIter *iter = (MnRangeIter *)malloc(sizeof(MnRangeIter));
    if (!iter) {
        fprintf(stderr, "mapanare: out of memory in __mn_range\n");
        exit(1);
    }
    iter->current = start;
    iter->end = end;
    iter->inclusive = 0;
    iter->exhausted = 0;
    return (void *)iter;
}

MN_EXPORT void *__mn_range_inclusive(int64_t start, int64_t end) {
    MnRangeIter *iter = (MnRangeIter *)__mn_range(start, end);
    iter->inclusive = 1;
    return (void *)iter;
}

MN_EXPORT int8_t __iter_has_next(void *iter_ptr) {
    MnRangeIter *iter = (MnRangeIter *)iter_ptr;
    return !iter->exhausted &&
        (iter->current < iter->end || (iter->inclusive && iter->current == iter->end));
}

MN_EXPORT void *__iter_next(void *iter_ptr) {
    MnRangeIter *iter = (MnRangeIter *)iter_ptr;
    int64_t val = iter->current;
    /* Do not compute end + 1 or increment INT64_MAX for inclusive ranges. */
    if (val == INT64_MAX) {
        iter->exhausted = 1;
    } else {
        iter->current++;
    }
    return (void *)(intptr_t)val;
}

MN_EXPORT void __mn_range_free(void *iter_ptr) {
    free(iter_ptr);
}

/* -----------------------------------------------------------------------
 * Function Type Registry — global, static, outside LowerState
 *
 * Simple open-addressing hash table. Fixed capacity of 4096 entries.
 * Used by the self-hosted compiler to track fn name → return type
 * without polluting LowerState (which gets deep-cloned on every copy).
 * ----------------------------------------------------------------------- */

#define MN_TYPEREG_CAP 4096

typedef struct {
    char     fn_name[256];
    char     kind[64];
    char     type_name[256];
    int      occupied;
} MnTypeRegEntry;

static MnTypeRegEntry mn_type_reg[MN_TYPEREG_CAP];

/*
 * v4.28.0: the type registry used to be an unlocked global hash table
 * (v4.26.0 panel: Viper H5). Under concurrent ``__mn_type_registry_put``
 * calls, two threads could scribble on the same entry mid-probe. Reads
 * were racing with writes too. This rwlock lets many readers proceed in
 * parallel while serialising writers — the common case in the self-hosted
 * compiler is many lookups vs. rare inserts during module lowering, so a
 * reader-writer lock is the right primitive.
 *
 * Windows has no ``pthread_rwlock_t``; SRWLOCK is the native equivalent.
 */
#ifdef _WIN32
static SRWLOCK mn_typereg_lock = SRWLOCK_INIT;
static inline void mn_typereg_read_lock(void)    { AcquireSRWLockShared(&mn_typereg_lock); }
static inline void mn_typereg_read_unlock(void)  { ReleaseSRWLockShared(&mn_typereg_lock); }
static inline void mn_typereg_write_lock(void)   { AcquireSRWLockExclusive(&mn_typereg_lock); }
static inline void mn_typereg_write_unlock(void) { ReleaseSRWLockExclusive(&mn_typereg_lock); }
#else
static pthread_rwlock_t mn_typereg_lock = PTHREAD_RWLOCK_INITIALIZER;
static inline void mn_typereg_read_lock(void)    { pthread_rwlock_rdlock(&mn_typereg_lock); }
static inline void mn_typereg_read_unlock(void)  { pthread_rwlock_unlock(&mn_typereg_lock); }
static inline void mn_typereg_write_lock(void)   { pthread_rwlock_wrlock(&mn_typereg_lock); }
static inline void mn_typereg_write_unlock(void) { pthread_rwlock_unlock(&mn_typereg_lock); }
#endif

static uint32_t mn_typereg_hash(const char *s, int64_t len) {
    uint32_t h = 5381;
    for (int64_t i = 0; i < len; i++)
        h = ((h << 5) + h) + (uint8_t)s[i];
    return h;
}

MN_EXPORT void __mn_type_registry_put(MnString fn_name, MnString kind, MnString type_name) {
    if (fn_name.len <= 0 || fn_name.data == NULL) return;
    const char *fdata = mn_untag(fn_name.data);
    int64_t flen = fn_name.len > 255 ? 255 : fn_name.len;
    uint32_t idx = mn_typereg_hash(fdata, fn_name.len) % MN_TYPEREG_CAP;

    mn_typereg_write_lock();
    for (int probe = 0; probe < MN_TYPEREG_CAP; probe++) {
        uint32_t i = (idx + probe) % MN_TYPEREG_CAP;
        if (!mn_type_reg[i].occupied ||
            (mn_type_reg[i].fn_name[flen] == '\0' &&
             memcmp(mn_type_reg[i].fn_name, fdata, (size_t)flen) == 0)) {
            memcpy(mn_type_reg[i].fn_name, fdata, (size_t)flen);
            mn_type_reg[i].fn_name[flen] = '\0';

            const char *kdata = mn_untag(kind.data);
            int64_t klen = kind.len > 63 ? 63 : kind.len;
            if (kdata && klen > 0) {
                memcpy(mn_type_reg[i].kind, kdata, (size_t)klen);
            }
            mn_type_reg[i].kind[klen] = '\0';

            const char *tdata = mn_untag(type_name.data);
            int64_t tlen = type_name.len > 255 ? 255 : type_name.len;
            if (tdata && tlen > 0) {
                memcpy(mn_type_reg[i].type_name, tdata, (size_t)tlen);
            }
            mn_type_reg[i].type_name[tlen] = '\0';

            mn_type_reg[i].occupied = 1;
            mn_typereg_write_unlock();
            return;
        }
    }
    mn_typereg_write_unlock();
}

/* Caller must hold the read lock. Populates *out_kind / *out_type_name
 * with a snapshot-on-success so readers can release the lock before
 * allocating a Mapanare string from the buffers. */
static int mn_typereg_snapshot(MnString fn_name,
                                char *out_kind, size_t kind_cap,
                                char *out_type_name, size_t type_cap) {
    if (fn_name.len <= 0 || fn_name.data == NULL) return 0;
    const char *fdata = mn_untag(fn_name.data);
    uint32_t idx = mn_typereg_hash(fdata, fn_name.len) % MN_TYPEREG_CAP;

    for (int probe = 0; probe < MN_TYPEREG_CAP; probe++) {
        uint32_t i = (idx + probe) % MN_TYPEREG_CAP;
        if (!mn_type_reg[i].occupied) return 0;
        int64_t flen = fn_name.len > 255 ? 255 : fn_name.len;
        if (mn_type_reg[i].fn_name[flen] == '\0' &&
            memcmp(mn_type_reg[i].fn_name, fdata, (size_t)flen) == 0) {
            if (out_kind && kind_cap > 0) {
                strncpy(out_kind, mn_type_reg[i].kind, kind_cap - 1);
                out_kind[kind_cap - 1] = '\0';
            }
            if (out_type_name && type_cap > 0) {
                strncpy(out_type_name, mn_type_reg[i].type_name, type_cap - 1);
                out_type_name[type_cap - 1] = '\0';
            }
            return 1;
        }
    }
    return 0;
}

MN_EXPORT MnString __mn_type_registry_get_kind(MnString fn_name) {
    char kind_buf[64] = {0};
    mn_typereg_read_lock();
    int found = mn_typereg_snapshot(fn_name, kind_buf, sizeof(kind_buf), NULL, 0);
    mn_typereg_read_unlock();
    if (found) return __mn_str_from_cstr(kind_buf);
    return __mn_str_empty();
}

MN_EXPORT MnString __mn_type_registry_get_name(MnString fn_name) {
    char name_buf[256] = {0};
    mn_typereg_read_lock();
    int found = mn_typereg_snapshot(fn_name, NULL, 0, name_buf, sizeof(name_buf));
    mn_typereg_read_unlock();
    if (found) return __mn_str_from_cstr(name_buf);
    return __mn_str_empty();
}

MN_EXPORT void __mn_type_registry_clear(void) {
    mn_typereg_write_lock();
    memset(mn_type_reg, 0, sizeof(mn_type_reg));
    mn_typereg_write_unlock();
}

/* -----------------------------------------------------------------------
 * Clock / sleep — used by stdlib/time.mn
 * ----------------------------------------------------------------------- */

#ifndef _WIN32
#include <time.h>
#endif

MN_EXPORT int64_t __mn_clock_monotonic_ns(void) {
#ifndef _WIN32
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
#else
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER now;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&now);
    return (int64_t)((double)now.QuadPart / (double)freq.QuadPart * 1e9);
#endif
}

MN_EXPORT void __mn_sleep_ms(int64_t ms) {
#ifndef _WIN32
    struct timespec req;
    req.tv_sec  = ms / 1000;
    req.tv_nsec = (ms % 1000) * 1000000L;
    nanosleep(&req, NULL);
#else
    Sleep((DWORD)ms);
#endif
}

/* -----------------------------------------------------------------------
 * Dynamic `any` type — boxing / unboxing / tag inspection
 * ----------------------------------------------------------------------- */

MN_EXPORT MnValue __mn_any_box_int(int64_t v) {
    MnValue val;
    val.tag = MN_TAG_INT;
    val._pad = 0;
    val.data.i = v;
    return val;
}

MN_EXPORT MnValue __mn_any_box_float(double v) {
    MnValue val;
    val.tag = MN_TAG_FLOAT;
    val._pad = 0;
    val.data.f = v;
    return val;
}

MN_EXPORT MnValue __mn_any_box_bool(uint8_t v) {
    MnValue val;
    val.tag = MN_TAG_BOOL;
    val._pad = 0;
    val.data.b = v;
    return val;
}

MN_EXPORT int64_t __mn_any_unbox_int(MnValue v) {
    if (v.tag != MN_TAG_INT) {
        fprintf(stderr, "TypeError: expected Int, got tag %d\n", v.tag);
        abort();
    }
    return v.data.i;
}

MN_EXPORT double __mn_any_unbox_float(MnValue v) {
    if (v.tag != MN_TAG_FLOAT) {
        fprintf(stderr, "TypeError: expected Float, got tag %d\n", v.tag);
        abort();
    }
    return v.data.f;
}

MN_EXPORT int32_t __mn_any_tag(MnValue v) {
    return v.tag;
}

static const char *mn_tag_names[] = {
    "Int", "Float", "Bool", "String",
    "List", "Map", "Struct", "Enum",
    "Fn", "Option", "Result", "None",
};
#define MN_TAG_COUNT (int)(sizeof(mn_tag_names) / sizeof(mn_tag_names[0]))
static MnString mn_tag_strings[12];
static MnString mn_tag_unknown;

/*
 * v4.28.0: ``mn_init_tag_strings`` used to be a hand-rolled "if (init)
 * return; ...; init = 1" guard — the classic racy double-check without a
 * memory barrier or mutex. Two concurrent callers could both run the
 * init loop and scribble on ``mn_tag_strings[]`` at the same time. The
 * v4.26.0 panel (Mamba) flagged this as the **7th** cycle carry-forward:
 * the fix has been on the wishlist for seven review cycles without
 * landing. It lands now, on the canonical primitive for each platform:
 * ``pthread_once`` on POSIX, ``InitOnceExecuteOnce`` on Windows.
 */
#ifdef _WIN32
static INIT_ONCE mn_tag_strings_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK mn_init_tag_strings_cb(PINIT_ONCE once, PVOID param, PVOID *ctx) {
    (void)once; (void)param; (void)ctx;
    for (int i = 0; i < MN_TAG_COUNT; i++)
        mn_tag_strings[i] = __mn_str_from_cstr(mn_tag_names[i]);
    mn_tag_unknown = __mn_str_from_cstr("Unknown");
    return TRUE;
}
static void mn_init_tag_strings(void) {
    InitOnceExecuteOnce(&mn_tag_strings_once, mn_init_tag_strings_cb, NULL, NULL);
}
#else
static pthread_once_t mn_tag_strings_once = PTHREAD_ONCE_INIT;
static void mn_init_tag_strings_impl(void) {
    for (int i = 0; i < MN_TAG_COUNT; i++)
        mn_tag_strings[i] = __mn_str_from_cstr(mn_tag_names[i]);
    mn_tag_unknown = __mn_str_from_cstr("Unknown");
}
static void mn_init_tag_strings(void) {
    pthread_once(&mn_tag_strings_once, mn_init_tag_strings_impl);
}
#endif

MN_EXPORT MnString __mn_any_typename(MnValue v) {
    mn_init_tag_strings();
    int idx = v.tag;
    if (idx >= 0 && idx < MN_TAG_COUNT) {
        return mn_tag_strings[idx];
    }
    return mn_tag_unknown;
}

/* -----------------------------------------------------------------------
 * v5.14.1 B.5/B.6: __mn_indent_to_braces — colon-block preprocessor.
 *
 * Bootstrap mirror of `mapanare/parser.py::_indent_to_braces`. Lives in
 * the C runtime rather than `.mn` because the bootstrap lower at v5.14.0
 * has two pathologies that fire on a port of this algorithm:
 *
 *   1. `String.split()` returns a `List<String>` whose elements read
 *      back as garbage when indexed locally (a subsequent
 *      `let p: String = lines[i]` sees a mangled value). Indexing
 *      through a function parameter works.
 *
 *   2. A function with deep nested if/else chains and short-circuit
 *      ops can emit IR with a `phi` whose entries don't match its
 *      block's predecessors, failing llvm-as verification. Stage2.ll
 *      breaks → strict 3-stage fixed point regresses.
 *
 * Routing through C sidesteps both: this code is plain C, compiled by
 * gcc/clang directly into libmapanare_rt.a, and bypasses the bootstrap
 * lower entirely. The Mapanare side is a one-line `extern "C" fn` decl
 * in `mapanare/self/parser.mn` and a single call before `tokenize()`.
 *
 * Both this and `_indent_to_braces` MUST produce byte-identical output
 * on every parseable golden — the v5.14.1 cross-bootstrap test
 * (`tests/bootstrap/test_indent_preprocessor.py`) is the oracle.
 * Any divergence on the corpus is a test failure.
 *
 * Algorithm, briefly (mirrors the Python reference line-by-line):
 *   - Lines ending with ':' open a block (replaced with '{').
 *   - Dedent closes blocks ('}' inserted).
 *   - struct/enum/match bodies get trailing commas inserted between
 *     siblings; the last child of a `match` deliberately does NOT
 *     get a trailing comma (the LALR grammar accepts the trailing
 *     comma in the rule shape but rejects it in practice).
 *   - Brace-style code passes through unchanged (mixed brace+colon
 *     in one file is legal; this only rewrites the colon lines).
 *   - Continuation keywords ('else', 'sino', 'else if', 'sino si')
 *     re-open the previous block on the same logical line.
 *   - Fast path: if no line ends with ':' (after rstrip), the source
 *     is returned unchanged.
 * ----------------------------------------------------------------------- */

/* Heap-allocated dynamic char array used as a scratch line buffer.
 * Grows via realloc; freed by the caller. */
typedef struct { char *data; int64_t len; int64_t cap; } MnIB_LineBuf;

/* List of fully-formed output lines. Each line is a malloc'd buffer
 * we own. Indices into `lines` are stable for the duration of the
 * preprocessor run, which is what makes the comma back-patch sound. */
typedef struct {
    MnIB_LineBuf *items;
    int64_t       len;
    int64_t       cap;
} MnIB_LineList;

/* Indent stack frame, mirrors the Python triple
 * (level, needs_comma, prev_child_idx). */
typedef struct {
    int64_t level;
    int64_t needs_comma;     /* parent body is comma-separated */
    int64_t prev_child_idx;  /* -1 = no previous child yet */
} MnIB_Frame;

typedef struct {
    MnIB_Frame *items;
    int64_t     len;
    int64_t     cap;
} MnIB_FrameStack;

static void mn_ib_buf_init(MnIB_LineBuf *b) {
    b->data = NULL; b->len = 0; b->cap = 0;
}

static void mn_ib_buf_reset(MnIB_LineBuf *b) {
    if (b->data) free(b->data);
    b->data = NULL; b->len = 0; b->cap = 0;
}

static void mn_ib_buf_grow(MnIB_LineBuf *b, int64_t needed) {
    if (b->cap >= needed) return;
    int64_t new_cap = b->cap < 16 ? 16 : b->cap;
    while (new_cap < needed) new_cap *= 2;
    char *new_data = (char *)realloc(b->data, (size_t)new_cap);
    if (!new_data) { fprintf(stderr, "mapanare: oom in indent_to_braces\n"); exit(1); }
    b->data = new_data;
    b->cap = new_cap;
}

static void mn_ib_buf_append(MnIB_LineBuf *b, const char *s, int64_t n) {
    if (n <= 0) return;
    mn_ib_buf_grow(b, b->len + n);
    memcpy(b->data + b->len, s, (size_t)n);
    b->len += n;
}

static void mn_ib_buf_append_char(MnIB_LineBuf *b, char c) {
    mn_ib_buf_grow(b, b->len + 1);
    b->data[b->len++] = c;
}

static void mn_ib_buf_take(MnIB_LineBuf *b, MnIB_LineBuf *out) {
    *out = *b;
    b->data = NULL; b->len = 0; b->cap = 0;
}

/* Move-by-value: claim ownership of `src`'s buffer; src is reset. */
static void mn_ib_lines_push(MnIB_LineList *L, MnIB_LineBuf *src) {
    if (L->len >= L->cap) {
        int64_t new_cap = L->cap < 8 ? 8 : L->cap * 2;
        L->items = (MnIB_LineBuf *)realloc(L->items, (size_t)new_cap * sizeof(MnIB_LineBuf));
        if (!L->items) { fprintf(stderr, "mapanare: oom in indent_to_braces\n"); exit(1); }
        L->cap = new_cap;
    }
    mn_ib_buf_take(src, &L->items[L->len]);
    L->len += 1;
}

/* Length of the code in a line, without a `//` comment and the spaces before
 * it. Mirrors `_end_of_code` in mapanare/parser.py. */
static int64_t mn_ib_end_of_code(const MnIB_LineBuf *b) {
    char quote = 0;
    int64_t i = 0;
    while (i < b->len) {
        char c = b->data[i];
        if (quote) {
            if (c == '\\') i++;
            else if (c == quote) quote = 0;
        } else if (c == '"' || c == '\'') {
            quote = c;
        } else if (c == '/' && i + 1 < b->len && b->data[i + 1] == '/') {
            break;
        }
        i++;
    }
    if (i > b->len) i = b->len;
    while (i > 0 && (b->data[i - 1] == ' ' || b->data[i - 1] == '\t' || b->data[i - 1] == '\r')) i--;
    return i;
}

/* Put `,` after the code of the line at index `idx` (used by the comma back-patch). */
static void mn_ib_lines_append_comma_to(MnIB_LineList *L, int64_t idx) {
    if (idx < 0 || idx >= L->len) return;
    MnIB_LineBuf *b = &L->items[idx];
    int64_t end = mn_ib_end_of_code(b);
    mn_ib_buf_append_char(b, ',');
    memmove(b->data + end + 1, b->data + end, (size_t)(b->len - 1 - end));
    b->data[end] = ',';
}

/* True if the code of the line at idx ends with `,`. */
static int mn_ib_line_rstripped_ends_with_comma(MnIB_LineList *L, int64_t idx) {
    if (idx < 0 || idx >= L->len) return 0;
    int64_t end = mn_ib_end_of_code(&L->items[idx]);
    return end > 0 && L->items[idx].data[end - 1] == ',';
}

static void mn_ib_stack_push(MnIB_FrameStack *S, int64_t lvl, int64_t nc, int64_t prev) {
    if (S->len >= S->cap) {
        int64_t new_cap = S->cap < 8 ? 8 : S->cap * 2;
        S->items = (MnIB_Frame *)realloc(S->items, (size_t)new_cap * sizeof(MnIB_Frame));
        if (!S->items) { fprintf(stderr, "mapanare: oom in indent_to_braces\n"); exit(1); }
        S->cap = new_cap;
    }
    S->items[S->len].level = lvl;
    S->items[S->len].needs_comma = nc;
    S->items[S->len].prev_child_idx = prev;
    S->len += 1;
}

/* String-view helpers that operate on a (char*, len) slice without
 * allocating. The preprocessor only needs prefix / suffix / contains
 * checks, all of which are trivial on byte arrays. */

static int mn_ib_starts_with(const char *s, int64_t n, const char *kw) {
    int64_t k = (int64_t)strlen(kw);
    if (k > n) return 0;
    for (int64_t i = 0; i < k; i++) if (s[i] != kw[i]) return 0;
    return 1;
}

static int mn_ib_ends_with_byte(const char *s, int64_t n, char c) {
    if (n <= 0) return 0;
    return s[n - 1] == c ? 1 : 0;
}

static int64_t mn_ib_count_leading_spaces(const char *s, int64_t n) {
    int64_t i = 0;
    while (i < n && s[i] == ' ') i++;
    return i;
}

/* rstrip start..end-of-line for space, tab, CR. Returns new logical length. */
static int64_t mn_ib_rstrip_len(const char *s, int64_t n) {
    int64_t e = n;
    while (e > 0) {
        char c = s[e - 1];
        if (c != ' ' && c != '\t' && c != '\r') break;
        e--;
    }
    return e;
}

/* lstrip space + tab. Returns first index >= start that is non-whitespace. */
static int64_t mn_ib_lstrip_off(const char *s, int64_t n) {
    int64_t i = 0;
    while (i < n && (s[i] == ' ' || s[i] == '\t')) i++;
    return i;
}

/* Mirrors Python's continuation boundary check:
 * starts_with(kw) AND (n == kw_len OR next char in {' ', ':', '{'}). */
static int mn_ib_kw_match(const char *s, int64_t n, const char *kw) {
    if (!mn_ib_starts_with(s, n, kw)) return 0;
    int64_t k = (int64_t)strlen(kw);
    if (n == k) return 1;
    char nc = s[k];
    return (nc == ' ' || nc == ':' || nc == '{') ? 1 : 0;
}

static int mn_ib_is_continuation(const char *s, int64_t n) {
    /* Order: longest first so `else` doesn't shadow `else if`. */
    if (mn_ib_kw_match(s, n, "sino si")) return 1;
    if (mn_ib_kw_match(s, n, "else if")) return 1;
    if (mn_ib_kw_match(s, n, "else"))    return 1;
    if (mn_ib_kw_match(s, n, "sino"))    return 1;
    return 0;
}

static int mn_ib_opener_needs_comma(const char *body, int64_t n) {
    if (mn_ib_starts_with(body, n, "struct ")) return 1;
    if (mn_ib_starts_with(body, n, "enum "))   return 1;
    if (mn_ib_starts_with(body, n, "match "))  return 1;
    if (mn_ib_starts_with(body, n, "pub struct ")) return 1;
    if (mn_ib_starts_with(body, n, "pub enum "))   return 1;
    /* A match may also be a value: `let n = match o:`. */
    int in_str = 0;
    int64_t word = 0, before = 0, before_len = -1;
    for (int64_t i = 0; i < n; i++) {
        char c = body[i];
        if (in_str) {
            if (c == '\\') i++;
            else if (c == in_str) in_str = 0;
        } else if (c == '"' || c == '\'') {
            in_str = c;
        } else if (c == '/' && i + 1 < n && body[i + 1] == '/') {
            break;
        } else if (c == ' ') {
            const char *prev = body + before;
            if (i - word == 5 && memcmp(body + word, "match", 5) == 0 &&
                ((before_len == 1 && prev[0] == '=') ||
                 (before_len == 2 && (memcmp(prev, "=>", 2) == 0 || memcmp(prev, "da", 2) == 0)) ||
                 (before_len == 6 && memcmp(prev, "return", 6) == 0)))
                return 1;
            before = word;
            before_len = i - word;
            word = i + 1;
        }
    }
    return 0;
}

/* True if (s, n) contains byte c. */
static int mn_ib_contains_byte(const char *s, int64_t n, char c) {
    for (int64_t i = 0; i < n; i++) if (s[i] == c) return 1;
    return 0;
}

/* True if (s, n) contains byte c OUTSIDE string/char literals and
 * outside `//` line comments. v5.48.1 Te.3.D.5.1: used by the
 * single-line guard to ignore `{` that appears only inside a string
 * literal (e.g. `if ch == "{": stmt`). Mirrors the Python
 * `_mask_strings_chars` walk inline without allocating a shadow buffer.
 */
static int mn_ib_contains_byte_unquoted(const char *s, int64_t n, char c) {
    int in_str = 0, in_char = 0;
    int64_t i = 0;
    while (i < n) {
        char ch = s[i];
        if (in_str) {
            if (ch == '\\' && i + 1 < n) { i += 2; continue; }
            if (ch == '"') in_str = 0;
            i += 1;
            continue;
        }
        if (in_char) {
            if (ch == '\\' && i + 1 < n) { i += 2; continue; }
            if (ch == '\'') in_char = 0;
            i += 1;
            continue;
        }
        if (ch == '/' && i + 1 < n && s[i + 1] == '/') return 0;
        if (ch == '"') { in_str = 1; i += 1; continue; }
        if (ch == '\'') { in_char = 1; i += 1; continue; }
        if (ch == c) return 1;
        i += 1;
    }
    return 0;
}

/* -----------------------------------------------------------------------
 * v5.48.1 Te.3.D.4.1: single-line colon block helpers (C mirror of the
 * Python helpers added in v5.48.0 at mapanare/parser.py:2105-2257).
 *
 * These mirror the Python helpers byte-for-byte. The cross-bootstrap
 * test (tests/bootstrap/test_indent_preprocessor.py) is the oracle —
 * if any helper diverges from its Python counterpart on any v5.48.1
 * fixture, the C side has the bug.
 * ----------------------------------------------------------------------- */

/* Detect `<head>: <body>` shape on a single logical line.
 *
 * Returns 1 if a top-level (depth-0) `:` splits the (content, n) slice
 * into a non-empty head and a non-empty body. Out-pointers receive
 * head_off / head_len (head is content[:i].rstrip()) and body_off /
 * body_len (body is content[i+1:].lstrip()). Returns 0 otherwise.
 *
 * Skips colons inside parentheses / brackets / braces, string literals,
 * and char literals. Bails on `//` line comments. Skips `::` namespace
 * operator (both prefix and suffix forms).
 *
 * Caller decides whether the returned head is a statement-block opener
 * via mn_ib_is_single_line_stmt_head and whether to migrate.
 *
 * Mirrors mapanare/parser.py::_split_inline_colon_body.
 */
static int mn_ib_split_inline_colon(const char *content, int64_t n,
                                     int64_t *out_head_off, int64_t *out_head_len,
                                     int64_t *out_body_off, int64_t *out_body_len)
{
    int64_t depth = 0;
    int in_str = 0, in_char = 0;
    int64_t i = 0;
    while (i < n) {
        char ch = content[i];
        if (in_str) {
            if (ch == '\\' && i + 1 < n) { i += 2; continue; }
            if (ch == '"') in_str = 0;
            i += 1;
            continue;
        }
        if (in_char) {
            if (ch == '\\' && i + 1 < n) { i += 2; continue; }
            if (ch == '\'') in_char = 0;
            i += 1;
            continue;
        }
        if (ch == '"') { in_str = 1; i += 1; continue; }
        if (ch == '\'') { in_char = 1; i += 1; continue; }
        if (ch == '/' && i + 1 < n && content[i + 1] == '/') return 0;
        if (ch == '(' || ch == '[' || ch == '{') {
            depth += 1;
        } else if (ch == ')' || ch == ']' || ch == '}') {
            if (depth > 0) depth -= 1;
        } else if (ch == ':' && depth == 0) {
            /* Skip `::` namespace operator (symmetric: a colon adjacent
             * to another colon either side is part of an operator). */
            if (i + 1 < n && content[i + 1] == ':') { i += 2; continue; }
            if (i > 0 && content[i - 1] == ':') { i += 1; continue; }
            int64_t head_len = mn_ib_rstrip_len(content, i);
            int64_t body_off_raw = i + 1;
            int64_t body_lstrip = mn_ib_lstrip_off(content + body_off_raw, n - body_off_raw);
            int64_t body_off = body_off_raw + body_lstrip;
            int64_t body_len = n - body_off;
            if (head_len <= 0 || body_len <= 0) return 0;
            *out_head_off = 0;
            *out_head_len = head_len;
            *out_body_off = body_off;
            *out_body_len = body_len;
            return 1;
        }
        i += 1;
    }
    return 0;
}

/* True iff (head, hn) is the head of a single-line statement block
 * (`if x`, `fn main()`, `while ready()`) or a continuation
 * (`else`, `else if x`, `sino si x`). Comma-body heads (struct/enum/
 * match/tipo/modo/way) and block-only heads (trait/impl/agent) return
 * false — those bodies need the multi-line block grammar.
 *
 * Mirrors mapanare/parser.py::_is_single_line_stmt_head.
 */
static int mn_ib_is_single_line_stmt_head(const char *head, int64_t hn) {
    /* strip */
    int64_t lo = mn_ib_lstrip_off(head, hn);
    const char *s = head + lo;
    int64_t n = mn_ib_rstrip_len(s, hn - lo);

    /* Strip a leading "} " continuation closer if present. */
    if (n >= 2 && s[0] == '}' && s[1] == ' ') {
        s += 2; n -= 2;
        int64_t off = mn_ib_lstrip_off(s, n);
        s += off; n -= off;
    }

    /* Strip optional modifier prefixes (`pub `, `async `, `extern `).
     * Loop because they may stack (`pub async fn`). */
    static const char *prefs[] = { "pub ", "async ", "extern ", NULL };
    int changed = 1;
    while (changed) {
        changed = 0;
        for (int pi = 0; prefs[pi]; pi++) {
            if (mn_ib_starts_with(s, n, prefs[pi])) {
                int64_t k = (int64_t)strlen(prefs[pi]);
                s += k; n -= k;
                int64_t off = mn_ib_lstrip_off(s, n);
                s += off; n -= off;
                changed = 1;
                break;
            }
        }
    }

    static const char *stmt_kws[] = {
        "fn", "if", "si", "while", "mien", "for", "cada", NULL
    };
    for (int ki = 0; stmt_kws[ki]; ki++) {
        const char *kw = stmt_kws[ki];
        int64_t k = (int64_t)strlen(kw);
        if (n == k && memcmp(s, kw, (size_t)k) == 0) return 1;
        if (n > k && memcmp(s, kw, (size_t)k) == 0) {
            char nc = s[k];
            if (nc == ' ' || nc == '(' || nc == '<') return 1;
        }
    }

    static const char *cont_kws[] = { "else", "sino", NULL };
    for (int ki = 0; cont_kws[ki]; ki++) {
        const char *kw = cont_kws[ki];
        int64_t k = (int64_t)strlen(kw);
        if (n == k && memcmp(s, kw, (size_t)k) == 0) return 1;
        if (n > k && memcmp(s, kw, (size_t)k) == 0 && s[k] == ' ') return 1;
    }
    return 0;
}

/* Append the recursive rewrite of (body, body_n) to `out`.
 * If body itself parses as `<head>: <body2>` with a stmt-block head,
 * emits `<head> { <rewrite(body2)> }`. Otherwise appends body verbatim.
 * Bounded recursion: each level strips one `<head>:` prefix.
 *
 * Mirrors mapanare/parser.py::_rewrite_inline_colon_body.
 */
static void mn_ib_rewrite_inline_colon_body(MnIB_LineBuf *out,
                                             const char *body, int64_t body_n)
{
    int64_t h_off, h_len, b_off, b_len;
    if (!mn_ib_split_inline_colon(body, body_n, &h_off, &h_len, &b_off, &b_len)) {
        mn_ib_buf_append(out, body, body_n);
        return;
    }
    if (!mn_ib_is_single_line_stmt_head(body + h_off, h_len)) {
        mn_ib_buf_append(out, body, body_n);
        return;
    }
    mn_ib_buf_append(out, body + h_off, h_len);
    mn_ib_buf_append(out, " { ", 3);
    mn_ib_rewrite_inline_colon_body(out, body + b_off, b_len);
    mn_ib_buf_append(out, " }", 2);
}

/* Append normalized `<head>` to `out`. If head is `fn name` or
 * `fn name -> Ret`, emits `fn name()` or `fn name() -> Ret`; otherwise
 * appends head verbatim.
 *
 * Mirrors mapanare/parser.py::_normalize_fn_zero_arg_head.
 */
static void mn_ib_normalize_fn_zero_arg_head(MnIB_LineBuf *out,
                                              const char *head, int64_t hn)
{
    if (!mn_ib_starts_with(head, hn, "fn ")) {
        mn_ib_buf_append(out, head, hn);
        return;
    }
    if (mn_ib_contains_byte(head, hn, '(')) {
        mn_ib_buf_append(out, head, hn);
        return;
    }
    /* Skip "fn ", lstrip whitespace. */
    int64_t off = 3;
    while (off < hn && (head[off] == ' ' || head[off] == '\t')) off++;
    /* fn_name spans [off, end) where end is the rstripped boundary. */
    int64_t end = mn_ib_rstrip_len(head, hn);
    if (end < off) end = off;
    int64_t fn_len = end - off;
    /* Search for "->" inside fn_name. */
    int64_t arrow_idx = -1;
    for (int64_t j = 0; j + 1 < fn_len; j++) {
        if (head[off + j] == '-' && head[off + j + 1] == '>') {
            arrow_idx = j;
            break;
        }
    }
    if (arrow_idx >= 0) {
        const char *np = head + off;
        int64_t np_len = arrow_idx;
        int64_t np_lo = mn_ib_lstrip_off(np, np_len);
        int64_t np_hi = mn_ib_rstrip_len(np + np_lo, np_len - np_lo);
        const char *rp = head + off + arrow_idx + 2;
        int64_t rp_len = fn_len - arrow_idx - 2;
        int64_t rp_lo = mn_ib_lstrip_off(rp, rp_len);
        int64_t rp_hi = mn_ib_rstrip_len(rp + rp_lo, rp_len - rp_lo);
        mn_ib_buf_append(out, "fn ", 3);
        mn_ib_buf_append(out, np + np_lo, np_hi);
        mn_ib_buf_append(out, "() -> ", 6);
        mn_ib_buf_append(out, rp + rp_lo, rp_hi);
    } else {
        mn_ib_buf_append(out, "fn ", 3);
        mn_ib_buf_append(out, head + off, fn_len);
        mn_ib_buf_append(out, "()", 2);
    }
}

/* Emit `level` 4-space indent groups into `out`. */
static void mn_ib_emit_indent(MnIB_LineBuf *out, int64_t level) {
    for (int64_t i = 0; i < level; i++) {
        mn_ib_buf_append(out, "    ", 4);
    }
}

/* Fast-path detector: any non-comment line ending in ':' OR any
 * non-comment line whose stripped content begins with a known
 * single-line statement-keyword prefix hint AND contains ':'. Walks the
 * source byte-by-byte; matches the Python `any(...)` pre-check at the
 * top of `_indent_to_braces`.
 *
 * v5.48.1 Te.3.D.4.2: extended with prefix-hint check so that lines
 * like `if x: stmt`, `fn main(): print(1)`, `else: stmt` route through
 * the slow path even though they do not end with ':'. The check
 * mirrors the Python `_SINGLE_LINE_PREFIX_HINT` tuple.
 */
static int mn_ib_has_colon_blocks(const char *src, int64_t n) {
    /* Order: longer prefixes first where ambiguous. The list mirrors
     * the Python _SINGLE_LINE_PREFIX_HINT verbatim. */
    static const char *PREFIX_HINT[] = {
        "if ", "si ", "while ", "mien ", "for ", "cada ",
        "fn ", "pub ", "async ", "extern ",
        /* `else`/`sino` matched without trailing space because they may
         * be followed by `:` directly (`else:` / `sino:`) or by `if`/
         * `si` (`else if x: ...` / `sino si x: ...`). */
        "else", "sino", "} else", "} sino",
        NULL
    };
    int64_t i = 0;
    while (i < n) {
        int64_t line_start = i;
        while (i < n && src[i] != '\n') i++;
        int64_t line_len = i - line_start;
        int64_t end = mn_ib_rstrip_len(src + line_start, line_len);
        if (end > 0) {
            int64_t off = mn_ib_lstrip_off(src + line_start, end);
            int64_t inner_len = end - off;
            if (inner_len > 0) {
                /* not blank */
                int is_comment = 0;
                const char *content = src + line_start + off;
                if (content[0] == '#') is_comment = 1;
                else if (inner_len >= 2 && content[0] == '/' && content[1] == '/') is_comment = 1;
                if (!is_comment) {
                    if (mn_ib_ends_with_byte(src + line_start, end, ':')) return 1;
                    /* v5.48.1 Te.3.D.4.2: prefix-hint + contains-colon. */
                    if (mn_ib_contains_byte(content, inner_len, ':')) {
                        for (int pi = 0; PREFIX_HINT[pi]; pi++) {
                            if (mn_ib_starts_with(content, inner_len, PREFIX_HINT[pi])) {
                                return 1;
                            }
                        }
                    }
                }
            }
        }
        if (i < n) i++;  /* skip '\n' */
    }
    return 0;
}

/* Emit a non-block content line into `out`, doing the sibling-comma
 * back-patch on the previous child of the innermost block when that
 * block is comma-separated. Mirrors Python's `_emit_content`. */
static void mn_ib_emit_content(MnIB_LineList *out, MnIB_FrameStack *S,
                                const char *prefix, int64_t plen,
                                const char *content, int64_t clen)
{
    MnIB_Frame *top = &S->items[S->len - 1];
    if (top->needs_comma && top->prev_child_idx >= 0) {
        if (!mn_ib_line_rstripped_ends_with_comma(out, top->prev_child_idx)) {
            mn_ib_lines_append_comma_to(out, top->prev_child_idx);
        }
    }
    MnIB_LineBuf line;
    mn_ib_buf_init(&line);
    mn_ib_buf_append(&line, prefix, plen);
    mn_ib_buf_append(&line, content, clen);
    mn_ib_lines_push(out, &line);
    top->prev_child_idx = out->len - 1;
}

MN_EXPORT MnString __mn_indent_to_braces(MnString source) {
    int64_t n_src = (int64_t)source.len;
    const char *src = source.data;

    /* Fast path: brace-only source returns a fresh copy (NOT the input
     * MnString aliased) — every caller treats the result as a separately
     * drop-tracked String, so returning ``source`` directly produced a
     * double-free at function-end drop glue when both ``source`` and the
     * returned ``preprocessed`` were freed. The aliasing was load-bearing
     * for the v5.14.1 fast-path performance claim, but post-v5.17.0 the
     * self-host is colon-style, the corpus split has flipped, and one
     * memcpy of a source file is negligible. Surfaced by
     * ``tests/bootstrap/test_indent_preprocessor.py::
     * test_fixture_matches_python[brace_only_passthrough]`` running the
     * ``mnc-stage1 preprocess`` subcommand on ``fn main() { print(1) }``. */
    if (!mn_ib_has_colon_blocks(src, n_src)) {
        return __mn_str_from_parts(src, n_src);
    }

    MnIB_LineList out = { NULL, 0, 0 };
    MnIB_FrameStack stack = { NULL, 0, 0 };
    /* Initial frame: level=0, no comma, no previous child. */
    mn_ib_stack_push(&stack, 0, 0, -1);

    /* Indent buffer reused for every prefix we emit. */
    MnIB_LineBuf indent_buf;
    mn_ib_buf_init(&indent_buf);

    int64_t pos = 0;
    while (pos <= n_src) {
        /* Find the next newline (or EOF). */
        int64_t line_start = pos;
        int64_t i = pos;
        while (i < n_src && src[i] != '\n') i++;
        int64_t raw_len = i - line_start;
        const char *raw = src + line_start;

        /* Empty / whitespace-only: emit raw and continue. Python preserves
         * leading whitespace exactly on these lines. */
        int64_t stripped_len = mn_ib_rstrip_len(raw, raw_len);
        if (stripped_len == 0) {
            MnIB_LineBuf line;
            mn_ib_buf_init(&line);
            mn_ib_buf_append(&line, raw, raw_len);
            mn_ib_lines_push(&out, &line);
            if (i >= n_src) break;
            pos = i + 1;
            continue;
        }

        int64_t spaces = mn_ib_count_leading_spaces(raw, raw_len);
        int64_t level = spaces / 4;

        /* Comment-only line: close blocks for dedent (so the `}` lands
         * above the comment), then emit raw unchanged. */
        int64_t lstrip_off = mn_ib_lstrip_off(raw, stripped_len);
        const char *content = raw + lstrip_off;
        int64_t content_len = stripped_len - lstrip_off;

        int is_comment = 0;
        if (content_len > 0) {
            if (content[0] == '#') is_comment = 1;
            else if (content_len >= 2 && content[0] == '/' && content[1] == '/') is_comment = 1;
        }
        if (is_comment) {
            while (level < stack.items[stack.len - 1].level) {
                stack.len -= 1;
                indent_buf.len = 0;
                mn_ib_emit_indent(&indent_buf, stack.items[stack.len - 1].level);
                MnIB_LineBuf cl;
                mn_ib_buf_init(&cl);
                mn_ib_buf_append(&cl, indent_buf.data, indent_buf.len);
                mn_ib_buf_append_char(&cl, '}');
                mn_ib_lines_push(&out, &cl);
                /* v5.50.0 Te.3.E.2: closer is the new last child of
                 * the parent block — without this the next sibling's
                 * comma lands on the opener line, not the closer. */
                stack.items[stack.len - 1].prev_child_idx = out.len - 1;
            }
            MnIB_LineBuf line;
            mn_ib_buf_init(&line);
            mn_ib_buf_append(&line, raw, raw_len);
            mn_ib_lines_push(&out, &line);
            if (i >= n_src) break;
            pos = i + 1;
            continue;
        }

        /* Continuation (else/sino) — must be detected before dedent close,
         * because the dedent target IS the close. */
        if (mn_ib_is_continuation(content, content_len)) {
            /* v5.17.0 Sh.A.1: pop nested colon-blocks until the stack
             * matches this continuation's level. Each inner pop emits
             * a `}` close brace; the outermost popped block then gets
             * the `} CONTINUATION {` form. Without this, multi-level
             * dedent on `else:` (e.g. `else:` at level 0 after content
             * at level 2) leaves intermediate blocks unclosed. Mirrors
             * the Python `_indent_to_braces` fix. */
            while (stack.items[stack.len - 1].level > level + 1) {
                stack.len -= 1;
                indent_buf.len = 0;
                mn_ib_emit_indent(&indent_buf, stack.items[stack.len - 1].level);
                MnIB_LineBuf cl;
                mn_ib_buf_init(&cl);
                mn_ib_buf_append(&cl, indent_buf.data, indent_buf.len);
                mn_ib_buf_append_char(&cl, '}');
                mn_ib_lines_push(&out, &cl);
                stack.items[stack.len - 1].prev_child_idx = out.len - 1;  /* v5.50.0 Te.3.E.2 */
            }
            MnIB_Frame *top = &stack.items[stack.len - 1];
            if (top->level > level) {
                stack.len -= 1;
                indent_buf.len = 0;
                mn_ib_emit_indent(&indent_buf, level);
                int line_ends_colon = mn_ib_ends_with_byte(raw, stripped_len, ':');
                /* v5.48.1 Te.3.D.4.3: single-line continuation body
                 * (`else: stmt`, `else if x: stmt`). Mirrors the
                 * Python pre-check in the continuation branch of
                 * _indent_to_braces — emits `} <head> { <body> }`
                 * inline, no indent_stack push. */
                int handled_single_line = 0;
                if (!line_ends_colon) {
                    int64_t h_off, h_len, b_off, b_len;
                    if (mn_ib_split_inline_colon(content, content_len,
                                                  &h_off, &h_len,
                                                  &b_off, &b_len)
                        && mn_ib_is_single_line_stmt_head(content + h_off, h_len)) {
                        MnIB_LineBuf line;
                        mn_ib_buf_init(&line);
                        mn_ib_buf_append(&line, indent_buf.data, indent_buf.len);
                        mn_ib_buf_append(&line, "} ", 2);
                        mn_ib_normalize_fn_zero_arg_head(&line, content + h_off, h_len);
                        mn_ib_buf_append(&line, " { ", 3);
                        mn_ib_rewrite_inline_colon_body(&line, content + b_off, b_len);
                        mn_ib_buf_append(&line, " }", 2);
                        mn_ib_lines_push(&out, &line);
                        handled_single_line = 1;
                    }
                }
                if (!handled_single_line) {
                    MnIB_LineBuf line;
                    mn_ib_buf_init(&line);
                    mn_ib_buf_append(&line, indent_buf.data, indent_buf.len);
                    if (line_ends_colon) {
                        /* `} body {` */
                        int64_t body_len = mn_ib_rstrip_len(content, content_len - 1);
                        mn_ib_buf_append(&line, "} ", 2);
                        mn_ib_buf_append(&line, content, body_len);
                        mn_ib_buf_append(&line, " {", 2);
                        mn_ib_lines_push(&out, &line);
                        /* Push frame with needs_comma=false. */
                        mn_ib_stack_push(&stack, level + 1, 0, -1);
                    } else {
                        mn_ib_buf_append(&line, "} ", 2);
                        mn_ib_buf_append(&line, content, content_len);
                        mn_ib_lines_push(&out, &line);
                    }
                }
            } else {
                /* Continuation at same level: emit as content. */
                indent_buf.len = 0;
                mn_ib_emit_indent(&indent_buf, level);
                mn_ib_emit_content(&out, &stack,
                                   indent_buf.data, indent_buf.len,
                                   content, content_len);
            }
            if (i >= n_src) break;
            pos = i + 1;
            continue;
        }

        /* Close blocks for dedent. */
        while (level < stack.items[stack.len - 1].level) {
            stack.len -= 1;
            indent_buf.len = 0;
            mn_ib_emit_indent(&indent_buf, stack.items[stack.len - 1].level);
            MnIB_LineBuf cl;
            mn_ib_buf_init(&cl);
            mn_ib_buf_append(&cl, indent_buf.data, indent_buf.len);
            mn_ib_buf_append_char(&cl, '}');
            mn_ib_lines_push(&out, &cl);
            stack.items[stack.len - 1].prev_child_idx = out.len - 1;  /* v5.50.0 Te.3.E.2 */
        }

        /* v5.48.1 Te.3.D.4.3: single-line statement-block colon
         * detection. If the line is `<head>: <body>` where the head
         * is a known stmt-block opener and the body is a single
         * statement, rewrite to `<head> { <body> }` inline (no
         * indent_stack push). The `'{' not in content` guard mirrors
         * the Python protection — handles `fn max<T: Ord>(...) {`
         * (multi-line opener with type-param colon) correctly.
         *
         * v5.48.1 Te.3.D.5.1: guard checks `{` OUTSIDE string/char
         * literals so lines like `if ch == "{": stmt` (the `{` is
         * inside a string literal in `lexer.mn`) still single-line-
         * migrate. Without the unquoted check the preprocessor
         * preserved them as colon form which the LALR parser then
         * rejected with `Unexpected ':' — expected '{'`. */
        if (!mn_ib_ends_with_byte(raw, stripped_len, ':') &&
            !mn_ib_contains_byte_unquoted(content, content_len, '{'))
        {
            int64_t h_off, h_len, b_off, b_len;
            if (mn_ib_split_inline_colon(content, content_len,
                                          &h_off, &h_len, &b_off, &b_len)
                && mn_ib_is_single_line_stmt_head(content + h_off, h_len)) {
                indent_buf.len = 0;
                mn_ib_emit_indent(&indent_buf, level);
                MnIB_LineBuf line;
                mn_ib_buf_init(&line);
                mn_ib_buf_append(&line, indent_buf.data, indent_buf.len);
                mn_ib_normalize_fn_zero_arg_head(&line, content + h_off, h_len);
                mn_ib_buf_append(&line, " { ", 3);
                mn_ib_rewrite_inline_colon_body(&line, content + b_off, b_len);
                mn_ib_buf_append(&line, " }", 2);
                /* Sibling-comma back-patch if parent block is comma-
                 * separated (rare for single-line, kept for symmetry
                 * with the Python implementation). */
                MnIB_Frame *top = &stack.items[stack.len - 1];
                if (top->needs_comma && top->prev_child_idx >= 0) {
                    if (!mn_ib_line_rstripped_ends_with_comma(&out, top->prev_child_idx)) {
                        mn_ib_lines_append_comma_to(&out, top->prev_child_idx);
                    }
                }
                mn_ib_lines_push(&out, &line);
                top->prev_child_idx = out.len - 1;
                if (i >= n_src) break;
                pos = i + 1;
                continue;
            }
        }

        if (mn_ib_ends_with_byte(raw, stripped_len, ':')) {
            /* Block opener: emit `body {` on this line and push a new frame. */
            int64_t body_len = mn_ib_rstrip_len(content, content_len - 1);
            indent_buf.len = 0;
            mn_ib_emit_indent(&indent_buf, level);

            MnIB_LineBuf line;
            mn_ib_buf_init(&line);
            mn_ib_buf_append(&line, indent_buf.data, indent_buf.len);

            /* `fn name:` (zero-arg, no parens) gets paren insertion.
             * Mirrors the Python special case verbatim. */
            int has_paren = 0;
            for (int64_t j = 0; j < body_len; j++) if (content[j] == '(') { has_paren = 1; break; }
            if (mn_ib_starts_with(content, body_len, "fn ") && !has_paren) {
                /* lstrip after "fn " then look for "->" to split name and ret. */
                int64_t after_off = 3;
                while (after_off < body_len && (content[after_off] == ' ' || content[after_off] == '\t')) after_off++;
                int64_t arrow_idx = -1;
                for (int64_t j = after_off; j + 1 < body_len; j++) {
                    if (content[j] == '-' && content[j + 1] == '>') { arrow_idx = j; break; }
                }
                if (arrow_idx >= 0) {
                    int64_t name_end = arrow_idx;
                    /* rstrip name */
                    while (name_end > after_off &&
                           (content[name_end - 1] == ' ' || content[name_end - 1] == '\t')) name_end--;
                    int64_t ret_start = arrow_idx + 2;
                    while (ret_start < body_len && (content[ret_start] == ' ' || content[ret_start] == '\t')) ret_start++;
                    int64_t ret_end = body_len;
                    while (ret_end > ret_start &&
                           (content[ret_end - 1] == ' ' || content[ret_end - 1] == '\t')) ret_end--;
                    mn_ib_buf_append(&line, "fn ", 3);
                    mn_ib_buf_append(&line, content + after_off, name_end - after_off);
                    mn_ib_buf_append(&line, "() -> ", 6);
                    mn_ib_buf_append(&line, content + ret_start, ret_end - ret_start);
                    mn_ib_buf_append(&line, " {", 2);
                } else {
                    mn_ib_buf_append(&line, "fn ", 3);
                    mn_ib_buf_append(&line, content + after_off, body_len - after_off);
                    mn_ib_buf_append(&line, "() {", 4);
                }
            } else {
                mn_ib_buf_append(&line, content, body_len);
                mn_ib_buf_append(&line, " {", 2);
            }
            mn_ib_lines_push(&out, &line);

            /* Sibling-comma back-patch for this opener: parent block may
             * be comma-separated (nested struct in a match arm, etc.). */
            MnIB_Frame *top = &stack.items[stack.len - 1];
            if (top->needs_comma && top->prev_child_idx >= 0) {
                if (!mn_ib_line_rstripped_ends_with_comma(&out, top->prev_child_idx)) {
                    mn_ib_lines_append_comma_to(&out, top->prev_child_idx);
                }
            }
            top->prev_child_idx = out.len - 1;

            int64_t nc = mn_ib_opener_needs_comma(content, body_len);
            mn_ib_stack_push(&stack, level + 1, nc, -1);
        } else {
            /* Plain content line. */
            indent_buf.len = 0;
            mn_ib_emit_indent(&indent_buf, level);
            mn_ib_emit_content(&out, &stack,
                               indent_buf.data, indent_buf.len,
                               content, content_len);
        }

        if (i >= n_src) break;
        pos = i + 1;
    }

    /* Close any blocks left open by EOF. */
    while (stack.len > 1) {
        stack.len -= 1;
        indent_buf.len = 0;
        mn_ib_emit_indent(&indent_buf, stack.items[stack.len - 1].level);
        MnIB_LineBuf cl;
        mn_ib_buf_init(&cl);
        mn_ib_buf_append(&cl, indent_buf.data, indent_buf.len);
        mn_ib_buf_append_char(&cl, '}');
        mn_ib_lines_push(&out, &cl);
    }

    /* Join lines with '\n'. Mirrors Python's `"\n".join(out)` —
     * specifically, NO trailing newline added (the source's own
     * trailing-newline line, if any, was emitted as a blank entry). */
    int64_t total = 0;
    for (int64_t k = 0; k < out.len; k++) total += out.items[k].len;
    if (out.len > 1) total += (out.len - 1);  /* separators */

    char *joined = mn_str_alloc(total + 1);
    int64_t off = 0;
    for (int64_t k = 0; k < out.len; k++) {
        if (k > 0) { joined[off++] = '\n'; }
        if (out.items[k].len > 0) {
            memcpy(joined + off, out.items[k].data, (size_t)out.items[k].len);
            off += out.items[k].len;
        }
    }

    /* Cleanup. */
    for (int64_t k = 0; k < out.len; k++) {
        if (out.items[k].data) free(out.items[k].data);
    }
    if (out.items) free(out.items);
    if (stack.items) free(stack.items);
    mn_ib_buf_reset(&indent_buf);

    MnString result;
    result.data = joined;
    result.len = total;
    result.is_heap = 1;
    return result;
}

/* -----------------------------------------------------------------------
 * v5.48.1 Te.3.D.4.4: __mn_rewrite_arm_stmt_shorthand.
 *
 * Bootstrap mirror of mapanare/parser.py::_rewrite_arm_stmt_shorthand.
 * Wraps `Pat => return X` -> `Pat => { return X }` for stmt-keyword
 * arm bodies (return/da/break/sal/continue/sigue/pass). Runs after
 * __mn_indent_to_braces — operates on the brace stream.
 *
 * Per-line: mask strings/chars/// to spaces in a shadow buffer; walk
 * for `=>` positions; for each, identify the keyword at body_start;
 * if the keyword matches and word-boundary-after holds, walk the body
 * to first depth-0 `,` / `}` / `//` / EOL; emit the replacement
 * `{ <body_text rstripped> }`. Replacements applied left-to-right
 * (collected left-to-right; reverse-apply not needed because we
 * stream into a fresh output buffer rather than splice in place).
 *
 * Lives in C alongside __mn_indent_to_braces — same rationale (the
 * bootstrap lower has pathologies on a .mn port of complex string-
 * walking logic). The byte-identity contract is enforced by
 * tests/bootstrap/test_indent_preprocessor.py v5.48.1 fixtures.
 * ----------------------------------------------------------------------- */

static int mn_arm_is_id_char(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '_';
}

static int mn_arm_is_alpha_underscore(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int mn_arm_is_stmt_kw(const char *s, int64_t n) {
    static const char *kws[] = {
        "return", "da", "break", "sal", "continue", "sigue", "pass", NULL
    };
    for (int i = 0; kws[i]; i++) {
        int64_t k = (int64_t)strlen(kws[i]);
        if (n == k && memcmp(s, kws[i], (size_t)k) == 0) return 1;
    }
    return 0;
}

/* Process one (line, n) and append the rewrite to `out`. Mirrors the
 * Python `_rewrite_arm_stmts_in_line` line-for-line. */
static void mn_arm_rewrite_line(MnIB_LineBuf *out, const char *line, int64_t n) {
    /* Fast skip: no `=>` on this line. */
    int has_arrow = 0;
    for (int64_t i = 0; i + 1 < n; i++) {
        if (line[i] == '=' && line[i + 1] == '>') { has_arrow = 1; break; }
    }
    if (!has_arrow) {
        mn_ib_buf_append(out, line, n);
        return;
    }

    /* Build shadow buffer (string/char/// → space). */
    char *shadow = (char *)malloc((size_t)(n > 0 ? n : 1));
    if (!shadow) {
        fprintf(stderr, "mapanare: oom in arm_rewrite_line\n");
        exit(1);
    }
    if (n > 0) memcpy(shadow, line, (size_t)n);

    {
        int in_str = 0, in_char = 0;
        int64_t i = 0;
        while (i < n) {
            char ch = line[i];
            if (in_str) {
                shadow[i] = ' ';
                if (ch == '\\' && i + 1 < n) { shadow[i + 1] = ' '; i += 2; continue; }
                if (ch == '"') in_str = 0;
                i += 1;
                continue;
            }
            if (in_char) {
                shadow[i] = ' ';
                if (ch == '\\' && i + 1 < n) { shadow[i + 1] = ' '; i += 2; continue; }
                if (ch == '\'') in_char = 0;
                i += 1;
                continue;
            }
            if (ch == '/' && i + 1 < n && line[i + 1] == '/') {
                for (int64_t j = i; j < n; j++) shadow[j] = ' ';
                break;
            }
            if (ch == '"') { shadow[i] = ' '; in_str = 1; i += 1; continue; }
            if (ch == '\'') { shadow[i] = ' '; in_char = 1; i += 1; continue; }
            i += 1;
        }
    }

    /* Replacement records: (body_start, body_end). Collected in source
     * order; applied as we stream into `out`. */
    typedef struct { int64_t s; int64_t e; } MnArmRep;
    MnArmRep *reps = NULL;
    int64_t reps_len = 0, reps_cap = 0;

    int64_t pos = 0;
    while (pos + 1 < n) {
        int64_t idx = -1;
        for (int64_t k = pos; k + 1 < n; k++) {
            if (shadow[k] == '=' && shadow[k + 1] == '>') { idx = k; break; }
        }
        if (idx < 0) break;
        pos = idx + 2;

        int64_t body_start = idx + 2;
        while (body_start < n &&
               (shadow[body_start] == ' ' || shadow[body_start] == '\t'))
            body_start += 1;
        if (body_start >= n) continue;
        if (shadow[body_start] == '{') continue;

        int64_t word_end = body_start;
        while (word_end < n && mn_arm_is_alpha_underscore(shadow[word_end]))
            word_end += 1;
        int is_kw = mn_arm_is_stmt_kw(shadow + body_start, word_end - body_start);
        /* Word-boundary check after keyword: reject if the next char is
         * an id continuation (e.g. `return_value`). */
        if (word_end < n && mn_arm_is_id_char(shadow[word_end])) continue;

        /* v5.50.0 Te.3.E.1: walk the body and detect any depth-0 `;`.
         * Multi-stmt bodies (`Pat => let x = []; return x`) wrap to
         * brace form regardless of first keyword; bare expressions
         * (`Pat => 1 + 2`) are NOT statement-arms unless they begin
         * with a stmt keyword. */
        int64_t depth = 0;
        int64_t body_end = word_end;
        int in_b_str = 0, in_b_char = 0;
        int has_semi_at_depth0 = 0;
        while (body_end < n) {
            char bc = line[body_end];
            if (in_b_str) {
                if (bc == '\\' && body_end + 1 < n) { body_end += 2; continue; }
                if (bc == '"') in_b_str = 0;
                body_end += 1;
                continue;
            }
            if (in_b_char) {
                if (bc == '\\' && body_end + 1 < n) { body_end += 2; continue; }
                if (bc == '\'') in_b_char = 0;
                body_end += 1;
                continue;
            }
            if (bc == '"') { in_b_str = 1; body_end += 1; continue; }
            if (bc == '\'') { in_b_char = 1; body_end += 1; continue; }
            if (bc == '/' && body_end + 1 < n && line[body_end + 1] == '/') break;
            if (bc == '(' || bc == '[' || bc == '{') {
                depth += 1;
            } else if (bc == ')' || bc == ']' || bc == '}') {
                if (depth == 0) break;
                depth -= 1;
            } else if (bc == ',' && depth == 0) {
                break;
            } else if (bc == ';' && depth == 0) {
                has_semi_at_depth0 = 1;
            }
            body_end += 1;
        }
        if (!is_kw && !has_semi_at_depth0) continue;

        /* body_text = line[body_start:body_end].rstrip() — verify
         * non-empty before recording. */
        int64_t bt_len = mn_ib_rstrip_len(line + body_start, body_end - body_start);
        if (bt_len <= 0) continue;

        if (reps_len >= reps_cap) {
            int64_t new_cap = reps_cap < 4 ? 4 : reps_cap * 2;
            reps = (MnArmRep *)realloc(reps, (size_t)new_cap * sizeof(MnArmRep));
            if (!reps) { fprintf(stderr, "mapanare: oom\n"); exit(1); }
            reps_cap = new_cap;
        }
        reps[reps_len].s = body_start;
        reps[reps_len].e = body_end;
        reps_len += 1;
    }

    if (reps_len == 0) {
        mn_ib_buf_append(out, line, n);
        free(shadow);
        if (reps) free(reps);
        return;
    }

    /* Stream into out: copy line[cur..reps[r].s], then `{ rstripped(body) }`,
     * advance cur to reps[r].e. Final tail copy. */
    int64_t cur = 0;
    for (int64_t r = 0; r < reps_len; r++) {
        int64_t bs = reps[r].s;
        int64_t be = reps[r].e;
        if (cur < bs) mn_ib_buf_append(out, line + cur, bs - cur);
        int64_t bt_len = mn_ib_rstrip_len(line + bs, be - bs);
        mn_ib_buf_append(out, "{ ", 2);
        mn_ib_buf_append(out, line + bs, bt_len);
        mn_ib_buf_append(out, " }", 2);
        cur = be;
    }
    if (cur < n) mn_ib_buf_append(out, line + cur, n - cur);

    free(shadow);
    free(reps);
}

MN_EXPORT MnString __mn_rewrite_arm_stmt_shorthand(MnString source) {
    int64_t n_src = (int64_t)source.len;
    const char *src = source.data;

    /* Fast path: no `=>` anywhere — return a fresh copy. (See
     * __mn_indent_to_braces fast-path note about why we don't return
     * the input MnString aliased: callers treat the result as a
     * separately-tracked String, and aliasing produced double-free
     * at function-end drop glue.) */
    int has_arrow = 0;
    for (int64_t i = 0; i + 1 < n_src; i++) {
        if (src[i] == '=' && src[i + 1] == '>') { has_arrow = 1; break; }
    }
    if (!has_arrow) {
        return __mn_str_from_parts(src, n_src);
    }

    /* Process line-by-line, joining with '\n' (mirrors Python's
     * `"\n".join(out_lines)` — no trailing newline added). */
    MnIB_LineBuf out;
    mn_ib_buf_init(&out);

    int64_t pos = 0;
    int first = 1;
    while (pos <= n_src) {
        int64_t line_start = pos;
        int64_t i = pos;
        while (i < n_src && src[i] != '\n') i++;
        int64_t line_len = i - line_start;
        if (!first) mn_ib_buf_append_char(&out, '\n');
        first = 0;
        mn_arm_rewrite_line(&out, src + line_start, line_len);
        if (i >= n_src) break;
        pos = i + 1;
    }

    MnString result = __mn_str_from_parts(out.data, out.len);
    if (out.data) free(out.data);
    return result;
}

/* -----------------------------------------------------------------------
 * v5.23.2 Te.3.B.2: __mn_count_user_brace_block_openers
 *                 + __mn_emit_brace_deprecation_warning.
 *
 * Bootstrap mirror of mapanare/parser.py::count_user_brace_block_openers
 * and ::_emit_brace_deprecation_warning. Lives in C for the same reason
 * as __mn_indent_to_braces (see comment above): the bootstrap lower has
 * pathologies on a .mn port of complex string-walking logic, and routing
 * through C gives a single source of truth for the byte-identity contract
 * (Python and stage1 must produce the same warning text).
 *
 * Algorithm (per-line, with strings / chars / `//` comments masked to
 * spaces):
 *   - Skip `#{` (map literal) and `${` (string interpolation).
 *   - Rule (a): `{` is the last non-WS char on its line — count.
 *   - Rule (b): a block keyword (fn/if/else/while/for/match/loop/do/try/
 *               impl/trait/agent/struct/enum) appears on the same line
 *               before the `{`, and there is no standalone `=` between
 *               the latest such keyword and the `{`.
 *   - Rule (c): `=>` immediately precedes the `{` (after WS).
 *
 * The `=` filter excludes implicit-return shapes like
 * `fn make() -> Point = Point { x }` — that's an expression, not a block.
 * Struct / map literals like `Point { x: 1, y: 2 }` on canonical
 * colon-style lines do not match any rule and are correctly NOT counted.
 *
 * The byte-identity contract is enforced by tests/bootstrap/
 * test_brace_deprecation_mirror.py.
 * ----------------------------------------------------------------------- */

static int mn_bd_is_block_keyword(const char *w, int64_t wlen) {
    /* fn / if / else / while / for / match / loop / do / try /
     * impl / trait / agent / struct / enum */
    if (wlen == 2) {
        if (w[0] == 'f' && w[1] == 'n') return 1;
        if (w[0] == 'i' && w[1] == 'f') return 1;
        if (w[0] == 'd' && w[1] == 'o') return 1;
    } else if (wlen == 3) {
        if (w[0] == 'f' && w[1] == 'o' && w[2] == 'r') return 1;
        if (w[0] == 't' && w[1] == 'r' && w[2] == 'y') return 1;
    } else if (wlen == 4) {
        if (memcmp(w, "else", 4) == 0) return 1;
        if (memcmp(w, "loop", 4) == 0) return 1;
        if (memcmp(w, "impl", 4) == 0) return 1;
        if (memcmp(w, "enum", 4) == 0) return 1;
    } else if (wlen == 5) {
        if (memcmp(w, "while", 5) == 0) return 1;
        if (memcmp(w, "match", 5) == 0) return 1;
        if (memcmp(w, "trait", 5) == 0) return 1;
        if (memcmp(w, "agent", 5) == 0) return 1;
    } else if (wlen == 6) {
        if (memcmp(w, "struct", 6) == 0) return 1;
    }
    return 0;
}

static int mn_bd_is_id_char(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '_';
}

static int mn_bd_is_id_start(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int mn_bd_compound_eq_prev(char c) {
    /* Chars that, before `=`, mark it as part of a compound op
     * (==, !=, <=, >=, +=, -=, *=, /=, %=). */
    return c == '=' || c == '!' || c == '<' || c == '>' ||
           c == '+' || c == '-' || c == '*' || c == '/' || c == '%';
}

/* Walk forward from `prefix[start..end)` looking for a standalone `=`
 * (not part of `==`, `!=`, `<=`, `>=`, `=>`, `+=`, `-=`, `*=`, `/=`,
 * `%=`). Returns 1 if found. */
static int mn_bd_has_standalone_eq(const char *prefix, int64_t start, int64_t end) {
    int64_t k = start;
    while (k < end) {
        if (prefix[k] == '=') {
            char prev_ch = k > start ? prefix[k - 1] : ' ';
            char next_ch = k + 1 < end ? prefix[k + 1] : ' ';
            if (next_ch == '=') { k += 2; continue; }   /* == */
            if (next_ch == '>') { k += 2; continue; }   /* => */
            if (mn_bd_compound_eq_prev(prev_ch)) { k += 1; continue; }
            return 1;
        }
        k += 1;
    }
    return 0;
}

MN_EXPORT int64_t __mn_count_user_brace_block_openers(MnString source) {
    int64_t n = source.len;
    if (n <= 0) return 0;
    const char *src = mn_untag(source.data);

    /* Build a masked copy: strings / chars / `//` comments → spaces.
     * Newlines preserved at their original column positions. */
    char *masked = (char *)malloc((size_t)n);
    if (!masked) {
        fprintf(stderr, "mapanare: oom in count_user_brace_block_openers\n");
        exit(1);
    }
    int64_t i = 0;
    int in_str = 0;
    int in_chr = 0;
    while (i < n) {
        char ch = src[i];
        if (in_str) {
            masked[i] = ' ';
            if (ch == '\\' && i + 1 < n) {
                masked[i + 1] = ' ';
                i += 2;
                continue;
            }
            if (ch == '\n') {
                /* Mapanare doesn't have multi-line raw strings in lex,
                 * but defensively reset on newline so the masking stays
                 * structurally aligned. */
                masked[i] = '\n';
                in_str = 0;
            } else if (ch == '"') {
                in_str = 0;
            }
            i += 1;
            continue;
        }
        if (in_chr) {
            masked[i] = ' ';
            if (ch == '\\' && i + 1 < n) {
                masked[i + 1] = ' ';
                i += 2;
                continue;
            }
            if (ch == '\n') {
                masked[i] = '\n';
                in_chr = 0;
            } else if (ch == '\'') {
                in_chr = 0;
            }
            i += 1;
            continue;
        }
        if (ch == '/' && i + 1 < n && src[i + 1] == '/') {
            /* Line comment — mask through end of line. */
            while (i < n && src[i] != '\n') {
                masked[i] = ' ';
                i += 1;
            }
            continue;
        }
        if (ch == '"') { masked[i] = ' '; in_str = 1; i += 1; continue; }
        if (ch == '\'') { masked[i] = ' '; in_chr = 1; i += 1; continue; }
        masked[i] = ch;
        i += 1;
    }

    /* Walk masked source line-by-line, applying the three rules. */
    int64_t count = 0;
    int64_t line_start = 0;
    int64_t pos = 0;
    while (pos <= n) {
        if (pos < n && masked[pos] != '\n') { pos += 1; continue; }
        int64_t line_end = pos;  /* exclusive */
        /* Process [line_start, line_end). */
        for (int64_t idx = line_start; idx < line_end; idx++) {
            if (masked[idx] != '{') continue;
            /* Skip `#{` and `${`. */
            if (idx > line_start) {
                char p = masked[idx - 1];
                if (p == '#' || p == '$') continue;
            }

            /* Rule (a): last non-WS char on line. */
            int64_t tail = idx + 1;
            while (tail < line_end &&
                   (masked[tail] == ' ' || masked[tail] == '\t' ||
                    masked[tail] == '\r')) {
                tail += 1;
            }
            if (tail >= line_end) {
                count += 1;
                continue;
            }

            /* Rule (c): immediately preceded by `=>` (after WS). */
            int64_t back = idx - 1;
            while (back >= line_start &&
                   (masked[back] == ' ' || masked[back] == '\t' ||
                    masked[back] == '\r')) {
                back -= 1;
            }
            if (back >= line_start + 1 &&
                masked[back] == '>' && masked[back - 1] == '=') {
                /* v5.50.0 Te.3.E.X: exclude ``Pat => {}`` empty arm
                 * body — no semantically equivalent colon form. */
                if (tail < line_end && masked[tail] == '}') {
                    continue;
                }
                count += 1;
                continue;
            }

            /* Rule (b): block keyword on line, no standalone `=`
             * between the latest such keyword and `{`. Bound the
             * keyword search at the most recent `{` / `}` / `;` so
             * nested constructs reset cleanly. */
            int64_t scope_start = line_start;
            for (int64_t k = idx - 1; k >= line_start; k--) {
                char c = masked[k];
                if (c == '{' || c == '}' || c == ';') {
                    scope_start = k + 1;
                    break;
                }
            }
            int64_t latest_kw_pos = -1;
            int64_t k = scope_start;
            while (k < idx) {
                char c = masked[k];
                if (mn_bd_is_id_start(c)) {
                    int64_t word_start = k;
                    while (k < idx && mn_bd_is_id_char(masked[k])) k += 1;
                    int64_t wlen = k - word_start;
                    if (mn_bd_is_block_keyword(masked + word_start, wlen)) {
                        latest_kw_pos = word_start;
                    }
                } else {
                    k += 1;
                }
            }
            if (latest_kw_pos < 0) continue;
            if (mn_bd_has_standalone_eq(masked, latest_kw_pos, idx)) {
                continue;
            }

            /* v5.50.0 Te.3.E.X — counter refinements per audit §5.3. */
            /* Find matching `}` at depth 0 on this line. */
            int64_t close_idx = -1;
            {
                int64_t d = 1;
                int64_t jj = idx + 1;
                while (jj < line_end) {
                    char cc = masked[jj];
                    if (cc == '{') {
                        d += 1;
                    } else if (cc == '}') {
                        d -= 1;
                        if (d == 0) { close_idx = jj; break; }
                    }
                    jj += 1;
                }
            }

            /* Re-extract kw at latest_kw_pos. */
            int64_t kw_end = latest_kw_pos;
            while (kw_end < idx && mn_bd_is_id_char(masked[kw_end])) kw_end += 1;
            int64_t kw_len = kw_end - latest_kw_pos;
            const char *kw_str = masked + latest_kw_pos;
            int kw_is_match = (kw_len == 5 && memcmp(kw_str, "match", 5) == 0);
            int kw_is_if    = (kw_len == 2 && memcmp(kw_str, "if", 2) == 0);
            int kw_is_else  = (kw_len == 4 && memcmp(kw_str, "else", 4) == 0);

            /* Refinement 1: single-line ``match X { ... }``. */
            if (kw_is_match && close_idx >= 0) continue;

            /* Refinement 2: single-line chained ``if X { ... } else { ... }``. */
            if ((kw_is_if || kw_is_else) && close_idx >= 0) {
                if (kw_is_else) {
                    continue;
                }
                /* For if: check whether content after the close
                 * starts with ``else`` (chain continuation). */
                int64_t after = close_idx + 1;
                while (after < line_end &&
                       (masked[after] == ' ' || masked[after] == '\t')) after += 1;
                if (after + 4 <= line_end &&
                    memcmp(masked + after, "else", 4) == 0) {
                    continue;
                }
            }

            /* Refinement 3: expression-context ``if`` — preceded by
             * ``=`` / ``->`` / ``,`` / ``(`` / ``[`` / ``return`` / ``da``. */
            if (kw_is_if) {
                int64_t bk = latest_kw_pos - 1;
                while (bk >= scope_start &&
                       (masked[bk] == ' ' || masked[bk] == '\t')) bk -= 1;
                if (bk >= scope_start) {
                    char bc = masked[bk];
                    if (bc == '=' || bc == ',' || bc == '(' || bc == '[') {
                        continue;
                    }
                    if (bc == '>' && bk - 1 >= scope_start && masked[bk - 1] == '-') {
                        continue;  /* `->` */
                    }
                    /* `return` / `da` — id token immediately preceding. */
                    if (mn_bd_is_id_char(bc)) {
                        int64_t wend = bk + 1;
                        int64_t ws = bk;
                        while (ws >= scope_start && mn_bd_is_id_char(masked[ws])) ws -= 1;
                        ws += 1;
                        int64_t wl = wend - ws;
                        if ((wl == 6 && memcmp(masked + ws, "return", 6) == 0) ||
                            (wl == 2 && memcmp(masked + ws, "da", 2) == 0)) {
                            continue;
                        }
                    }
                }
            }

            count += 1;
        }
        if (pos >= n) break;
        line_start = pos + 1;
        pos = line_start;
    }

    free(masked);
    return count;
}

MN_EXPORT void __mn_emit_brace_deprecation_warning(MnString path, int64_t count) {
    if (count <= 0) return;
    /* MAPANARE_NO_BRACE_WARNING=1 opt-out (mirrors Python). */
    const char *opt = getenv("MAPANARE_NO_BRACE_WARNING");
    if (opt && opt[0]) return;

    const char *plural = (count == 1) ? "occurrence" : "occurrences";
    /* Match Python text byte-for-byte. */
    fputs("warning: ", stderr);
    if (path.len > 0) {
        fwrite(mn_untag(path.data), 1, (size_t)path.len, stderr);
    }
    fputs(": uses deprecated {}-block syntax (", stderr);
    fprintf(stderr, "%lld %s", (long long)count, plural);
    fputs("). Run `mnc fmt ", stderr);
    if (path.len > 0) {
        fwrite(mn_untag(path.data), 1, (size_t)path.len, stderr);
    }
    fputs("` to migrate. Hard removal in v6.0.\n", stderr);
}
