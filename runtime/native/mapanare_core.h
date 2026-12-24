/**
 * mapanare_core.h — Core runtime for the Mapanare self-hosted compiler.
 *
 * Provides fundamental data type operations that native-compiled Mapanare
 * programs link against:
 *   - MnString: heap-allocated, length-prefixed strings
 *   - MnList:   type-erased growable arrays
 *   - File I/O: read source files
 *   - Memory:   alloc/free wrappers
 *
 * All functions use the __mn_ prefix to avoid collisions.
 * Strings are the Mapanare { i8*, i64 } struct passed by value.
 */

#ifndef MAPANARE_CORE_H
#define MAPANARE_CORE_H

#include <stdint.h>
#include <stddef.h>
#include "mapanare_platform.h"

#ifdef _WIN32
  #define MN_EXPORT __declspec(dllexport)
#else
  #define MN_EXPORT __attribute__((visibility("default")))
#endif

/* -----------------------------------------------------------------------
 * MnString — matches LLVM layout { ptr, i64 } (16 bytes, unchanged).
 *
 * The data pointer points at an unmodified C string (heap-allocated or
 * a .rodata/global literal). Length does NOT include a null terminator,
 * but we always allocate one extra byte and null-terminate for C interop.
 *
 * v4.100.0: the heap-vs-constant flag no longer rides in the data
 * pointer (the old ``mn_tag_heap`` scheme OR'd bit 0 into the pointer,
 * producing a ``const char *`` that wasn't a valid pointer — LLVM at
 * -O2 treated that as pointer-provenance UB and produced garbled
 * output from mnc-stage1). It has been moved into a 1-bit field that
 * shares the ``len`` storage word via C bitfields. The struct remains
 * a single ``{ ptr, i64 }`` (two eightbytes) at the LLVM-IR / ABI
 * level — same 16 bytes, same register-return path on SysV AMD64 and
 * Win64. Only the C compiler sees the bitfield split, and it inserts
 * the required mask-and-shift instructions automatically.
 *
 * Max string length is 2^63 − 1 bytes (8 EiB) — unlimited in practice.
 *
 * At the LLVM-IR level the second eightbyte is a plain i64 whose
 * high bit is is_heap; Mapanare-generated code reading ``.len`` via
 * ``extractvalue`` must mask bit 63 explicitly, since LLVM does not
 * know about the bitfield layout. Both native LLVM emitters mask inline.
 * ----------------------------------------------------------------------- */

typedef struct {
    const char *data;
    uint64_t    len     : 63;  /* actual byte length, 0 .. 2^63 − 1 */
    uint64_t    is_heap : 1;   /* 1 = heap-owned (freeable), 0 = constant */
} MnString;

/* Exact-key, best-effort native compiler object cache (1 = hit/stored). */
MN_EXPORT int64_t __mn_build_cache_lookup(MnString key, MnString output);
MN_EXPORT int64_t __mn_build_cache_store(MnString key, MnString object_path);
/** Names one exact build of a compiler without running it: its real path, size
 *  and time of change. "" when it is missing or is a script, which could run
 *  anything, and on systems other than Linux. */
MN_EXPORT MnString __mn_tool_identity(MnString program);
MN_EXPORT MnString __mn_temp_path(MnString name);

/* Raw-layout constants for LLVM-IR emitters that read the second
 * eightbyte directly and need to recover just the length. Kept here so
 * the C side and the IR emitters stay in sync if the bitfield layout
 * ever moves. */
#define MN_STR_LEN_MASK   0x7FFFFFFFFFFFFFFFLL
#define MN_STR_HEAP_BIT   ((int64_t)0x8000000000000000LL)

/* Transfer a String out of local owner slots. The table ends with NULL. */
MN_EXPORT void __mn_str_clear_matching_owners(const char *data, MnString **slots);

/** Create a string from a C string (copies the data). */
MN_EXPORT MnString __mn_str_from_cstr(const char *cstr);

/** Create a string from data + length (copies the data). */
MN_EXPORT MnString __mn_str_from_parts(const char *data, int64_t len);

/** Create an empty string. */
MN_EXPORT MnString __mn_str_empty(void);

/* Immutable packed bytes. U32 elements use four little-endian bytes.
 * Inputs are borrowed. Returned strings follow the ordinary string ABI.
 * Invalid buffer shapes return an empty string or -1 for scalar queries. */
MN_EXPORT MnString __mn_packed_u32_fill(int64_t count, int64_t value);
MN_EXPORT int64_t __mn_packed_u32_at(MnString bytes, int64_t index);
MN_EXPORT MnString __mn_packed_u32_with(MnString bytes, int64_t index, int64_t value);
MN_EXPORT MnString __mn_packed_u32_add(MnString a, MnString b);
/* One little-endian insertion index per query. Keys must be sorted. */
MN_EXPORT MnString __mn_packed_u32_lower_bounds(MnString keys, MnString queries);
MN_EXPORT int64_t __mn_packed_u32_sum(MnString bytes);
/* Optional single-use output storage for the next valid blur, up to 64 MiB.
 * Pass (0, 0) to release. Returns 1 on success, 0 on failure. */
MN_EXPORT int64_t __mn_packed_blur3_reserve(int64_t width, int64_t height);
MN_EXPORT MnString __mn_packed_blur3(MnString pixels, int64_t width, int64_t height);

/** Concatenate two strings. Returns a new heap-allocated string. */
MN_EXPORT MnString __mn_str_concat(MnString a, MnString b);

/** Add `piece` to the end of a string that its owner may change. A buffer with
 *  no other owner grows in place, so building a string in steps is linear. */
MN_EXPORT void __mn_str_append(MnString *s, MnString piece);

/* --- StringBuilder (v4.95.0) --- */
typedef struct { char *buf; int64_t len; int64_t cap; } MnStringBuilder;
MN_EXPORT MnStringBuilder __mn_sb_create(int64_t initial_cap);
MN_EXPORT void __mn_sb_append(MnStringBuilder *sb, MnString s);
MN_EXPORT void __mn_sb_append_char(MnStringBuilder *sb, char c);
MN_EXPORT MnString __mn_sb_to_string(MnStringBuilder *sb);
MN_EXPORT void __mn_sb_destroy(MnStringBuilder *sb);

/* v4.108.0: pointer-based API for the MIR auto-StringBuilder pass.
 * These thin wrappers let the emitter work with scalar pointers
 * instead of the 24-byte `MnStringBuilder` struct-by-value return.
 * See mapanare/mir_opt.py:string_concat_optimization. */
MN_EXPORT MnStringBuilder *__mn_sb_new(int64_t initial_cap);
MN_EXPORT MnString __mn_sb_finish(MnStringBuilder *sb);

/** Get the character at index `i` as a single-character string.
 *  Returns empty string if out of bounds. */
MN_EXPORT MnString __mn_str_char_at(MnString s, int64_t i);

/** Get the raw byte value at index `i`. Returns -1 if out of bounds. */
MN_EXPORT int64_t __mn_str_byte_at(MnString s, int64_t i);

/** String length. */
MN_EXPORT int64_t __mn_str_len(MnString s);

/** String equality. Returns 1 if equal, 0 otherwise. */
MN_EXPORT int64_t __mn_str_eq(MnString a, MnString b);

/** String comparison (lexicographic). Returns <0, 0, or >0. */
MN_EXPORT int64_t __mn_str_cmp(MnString a, MnString b);

/** Substring from `start` (inclusive) to `end` (exclusive).
 *  Clamps to valid range. */
MN_EXPORT MnString __mn_str_substr(MnString s, int64_t start, int64_t end);

/** Returns 1 if `s` starts with `prefix`. */
MN_EXPORT int64_t __mn_str_starts_with(MnString s, MnString prefix);

/** Returns 1 if `s` ends with `suffix`. */
MN_EXPORT int64_t __mn_str_ends_with(MnString s, MnString suffix);

/** Find first occurrence of `needle` in `haystack`. Returns index or -1. */
MN_EXPORT int64_t __mn_str_find(MnString haystack, MnString needle);

/** Returns 1 if `haystack` contains `needle`, 0 otherwise. */
MN_EXPORT int64_t __mn_str_contains(MnString haystack, MnString needle);

/** Trim whitespace from both ends. */
MN_EXPORT MnString __mn_str_trim(MnString s);

/** Trim whitespace from the start. */
MN_EXPORT MnString __mn_str_trim_start(MnString s);

/** Trim whitespace from the end. */
MN_EXPORT MnString __mn_str_trim_end(MnString s);

/** Convert all ASCII lowercase to uppercase. */
MN_EXPORT MnString __mn_str_to_upper(MnString s);

/** Convert all ASCII uppercase to lowercase. */
MN_EXPORT MnString __mn_str_to_lower(MnString s);

/** Replace all occurrences of `old_s` with `new_s`. */
MN_EXPORT MnString __mn_str_replace(MnString s, MnString old_s, MnString new_s);

/** Convert a boolean (0/1) to "true" or "false". */
MN_EXPORT MnString __mn_str_from_bool(int64_t value);

/** Convert an i64 to its decimal string representation. */
MN_EXPORT MnString __mn_str_from_int(int64_t value);

/** Convert a double to its string representation. */
MN_EXPORT MnString __mn_str_from_float(double value);

/** Parse a string to an integer. Handles decimal, 0x hex, 0b binary, 0o octal. */
MN_EXPORT int64_t __mn_str_to_int(MnString s);

/** Parse a string to a float. */
MN_EXPORT double __mn_str_to_float(MnString s);

/** Free a heap-allocated string. No-op for constant strings.
 *  Uses the high bit of `len_with_heap_bit` (== ``MN_STR_HEAP_BIT``)
 *  to distinguish heap from constant.
 *
 *  v5.8.3 Wb.1: takes decomposed (data, len_with_heap_bit) instead of
 *  ``MnString`` by value. Win64's 16-byte-by-value ABI rule (hidden
 *  pointer in %rcx) does not match what LLVM emits at IR-level for an
 *  aggregate-by-value argument (decomposed into two registers, %rcx +
 *  %rdx). The decomposed C signature matches LLVM's aggregate lowering
 *  on both Win64 (rcx, rdx) and SysV AMD64 (rdi, rsi). */
MN_EXPORT void __mn_str_free(const char *data, int64_t len_with_heap_bit);

/** Take one more share of a heap string (same decomposed arguments).
 *  Each share is released with __mn_str_free. Static strings are ignored. */
MN_EXPORT void __mn_str_retain(const char *data, int64_t len_with_heap_bit);

/** v5.8.3 Wb.1: convenience wrapper for C-side callers that have an
 *  ``MnString`` by value and don't want to spell out the bitfield
 *  reinterpretation themselves. Forwards to the decomposed-args
 *  ``__mn_str_free``. ``static inline`` so it adds no symbol and
 *  costs nothing at -O2. */
static inline void __mn_str_free_v(MnString s) {
    int64_t len_bits = (s.is_heap ? MN_STR_HEAP_BIT : (int64_t)0)
                     | (int64_t)s.len;
    __mn_str_free(s.data, len_bits);
}

/** Print a string to stdout (no newline). */
MN_EXPORT void __mn_str_print(MnString s);

/** Print a string to stdout with newline. */
MN_EXPORT void __mn_str_println(MnString s);

/** Print a string to stderr with newline (for diagnostics). */
MN_EXPORT void __mn_str_eprintln(MnString s);

/** Print a string to stderr (no newline). */
MN_EXPORT void __mn_str_eprint(MnString s);

/** Return the ASCII/byte value of the first character. Returns -1 if empty. */
MN_EXPORT int64_t __mn_str_ord(MnString s);

/** Return a single-character string from an ASCII/byte code. */
MN_EXPORT MnString __mn_str_chr(int64_t code);

/* -----------------------------------------------------------------------
 * MnList — type-erased growable array
 *
 * LLVM layout: { i8*, i64, i64, i64 }
 *   - data:      pointer to heap-allocated element buffer
 *   - len:       number of elements
 *   - cap:       allocated capacity
 *   - elem_size: size of each element in bytes
 *
 * Elements are stored inline (memcpy'd). For pointer-sized elements
 * (strings, other lists), this stores them by value.
 * ----------------------------------------------------------------------- */

typedef struct MnList {
    char   *data;
    int64_t len;
    int64_t cap;
    int64_t elem_size;
    int64_t managed;      /* 1 if data was allocated via mn_list_alloc_buf (COW header present) */
} MnList;

/* Guarded loop reductions return the next scalar index. */
MN_EXPORT int64_t __mn_vec_sum_u8(const MnString *s, int64_t i, int64_t end, int64_t *acc);
MN_EXPORT int64_t __mn_vec_sum_i64(const MnList *xs, int64_t i, int64_t end, int64_t *acc);
MN_EXPORT int64_t __mn_vec_hist_u8(const MnString *s, int64_t i, int64_t end, MnList *bins);
MN_EXPORT int64_t __mn_vec_lower_bounds_i64(const MnList *keys, const MnList *queries, MnList *out,
                                            int64_t n, int64_t offset, int64_t end);
MN_EXPORT int64_t __mn_vec_merge_i64(const MnList *src, MnList *dst,
                                     int64_t count, int64_t width);
MN_EXPORT int64_t __mn_vec_blur_i64(const MnString *file, MnList *pixels, int64_t w,
                                    int64_t h, int64_t byte_offset);

/** Split `s` by `delim`. Returns a List<String>. */
MN_EXPORT MnList __mn_str_split(MnString s, MnString delim);

/** Join a list of strings with a separator. */
MN_EXPORT MnString __mn_str_join(MnString sep, MnList *parts);

/** Create an empty list for elements of `elem_size` bytes. */
MN_EXPORT MnList __mn_list_new(int64_t elem_size);

/** Sort signed 64-bit integers in ascending order. Borrow the source and
 * return a fresh managed list, including when the input is already sorted. */
MN_EXPORT MnList __mn_sort_ints(const MnList *values);

/** Opt-in element ownership. copy constructs an independently owned value in
 *  uninitialized dst from borrowed src; drop destroys one owned value. Both
 *  callbacks are required, must not fail/re-enter this container, and their code
 *  must outlive it. The descriptor itself is copied into the backing buffer.
 *  Callbacks/element storage must not require alignment beyond max_align_t.
 *  Cyclic owning values are unsupported. */
typedef struct MnOwnedField {
    int64_t offset;
    int64_t kind;  /* 1: String, 2: List, 3: Map */
} MnOwnedField;

typedef struct MnElementOps {
    void (*copy)(void *dst, const void *src);
    void (*drop)(void *value);
    const MnOwnedField *fields;
    /** Number of fields; when fields is NULL, 1 marks callbacks that only
     *  adjust reference counts (appends may then share a prefix). */
    int64_t field_count;
} MnElementOps;

/** Create an owned list (including an empty backing buffer to retain its policy).
 *  The ordinary list API dispatches by the list's internal management tag:
 *  push/set copy borrowed input; get borrows read-only storage, including nested
 *  fields; clone shares a COW buffer; mutation
 *  detaches with element copies; clear/free drop elements; pop transfers one
 *  owned value into non-aliasing caller storage. Do not byte-copy owning handles:
 *  use clone. concat requires identical element sizes and callback pairs on both
 *  lists; mixing owned/raw lists aborts. Existing raw-byte lists are unchanged.
 *  Treat managed and backing headers as opaque; MnList's public layout is stable. */
MN_EXPORT MnList __mn_list_new_owned(int64_t elem_size, const MnElementOps *ops);
/** Create a list whose struct elements own the specified resource fields.
 *  The descriptor is copied, including across COW detach, so stack-based
 *  descriptors are valid. Offsets are byte offsets into one element. */
MN_EXPORT MnList __mn_list_struct_new_owned(int64_t elem_size,
                                           const MnOwnedField *fields,
                                           int64_t field_count);

/** An owned String list. Insertion copies the String; callers keep their input.
 *  Returned/popped owned Strings must be freed by the caller. Getter results
 *  remain borrowed until mutation/free of the owning buffer. */
MN_EXPORT MnList __mn_list_str_new_owned(void);
/** Owned nested list: copy retains the inner COW buffer, drop releases it.
 *  The inner buffer keeps its own element policy, so List<List<String>>
 *  destruction cascades. */
MN_EXPORT MnList __mn_list_list_new_owned(void);
/** Retain one share of a list buffer (NULL/unmanaged-safe). */
MN_EXPORT void __mn_list_retain(MnList *list);

/** Push an element (copied from `elem_ptr`) onto the end of the list. */
MN_EXPORT void __mn_list_push(MnList *list, const void *elem_ptr);

/** Policies for String and List elements, shared with compiled code. */
extern MN_EXPORT const MnElementOps __mn_string_element_ops;
extern MN_EXPORT const MnElementOps __mn_list_element_ops;

/** Push onto a list of statically known element type. The first push onto an
 *  unallocated list sets its element size and policy (ops may be NULL). */
MN_EXPORT void __mn_list_push_typed(MnList *list, const void *elem_ptr,
                                    int64_t elem_size, const MnElementOps *ops);

/** Make the list the sole owner of its buffer before an in-place write. */
MN_EXPORT void __mn_list_detach(MnList *list);

/** Reference-counted payload box. `drop` (may be NULL) destroys the contents
 *  when the last share is released. Retain and release accept NULL. */
MN_EXPORT void *__mn_box_new(int64_t size, void (*drop)(void *));
MN_EXPORT void __mn_box_retain(void *payload);
MN_EXPORT void __mn_box_release(void *payload);

/** Box drop for a String payload: releases the string. */
MN_EXPORT void __mn_str_drop(void *payload);

/** A new box holding a copy of the string at `value`, freed with the box. */
MN_EXPORT void *__mn_str_box(const MnString *value);

/** Get pointer to element at index `i`. Returns NULL if out of bounds. */
MN_EXPORT void *__mn_list_get(MnList *list, int64_t i);

/** Set element at index `i` (copied from `elem_ptr`). No-op if OOB. */
MN_EXPORT void __mn_list_set(MnList *list, int64_t i, const void *elem_ptr);

/** Number of elements. */
MN_EXPORT int64_t __mn_list_len(MnList *list);

/** Remove and return the last element. Caller provides buffer `out_ptr`.
 *  Returns 0 on success, -1 if empty. */
MN_EXPORT int64_t __mn_list_pop(MnList *list, void *out_ptr);

/** Clone a list handle, sharing managed buffers through copy-on-write. */
MN_EXPORT MnList __mn_list_clone(MnList *src);

/** Deep-clone a list, also cloning nested MnList fields within each element.
 *  list_offsets: array of byte offsets within each element where nested lists are.
 *  num_offsets: number of offsets. */
MN_EXPORT MnList __mn_list_deep_clone(MnList *src, const int64_t *list_offsets, int64_t num_offsets);

/** Clear the list (set len to 0, keep capacity). */
MN_EXPORT void __mn_list_clear(MnList *list);

/** Release a list handle. Raw lists free only the buffer; the last owner of an
 *  owned list also drops its elements. */
MN_EXPORT void __mn_list_free(MnList *list);

/** Drop a dense array of private list owners at end of lifetime. */
MN_EXPORT void __mn_drop_many_lists(MnList *slots, int64_t count);
/** __mn_list_free with the signature that a box uses to drop its contents. */
MN_EXPORT void __mn_list_drop(void *list);

/** Concatenate two lists into a new list. Both must have the same elem_size. */
MN_EXPORT MnList __mn_list_concat(MnList *a, MnList *b);

/** Destroy a raw String list with exclusive ownership of its elements, or
 *  release an owned String list's COW handle. Raw clones/detaches do not establish
 *  independent String ownership; use __mn_list_str_new_owned for that contract. */
MN_EXPORT void __mn_list_free_strings(MnList *list);

/* -----------------------------------------------------------------------
 * Convenience: MnList of MnString
 * ----------------------------------------------------------------------- */

/** Create a new list of strings. */
MN_EXPORT MnList __mn_list_str_new(void);

/** Push a string onto a string list. */
MN_EXPORT void __mn_list_str_push(MnList *list, MnString s);

/** Get string at index `i`. Returns empty string if OOB. */
MN_EXPORT MnString __mn_list_str_get(MnList *list, int64_t i);

/* -----------------------------------------------------------------------
 * File I/O
 * ----------------------------------------------------------------------- */

/** Read an entire file into a string. Returns empty string on error.
 *  The `ok` flag is set to 1 on success, 0 on failure. */
MN_EXPORT MnString __mn_file_read(MnString path, int64_t *ok);

/** Read a file, returning content or empty string with len == -1 on error.
 *  Pointer-free alternative to __mn_file_read for Mapanare code. */
MN_EXPORT MnString __mn_file_read_or_empty(MnString path);

/** Write a string to a file. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_file_write(MnString path, MnString content);

/** Append a string to a file. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_file_append(MnString path, MnString content);

/** Read one line from stdin (strips trailing newline). */
MN_EXPORT MnString __mn_read_line(void);

/** List directory entries as a List<String> (skips . and ..). */
MN_EXPORT MnList __mn_dir_list_strings(MnString path);

/** Check if a file exists. Returns 1 if it does, 0 otherwise. */
MN_EXPORT int64_t __mn_file_exists(MnString path);

/** Remove a file. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_file_remove(MnString path);

/** Get file size in bytes. Returns -1 on error. */
MN_EXPORT int64_t __mn_file_size(MnString path);

/** Get file modification time (epoch seconds). Returns -1 on error. */
MN_EXPORT int64_t __mn_file_mtime(MnString path);

/** Create a directory. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_dir_create(MnString path, int64_t recursive);

/** Remove a directory. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_dir_remove(MnString path);

/** Rename a file. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_file_rename(MnString old_path, MnString new_path);

/** Copy a file. Returns 0 on success, -1 on error. */
MN_EXPORT int64_t __mn_file_copy(MnString src, MnString dst);

/** Resolve real path. Returns empty string on error. */
MN_EXPORT MnString __mn_realpath(MnString path);

/** Generate a temporary file path. */
MN_EXPORT MnString __mn_tmpfile_path(void);

/* -----------------------------------------------------------------------
 * Memory
 * ----------------------------------------------------------------------- */

/** Allocate `size` bytes, zero-initialized. Aborts on failure. */
MN_EXPORT void *__mn_alloc(int64_t size);

/** Reallocate to `new_size` bytes. Aborts on failure. */
MN_EXPORT void *__mn_realloc(void *ptr, int64_t new_size);

/** Free memory. */
MN_EXPORT void __mn_free(void *ptr);

/* -----------------------------------------------------------------------
 * Checked arithmetic — abort on integer overflow instead of wrapping.
 * ----------------------------------------------------------------------- */

int64_t mn_checked_mul(int64_t a, int64_t b);
int64_t mn_checked_add(int64_t a, int64_t b);

/* -----------------------------------------------------------------------
 * Arena Allocator
 *
 * Bump allocator for scope-local temporaries. All allocations are freed
 * in one shot when the arena is destroyed. Blocks are linked together
 * and grow as needed.
 * ----------------------------------------------------------------------- */

typedef struct MnArenaBlock {
    struct MnArenaBlock *next;
    int64_t size;
    int64_t used;
    /* Flexible array member: data follows the header. */
    char data[];
} MnArenaBlock;

typedef struct {
    MnArenaBlock *head;
    int64_t default_block_size;
    volatile int lock;  /* v4.34.0: spinlock for thread safety */
} MnArena;

/** Create a new arena with the given default block size. */
MN_EXPORT MnArena *mn_arena_create(int64_t block_size);

/** Allocate `size` bytes from the arena (zero-initialized). */
MN_EXPORT void *mn_arena_alloc(MnArena *arena, int64_t size);

/** Destroy the arena, freeing all blocks. */
MN_EXPORT void mn_arena_destroy(MnArena *arena);

/* -----------------------------------------------------------------------
 * Agent-Scoped Arenas (Phase 2.1 integration point)
 *
 * Each agent owns an arena tied to its lifetime. When the agent is
 * stopped or destroyed, its arena is freed in one shot. The actual
 * wiring happens in Phase 2.1 (Native Agents).
 * ----------------------------------------------------------------------- */

/** Create an arena for an agent's lifetime. */
MN_EXPORT MnArena *mn_agent_arena_create(void);

/** Destroy an agent's arena (called on agent stop/destroy). */
MN_EXPORT void mn_agent_arena_destroy(MnArena *arena);

/* -----------------------------------------------------------------------
 * MnValue — Dynamic `any` type (tagged union for gradual typing)
 *
 * MnValue holds a type tag and a value of any primitive or pointer type.
 * Used by the `any` type in the Mapanare language for dynamic dispatch.
 * ----------------------------------------------------------------------- */

typedef enum {
    MN_TAG_INT = 0, MN_TAG_FLOAT, MN_TAG_BOOL, MN_TAG_STRING,
    MN_TAG_LIST, MN_TAG_MAP, MN_TAG_STRUCT, MN_TAG_ENUM,
    MN_TAG_FN, MN_TAG_OPTION, MN_TAG_RESULT, MN_TAG_NONE,
} MnTypeTag;

typedef struct {
    int32_t tag;
    int32_t _pad;
    union {
        int64_t  i;
        double   f;
        uint8_t  b;
        MnString s;
        void*    ptr;
    } data;
} MnValue;

/** Box an integer into an MnValue. */
MN_EXPORT MnValue __mn_any_box_int(int64_t v);

/** Box a float into an MnValue. */
MN_EXPORT MnValue __mn_any_box_float(double v);

/** Box a boolean into an MnValue. */
MN_EXPORT MnValue __mn_any_box_bool(uint8_t v);

/** Unbox an MnValue as an integer. Aborts on type mismatch. */
MN_EXPORT int64_t __mn_any_unbox_int(MnValue v);

/** Unbox an MnValue as a float. Aborts on type mismatch. */
MN_EXPORT double __mn_any_unbox_float(MnValue v);

/** Get the type tag of an MnValue. */
MN_EXPORT int32_t __mn_any_tag(MnValue v);

/** Get the type name of an MnValue as a string. */
MN_EXPORT MnString __mn_any_typename(MnValue v);

/* -----------------------------------------------------------------------
 * MnMap — open-addressing hash table with Robin Hood hashing
 *
 * Opaque struct; all access via __mn_map_* functions.
 * Keys and values are stored inline (memcpy'd) like MnList elements.
 *
 * Key type tags select hash/equality functions:
 *   0 = Int (i64), 1 = String (MnString), 2 = Float (double)
 * ----------------------------------------------------------------------- */

/** Opaque map type — heap-allocated via __mn_map_new. */
typedef struct MnMap MnMap;

/** Opaque map iterator — heap-allocated via __mn_map_iter_new. */
typedef struct MnMapIter MnMapIter;

/** Key type tags for hash/equality function selection. */
#define MN_MAP_KEY_INT   0
#define MN_MAP_KEY_STR   1
#define MN_MAP_KEY_FLOAT 2

/** Value type tags for deep-free behavior. */
#define MN_MAP_VAL_OPAQUE 0
#define MN_MAP_VAL_STR    1

/** Create a new empty map. key_type: MN_MAP_KEY_INT/STR/FLOAT. */
MN_EXPORT MnMap *__mn_map_new(int64_t key_size, int64_t val_size, int64_t key_type, int64_t val_type);

/** Create an owned map. Policies are copied; a NULL policy means plain byte
 *  values with no owned resources. Non-NULL policies require both copy/drop.
 *  String keys require an explicit policy; key_size must match key_type.
 *  String values and other owning values require an appropriate value policy.
 *  Callbacks obey the MnElementOps contract, preserve key hash/equality, and
 *  must not re-enter this map. Stored objects support max_align_t alignment.
 *  Set copies borrowed inputs before mutation; replacement drops the old value,
 *  deletion/free drops both fields, and growth transfers existing ownership.
 *  Get/iteration borrow read-only values (including nested fields), valid only
 *  until mutation/free. Keys returns independent copies, sized to key_size.
 *  Retain explicitly to share the same mutable map; no independent clone or
 *  concurrent access support. Retaining does not preserve views across mutation.
 *  Free and free_deep are equivalent for owned maps. */
MN_EXPORT MnMap *__mn_map_new_owned(int64_t key_size, int64_t val_size,
                                    int64_t key_type, const MnElementOps *key_ops,
                                    const MnElementOps *val_ops);

/** Owned Map<String, String> with independent String copies on insertion. */
MN_EXPORT MnMap *__mn_map_str_str_new_owned(void);

/** Compiler copy-in maps: value_type is 1 for String, 0 for plain values.
 *  Resource-bearing aggregates must use explicit element policies instead. */
MN_EXPORT MnMap *__mn_map_new_copying(int64_t key_size, int64_t val_size,
                                     int64_t key_type, int64_t value_type);
/** Independent owned copy of a borrowed String descriptor. */
MN_EXPORT MnString __mn_str_copy(MnString value);

/** Acquire another owner of the same map, returning the same handle (NULL-safe).
 *  Balance each successful retain and initial allocation with one free/free_deep.
 *  A plain pointer copy does not acquire ownership. Not atomic/thread-safe. */
MN_EXPORT MnMap *__mn_map_retain(MnMap *map);

/** Insert or update a key-value pair. */
MN_EXPORT void __mn_map_set(MnMap *map, const void *key, const void *val);

/** Look up a key. Returns pointer to value, or NULL if not found. */
MN_EXPORT void *__mn_map_get(MnMap *map, const void *key);

/** The value `map[key]` that __mn_map_get found; stops the program if there is none. */
MN_EXPORT void *__mn_map_found(void *value);

/** Delete a key. Returns 1 if deleted, 0 if not found. */
MN_EXPORT int64_t __mn_map_del(MnMap *map, const void *key);

/** Number of entries. */
MN_EXPORT int64_t __mn_map_len(MnMap *map);

/** Check if key exists. Returns 1 if present, 0 otherwise. */
MN_EXPORT int64_t __mn_map_contains(MnMap *map, const void *key);

/** Create an iterator over map entries, retaining its parent until iterator free.
 *  Mutation still invalidates active iterators and borrowed element pointers. */
MN_EXPORT MnMapIter *__mn_map_iter_new(MnMap *map);

/** Advance iterator. Returns 1 and sets key_out/val_out, or 0 when done. */
MN_EXPORT int64_t __mn_map_iter_next(MnMapIter *iter, void **key_out, void **val_out);

/** Free the iterator and release its retained parent reference (NULL-safe). */
MN_EXPORT void __mn_map_iter_free(MnMapIter *iter);

/** Return all keys. Owned maps return independent elements of key_size;
 *  legacy maps return borrowed MnString elements. Caller owns the list. */
MN_EXPORT MnList __mn_map_keys(MnMap *map);

/** Release one owner; the last release frees storage and drops owned-map entries.
 *  Legacy entries remain borrowed unless any owner requested free_deep. */
MN_EXPORT void __mn_map_free(MnMap *map);

/** Release one owner. Owned maps: same as free. Legacy maps: request destruction
 *  of tagged String keys/values on the last release, even if it uses free. */
MN_EXPORT void __mn_map_free_deep(MnMap *map);

/* -----------------------------------------------------------------------
 * Hash functions (exposed for testing; used internally by MnMap)
 * ----------------------------------------------------------------------- */

MN_EXPORT uint64_t __mn_hash_int(const void *key);
MN_EXPORT uint64_t __mn_hash_str(const void *key);
MN_EXPORT uint64_t __mn_hash_float(const void *key);

/* -----------------------------------------------------------------------
 * MnSignal — reactive signal with dependency graph
 *
 * Signals hold a typed value and participate in a reactive dependency graph.
 * When a signal's value changes, all subscribers (dependent computed signals
 * and callbacks) are automatically notified and recomputed.
 *
 * Plain signals: created with __mn_signal_new(), updated with __mn_signal_set().
 * Computed signals: created with __mn_signal_computed(), auto-recompute on
 *   dependency change.
 *
 * Subscribers are stored as a dynamic array of signal pointers.
 * Topological propagation prevents glitches (stale reads).
 * Batching defers propagation until the outermost batch ends.
 * ----------------------------------------------------------------------- */

/** Opaque signal type — heap-allocated via __mn_signal_new. */
typedef struct MnSignal MnSignal;

/** Callback function type for signal subscriptions. */
typedef void (*MnSignalCallback)(void *value, void *user_data);

/** Computed signal function type: returns void, writes result via out_ptr. */
typedef void (*MnSignalComputeFn)(void *out_ptr, void *user_data);

/** Create a new plain signal with the given initial value.
 *  val_size is the byte size of the value type. */
MN_EXPORT MnSignal *__mn_signal_new(const void *initial_value, int64_t val_size);

/** Read the current signal value. Returns pointer to internal value storage.
 *  If called during a computed signal evaluation, registers a dependency. */
MN_EXPORT void *__mn_signal_get(MnSignal *signal);

/** Set a plain signal's value. Triggers subscriber notification. */
MN_EXPORT void __mn_signal_set(MnSignal *signal, const void *value);

/** Create a computed signal that depends on `n_deps` signals.
 *  The compute_fn is called with (out_ptr, user_data) to produce the value.
 *  deps is an array of MnSignal* that this computed signal reads. */
MN_EXPORT MnSignal *__mn_signal_computed(
    MnSignalComputeFn compute_fn,
    void *user_data,
    MnSignal **deps,
    int64_t n_deps,
    int64_t val_size
);

/** Add a dependent signal as a subscriber. When this signal changes,
 *  the subscriber will be notified (marked dirty and re-evaluated). */
MN_EXPORT void __mn_signal_subscribe(MnSignal *signal, MnSignal *subscriber);

/** Remove a subscriber from the signal's subscriber list. */
MN_EXPORT void __mn_signal_unsubscribe(MnSignal *signal, MnSignal *subscriber);

/** Register a callback to be called when the signal value changes.
 *  The callback receives a pointer to the new value and the user_data. */
MN_EXPORT void __mn_signal_on_change(MnSignal *signal, MnSignalCallback cb, void *user_data);

/** Begin a batch update. Propagation is deferred until the matching
 *  __mn_signal_batch_end() call. Batches can be nested. */
MN_EXPORT void __mn_signal_batch_begin(void);

/** End a batch update. If this is the outermost batch, triggers
 *  propagation for all signals that changed during the batch. */
MN_EXPORT void __mn_signal_batch_end(void);

/** Free a signal and its internal storage. */
MN_EXPORT void __mn_signal_free(MnSignal *signal);

/* -----------------------------------------------------------------------
 * MnStream — lazy, composable stream (iterator-based)
 *
 * Streams are lazy pipelines: operators (map, filter, take, skip) create
 * new stream nodes that compose without evaluating. Evaluation happens
 * when a terminal operation (collect, fold, next) pulls elements.
 *
 * Each stream node has a `next_fn` that produces the next element:
 *   - Returns 1 and writes to `out_ptr` if an element is available
 *   - Returns 0 when the stream is exhausted
 *
 * Function pointer types for stream operations:
 *   MapFn:    void (*)(void *out, const void *in, void *user_data)
 *   FilterFn: int64_t (*)(const void *elem, void *user_data)
 *   FoldFn:   void (*)(void *acc, const void *elem, void *user_data)
 * ----------------------------------------------------------------------- */

/** Opaque stream type — heap-allocated via __mn_stream_* functions. */
typedef struct MnStream MnStream;

/** Stream next function: returns 1 + writes out_ptr, or 0 when done. */
typedef int64_t (*MnStreamNextFn)(void *out_ptr, void *state);

/** Map function: transforms an element. */
typedef void (*MnStreamMapFn)(void *out, const void *in, void *user_data);

/** Filter predicate: returns 1 to keep, 0 to skip. */
typedef int64_t (*MnStreamFilterFn)(const void *elem, void *user_data);

/** Fold function: accumulates a value. */
typedef void (*MnStreamFoldFn)(void *acc, const void *elem, void *user_data);

/** Create a stream from a list. elem_size is the byte size of each element. */
MN_EXPORT MnStream *__mn_stream_from_list(MnList *list, int64_t elem_size);

/** Lazy map: transform each element. out_elem_size is the output element size. */
MN_EXPORT MnStream *__mn_stream_map(MnStream *source, MnStreamMapFn map_fn,
                                     void *user_data, int64_t out_elem_size);

/** Lazy filter: keep elements where pred returns 1. */
MN_EXPORT MnStream *__mn_stream_filter(MnStream *source, MnStreamFilterFn pred_fn,
                                        void *user_data);

/** Lazy take: yield at most n elements. */
MN_EXPORT MnStream *__mn_stream_take(MnStream *source, int64_t n);

/** Lazy skip: skip the first n elements. */
MN_EXPORT MnStream *__mn_stream_skip(MnStream *source, int64_t n);

/** Terminal: collect stream into a new list. */
MN_EXPORT MnList __mn_stream_collect(MnStream *stream, int64_t elem_size);

/** Terminal: fold stream into a single value.
 *  init_ptr points to the initial accumulator (copied).
 *  acc_size is the byte size of the accumulator. */
MN_EXPORT void __mn_stream_fold(MnStream *stream, void *init_ptr, int64_t acc_size,
                                 MnStreamFoldFn fold_fn, void *user_data, void *out_ptr);

/** Pull next element. Returns 1 + writes out_ptr, or 0 when done. */
MN_EXPORT int64_t __mn_stream_next(MnStream *stream, void *out_ptr);

/** Lazy bounded: apply backpressure via bounded buffer of given capacity. */
MN_EXPORT MnStream *__mn_stream_bounded(MnStream *source, int64_t capacity,
                                         int64_t elem_size);

/** Free a stream node (does NOT free upstream sources). */
MN_EXPORT void __mn_stream_free(MnStream *stream);

/** Free a stream node AND all upstream sources (iterative, no stack overflow). */
MN_EXPORT void __mn_stream_free_chain(MnStream *stream);

/* -----------------------------------------------------------------------
 * String Interning — deduplication pool with configurable cap
 *
 * Interned strings share storage: if two strings have the same content,
 * they point to the same heap buffer.  The intern table is a hash set
 * with a configurable maximum entry count (MAPANARE_DEFAULT_INTERN_CAP).
 * When the cap is reached, new strings are returned as normal heap
 * allocations (no dedup) — the table is NOT evicted.
 * ----------------------------------------------------------------------- */

/** Intern a string: if an identical string is already in the table,
 *  return the existing MnString (same data pointer).  Otherwise insert
 *  a copy and return it.  If the table is full (>= cap), returns a
 *  fresh heap copy without inserting. */
MN_EXPORT MnString __mn_str_intern(MnString s);

/** Query intern table statistics.
 *  count: number of interned entries.  bytes: total value bytes stored. */
MN_EXPORT void __mn_intern_stats(size_t *count, size_t *bytes);

/** Set the intern table capacity (max entries).  Default is
 *  MAPANARE_DEFAULT_INTERN_CAP from mapanare_platform.h.
 *  Must be called before any interning; ignored after first intern. */
MN_EXPORT void __mn_intern_set_cap(size_t cap);

/** Free all interned strings and destroy the intern table.
 *  Call at shutdown. */
MN_EXPORT void __mn_intern_destroy(void);

/* -----------------------------------------------------------------------
 * Process
 * ----------------------------------------------------------------------- */

/** Initialize CLI argument storage (call from main before any Mapanare code). */
MN_EXPORT void __mn_argv_init(int argc, char **argv);

/** Get the number of CLI arguments. */
MN_EXPORT int64_t __mn_argc(void);

/** Get CLI argument at index as a string. Returns empty string if OOB. */
MN_EXPORT MnString __mn_argv(int64_t index);

/** Exit with status code. */
MN_EXPORT void __mn_exit(int64_t code);

/** Run a shell command, return exit code (0 = success). */
MN_EXPORT int64_t __mn_system(MnString command);

/** Print an error and exit with code 1. */
MN_EXPORT void __mn_panic(MnString message);

/** v5.13.1 At.2: assertion-failure runtime called by lowered `assert` IR.
 *  Prints `assertion failed[: <message>]` to stderr and exits 1. */
MN_EXPORT void __mn_assert_fail(MnString message);

/** v5.14.1 B.5/B.6: colon-block preprocessor. Mirror of
 *  mapanare/parser.py::_indent_to_braces. Returns a heap MnString;
 *  caller owns the result. */
MN_EXPORT MnString __mn_indent_to_braces(MnString source);

/** v5.8.4 Wb.2: returns 1 if the running host is Win64, 0 otherwise.
 *  Kept for source-compat with v5.8.4–v5.8.5 self-hosted emitter
 *  builds. The v5.8.6 We.1 closure of the i686 latent gap supersedes
 *  this with the (is_windows, arch_bits) pair below; new code should
 *  use those. The export remains so a v5.8.5-vintage stage1 binary
 *  can still find its host-detection symbol when self-compiling
 *  against a v5.8.6+ runtime. */
MN_EXPORT int64_t __mn_host_is_win64(void);

/** v5.8.6 We.1: returns 1 if the running host is any Windows
 *  (32-bit or 64-bit), 0 otherwise. Pair with __mn_host_arch_bits
 *  to disambiguate Win32 (i686) from Win64 (x86_64). The v5.8.4
 *  __mn_host_is_win64 export confused "is Windows" with "use Win64
 *  ABI rules" — `_WIN32` is defined for both Win32 and Win64
 *  toolchains, so `is_win64` returned 1 even on i686-w64-mingw32.
 *  Used by the self-hosted emit_llvm.mn ABI classifier together
 *  with __mn_host_arch_bits to choose between Win64 sret/sarg,
 *  i686 cdecl sret/byval, and SysV by-value emission. */
MN_EXPORT int64_t __mn_host_is_windows(void);

/** v5.8.6 We.1: returns the host's pointer/architecture width in
 *  bits (32 or 64) — i.e. ILP32 vs LP64/LLP64. On i686 / armv7
 *  / 32-bit POSIX returns 32; on x86_64 / aarch64 / 64-bit Windows
 *  returns 64. Defaults to 64 on unknown architectures (matches the
 *  v5.8.5 baseline assumption — no 32-bit-non-x86 targets ship
 *  today). Read in concert with __mn_host_is_windows: ABI dispatch
 *  is (is_windows && arch_bits == 64) → Win64, (is_windows &&
 *  arch_bits == 32) → i686 cdecl, otherwise SysV / AAPCS64. */
MN_EXPORT int64_t __mn_host_arch_bits(void);

/* -----------------------------------------------------------------------
 * Range Iterator — used by `for i in start..end` loops
 * ----------------------------------------------------------------------- */

/** Create a range iterator from start (inclusive) to end (exclusive). */
MN_EXPORT void *__mn_range(int64_t start, int64_t end);

/** Create an inclusive range, including end even when it is INT64_MAX. */
MN_EXPORT void *__mn_range_inclusive(int64_t start, int64_t end);

/** Check if the iterator has more elements. Returns 1 or 0. */
MN_EXPORT int8_t __iter_has_next(void *iter);

/** Get the next element and advance. Returns value as i8* (inttoptr). */
MN_EXPORT void *__iter_next(void *iter);

/** Release a range iterator. Accepts NULL. */
MN_EXPORT void __mn_range_free(void *iter);

/* -----------------------------------------------------------------------
 * Function Type Registry — global, lives outside LowerState
 *
 * Used by the self-hosted compiler to track function return types
 * without adding fields to LowerState (which causes OOM due to
 * deep-clone on every copy).
 * ----------------------------------------------------------------------- */

/** Store a function name → return type mapping.
 *  kind: "int", "string", "bool", "struct", "enum", "list", etc.
 *  name: the type name (e.g., "Token" for struct Token) */
MN_EXPORT void __mn_type_registry_put(MnString fn_name, MnString kind, MnString type_name);

/** Look up a function's return type kind. Returns empty string if not found. */
MN_EXPORT MnString __mn_type_registry_get_kind(MnString fn_name);

/** Look up a function's return type name. Returns empty string if not found. */
MN_EXPORT MnString __mn_type_registry_get_name(MnString fn_name);

/** Clear the registry (call before each compilation). */
MN_EXPORT void __mn_type_registry_clear(void);

#endif /* MAPANARE_CORE_H */
