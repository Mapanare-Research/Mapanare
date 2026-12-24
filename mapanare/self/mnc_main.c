/**
 * mnc_main.c — Entry point for the Mapanare self-hosted compiler (mnc).
 *
 * Reads a .mn source file from argv[1], calls the self-hosted compiler's
 * compile() function, and prints the resulting LLVM IR or error messages.
 *
 * This file is linked with:
 *   - main.o (self-hosted compiler, compiled from main.ll)
 *   - mapanare_core.o (C runtime: strings, lists, file I/O)
 */

#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#ifndef _WIN32
#include <pthread.h>
#include <unistd.h>
#else
#include <wchar.h>
#include <windows.h>
#endif

/* v4.105.0 Phase 4 — crash breadcrumbs.
 * The legacy handler (pre-v4.105.0) called fprintf() and backtrace() from
 * inside a signal handler, both async-signal-unsafe. Phase 3's TSan run
 * flagged this across 29 crashing tests. The replacement lives in the
 * runtime (runtime/native/mapanare_runtime.c) and is installed via
 * __mn_install_crash_handler(). It uses only write(2) and hand-rolled
 * formatters, then hands off to backtrace_symbols_fd (explicitly AS-safe
 * per signal-safety(7)). */
extern void __mn_install_crash_handler(void);
extern void __mn_set_current_source(const char *filename, int32_t line);
extern void __mn_set_current_phase(const char *phase);

/* -----------------------------------------------------------------------
 * ABI types — must match the LLVM IR layout exactly
 * ----------------------------------------------------------------------- */

typedef struct {
    const char *data;
    int64_t     len;
} MnString;

typedef struct {
    char   *data;
    int64_t len;
    int64_t cap;
    int64_t elem_size;
    int64_t managed;
} MnList;

/* SemanticError: { filename: String, line: Int, column: Int, message: String } */
typedef struct {
    MnString filename;
    int64_t  line;
    int64_t  column;
    MnString message;
} SemanticError;

/* CompileResult: { success: Bool, ir_text: String, errors: List<SemanticError> } */
typedef struct {
    int8_t   success;    /* i1 in LLVM — passed as i8 in C ABI */
    MnString ir_text;
    MnList   errors;
} CompileResult;

/* -----------------------------------------------------------------------
 * External: self-hosted compiler functions (from main.o)
 * ----------------------------------------------------------------------- */

extern CompileResult compile(MnString source, MnString filename);
extern MnString format_error(SemanticError err);

/* -----------------------------------------------------------------------
 * External: C runtime functions (from mapanare_core.o)
 * ----------------------------------------------------------------------- */

extern MnString __mn_file_read(MnString path, int64_t *ok);
extern MnString __mn_str_from_cstr(const char *cstr);
extern MnString __mn_str_concat(MnString a, MnString b);

/* Debug: call compile_and_print to see println output */
extern CompileResult compile_and_print(MnString source, MnString filename);

/* -----------------------------------------------------------------------
 * main
 * ----------------------------------------------------------------------- */

extern void __mn_argv_init(int argc, char **argv);
extern void mn_main(void);

/* The worker has its own stack, independent of the linker's reservation.
 * Match the 64 MiB budget used for recursive lowering in the native build. */
#define MNC_STACK_SIZE (64 * 1024 * 1024)

#ifndef _WIN32
/* Passed to compiler_thread so the breadcrumb lives on the same thread
 * as the crash. Thread-locals in main() do not cross to the worker. */
typedef struct {
    const char *source_path;
} compiler_thread_arg;

static void *compiler_thread(void *arg) {
    compiler_thread_arg *ca = (compiler_thread_arg *)arg;
    if (ca && ca->source_path) {
        __mn_set_current_source(ca->source_path, 0);
    }
    __mn_set_current_phase("compile");
    mn_main();
    __mn_set_current_phase("shutdown");
    return NULL;
}
#endif

static int is_companion_command(const char *name) {
    return strcmp(name, "prove") == 0 || strcmp(name, "tool") == 0;
}

/* Preserve argv, stdio and the companion's exact exit code. In particular,
 * file names and JSON arguments must never pass through a command shell. */
static int run_proof_companion(char **argv, const char *help) {
    const char *guard = "MAPANARE_MNC_FORWARDING";
    if (getenv(guard)) {
        fputs("mnc: recursive delegation to mapanare. Check PATH.\n", stderr);
        return 126;
    }
#ifndef _WIN32
    if (setenv(guard, "1", 1) != 0) {
        perror("mnc: setting companion environment");
        return 126;
    }
    char *usage[] = {"mapanare", (char *)help, "--help", NULL};
    argv[0] = "mapanare";
    execvp("mapanare", help ? usage : argv);
#else
    /* Keep the original UTF-16 argument tail, including the quoting of
     * empty strings, embedded quotes and trailing backslashes. */
    const wchar_t *tail = GetCommandLineW();
    int quoted = 0;
    while (*tail && (quoted || (*tail != L' ' && *tail != L'\t'))) {
        if (*tail == L'"') quoted = !quoted;
        ++tail;
    }
    if (help) tail = strcmp(help, "prove") == 0 ? L" prove --help" : L" tool --help";
    wchar_t command[32768] = L"mapanare.exe";
    wchar_t program[32768];
    size_t prefix = wcslen(command), remaining = wcslen(tail);
    if (prefix + remaining >= 32768 || !SetEnvironmentVariableA(guard, "1")) {
        fputs("mnc: cannot prepare companion command\n", stderr);
        return 126;
    }
    memcpy(command + prefix, tail, (remaining + 1) * sizeof(wchar_t));
    const wchar_t *path = _wgetenv(L"PATH");
    DWORD n = path && *path ? SearchPathW(path, L"mapanare.exe", NULL, 32768, program, NULL) : 0;
    STARTUPINFOW si = {0};
    PROCESS_INFORMATION pi = {0};
    si.cb = sizeof(si);
    if (n && n < 32768 &&
        CreateProcessW(program, command, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        DWORD status = 126;
        CloseHandle(pi.hThread);
        if (WaitForSingleObject(pi.hProcess, INFINITE) == WAIT_OBJECT_0)
            GetExitCodeProcess(pi.hProcess, &status);
        CloseHandle(pi.hProcess);
        return (int)status;
    }
    (void)argv;
#endif
    fputs("mnc: install the mapanare companion CLI and add it to PATH\n", stderr);
    return 127;
}

int main(int argc, char *argv[]) {
    if (argc > 1 && is_companion_command(argv[1]))
        return run_proof_companion(argv, NULL);
    if (argc > 2 && is_companion_command(argv[2]) &&
        (!strcmp(argv[1], "help") || !strcmp(argv[1], "-h") || !strcmp(argv[1], "--help")))
        return run_proof_companion(argv, argv[2]);

    __mn_install_crash_handler();
    __mn_set_current_phase("startup");
    if (argc > 1) {
        /* argv[1] lives for the duration of the process, safe to stash. */
        __mn_set_current_source(argv[1], 0);
    }
    __mn_argv_init(argc, argv);
    __mn_set_current_phase("pre-compile");

    /* Run mn_main() on a thread with a larger stack so the compiler
     * can handle self-compilation (13K+ lines) without ulimit. */
#ifndef _WIN32
    compiler_thread_arg ca = { .source_path = (argc > 1) ? argv[1] : NULL };
    pthread_t tid;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, MNC_STACK_SIZE);
    if (pthread_create(&tid, &attr, compiler_thread, &ca) == 0) {
        pthread_attr_destroy(&attr);
        pthread_join(tid, NULL);
    } else {
        /* Fallback: run on main thread if thread creation fails.
         * Breadcrumb is already set on this thread from main() above. */
        pthread_attr_destroy(&attr);
        __mn_set_current_phase("compile");
        mn_main();
    }
#else
    mn_main();
#endif
    return 0;
}
