/* Reduce wide record copies in the compiler build, for either LLVM emitter.
 *
 * Both emitters use plain aggregate loads, stores and insertvalue. LLVM may
 * expand a copy of a kilobyte-sized compiler state into hundreds of moves.
 * Keep a private snapshot of each such SSA value and pass its address to
 * one out-of-line copy routine per layout. Never substitute the original
 * load address: the program may overwrite it before consuming the value.
 *
 * Only match the canonical, unannotated forms emitted by our compilers.
 * Unrecognized instructions continue to use the original SSA definitions.
 * The canonical IR used for fixed-point verification stays untouched.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { const char *start; size_t len; } Span;
/* Only the latest snapshots in a basic block are candidates for reuse.
 * Every SSA result still exists, so an evicted value or cross-block use
 * safely falls back to an ordinary LLVM store or insertvalue. */
enum { SLOTS = 4 };
typedef struct { Span name[SLOTS]; int next, used; } Scratch;

static Span *layouts;
static int nlayouts;
static Scratch *scratch;
static int serial;
static FILE *output;

static void fail(const char *message) {
    fprintf(stderr, "compact_records: %s\n", message);
    exit(1);
}

static void *resize(void *p, size_t n) {
    p = realloc(p, n);
    if (!p) fail("out of memory");
    return p;
}

static int same(Span a, Span b) {
    return a.len == b.len && !memcmp(a.start, b.start, a.len);
}

/* A literal type can contain nested records. Named types use the module's
 * canonical identifier. The compiler emits no quoted names here. */
static Span token(const char **cursor) {
    const char *s = *cursor, *p = s;
    if (*s == '{') {
        int depth = 0;
        do {
            if (!*p) return (Span){s, 0};
            depth += (*p == '{') - (*p == '}');
            ++p;
        } while (depth);
    } else {
        p += strcspn(s, " ,\t");
    }
    *cursor = p;
    return (Span){s, (size_t)(p - s)};
}

static int consume(const char **p, const char *prefix) {
    size_t n = strlen(prefix);
    if (strncmp(*p, prefix, n)) return 0;
    *p += n;
    return 1;
}

static int layout(Span type, int add) {
    for (int i = 0; i < nlayouts; i++)
        if (same(type, layouts[i])) return i;
    if (!add) return -1;
    layouts = resize(layouts, (nlayouts + 1) * sizeof(*layouts));
    scratch = resize(scratch, (nlayouts + 1) * sizeof(*scratch));
    scratch[nlayouts] = (Scratch){0};
    layouts[nlayouts] = type;
    return nlayouts++;
}

static int lookup(Span name, int type) {
    for (int i = 0; i < SLOTS; ++i)
        if (same(name, scratch[type].name[i])) return type * SLOTS + i + 1;
    return 0;
}

#define PRINT_SPAN(s) (int)(s).len, (s).start

/* First pass reserves stack space in the entry block. Second pass emits
 * copies at their original program points. Each function has its own SSA
 * namespace. Zero means the original line should be kept unchanged. */
static int lower(const char *p, int reserve) {
    if (!consume(&p, "  ")) {
        /* A jump can reach this block with different slot contents. */
        if (*p && *p != ';')
            for (int i = 0; i < nlayouts; ++i)
                memset(scratch[i].name, 0, sizeof(scratch[i].name));
        return 0;
    }
    Span lhs = {0};
    if (*p == '%') {
        lhs = token(&p);
        if (!consume(&p, " = ")) return 0;
    }
    int load = lhs.len && consume(&p, "load ");
    int store = !lhs.len && consume(&p, "store ");
    if (!load && !store && !(lhs.len && consume(&p, "insertvalue "))) return 0;
    if (*p != '{' && *p != '%') return 0;
    Span ty = token(&p);
    int t = layout(ty, ty.len >= 180 && *ty.start == '{');
    if (t < 0 || !consume(&p, load ? ", ptr " : " ")) return 0;
    if (*p != '%') return 0;
    Span src = token(&p);
    int from = load ? 0 : lookup(src, t);
    if (!load && !from) return 0;
    if (store) {
        if (!consume(&p, ", ptr %") || !*p || strpbrk(p, " ,\t")) return 0;
        if (!reserve)
            fprintf(output, "  call void @__mn.bulk.%d(ptr %%%s, ptr %%mn.snap.%d)\n", t, p, from);
        return 1;
    }
    Span field = {0};
    if (load) {
        if (*p) return 0;
    } else {
        if (!consume(&p, ", ")) return 0;
        const char *start = p;
        if (!token(&p).len || !consume(&p, " ") || *p != '%') return 0;
        token(&p);
        field = (Span){start, (size_t)(p - start)};
        if (!consume(&p, ", ") || !*p || p[strspn(p, "0123456789, ")]) return 0;
    }
    Scratch *pool = &scratch[t];
    int base = t * SLOTS + 1;
    if (reserve) {
        if (!pool->used) {
            pool->used = 1;
            for (int i = 0; i < SLOTS; ++i)
                fprintf(output, "  %%mn.snap.%d = alloca %.*s, align 8\n",
                        base + i, PRINT_SPAN(ty));
        }
        return 1;
    }
    if (base + pool->next == from) pool->next = (pool->next + 1) % SLOTS;
    int id = base + pool->next;
    pool->name[pool->next] = lhs;
    pool->next = (pool->next + 1) % SLOTS;
    fprintf(output, "  call void @__mn.bulk.%d(ptr %%mn.snap.%d, ptr ", t, id);
    if (load) {
        fprintf(output, "%.*s)\n", PRINT_SPAN(src));
    } else {
        fprintf(output, "%%mn.snap.%d)\n", from);
        ++serial;
        fprintf(output, "  %%mn.field.%d = getelementptr %.*s, ptr %%mn.snap.%d, i32 0",
                serial, PRINT_SPAN(ty), id);
        do {
            fprintf(output, ", i32 %lu", strtoul(p, NULL, 10));
            p += strspn(p, "0123456789");
        } while (consume(&p, ", "));
        fprintf(output, "\n  store %.*s, ptr %%mn.field.%d\n", PRINT_SPAN(field), serial);
    }
    fprintf(output, "  %.*s = load %.*s, ptr %%mn.snap.%d\n", PRINT_SPAN(lhs), PRINT_SPAN(ty), id);
    return 1;
}

int main(int argc, char **argv) {
    if (argc != 3) fail("expected source.ll output.ll");
    FILE *input = fopen(argv[1], "rb");
    if (!input || fseek(input, 0, SEEK_END)) fail("cannot read source");
    long size = ftell(input);
    if (size < 1 || fseek(input, 0, SEEK_SET)) fail("empty input");
    char *data = resize(NULL, (size_t)size + 1);
    if (fread(data, 1, size, input) != (size_t)size) fail("short read");
    fclose(input);
    data[size] = 0;
    if (strstr(data, "%mn.snap.") || strstr(data, "@__mn.bulk."))
        fail("unexpected existing snapshot names");

    char **line = NULL;
    size_t count = 0;
    for (char *p = data; p < data + size;) {
        if (count % 8192 == 0) line = resize(line, (count + 8192) * sizeof(*line));
        line[count++] = p;
        p += strcspn(p, "\r\n");
        if (p < data + size && *p == '\r') *p++ = 0;
        if (p < data + size && *p == '\n') *p++ = 0;
    }
    output = fopen(argv[2], "wb");
    if (!output) fail("cannot create output");
    int memcpy_declared = 0;
    for (size_t i = 0; i < count; ++i) {
        const char *p = line[i];
        fprintf(output, "%s\n", p);
        if (consume(&p, "declare void @llvm.memcpy.p0.p0.i64(")) memcpy_declared = 1;
        if (!strncmp(p, "%struct.", 8)) {
            Span ty = token(&p);
            /* Named records hide the size of nested members. Include
             * containers of other records even if their own spelling is short. */
            if (consume(&p, " = type {") && (strlen(p) >= 90 || strstr(p, "%struct.")))
                layout(ty, 1);
        }
        if (strncmp(p, "define ", 7) || i + 1 == count || !strchr(line[i+1], ':')) continue;
        fprintf(output, "%s\n", line[++i]);
        size_t end = i + 1;
        for (int j = 0; j < nlayouts; j++) scratch[j] = (Scratch){0};
        while (end < count && strcmp(line[end], "}")) lower(line[end++], 1);
        if (end == count) fail("unterminated function");
        serial = 0;
        while (++i < end)
            if (!lower(line[i], 0)) fprintf(output, "%s\n", line[i]);
        fputs("}\n", output);
    }
    if (nlayouts && !memcpy_declared)
        fputs("declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1 immarg)\n", output);
    for (int i = 0; i < nlayouts; i++) {
        fprintf(output, "define private void @__mn.bulk.%d(ptr %%dst, ptr %%src) noinline {\n"
                "  call void @llvm.memcpy.p0.p0.i64(ptr %%dst, ptr %%src, "
                "i64 ptrtoint (ptr getelementptr (%.*s, ptr null, i32 1) to i64), i1 false)\n"
                "  ret void\n}\n", i, PRINT_SPAN(layouts[i]));
    }
    if (ferror(output) || fclose(output)) fail("failed to write output");
    free(layouts);
    free(scratch);
    free(line);
    free(data);
    return 0;
}
