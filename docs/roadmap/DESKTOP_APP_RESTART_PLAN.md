# Mapanare desktop application restart plan

Assessment date: October 5, 2026. Baseline: version 5.54.1, commit `e14477192f8489f3a2030abb891a768cce966074`.

The next product milestone should be a Windows calculator that an AI coding agent can build, test, package, and install using a documented Mapanare workflow. Its application logic and UI definition should be authored in Mapanare. A reusable native host and generated rendering assets can provide the platform implementation.

Mapanare has a substantial compiler foundation and can execute meaningful native programs. It does not yet provide the complete desktop application platform this goal requires. Prioritize runtime correctness, Windows execution, a small UI package, and distribution around one working application. Expand toward Faro after a second application proves the workflow is reusable.

## Progress on the first implementation branch

On `codex/desktop-app-foundation`, the first compiler fix is committed as `d4481ef8`: C extern calls now use the target ABI on Win64, with focused regression tests. The broader LLVM/FFI suite passed 690 cases with 152 skips in the available WSL environment. A Windows calculator interaction spike at `examples/desktop-calculator/` now compiles through the Python bootstrap, links with a thin Win32 host, and passes an automated GUI smoke for button events, arithmetic, clear, division by zero, and shutdown.

This is partial progress toward milestones 1 through 3. A fresh Win64 self-hosted compiler built from this branch emits the calculator and counter; both executables pass GUI smoke tests. The older available `mnc-stage1.exe` reports 5.54.0 and crashes on the calculator; that stale binary is not a current-source regression result. The minimal public `desktop::window` module and shared build script are reused by both apps without app-specific native glue. The calculator's self-hosted build passed 100,000 state changes with flat private memory and handle counts. The host also passed 100 sequential window opens and closes in one process with zero measured memory and handle growth. A desktop template, richer controls, one-hour soak, and installer remain release gates below.

The self-hosted semantic checker now registers C extern declarations, and its LLVM emitter uses the target C ABI for those calls. Native semantic tests pass, calculator IR passes `llvm-as` under Linux, and fresh Win64 IR declares 16-byte `String` arguments as `ptr` and calls them through stored pointers. The fresh Windows executable passes the same GUI smoke as the Python-bootstrap build.

A repeated-event test found a stack overflow in the self-hosted calculator after roughly 40,000 state changes: fixed-size `alloca` instructions were emitted inside its event loop. The bootstrap build completed 100,000 changes with flat private memory and handles. The self-hosted emitter now places MIR and C-call scratch allocations in the function entry block; a fresh default-stack Windows build also completed 100,000 changes with flat private memory and 87 handles after warm-up. A separate fixture passed 100 window lifecycles in one process through both compiler paths. A one-hour soak remains outstanding.

## Current position

| Area | Evidence at the assessed baseline | Implication |
|---|---|---|
| Native language implementation | Python bootstrap, self-hosted compiler, LLVM emission, C runtime, structs, enums, collections, modules, and native examples exist. | Start from the existing language; a new compiler or syntax redesign is unnecessary for a calculator. |
| Real application logic | Cascabel's chess tests compiled and ran through both compiler paths under Linux/WSL during this assessment. | Mapanare can express substantially more than calculator arithmetic. |
| Memory and ownership | The baseline Cascabel README records retained allocations, string-list indexing problems, and aliased-string cleanup problems. `docs/known_issues.md` also records nested-alias cleanup limitations. | Repeated UI events, text changes, and history lists need application-level lifetime testing. Passing small programs does not establish long-running stability. |
| Windows reliability | Windows SDK packaging and ABI regression tests exist. The baseline chess README records a Windows v5.54.0 PHI/predecessor compilation failure. The bootstrap emitter still contains direct aggregate calls to `__mn_str_free`, matching the pattern discussed in the v5.53.0 audit. | Reproduce against the exact current Windows compiler before declaring these fixed or attributing them to one cause. Native Windows execution is a release gate. |
| Reactive primitives | Signals have runtime and compiler tests; the runtime signal tests passed in this assessment. | These are useful building blocks, but do not provide widgets, UI-thread dispatch, layout, or event lifetimes. |
| Native interop | C extern support and tests exist. | A host bridge is plausible. The selected host's strings, handles, callbacks, and cleanup still require executable integration tests. |
| Libraries | Filesystem, JSON, HTTP, SQLite, and other standard-library modules exist. | Use only what the application needs and validate it on the target platform. Module presence is not a compatibility certification. |
| Desktop UI | No reusable desktop UI package or window/widget application template was found in the inspected compiler, runtime, stdlib, packaging, examples, and tests. | This is new product work. |
| Developer workflow | Init, check, build, formatting, LSP, package manifests, and tests exist. The inspected `init` CLI exposes name and Docker options, not a desktop template. | Extend existing tools into one supported app workflow. Some native CLI commands still depend on the Python implementation; audit the developer bundle accordingly. |
| Application distribution | Compiler installers and release bundles exist. No general desktop app installer workflow was found in the inspected surfaces. | Installing Mapanare and packaging a user's application are separate deliverables. |

The strongest description today is **an implemented native language with working application prototypes and unresolved application-runtime risks**. A dependable desktop app SDK remains to be built and demonstrated.

## Recommended architecture

Use a small Mapanare UI library backed initially by a webview host on Windows. This is a proposed integration, not an existing Mapanare capability.

```text
Application author writes .mn
    UI structure, styling options, state, events, calculation logic
            |
Small Mapanare UI package
    supported controls, state updates, event identifiers
            |
C ABI adapter and reusable renderer
    window lifecycle, UI-thread dispatch, resource ownership
            |
Webview host and operating system
```

The [webview project](https://github.com/webview/webview) provides a C/C++ GUI library, browser rendering, and two-way bindings; its Windows backend uses WebView2. It supplies a host, not Mapanare's UI API, installer, or application framework. A web renderer provides a route toward the richer interfaces represented by Faro without building a text and graphics engine from scratch.

Application authors should not need to edit C++, HTML, CSS, or JavaScript for supported components. Those may exist inside the SDK implementation or as generated assets. This is a precise, achievable meaning of “write my app in Mapanare”; it does not mean every implementation dependency must be written in the language.

Keep the first public UI surface small: window, text, button, text input, row, column, grid, spacing, basic theme, and event handling. Use ordinary library functions and existing language constructs before adding UI-specific syntax. Start with explicit state updates; integrate signals only after subscription cleanup and thread affinity are tested.

The initial bridge should use explicit ownership and narrow data contracts. Prefer opaque handles and copied byte buffers with lengths over passing language aggregates or closures directly across the ABI. Keep browser/native callbacks inside the adapter until cross-language callback behavior is proven. Validate event delivery, queue bounds, and shutdown before extending the API.

## Milestones and acceptance criteria

| Order | Deliverable | Required evidence before advancing |
|---|---|---|
| 1 | Current Windows and lifetime baseline | Small reproducers for the recorded Windows, string, container, and cleanup problems; exact compiler/toolchain versions; native Windows executions; fresh compiler output rather than cached IR. |
| 2 | Mapanare opens and controls one window | One button event changes state in compiled `.mn` code and updates visible text. Repeated open/close works. ABI, UTF-8 text, UI-thread dispatch, and host cleanup are tested. |
| 3 | Reusable UI package and calculator | The calculator's UI definition and behavior live in `.mn`; it uses the public package with no app-specific native glue. Keyboard input, decimals, negative values, clear, backspace, and division-by-zero behavior are specified and tested. |
| 4 | Installable application | A versioned installer installs, launches, upgrades, and uninstalls on a clean Windows machine. The app launches without a source checkout, Python, WSL, Node, or a compiler. Runtime dependencies are detected or provisioned. |
| 5 | Repeatable AI-agent workflow | An agent builds the calculator and a second small app from shipped docs and templates without changing compiler/SDK internals. Record time to first run, failed commands, missing docs, and manual interventions. |
| 6 | First Faro-shaped application | A file browser with persisted settings and one cancellable background job proves filesystem access, responsive UI, progress, errors, and shutdown. Only then scope a Faro component migration. |

Milestone 1 should target the bug classes exercised by the application. A complete borrow checker is not an automatic prerequisite for a window prototype. However, memory safety and bounded resource use cannot be waived for a distributed application. If local cleanup fixes cannot provide a coherent ownership contract, make that design decision explicitly before growing the UI framework.

For milestones 2–4, run a fixed repeated-interaction workload after warm-up. Include at least 10,000 state changes, repeated window lifecycle operations, and a one-hour interactive/background soak. Check language/adapter allocations with sanitizers where supported; on Windows record process memory and handle counts. Separate bounded browser caches from continuously growing app allocations. Establish numerical budgets from the first measurements and require subsequent runs to stay within them. A passing arithmetic test alone does not pass this gate.

The calculator should use a documented arithmetic model and expected-result fixtures. Keep scientific functions and arbitrary-precision arithmetic out of the first release unless they are needed to resolve a correctness issue in the chosen basic model.

For milestone 4, start with a reproducible portable bundle, then wrap the same bundle in an installer. Include application identity, icon, version, shortcuts, assets, writable settings location, and uninstall behavior. Test paths with spaces and non-ASCII characters. Preserve user settings through upgrade and document uninstall data handling. Decide signing for public distribution; do not make purchasing a signing certificate a prerequisite for an internal prototype.

WebView2 is an application dependency even if it is already present on the test machine. Follow Microsoft's [runtime distribution guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and test the missing-runtime path. The end user's runtime bundle and the developer's SDK/toolchain bundle need separate acceptance tests.

## First sprint

1. Establish one small current-status ledger: supported compiler commands, tested platforms, known failing reproducers, and links to fresh results. Keep historical release narratives as history.
2. Reproduce the Windows PHI failure and the Win64 string-free ABI concern independently. They may be separate bugs. Turn confirmed failures into focused regression cases on both compiler paths where applicable.
3. Reduce string/list alias and repeated-allocation failures to minimal programs. Confirm return, copy, mutation, loop, and nested-container behavior. Decide which ownership semantics the UI package can safely rely on.
4. Build the one-window/one-button interop spike. Record native build prerequisites and ship the spike as a reproducible example. This tests the highest-risk integration before designing a broad widget API.
5. Agree the calculator behavior and the clean-machine installation checklist. Use these as the next release's acceptance criteria.

If runtime repairs consume the sprint, finish with reliable reproducers and verified fixes rather than claiming the desktop milestone is complete. If the compiler already passes the target cases, advance directly into the UI package.

## Make the workflow easy for AI agents

The desired loop is create project → check → run → test → package. Build it into one documented toolchain. Proposed additions include a desktop template, dependency/SDK diagnostics, and application packaging; do not advertise invented commands as currently available.

The workflow needs stable API examples that execute in CI, consistent imports and component names, useful source-level errors, machine-readable compiler diagnostics, predictable exit codes, pinned dependencies, and clear output paths. The existing `--diag-json` package-resolution output is not a substitute for a general compiler diagnostic contract.

Test the agent against the installed developer bundle, outside the compiler repository. It should follow public instructions and produce the expected installer. Record interventions instead of treating success after undocumented compiler edits as a successful onboarding experience.

A second app should exercise different needs: for example, notes with persisted state, or a timer with lifecycle cleanup. Require it to reuse the UI library and packaging path. This distinguishes a reusable SDK from a calculator with hard-coded infrastructure.

## Priorities to defer

- A full Faro rewrite, game-mod ecosystem, mobile launch, and simultaneous three-platform desktop launch.
- Additional language syntax, AI keyword sugar, GPU breadth, or benchmark work without a demonstrated need in the application path.
- A universal component framework, custom rendering engine, or large widget catalog before the calculator and second app work.
- Broad breaking changes during the first app cycle. Stabilize the subset agents will learn and use.

The planned v5.55.0 generic-specialization fix remains relevant if application code triggers it: the inspected `_specialize_fn` still substitutes parameter/return annotations without a body type-argument rewrite. Triage it as compiler correctness, independently of the deferred AI keyword feature. macOS notarization becomes a desktop release prerequisite when macOS enters the supported scope.

## How far away

A calculator's computation is already within the demonstrated language's scope. An exploratory desktop prototype is plausibly weeks of focused work; a dependable reusable Windows app workflow should be planned on a months scale. These are planning judgments, not measured delivery estimates. Re-estimate after the native Windows and host-interop gates because compiler defects could dominate the schedule.

A full Faro replacement remains a substantially larger project involving libraries, OS integration, storage providers, concurrency, and compatibility. Passing the calculator milestone would prove the app creation/distribution path, not certify all those capabilities.

## Evidence and limits

Fresh checks under the existing WSL environment:

- `tests/integration/test_mapanare_chess.py`, `tests/test_init.py`, and `tests/ffi/test_ffi.py`: **87 passed** in 33.52 seconds.
- `tests/llvm/test_signal_runtime.py`, `tests/llvm/test_drop_glue.py`, and `tests/native/test_windows_run_smoke.py`: **26 passed, 1 skipped** in 3.74 seconds. The native Windows executable smoke was skipped under Linux; passing Windows-target IR checks does not replace it.

These checks used the existing self-hosted compiler binary; it was not rebuilt during the assessment. No full golden suite, bootstrap fixed-point verification, fresh leak reproduction, native Windows application run, or clean-machine installer validation was performed. Recorded chess failure findings are historical observations, not new reproductions in this assessment.

GitNexus MCP tools were unavailable, and the attempted local CLI was not installed. The assessment used direct source inspection. No compiler/runtime symbols were modified.

The working tree changed concurrently to move Cascabel to its own repository after the chess test run. The run above describes the original baseline test file. The new pointer README is at `examples/mapanare-chess/README.md`; the historical limitations can be retrieved with `git show e1447719:examples/mapanare-chess/README.md`. The unrelated migration changes were left untouched.

Source anchors:

- `VERSION`, `README.md`, and `CHANGELOG.md` for the baseline and claimed compiler capabilities.
- `mapanare/lower.py`, `_specialize_fn`, and `docs/roadmap/v5/v5.55.0/PLAN.md` for the generic specialization carry.
- `mapanare/emit_llvm_text.py`, `_track_string` and string drop emission, plus `docs/roadmap/v5/v5.53.0/PRE_PHASE_AUDIT.md` for the Win64 cleanup concern.
- `mapanare/cli.py`, `mapanare/templates/init/`, and `docs/guides/init.md` for current scaffolding.
- `stdlib/fs.mn`, `stdlib/net/http.mn`, and `stdlib/db/sqlite.mn` for existing application library surfaces.
- `docs/known_issues.md` for documented nested-alias limitations; its old last-updated version means it should be reconciled against current reproductions.
- `.github/workflows/publish.yml` and `packaging/` for compiler distribution infrastructure.

Success means a new user can ask an agent for a small desktop app and receive an installer that works on another machine, with the application's behavior and UI authored in Mapanare.
