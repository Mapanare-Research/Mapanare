# Mapanare Language Specification

**Version:** 5.63.1
**Status:** Live. Both LLVM compilers recognize guarded lower-bound searches, stable integer merge passes and 3 × 3 grayscale averages.

> **v5.53.0 — Te.3.F — nested single-line stmt-block recursive
> migration. Sf.\* split to v5.53.1.** Phase 0 audit produced two
> load-bearing reversals: (1) the Sf.\* PLAN hypothesis (Win64
> `82_struct_update` overflow lives in `_lower_struct_update`) was
> wrong — Python-bootstrap IR is structurally correct; the actual
> root cause is a Win64-ABI mismatch on `__mn_str_free` drop-glue
> bypassing `_rt`'s sarg lowering, with the same bypass mirrored
> in `mapanare/self/emit_llvm.mn`. ~100 LOC fix scope + no Windows
> clang locally to verify → split to v5.53.1 per PLAN.md Risk #1.
> (2) Te.3.F empirical migration target — only 7 of 11 first-party
> residuals are migrate-able under v5.48.0 grammar; the 4 chained-
> if-else cases (lexer.mn 267/276/285 + lower.mn:4843) need a
> single-line `else:` continuation rule deferred to v6.0 PLAN.
> v5.53.0 ships Te.3.F.1's inside-out formatter recursion in
> `mapanare/format.py::_migrate_one_line_stmt_block`. Te.3.F.2
> migrates 7 sites in `mapanare/self/lexer.mn` via `mnc fmt
> --to-terse`. `mnc_all.mn` regenerated. **First-party brace
> surface drops 25 → 18 (28% reduction).** STRICT 3-stage fixed
> point preserved by construction at v5.52.0's baseline of 246,347
> lines / 0 diff — the 7 migrations are AST-equivalent (via
> `to_terse` round-trip through `to_braces` to identical brace
> stream). Falsifiability locked in
> `tests/test_single_line_colon_blocks.py::TestNestedStmtBlock`
> (7 cases — 5 positive, 2 deferred-shape negative); reverting the
> recursion → 3 of 5 positive tests fail with recorded
> AssertionError signature. **Te.3.F arc CLOSED; Sf.\* IN-FLIGHT.**

> **v5.50.0 — Te.3.E — match-arm body grammar extensions; close
> v5.48.1 brace residuals.** Adds colon-form shorthand for the two
> arm-body shapes v5.48.0 Te.3.D had no migration target for:
> multi-stmt single-line `Pat => let X = []; return X` (Te.3.E.1)
> and multi-line `Pat =>:` with indented body (Te.3.E.2). Pulls the
> brace-form removal runway forward from v6.0; legacy brace source
> still parses with the v5.19.0 deprecation warning unchanged.
> Te.3.E.X tightens `count_user_brace_block_openers` to stop
> flagging non-deprecated forms (inline match, chained if-else,
> expr-position if, empty arm). Te.3.E.4 mirrors all changes
> byte-for-byte to `runtime/native/mapanare_core.c`; cross-bootstrap
> fixture suite extended from 37 to 46 + corpus sweep — 252/252
> Python ≡ C. Te.3.E.5 migrates `mapanare/self/*.mn` to colon-form
> arm bodies in 4 clusters; **first-party brace surface drops from
> 737 to 25 (96.6% reduction)** within audit ≤50 success criterion.
> STRICT 3-stage fixed point preserves at the new v5.50.0 baseline
> of 245,155 lines / 0 diff (∆ +40 from v5.48.1's 245,115;
> 53-release strict streak from v5.7.1). Goldens 103/103 at every
> cluster checkpoint. **Te.3.E arc CLOSED.**

> **v5.49.0 — Wn.\* — Windows native binary smoke fix.** Closes
> the `mnc.exe run hello.mn` Win64 OOM regression on every
> release tarball's `dist/mapanare/mnc.exe`. Wn.0 Phase 0 audit
> localized the failure to `find_clang() →
> __mn_file_exists(MnString)` — Win64 ABI mismatch on a 16-byte
> `MnString` aggregate-by-value runtime arg passed by a direct
> `__mn_*` call from .mn source. Wn.1 added `_RUNTIME_FN_SIGS`
> registry to `mapanare/emit_llvm_text.py` (parallels
> `_RUNTIME_FN_ATTRS`) and routed direct `__mn_*` calls through
> `_rt` for ABI-correct sarg lowering. Wn.2 mirrored the fix to
> `mapanare/self/emit_llvm.mn` via explicit `emit_rt_call`
> routing branches (extends the v5.26.0 Mb.9 / v5.29.0 Mb.10 /
> v5.48.1 Te.3.D.4.4 pattern to ~30 more runtime symbols).
> Wn.3 paid forward a permanent gdb-backtrace wrapper at
> `publish.yml:596` (PowerShell mirror of the bash Wb.1.dx
> wrapper at `publish.yml:802-825`). Wn.4 falsifiability anchor
> at `tests/native/test_windows_run_smoke.py` (5 IR-shape gates
> + 1 Windows end-to-end smoke). **No language surface change.
> No C runtime export change.** STRICT 3-stage fixed point
> preserves at the new v5.49.0 baseline (CI verifies). Goldens
> 100/103 locally on Windows (3 unrelated pre-existing
> failures).

> **v5.47.5 — Cp.\* — end-of-v5 closeout panel.** Panel-only
> release. **Zero compiler edits. Zero runtime edits. Zero
> `mapanare/self/*.mn` source edits.** No new language surface,
> no new C runtime exports, no new MIR ops. Strict 3-stage
> fixed point preserved by construction at v5.47.0's
> **244,654 lines / 0 diff** (50-release strict streak from
> v5.7.1 baseline). Goldens **103/103**.
> **Aggregate panel score 9.76 / 10. Decision: Option A.**
> 7-reviewer panel (Rattler 9.85 / Viper 9.85 / Anaconda 9.75
> / Cobra 9.75 / Coral 9.65 PASS WITH NOTES / Boa 9.65 PASS
> WITH NOTES / Mamba 9.85) reviewed v5.31.0 → v5.47.0
> (17 substantive releases plus v5.39.1–v5.39.7 sub-releases).
> Spread 0.20 (well below 0.5 follow-up trigger). 0 HIGH /
> 6 dedup MEDIUM / 31 LOW findings. Second consecutive
> Option A under the v5-gate framework; second consecutive
> panel above the v5.7.1 / v5.8.0 9.66 ceiling (+0.04 vs
> v5.28.0 RE-PANEL's 9.72 across +9 releases of scope).
> **v5 series state at panel cut:** Foundation arc CLOSED.
> Stdlib gap-close arc CLOSED. Manifesto arc CLOSED. Tensor
> closeout arc CLOSED. Package-system runway CLOSED. v5.43.0
> lowerer-bug closeout CLOSED at v5.46.0. Pre-panel hygiene
> cleanup CLOSED at v5.47.0. Mb.\* arc CLOSED (since v5.29.0).
> Pv.\* arc CLOSED (since v5.32.0/v5.33.0). Js.4 arc CLOSED
> (v5.39.7). Terseness arc CLOSED (since v5.27.0).
> **Cadence-gap acknowledgment:** v5.47.5 closes 19 minor
> versions late on purpose. Per project memory + v5.28.0
> directive: panels at the end of an arc, not in the middle.
> **v6.0 PLAN drafting begins** at `docs/roadmap/v6/PLAN.md`
> per `.reviews/v5.47.5/V5_TO_V6_CARRY.md` inputs. v5.47.x
> patches recommended pre-v6.0: v5.47.1 (Cl.2 + Cl.3 already
> named); v5.47.2 (proposed: 5 docs/process polish items).
> See `.reviews/v5.47.5/{PRE_PANEL_AUDIT.md, V5_DECISION.md,
> V5_TO_V6_CARRY.md, V5_RETRO.md, README.md,
> <reviewer>/findings.md}` and
> `docs/roadmap/v5/v5.47.5/{PLAN.md, PROMPT.md,
> SESSION_REPORT.md}`.

> **v5.47.0 — Cl.\* — pre-panel hygiene cleanup.** Drains every
> closeable LOW-tier carry before the v5.47.5 closeout panel sees
> the docket. Mirrors the v5.28.0 hygiene-before-panel precedent.
> **Cl.1 (Lf.4) — variant-name collision** closed across both
> Python bootstrap (`mapanare/semantic.py` `_variant_alternatives`
> multimap + `_check_let` annotation-as-`_expected_type` context;
> `_check_call` and Identifier-resolution disambiguation) and
> self-host stage1 (`mapanare/self/semantic.mn` `expected_type` on
> `SemState` + `scope_has_variant_for_enum` post-inference helper;
> `mapanare/self/lower.mn` `expected_enum_name` on `LowerState` +
> `enum_has_variant` lookup; `lower_let` sets the hint when
> type_ann is TK_ENUM; `lower_call_by_name` enum-variant branch
> prefers the hint over `enum_name_for_variant`'s first-match).
> Self-host stage1 had the bug too (different from v5.46.0
> Lf.\*); Cl.5 mirror is non-trivial (~80 LOC). **Cl.4** —
> `stdlib/net/websocket.mn` 11 `str(byte)` decimal-stringification
> sites replaced with `__mn_str_chr` (v5.43.0 Da.0 export, full
> 0..255 range). **Two Phase-0-driven scope splits** (Cl.2 agent
> stdlib refactor → v5.47.1; Cl.3 fs.mn walk_dir IR codegen →
> v5.47.1); both warrant dedicated focus rather than fitting in
> the tail of a hygiene release. **STRICT 3-stage fixed point
> preserved at 244,654 lines / 0 diff** (50-release strict
> streak from v5.7.1; +889 lines vs v5.46.0's 243,749 from new
> self-host paths in semantic.mn + lower.mn + lower_state.mn).
> Goldens **103/103** (102 + `103_variant_name_collision.mn`).
>
> **v5.46.0 — Lf.\* — v5.43.0 lowerer-bug closeout.** Closes
> three v5.x lowerer bugs (Lf.1 + Lf.2 + Lf.3) that v5.43.0
> SESSION_REPORT documented and worked around with the flat-
> tuple `(ok: Bool, value, err_kind: Int, err_msg: String)`
> shape. Phase 0 audit established that **all three bugs share
> one root cause and that root cause exists only in the Python
> bootstrap lowerer** — the self-host (`mapanare/self/lower.mn`)
> already had the v5.26.1 Eu.2 fix consulting
> `current_fn.return_type`. v5.46.0 backports the same logic
> into Python (~30-LOC edit at `mapanare/lower.py:2398-2429`
> Ok/Err constructor branches). Pre-fix: `Result<T, E>` returns
> with non-trivial `T` and `Err(VARIANT(...))` body produced
> the small `Result<Int, E>` wrapper shape, stored 32 bytes
> into the larger sret slot, and consumers read garbage from
> the trailing zero-filled bytes (Lf.1 silent variant tag
> corruption; Lf.2 IR-validation failure on rewrap; Lf.3
> silent no-fire on nested 15+-arm match). **Zero
> `mapanare/self/*.mn` source touches** — STRICT 3-stage fixed
> point preserved by construction at v5.45.0's **243,749
> lines / 0 diff** (49-release strict streak from v5.7.1).
> Goldens **102/102** (99 + 3 new). All three Fixed entries
> are potentially behavior-changing (pre-fix paths produced
> wrong values; v5.46.0 produces correct values). **Lf.4
> variant-name collision split to v5.46.x** per Phase 0 LOC
> measurement (≥50 LOC fix exceeds bundle threshold;
> needs multimap-of-variants infrastructure).
>
> **v5.45.0 — Ts.\* — tensor closeout arc CLOSED.** Closes
> the v5.41.0 option-B contract carried 4 releases past slot.
> Mutable views (`t.view(shape)`), stepped slices
> (`t[start..end:step]`), and an aliasing-flavor reshape ship
> together. **`mapanare_tensor_t` grows from 40 → 64 bytes**
> (append-only: `int64_t refcount` + `uint8_t is_view` + 7
> padding bytes + `mapanare_tensor_t *parent`). Pre-v5.45.0
> fields preserved at original offsets 0/8/16/24/32. Two new
> C runtime exports: `__mn_tensor_view`,
> `__mn_tensor_step_slice`, plus internal delegation of
> `__mn_tensor_reshape` → `__mn_tensor_view`. Drops the
> `noalias` LLVM attribute on `__mn_tensor_reshape` —
> potentially breaking semantic change for any code that
> relied on v5.41.0 copy semantics (Phase 0 audit confirmed
> zero production callers did). Stepped slice grammar adds
> two new productions in `mapanare/mapanare.lark` and
> `bootstrap/mapanare.lark` (range_step_op +
> range_incl_step_op) using the existing COLON token. New
> `step: Expr | None` field on `RangeExpr` and `IndexItem`.
> First v5.45.0 release to touch `mapanare/self/*.mn` source;
> STRICT 3-stage fixed point preserved at **243,749 lines /
> 0 diff** (48-release strict streak from v5.7.1; +1,411
> lines vs v5.44.1's 242,338). Goldens **99/99** (96 +
> `97_tensor_view_aliasing` + `98_tensor_stepped_slice` +
> `99_tensor_reshape_aliased`). UB-risk tier complete: 14
> ASan + valgrind sweeps (0 leaks 0 errors); binary-compat
> regression `tests/runtime/test_tensor_struct_compat.py`
> pinning `sizeof = 64` and field offsets. After v5.45.0 the
> "Not yet on LLVM" line in CLAUDE.md no longer mentions
> tensor mutable views or stepped slices — the line is
> removed entirely.
>
> **v5.44.1 — Ps.11 + Ps.12 — scripts parity + gitignore
> template.** Tactical hotfix completing the v5.44.0 Ps.\*
> arc end-to-end. Extends the v5.44.0 Ps.3 resolver-parity
> contract beyond the `mapanare/` boundary to
> `scripts/build_stage1.py`, `scripts/ir_doctor.py`,
> `scripts/measure_divergence.py`, `benchmarks/bench_stdlib.py`,
> and adds `mn_modules/` plus canonical build artifacts to
> the `mnc init` default `.gitignore`. **Zero compiler edits,
> zero runtime edits, zero self-host source touches, zero
> language surface changes.** STRICT preserved at v5.44.0's
> **242,338 lines / 0 diff** (47-release strict streak);
> goldens 96/96.
>
> **v5.44.0 — Ps.\* — package-aware imports + stdlib
> extraction runway.** First release in the package-system
> arc. Wires the existing `stdlib/pkg.py` machinery
> (manifest parser, lockfile, registry+git install,
> `mn_modules/` layout, publish tarball — all 1037 LOC
> shipped pre-v5.44.0) into the existing
> `mapanare/modules.py` resolver. After v5.44.0, a project
> with `mapanare.toml` + `mapanare.lock` + `mn_modules/`
> imports installed packages without manual
> `--stdlib-path` hacks.
>
> **Adds zero language features, zero new MIR ops, zero
> new IR shapes, zero new C runtime exports, zero
> `mapanare/self/*.mn` source touches.** Strict 3-stage
> fixed point preserved by construction at v5.43.0's
> **242,338 lines / 0 diff** (46-release strict streak
> from the v5.7.1 baseline). Goldens **96/96** (no new
> goldens; no compiler edits).
>
> **Resolver search order (locked):**
> source-local → explicit (`--stdlib-path` /
> `--extra-path` / `MAPANARE_PATH`) → installed packages
> → bundled stdlib. Source-local always wins; explicit
> overrides outrank packages; packages outrank bundled
> stdlib. Hyphen→underscore canonicalization for package
> import names (`mn-foo` → `import mn_foo`).
>
> **Lockfile policy:** authoritative when present.
> Missing install dir → `PackageDiscoveryError(... run
> mnc install)`. No silent version fallback. Multiple
> installed versions in scan mode (no lockfile) → error.
>
> **Bundled-vs-package classification** documented in
> `docs/guides/stdlib-packaging.md`: bundled-core /
> pure-package candidate / runtime-bound (uses `extern
> "C"` against `__mn_*` runtime symbols — stays bundled
> until `mapanare.toml` can declare native-ABI deps,
> deferred to v6.0+) / downstream-only.
>
> **CLI parity:** every compile / check / emit / test
> entry point routes resolver construction through
> `_build_resolver_from_args(args, source_path)` and
> exposes identical `--stdlib-path` / `--extra-path` /
> `--verbose` / `--diag-json` flags. Locked by
> `tests/packages/test_cli_parity.py`.
>
> **Diagnostics:** `--verbose` emits one
> `[package] <name>@<version> from <source>` line per
> resolved package import on stderr. `--diag-json PATH`
> writes a machine-readable JSON record (schema v1) of
> resolved packages and their import paths. Both
> surfaces silent when not requested.
>
> **What this release does NOT do:** does not move any
> stdlib module out of the main repo (Ps.\* is the
> runway, not the migration); does not implement a
> global package cache (`PackageRoot.source` field
> reserved for future `"global-cache"` literal); does
> not design native-ABI dependency metadata (deferred to
> v6.0+).
>
> **v5.45.0 is the closeout panel** auditing v5.31.0 →
> v5.44.0 and green-lighting v6.0.

> **v5.43.0 — Da.\* — distributed agents v0; manifesto arc
> CLOSED for v5.x.** Third and final manifesto-arc release
> (after v5.40.0 `ask` and v5.42.0 As.\* supervision). Ships
> network-transparent `agent.send` over TCP/TLS:
> `RemoteAgent` handles addressed by
> `tcp://host:port/agent-id` (or `tls://...`), versioned
> length-prefixed HMAC-SHA256-signed wire protocol, Node
> listener with per-connection state, supervision interop
> bridging remote `ChildExited` frames into the v5.42.0
> `supervisor_handle_exit` strategy library. After v5.43.0
> Mapanare's "first-class agents" pitch is no longer
> library-class-with-extra-steps — agents span machines.
>
> Adds two new stdlib modules (`stdlib/agent/node.mn`,
> `stdlib/agent/remote.mn`) plus extensions to two existing
> modules (`stdlib/agent/url.mn` shipping `NetworkError` /
> `AgentUrl` / `parse_agent_url`; `stdlib/agent/supervision.mn`
> shipping `RemoteExitReason` / `ChildExitedMsg` / heartbeat
> helpers). One new C runtime file
> (`runtime/native/mapanare_node.c` ~360 LOC) plus
> server-side TLS additions to `mapanare_io.{c,h}` (5 new
> dlopen symbols + 3 new public exports). **Adds zero new
> MIR ops, zero compiler edits, zero `mapanare/self/*.mn`
> source touches.** Strict 3-stage fixed point preserved by
> construction at v5.42.0's **242,338 lines / 0 diff**
> (45-release strict streak from the v5.7.1 baseline).
> Goldens **96/96** (no new goldens — distributed agents
> tested via 4 link-and-run cases under
> `stdlib/agent/tests/test_dist_*.mn`).
>
> **Wire format (v1, locked at PRE_PHASE_AUDIT):**
> `[u32 length BE][u8 v=1][u8 mt][u64 seq BE][16 b hmac][JSON]`.
> HMAC-SHA256(key, version || msg_type || sequence_be ||
> payload) truncated to 16 bytes (RFC 4868 secure for keys
> ≥ 32 bytes; KEY_MIN_BYTES). Replay rejection via
> per-connection last_seen watermark. Six msg_types locked
> append-only (Send / Reply / Ping / Pong / ChildExited /
> ProtoError; 7-15 reserved for v1.x; 16+ require v2 frame).
> DoS guard at 100 MB.
>
> **PROMPT/PLAN deviation (load-bearing).** Phase 0 audit
> surfaced server-side TLS gap (existing dlopen plumbing was
> client-only); lead-approved Option B added the 5 missing
> dlopen symbols + 3 exports. Three v5.x lowerer bugs
> surfaced + worked around via flat result structs at every
> public boundary (Result wrap-shape mismatch with complex
> Ok types; variant-tag corruption on Err rewrap; nested
> 15-arm match silent-no-fire). Variant rename
> `TransportLost` → `RemoteUnreachable` to avoid collision
> with NetworkError's `TransportLost`. Async per-connection
> heartbeat task and auto-routing of inbound
> `MSG_CHILD_EXITED` frames deferred to v5.43.x; v5.43.0
> ships the synchronous heartbeat primitive + conversion
> helpers. Generic `RemoteAgent<T>` deferred behind v5.40.0
> Ai.1 prerequisite.
>
> **Da.0 runtime fix:** `__mn_str_chr` extended from 0..127
> to 0..255 (Mapanare strings are byte arrays, not UTF-8;
> the previous range blocked any pure-Mapanare binary
> protocol). Goldens 96/96 preserved post-fix.
>
> SPEC body unchanged from the v5.21.0 cut. v5.43.0 ships
> entirely as runtime + stdlib + tests + docs + examples; no
> SPEC-level surface changes.

> **v5.42.0 — As.\* — agent supervision trees.** Second
> manifesto-arc release after v5.40.0 `ask`. Ships
> Erlang/OTP-style supervision on top of the existing agent
> runtime: the strategy library `stdlib/agent/supervisor.mn`
> (~370 LOC; `Supervisor`, `ChildSpec`, `RestartPolicy`,
> `RestartStrategy` with the three Erlang-exact strategies
> `OneForOne` / `RestForOne` / `OneForAll`,
> `RestartDecision`, `WindowCheck`, `SupervisorTransition`)
> plus the C runtime substrate for push-based child-exit
> notifications. **Adds four new C runtime exports**:
> `mapanare_agent_set_parent`, `mapanare_agent_set_on_exit`,
> `mapanare_agent_set_exit_reason`,
> `mapanare_agent_get_exit_reason` — plus the static C
> trampoline `__mn_supervisor_install_child_hook` and a new
> `mapanare_exit_reason_kind_t` enum (NORMAL / SHUTDOWN /
> KILLED / CRASHED). Append-only struct extension on
> `mapanare_agent_t` (4 fields totalling ~496 bytes,
> bringing the struct from 488 to 984 bytes on x86_64
> Linux); zero-init by the existing `memset` in
> `mapanare_agent_init` keeps pre-v5.42.0 callers working
> unchanged. Adds **zero new MIR ops, zero compiler edits,
> zero `mapanare/self/*.mn` source touches**. Strict 3-stage
> fixed point preserved by construction at v5.41.0's
> **242,338 lines / 0 diff** (44-release strict streak).
> Goldens **96/96** (no new goldens — supervision tested
> via 9 .mn link-and-run cases under `stdlib/agent/tests/`).
>
> **PROMPT/PLAN deviation (load-bearing).** Phase 0 audit
> (`docs/roadmap/v5/v5.42.0/PRE_PHASE_AUDIT.md`) surfaced
> five premise errors: naming throughout (`MnAgent` /
> `mn_agent_*` / `MN_MSG_*` don't exist — runtime is
> `mapanare_agent_t` / `mapanare_agent_*`); no
> system-message-kind enum exists (PLAN.md Risk #4 cannot
> materialize as written; re-targeted to lock the struct-
> extension binary-compat case); no `mn_agent_exit*` API
> (As.4 structured-payload routing implemented as a
> side-channel: handler calls
> `mapanare_agent_set_exit_reason` before returning rc != 0;
> on_exit reads back via the FAILED state-store release);
> pre-existing `restart_policy` field is intra-agent
> handler-error retry, NOT supervisor-driven; v5.42.0 As.6
> adds the latter on top, leaving the former untouched.
> Lead-approved Path B (push-driven via opt-in C callback)
> over Path A (pure-Mapanare poll-based).
>
> SPEC body unchanged from the v5.21.0 cut. v5.42.0 ships
> entirely as runtime + stdlib + tests + docs + examples;
> no SPEC-level surface changes.

> **v5.41.0 — Ts.1 — `tensor.reshape` on the LLVM backend
> (option B part 1).** SPEC body unchanged from the v5.21.0
> cut. v5.41.0 closes part 1 of the longest-standing v5.x
> tensor parity gap: the language-builtin `Tensor`
> (`TypeKind.TENSOR`) now has `reshape(shape: List<Int>) ->
> Tensor` end-to-end through both the Python bootstrap LLVM
> emitter and the self-hosted compiler (`mnc-stage1`).
> Validates that the new shape's element count matches the
> source's `size`; aborts with a structured fprintf+abort
> message on mismatch. **Ships copy semantics** at v5.41.0:
> each call allocates a fresh tensor and memcpys the source
> data; v5.41.1 will swap to refcount-based aliasing under
> the same surface. Adds **one new C runtime export** —
> `__mn_tensor_reshape(const mapanare_tensor_t *,
> const MnList *) -> mapanare_tensor_t *` in
> `runtime/native/mapanare_gpu_builtins.c`. Adds **zero new
> MIR ops** — the lower path emits a plain `Call` to the
> runtime helper (matching the `__mn_tensor_slice` pattern,
> not the PLAN's "new MIR op" framing). Strict 3-stage
> fixed point preserved by construction at **242,338 lines /
> 0 diff** (43-release strict streak from the v5.7.1
> baseline). Goldens **96/96** (95 existing + new
> `tests/golden/96_tensor_reshape.mn`).
>
> **PROMPT/PLAN deviation (load-bearing) — option B scope
> split.** Phase 0 audit
> (`docs/roadmap/v5/v5.41.0/PRE_PHASE_AUDIT.md`) surfaced
> four mismatches between PLAN framing and v5.40.0 HEAD: (1)
> grammar does NOT accept `[start..end:step]` (PLAN said it
> did); (2) the existing `stdlib/gpu/tensor.mn` `reshape` is
> on a stdlib `GpuTensor` struct — different type from the
> language-builtin `Tensor`; (3) `mapanare_tensor_t` has no
> refcount/strides/offset and views need struct surgery; (4)
> realistic budget for full closeout is ~1,900 LOC across
> 3–5 working days, not the PLAN's ~750 / 1–2 sessions.
> Lead-approved option B: v5.41.0 = Ts.1 only with copy
> semantics (~700 LOC); v5.41.1 = Ts.2 (mutable views) +
> Ts.3 (stepped slices, including grammar + AST + parser
> changes for `:step`) + refcount infrastructure +
> remaining tests/docs (~1,200 LOC). CLAUDE.md "Not yet on
> LLVM" line partially closed at v5.41.0: `tensor reshape`
> removed; `mutable views, stepped slices` remain with
> v5.41.1 forward link.

> **v5.40.0 — Ai.\* — `ask` runtime adapter; manifesto-arc
> kickoff.** SPEC body unchanged from the v5.21.0 cut. v5.40.0
> ships `stdlib/ai/ask.mn` (provider-agnostic env-driven LLM
> dispatch + `AskError` 8-variant enum + `ask_text` +
> `ask_with_schema` + `map_extract_error`) and
> `stdlib/ai/ask_cache.mn` (opt-in SHA-256-keyed response cache)
> on top of v5.36.0's `__struct_meta::<T>()` schema intrinsic and
> v5.39.x's typed-serde round-trip. **Zero compiler edits, zero
> new C runtime exports, zero `mapanare/self/*.mn` source
> touches.** STRICT preserved by construction at v5.39.7's
> 241,898 lines / 0 diff (42-release strict streak). PROMPT/PLAN
> deviation (load-bearing): the reserved `ask` keyword + binding-
> context type inference (Ai.1 + Ai.2) and the
> `ask_typed::<T>(prompt)` intrinsic (Ai.8) are deferred to
> v5.41.0 — Phase 0 audit confirmed nested-generic intrinsic
> dispatch in `mapanare/lower.py::_specialize_fn` does NOT
> propagate substituted type arguments to inner intrinsic call
> sites (e.g., `from_json::<T>` lowered with literal "T" instead
> of the substituted struct), so a user-level
> `pub fn ask_typed<T>` cannot work without a structural fix that
> threatens the strict streak. v5.40.0 ships function-syntax
> (`ask_with_schema(prompt, __struct_meta::<T>())` paired with
> `from_json::<T>`); v5.41.0 picks up the keyword on the back of
> the `_specialize_fn` body-walk fix. Manifesto demo:
> `examples/ai/plan_generator.mn` (Plan with steps + ETA from a
> goal string). Goldens 95/95.

> **v5.39.7 — Js.4.F.1 + Js.4.F.2 — typed-serde ENUM encode +
> decode; round-trip closure for enum-typed fields. Final
> release in the v5.39.x typed-serde arc; Js.4.\* arc CLOSED.**
> SPEC body unchanged from the v5.21.0 cut. After v5.39.7 the
> typed-serde round-trip `to_json::<T>` ↔ `from_json::<T>`
> closes for every common LLM JSON response shape (primitive,
> struct, nested struct, `List<X>`, `Map<String, V>`, and
> tagged-union enums). **Js.4.F.1**: added missing
> `TypeKind.ENUM` branch in
> `mapanare/lower.py::_encode_field_to_json` (routed inside the
> existing STRUCT branch since `_resolve_type_expr` cannot
> distinguish enum from struct at parse time; skip list
> `{Option, Result, JsonValue}` keeps compiler-internal enums on
> their existing paths); new `_emit_enum_json_body` helper
> switches on `EnumTag` with one block per variant + default,
> merges via Phi. Per-variant payload shape: no-payload → bare
> string `"VariantName"`; single-payload →
> `{"VariantName": <encoded>}`; multi-payload →
> `{"VariantName": [<p0>, <p1>, ...]}` (positional tuple → JSON
> array). **Js.4.F.2**: added missing `TypeKind.ENUM` branch in
> `mapanare/lower.py::_decode_json_field`; new
> `_emit_enum_decode_body` helper switches on JsonValue tag
> (Str / Object / default), then runs a string-cascade compare
> against each variant name. For Str: each no-payload variant
> gets one `if jstr == "VariantName" { EnumInit(VariantName) }`
> arm. For Object: extract `Map<String, JsonValue>` entries via
> `EnumPayload(variant="Object")`, pull the single variant key
> via `__mn_map_keys`+`keys[0]`, cascade-compare against each
> payload-bearing variant, decode payload(s) positionally
> (1-tuple → recurse `_decode_json_field`; n-tuple → extract
> `JsonValue::Array`'s inner `List<JsonValue>` and decode each
> element by its declared payload type), then `EnumInit`.
> **Externally-tagged JSON shape locked at PLAN** —
> `{"VariantName": payload}` with bare-string for unit variants;
> matches Rust serde's default derive output and what most LLMs
> produce in function-call responses. Adds **zero language
> features, zero new MIR ops, zero new IR shapes, zero new C
> runtime exports**. Strict 3-stage fixed point preserved by
> construction at v5.39.6's 241,898 lines / 0 diff (41-release
> strict streak from v5.7.1; zero `mapanare/self/*.mn` source
> touches — Phase 0 grep returned 0 matches; mirror is
> structurally N/A). **Js.4.\* arc CLOSED.** v5.40.0 manifesto-
> arc kickoff (`ask` / `ask_typed::<T>`) fully unblocked.

> **v5.39.6 — Js.4.E.1 + Js.4.E.2 — typed-serde MAP encode +
> decode; round-trip closure for `Map<String, V>`-typed fields.**
> SPEC body unchanged from the v5.21.0 cut. Sibling release to
> v5.39.5 (LIST decode); bundles encode + decode in one release
> because Map's invariant decision is simpler than LIST's was
> (string-key only — JSON object keys are strings per RFC 8259
> §4) and both halves are mechanical mirrors of v5.39.4 +
> v5.39.5 patterns. **Js.4.E.1**: added missing `TypeKind.MAP`
> branch in `mapanare/lower.py::_encode_field_to_json`; new
> `_emit_map_json_body` helper iterates via `__mn_map_keys` +
> per-key IndexGet on the map, emits `"key": value` pairs
> separated by `, `, recurses through `_encode_field_to_json`
> per value. Pre-fix `Bag("box", #{"a": 1})` encoded as
> `{"name": "box", "lookup": <?>}`. **Js.4.E.2**: added missing
> `TypeKind.MAP` branch in `mapanare/lower.py::_decode_json_field`;
> new `_emit_map_decode_body` helper extracts inner
> `Map<String, JsonValue>` from the Object variant, initializes
> empty `Map<String, V>` accumulator (relies on v5.39.2's
> `_do_map_init` empty-literal fix), iterates keys, recurse-decodes
> per value, accumulates via `IndexSet` (lowered to
> `__mn_map_set`). Unlike v5.39.5 LIST decode, no SSA-name-reuse
> trick needed: MAP lowers to `PTR` and `__mn_map_set` mutates the
> bucket array in place without changing the outer pointer.
> **Invariant decision (locked at PLAN):** `Map<K, V>` fields with
> non-String K → compile-time error (rejected over silent lossy
> coercion via `str(key)` and runtime error). Diagnostic shape:
> `to_json/from_json: Map<K, V> requires K = String (got <KIND>)`.
> ENUM encoding (tagged-union shape) and ENUM decoding remain
> held — last typed-serde piece, scoped for v5.39.7. Adds **zero
> language features, zero new MIR ops, zero new IR shapes, zero
> new C runtime exports**. Strict 3-stage fixed point preserved
> by construction at v5.39.5's 241,898 lines / 0 diff
> (40-release strict streak from v5.7.1; zero
> `mapanare/self/*.mn` source touches — Phase 0 grep returned
> 0 matches; mirror is structurally N/A).

> **v5.39.5 — Js.4.D.3 — typed-serde LIST decode (round-trip
> closure for List-typed fields); v5.39.x arc CLOSED.** SPEC body
> unchanged from the v5.21.0 cut. Symmetric pair to v5.39.4
> Js.4.D.1 (LIST encode). Closes the last v5.39.x-deferred
> typed-serde gap before the v5.40.0 manifesto-arc kickoff. After
> this release, the typed-serde round-trip
> `to_json::<T>` ↔ `from_json::<T>` closes for **every shape
> v5.40.0 Ai.\* (`ask_typed::<T>`) actually returns** from typical
> LLM responses (primitive, struct, nested struct,
> `List<primitive>`, `List<struct>`). Single load-bearing fix in
> `mapanare/lower.py::_decode_json_field`: added the missing
> `TypeKind.LIST` branch (the dispatch had
> `STRING`/`INT`/`FLOAT`/`BOOL`/`OPTION`/`STRUCT` (the latter from
> v5.39.4) but fell through to the raw-jval return for LIST). New
> `_emit_list_decode_body(arr_jval, inner_type) -> Value` helper
> mirrors v5.39.4's `_emit_list_json_body` shape on the decode
> side: extract `List<JsonValue>` from the `Array` variant via
> `EnumPayload(variant="Array", payload_idx=0)`, initialize an
> empty typed accumulator, loop over the inner array, recurse
> through `_decode_json_field` per element, accumulate via
> in-place `ListPush` (mirrors `_lower_method_call`'s `.push()`
> SSA name-reuse pattern at `mapanare/lower.py:3298`). MAP
> encoding (string-key invariant), ENUM encoding (tagged-union
> shape), and MAP/ENUM decoding remain held with documented
> invariant questions — none load-bearing for v5.40.0 Ai.\*. Adds
> **zero language features, zero new MIR ops, zero new IR
> shapes, zero new C runtime exports**. Strict 3-stage fixed
> point preserved by construction at v5.39.4's 241,898 lines / 0
> diff (39-release strict streak from v5.7.1; zero
> `mapanare/self/*.mn` source touches — Phase 0 grep returned 0
> matches, mirror is structurally N/A). **Js.4.\* arc CLOSED
> for v5.40.0 dependencies.**

> **v5.39.4 — Js.4.D.1 + Js.4.D.2 — typed-serde round-trip closure
> for nested-struct + List-typed fields.** SPEC body unchanged from
> the v5.21.0 cut. Two siblings to v5.39.3's STRUCT encoding (Js.4.C),
> bundled because together they unlock the `to_json::<T>` ↔
> `from_json::<T>` round-trip for the shapes v5.40.0 Ai.\*
> (`ask_typed::<T>`) actually returns. **Js.4.D.1**: added the
> missing `TypeKind.LIST` branch in
> `mapanare/lower.py::_encode_field_to_json` (sibling to v5.39.3's
> STRUCT branch); the new `_emit_list_json_body` helper emits a
> counter+phi loop calling `_encode_field_to_json` per element, so
> nested `List<List<T>>` and `List<Struct>` recurse uniformly through
> the existing branches. Pre-fix `Bag("box", [1, 2, 3])` encoded as
> `{"name": "box", "items": <?>}`. **Js.4.D.2**: added the missing
> `TypeKind.STRUCT` branch in
> `mapanare/lower.py::_decode_json_field`. Sibling factoring to
> v5.39.3 on the encode side: extracted
> `_emit_decode_struct_inline(json_val, struct_name) -> Value` from
> `_lower_decode_to`'s Object branch; the helper is shared between
> the top-level `decode_to::<T>` / `from_json::<T>` Ok-path and the
> new STRUCT field-recursion. Pre-fix nested struct fields decoded
> to garbage (silent shape mismatch — fallback returned the raw
> `JsonValue` enum). Bundle scope locked: STRUCT-decode + LIST-encode
> only; MAP encoding (string-key invariant), ENUM encoding (tagged-
> union shape), and LIST/MAP/ENUM decoding held for v5.39.5+ — each
> deserves its own Phase 0 audit. Adds **zero language features,
> zero new MIR ops, zero new IR shapes, zero new C runtime exports**.
> Strict 3-stage fixed point preserved by construction at v5.39.3's
> 241,898 lines / 0 diff (38-release strict streak from v5.7.1;
> zero `mapanare/self/*.mn` source touches — Phase 0 grep returned
> 0 matches, mirror is structurally N/A).

> **v5.39.3 — Js.4.C — `to_json::<T>` nested-struct recursion.**
> SPEC body unchanged from the v5.21.0 cut. Split-from-v5.39.2
> follow-on. v5.39.2 closed the runtime SEGV in `from_json::<T>`
> (Js.4.B.2) but explicitly held back the `to_json::<T>` nested-
> struct fix because it lives in a different code path. v5.39.3
> closes that hole. Single load-bearing fix in
> `mapanare/lower.py::_encode_field_to_json`: added the missing
> `TypeKind.STRUCT` branch (the dispatch had `STRING` / `INT` /
> `FLOAT` / `BOOL` / `OPTION` but fell through to the `str()`
> fallback for STRUCT, producing the `<?>` placeholder via
> `mapanare/emit_llvm_text.py:3465`). Refactored
> `_lower_encode_struct` to share `_emit_struct_json_body(struct_val,
> struct_name) -> Value` with the new STRUCT branch — both the
> top-level intrinsic and the field-recursion call the same
> emitter. Bundle scope: STRUCT only; LIST/MAP/ENUM held for
> v5.39.4 (LIST runtime-iteration MIR exceeded ~20 LOC bundle
> threshold; MAP/ENUM have invariant questions deserving their
> own session). After v5.39.3 ships, the typed-serde encode path
> (`to_json::<T>`) handles nested structs end-to-end; the manifesto-
> arc ergonomic v5.40.0 Ai.\* will exercise via `ask_typed::<T>`.
> Adds **zero language features, zero new MIR ops, zero new IR
> shapes, zero new C runtime exports**. Strict 3-stage fixed point
> preserved by construction at v5.39.2's 241,898 lines / 0 diff
> (37-release strict streak from v5.7.1; zero
> `mapanare/self/*.mn` source touches — Phase 0 verified the
> typed-serde surface remains Python-bootstrap-only, so the
> PROMPT-scoped mirror is structurally N/A).

> **v5.39.2 — Js.4.B.2 — `from_json::<T>` runtime SEGV closeout +
> link-and-run regression suite. v5.39.1+v5.39.2 arc CLOSED.** SPEC
> body unchanged from the v5.21.0 cut. Second of two release
> sessions on Js.4.B; together they close the v5.36.0-deferred
> typed-serde defect surfaced at v5.40.0 Phase 0 audit. Single
> load-bearing fix in `mapanare/emit_llvm_text.py::_do_map_init`:
> empty-literal `Map<K, V> = #{}` now derives `key_size` /
> `val_size` / `key_tag` from the declared `MapInit.key_type` /
> `MapInit.val_type` regardless of pair count, instead of
> hardcoding `(8, 8, 0)`. The hardcoded defaults silently broke
> any non-Int-keyed empty map (`Map<String, X>` was the load-
> bearing case via `decode_object_inner`'s `entries: Map<String,
> JsonValue> = #{}`). Defensive symmetry fix in
> `_do_enum_init`: Map values consumed as enum payloads now also
> drain from `_map_vars` (was: only `_list_vars`). New link-and-run
> regression harness `tests/stdlib/test_struct_json_runtime.py`
> with 6 .mn cases under `stdlib/encoding/json/tests/` — the
> infrastructure that should have existed since v5.36.0; the
> compile-only carry `tests/stdlib/test_struct_json.py` is what
> kept Js.4.B latent for 4 releases. Adds **zero language features,
> zero new MIR ops, zero new IR shapes, zero new C runtime
> exports**. Strict 3-stage fixed point preserved by construction
> at v5.39.1's 241,898 lines / 0 diff (36-release strict streak
> from v5.7.1; zero `mapanare/self/*.mn` source touches — self-host
> `emit_map_init` already had the correct shape, so PROMPT-scoped
> mirror is structurally N/A). `to_json::<T>` nested-struct
> serialization (`<?>` placeholder for struct-typed fields) split
> to v5.39.3; different code path. v5.40.0 (Ai.\* — `ask` keyword
> manifesto-arc kickoff) unblocked.

> **v5.39.1 — Js.4.B.1 — `from_json::<T>` IR-emission shape fix
> (no-import case).** SPEC body unchanged from the v5.21.0 cut.
> First of two release sessions dedicated to closing **Js.4.B**
> (the v5.36.0-deferred typed-serde defect). v5.39.1 closes the
> **IR-emission shape mismatch** when user code calls
> `from_json::<T>(s)` without importing `stdlib/encoding/json`;
> the lowerer's new `_ensure_json_types_registered()` helper
> (`mapanare/lower.py`) injects canonical `JsonValue` (7 variants)
> and `JsonError` (3 fields) layouts into `self._module.enums` /
> `self._module.structs` when missing, so the emitter's proper
> boxed-enum extraction path fires instead of the Result/Option
> fallback. v5.39.2 will close the remaining runtime SEGV in
> `__mn_map_get` when the json import IS present. Adds **zero
> language features, zero new MIR ops, zero new IR shapes, zero
> new C runtime exports**. Strict 3-stage fixed point preserved
> by construction at v5.39.0's 241,898 lines / 0 diff (35-release
> strict streak from v5.7.1; zero `mapanare/self/*.mn` source
> touches — the self-host has no `from_json` / `decode_to`
> lowering, so the PROMPT-scoped mirror is structurally N/A).

> **v5.39.0 — Cr.\* — crypto stdlib hashing/MAC/random extensions.**
> SPEC body unchanged from the v5.21.0 cut. v5.39.0 audits + extends
> the existing `stdlib/crypto.mn` (283 LOC; SHA-1/256/512 + HMAC-SHA256
> + Base64 + Hex + JWT HS256 + random_bytes already shipped) with
> SHA-3-256, BLAKE2b-512, HMAC-SHA512, `constant_time_eq`, streaming
> `DigestCtx` + `HmacCtx`, `random_u64`, `random_range`. Eight new
> `__mn_*` C runtime exports appended at the end of the existing
> crypto block in `runtime/native/mapanare_io.c`:
> `__mn_sha3_256_str`, `__mn_blake2b_str`, `__mn_hmac_sha512_str`,
> `__mn_constant_time_eq`, `__mn_md_ctx_new` /
> `__mn_md_ctx_update` / `__mn_md_ctx_finalize`,
> `__mn_hmac_ctx_new` / `__mn_hmac_ctx_update` /
> `__mn_hmac_ctx_finalize`. ABI-stable: appended, not inserted.
> SHA-3 / BLAKE2 / HMAC_CTX symbols probed as **optional** in
> `evp_load()` — NULL is legitimate; callers gate. Pre-existing
> SHA-1/256/512 + HMAC-SHA256 + Base64 + Hex + JWT surface preserved
> unchanged. **Cr.0 emitter shortcut fix (load-bearing):** the
> Python LLVM emitter at `mapanare/emit_llvm_text.py` had
> unconditional builtin shortcuts for `sha256` / `hmac_sha256` /
> `base64_*` / `hex_encode` / `random_bytes` / `regex_match` /
> `regex_replace` that bypassed user-defined wrappers when MIR
> inlining failed (high call-site count). Now gated on `fn not in
> self._sigs`; user-defined wrappers win when present. AEAD,
> Ed25519/X25519, KDFs (PBKDF2/HKDF/Argon2id) explicitly deferred to
> v5.39.1 — staged scope per Phase-0 audit; each has its own
> correctness trap (GCM nonce reuse, Ed25519 key serialization,
> Argon2 availability skew across OpenSSL major versions).
> **Stdlib gap-close arc CLOSED** — v5.34.0 (date/time) → v5.35.0
> (sqlite) → v5.36.0 (JSON) → v5.37.0 (HTTP App) → v5.38.0 (regex
> closeout) → v5.39.0 (crypto extensions). Manifesto arc begins
> v5.40.0 with `ask`.

> **v5.38.0 — Re.\* — regex stdlib closeout.** SPEC body unchanged
> from the v5.21.0 cut. v5.38.0 audits + extends the existing
> `stdlib/text/regex.mn` (PCRE2 wrapper shipped at v0.9.0): adds the
> `Regex`-first compile-once API (`regex_is_match` / `regex_find` /
> `regex_find_all` / `regex_replace` / `regex_replace_all` /
> `regex_captures` / `regex_captures_iter` / `regex_free`) plus a
> `Captures` type with named-group lookup (`captures_get`,
> `captures_get_named`, `captures_count`). Named groups parse
> `(?P<name>...)` / `(?<name>...)` in the pattern source via the
> new `parse_named_groups` walker — **no new C runtime exports**.
> Backref-bearing replacements (`$0..$9`, `${name}`, `$$`) work
> through PCRE2's default substitute mode. PLAN-deviated from a
> Pike VM rewrite (kept PCRE2; rewrite is a v6.0+ candidate).
> Source: `stdlib/text/regex.mn` extended; new
> `stdlib/text/tests/test_regex_smoke.mn` (10 sections) +
> `stdlib/text/tests/test_regex_corpus.mn` (~40 cases) +
> `tests/stdlib/test_text_regex.py` harness; new
> `docs/stdlib/regex.md`. Adds **zero language features, zero
> new MIR ops, zero new IR shapes, zero new runtime functions**.
> Strict 3-stage fixed point preserved by construction at
> v5.37.0's 241,898 lines / 0 diff; 33-release strict streak from
> v5.7.1.

> **v5.37.0 — Ht.\* — HTTP App / router / middleware / streaming
> encoders.** SPEC body unchanged from the v5.21.0 cut. v5.37.0 adds
> two new stdlib modules under `stdlib/net/http/`: **`router.mn`**
> ships an opt-in `App` container with a path-pattern router
> (`:name` parameters, `*name` wildcards alongside literals; method
> dispatch GET/POST/PUT/DELETE/PATCH/HEAD/OPTIONS) and a
> **registration-table middleware** list (Logger, Cors, BodyLimit,
> RequestId, Custom). **`streaming.mn`** ships RFC 7230 §4.1 chunked
> transfer encoding (`chunked_encode`, `build_chunked_response`,
> `int_to_hex`) and a Server-Sent Events encoder (`SseLite`,
> `sse_lite_encode`, `sse_lite_encode_stream`). Adds **zero language
> features, zero new MIR ops, zero new IR shapes, zero new runtime
> functions**. The legacy `stdlib/net/http/server.mn` `Router`
> (string-named handlers, `${name}` syntax) is preserved unchanged.
> Three PROMPT deviations documented in `### Changed` /
> `### Deviations from PROMPT`: middleware as registration table
> (not closure chain — fn-value calls broken in both backends);
> ordered list of compiled patterns (not recursive trie); Ht.3
> ships as documentation only since `stdlib/net/websocket.mn`
> already has a complete RFC 6455 server; Ht.4 ships encoders, not
> a bounded-RSS streamer (needs new `__mn_tcp_send_bytes` C
> export). Ht.5 typed-handler-shorthand deferred to v5.38.0+
> pending Js.4.B drop-glue fix from v5.36.0 carry. Strict 3-stage
> fixed point preserved at v5.36.0's 241,898 lines / 0 diff;
> 32-release strict streak from v5.7.1.

> **v5.36.0 — Js.\* — JSON completeness arc.** SPEC body unchanged
> from the v5.21.0 cut. v5.36.0 makes `stdlib/encoding/json.mn`
> RFC 8259 strict — inputs that previously parsed silently and now
> error: leading-zero numbers (`01`, `-01`), unescaped control
> characters in strings (bytes U+0000..U+001F including embedded
> `\n` / `\t` / `\r`), and documents nesting deeper than 256 levels.
> Surface additions: `parse` / `to_json` / `to_json_pretty` aliases;
> `to_json_pretty(value, indent: Int)` with configurable indent
> (was hardcoded 2-space pre-fix); pull-based streaming API
> (`json_stream_open` / `json_stream_next` / `JsonStreamParser`);
> typed serde intrinsics `to_json::<T>` / `from_json::<T>` —
> compile-time monomorphized, sister to existing
> `encode_struct::<T>` / `decode_to::<T>`. **Js.4 caveat:**
> `to_json::<T>` ships fully working at runtime; `from_json::<T>`
> ships compile-tested, runtime SEGV deferred to v5.36.1 as Js.4.B
> (a pre-existing v5.x drop-glue bug uncovered by the fix). Adds
> **zero language features, zero new MIR ops, zero new IR shapes,
> zero new runtime functions**. Two compiler-side bug-fixes
> (Js.0, Js.0.B) in `mapanare/emit_llvm_text.py` and
> `mapanare/lower.py` that were required for end-to-end JSON build.
> Goldens 95/95. Strict 3-stage fixed point preserved by
> construction at v5.35.0's 241,898 lines / 0 diff (31-release
> strict streak from v5.7.1).

> **v5.35.0 — Sq.\* — first-class SQLite3 stdlib driver + Tn.1
> closure.** SPEC body unchanged from the v5.21.0 cut. v5.35.0 ships
> net-new `stdlib/sql/sqlite.mn` surface (`Database`, `Statement`,
> `Value`, `SqlError`, `SavepointHandle` types; typed `column<T>`
> with mismatch detection; named parameter binding via `:name` /
> `@name` / `$name`; explicit transaction primitives + nested
> SAVEPOINTs; blob support carrying raw bytes through `String`)
> backed by `dlopen(libsqlite3)` wrappers in
> `runtime/native/mapanare_db.c`. Adds **zero language features,
> zero new MIR ops, zero new IR shapes** but DOES add **eight new C
> runtime functions** in `mapanare_db.c` extending the v5.34.x
> sqlite3 surface: `__mn_sqlite3_libversion`,
> `__mn_sqlite3_bind_blob`, `__mn_sqlite3_column_blob`,
> `__mn_sqlite3_reset`, `__mn_sqlite3_bind_parameter_index`,
> `__mn_sqlite3_changes`, `__mn_sqlite3_last_insert_rowid`,
> `__mn_sqlite3_extended_errcode`. Also lands **Sq.0 (formerly
> Tn.1)** — `tests/llvm/test_llvm_link_all.py` — closing the
> v5.28.0 RE-PANEL convergent recommendation that had carried 6
> releases. Strict 3-stage fixed point preserved by construction at
> v5.34.0's 241,898 lines / 0 diff (30-release strict streak from
> v5.7.1). Goldens 95/95.

> **v5.34.0 — Dt.\* — first-class date / time stdlib.** SPEC body
> unchanged from the v5.21.0 cut. v5.34.0 ships net-new
> `stdlib/time.mn` surface (`Date`, `Time`, `DateTime`, `Duration`,
> `Timezone` types; ISO 8601 + RFC 3339 parse / format; arithmetic
> with month/day rollover; v0 timezone surface — UTC + system-local
> only, named tzdb deferred to v5.34.1+) on top of a new portable C
> shim at `runtime/native/mapanare_time.c`. Adds **zero language
> features, zero new MIR ops, zero new IR shapes** but DOES add
> **six new C runtime functions** (the first SPEC-scoped runtime
> additions since v5.21.0): `__mn_now_realtime_ns`,
> `__mn_utc_pack`, `__mn_local_pack`, `__mn_local_offset_minutes`,
> `__mn_timegm`, `__mn_normalize_pack`. Strict 3-stage fixed point
> preserved by construction at v5.33.x's 241,898 lines / 0 diff
> (29-release strict streak from v5.7.1). Goldens 95/95. v5.34.0
> closes the v5.33.0 cadence-gap-acknowledged carry.

> **v5.31.0 → v5.33.2 — banner UX hotfix + native `mnc` desktop
> distribution + SPEC header re-sync + cadence-gate relaxation.**
> SPEC body unchanged from the v5.21.0 cut. v5.31.0 (Bn.\* — banner
> hotfix; "[dev mode]" lie killed on release installs), v5.32.0
> (Nw.\* — native `mnc.exe` shipped in Windows SDK ZIP; Python
> becomes bootstrap-only on Windows release installs), v5.33.0
> (Nu.\* — native `mnc` shipped in Linux x86_64 + macOS arm64
> release tarballs; Linux aarch64 + macOS x86_64 deferred to
> v5.34.0+), v5.33.1 (Hd.\* — SPEC header drift hotfix), and
> v5.33.2 (Cd.\* — relax panel-cadence enforcement to
> informational-only) together added **zero language features,
> zero new MIR ops, zero new IR shapes, zero new runtime
> functions** — packaging / hotfix / tooling-policy releases only.
> The v5.21.0 sync block below remains authoritative for language
> semantics.

> **v5.28.0 → v5.30.0 — RE-PANEL + Win64 ABI closeout +
> packaging.** SPEC body unchanged from the v5.21.0 cut.
> v5.28.0 (RE-PANEL — 7-reviewer aggregate 9.72/10, +0.31
> recovery from v5.22.0's 9.41 floor), v5.29.0 (Mb.10 self-host
> emitter routing for `__mn_indent_to_braces` Win64 ABI; Pv.7 /
> Pv.8 CI race prevention), and v5.30.0 (Vb.\* packaging-only
> version bump) together added **zero language features, zero
> new MIR ops, zero new IR shapes, zero new runtime functions**
> — panel + codegen-correctness + packaging releases only. The
> v5.21.0 sync block below remains authoritative for language
> semantics.

> **v5.27.0 — Mc.\* parity arc CLOSED.** SPEC body unchanged from
> the v5.21.0 cut. v5.25.0 (Pv.\* CI prevention), v5.26.0 (Mb.7 +
> Mb.9 codegen / Win64 ABI), v5.26.1 (Eu.\* enum-payload codegen
> closures), and v5.27.0 (Mc.8 + Mc.9 + Tk.1 formatter polish)
> together added **zero language features, zero new MIR ops, zero
> new IR shapes, zero new runtime functions** — codegen-correctness
> + tooling-polish releases only. The v5.21.0 sync block below
> remains authoritative for language semantics.

> **v5.24.0 — Hy.\* hygiene re-anchor.** SPEC body unchanged from
> the v5.21.0 cut. The v5.22.0 panel, v5.23.0/v5.23.1/v5.23.2
> recovery arc, and v5.24.0 hygiene release added **zero language
> features, zero new MIR ops, zero new IR shapes** (RC.\* CI
> recovery, Mb.\* memory hygiene, Te.3.B brace-deprecation mirror,
> Hy.\* structural gates — all infrastructure). The v5.21.0 sync
> block below remains authoritative for language semantics.

> **v5.21.1 — pre-panel docs hygiene.** SPEC re-synced from the
> v5.7.1 cut to reflect the **v5.13–v5.21 terseness arc** plus
> tooling/packaging waypoints. No language regressions; every
> form documented below either was already present at v5.7.1 or
> ships additively. The v5.22.0 panel cross-references this
> sync block against the SESSION_REPORTs.

> **What changed since the v5.7.1 sync.** The v5.13–v5.21 arc
> is the largest feature-velocity arc in v5 history. Six
> additive language features (Te.1–Te.6) shipped with **zero
> new MIR ops, zero new IR shapes, zero new runtime function
> additions** — every desugaring routes through existing
> primitives. Strict 3-stage fixed point preserved across all
> 13 consecutive releases (longest streak in project history).
>
> - **v5.13.0 — Mc.2 `mnc fmt`.** Idempotent, AST-preserving,
>   whitespace-only canonicalizer. The linchpin: every later
>   terseness release adds one rewrite pass on top.
> - **v5.14.0 — Te.1 colon-block syntax.** Indent-based blocks
>   for every block-introducing construct alongside `{}`. New
>   reserved word `pass` for empty bodies.
> - **v5.14.1 — bootstrap colon-block mirror.** New
>   `__mn_indent_to_braces` C-runtime preprocessor wired into
>   the bootstrap parser; `mnc-stage1` now accepts colon-style
>   on every parseable golden.
> - **v5.15.0 — Te.2 comprehensions, terse lambdas,
>   implicit-return one-liner.** `[expr for x in iter (if c)*]`,
>   `#{ k: v for ... }`, `|x| body`, `fn name(args) = expr`.
> - **v5.15.1 — bootstrap comprehension mirror.**
> - **v5.16.0 — Te.4 self-host string-interpolation parity.**
>   `mnc-stage1` lexes/parses/lowers `"${expr}"` identically to
>   the Python bootstrap.
> - **v5.17.0/.1/.2 — Sh.\* mechanical self-host rewrite to
>   terse syntax.** 17 modules; **-3,950 lines (-13.8%)** off
>   the v5.13.0 baseline. Strict fixed point preserved at every
>   per-module commit.
> - **v5.18.0 — Mc.\* LSP + init + check tooling pack.**
>   `mapa lsp` (pygls), `mapa init` (template scaffolding),
>   `mapa check --all` (recursive walk), VSCode extension at
>   `editors/vscode/`.
> - **v5.19.0 — Te.3 `{}` soft-deprecation.** Brace-syntax
>   sources still parse but emit a one-time per-file warning;
>   `mnc fmt` (no flag) auto-migrates `{}` → `:`.
>   `MAPANARE_NO_BRACE_WARNING=1` opts out. Hard removal at
>   v6.0.
> - **v5.19.1 — Dk.\* GHCR Docker images.**
>   `mapanare-builder` / `mapanare-runtime` on GHCR;
>   `mnc init --docker` overlay.
> - **v5.20.0 — Te.5 struct ergonomics.** Field shorthand
>   (`Point { x, y }`), struct update (`{ x: 5, ..base }`), let
>   destructuring, refutable-binding forms (if-let, while-let,
>   let-else).
> - **v5.20.1 — bootstrap Te.5 mirror.** `mnc-stage1` parses
>   and lowers all four Te.5 surface forms identically.
> - **v5.21.0 — Te.6 chained comparisons.** Python-style
>   `0 < x < 10` parses as a single chained expression with
>   once-evaluation of interior operands. Six comparison
>   operators (`<`, `<=`, `>`, `>=`, `==`, `!=`) merged at a
>   single precedence level (was: ordering at L4, equality
>   at L3 pre-v5.21.0).
> - **Goldens 66/66 → 95/95.** +29 new goldens covering Te.1
>   `pass`, Te.2 comprehensions/lambda/implicit-return, Te.4
>   string-interp, Te.5 struct ergonomics, Te.6 chained-cmp.
> - **Strict 3-stage fixed point preserved** at 238,086 lines
>   / 0 diff (was 226,603 at v5.9.0).

Mapanare is an AI-native compiled programming language where agents, signals, streams, and tensors are first-class primitives -- not libraries. The production backend targets LLVM for native machine code; a C backend (gcc/clang) exists as fallback; a WebAssembly backend targets browser and server environments.

> **Spec sync discipline.** Each release fact-checks this spec
> against the live grammar (`mapanare/mapanare.lark`), type system
> (`mapanare/types.py`), and self-hosted lexer
> (`mapanare/self/lexer.mn`). The v5.21.1 sync re-audits §2.1
> (keywords — `pass` reserved at v5.14.0), §2.2 (operator
> precedence — chained comparisons + L7 merge at v5.21.0),
> §3.7 (struct ergonomics — field shorthand, struct update,
> let destructuring), §4.0 (block syntax — Te.3
> soft-deprecation), §4.3.1 (conditional binding), and §6.x
> (closures + comprehensions + lambdas) against the v5.13–v5.21
> changes. If you discover drift, open a documentation issue
> against the specific section number.

---

## 1. Language Goals and Non-Goals

### Goals

- **AI-native primitives.** Agents, signals, streams, and tensors are built into the language, not imported from libraries. AI workflows are expressible without external frameworks.
- **Compiled.** Mapanare is always compiled. The production backend targets LLVM for native machine code; a C backend (gcc/clang) exists as fallback; a WebAssembly backend targets browser and server environments.
- **Simple, familiar syntax.** The syntax draws from Rust (enums, pattern matching), TypeScript (type annotations, generics), and Python (readability, minimal ceremony).
- **Type-safe with inference.** Static types catch errors at compile time. Type inference reduces annotation burden -- you write types where they clarify, the compiler infers the rest.
- **Concurrency via agents and message passing.** No raw threads, no shared mutable state. Agents are concurrent actors that communicate through typed channels.
- **Reactive via signals.** Signals propagate changes automatically. Computed values recompute when their dependencies change, enabling declarative reactive dataflow.
- **Pipeline-oriented.** The `|>` pipe operator chains transformations naturally. Named pipelines compose agents into data-processing graphs.
- **ML-ready (via GPU builtins).** GPU-accelerated tensor operations via `gpu_tensor_add/mul/matmul` builtins using CUDA. `Tensor<T>[shape]` type with compile-time shape verification is planned.

### Non-Goals

- **Not a general-purpose systems language.** Mapanare does not aim to replace C or Rust for kernel development, device drivers, or bare-metal programming.
- **Not interpreted.** All Mapanare code is compiled before execution. An interactive REPL exists (`mapanare repl`) but it compiles each input before evaluating.
- **No garbage collector in native mode.** The LLVM backend uses arena-based memory management with scope-level cleanup and tag-bit freeing for heap-allocated strings.
- **No OOP class hierarchies.** There are no classes, no inheritance, no `extends`. Use agents for concurrent behavior and structs for data.
- **Not backwards-compatible with Python syntax.** Mapanare's syntax is its own: valid Python is not valid Mapanare and vice versa. (The legacy Python transpiler emitter `mapanare/emit_python_mir.py` was removed in v4.58.0; `mapanare bind --lang python` is the canonical Python-interop path via compiled `.so` + ctypes.)

---

## 2. Lexical Structure

### 2.1 Keywords

The following identifiers are reserved as keywords and cannot be used
as variable, function, struct, enum, or type names. Attempting to do so
is a parse error (`MN-P-006: unexpected token`) — for example
`let sino = 42` fails because `sino` is the Spanish form of `else`.
All keywords are case-sensitive and match only whole-word tokens
(`ifcount` is a valid identifier; `if` is not).

Every keyword listed below is hard-reserved in both lexers: the
Python bootstrap grammar at `mapanare/mapanare.lark:380-427` and the
self-hosted lexer at `mapanare/self/lexer.mn:59-177`
(`is_keyword` and `keyword_token_type`). The two lists are kept in
lock-step. Section 2.1.1 gives the authoritative alphabetical master
list; sections 2.1.2 onward group the same keywords by role for
readability. Tokens reserved for *future* use but not currently
tokenized live in Appendix C.

#### 2.1.1 Reserved Keyword Master List

Every token in the following table is reserved by both lexers and
cannot appear as an identifier. Bilingual pairs are grouped on the
same row; multi-alias keywords (`trait`/`modo`/`way`) list every
spelling.

| English | Spanish / alias | Category | AST role |
|---|---|---|---|
| `agent` | — | Declarations | Define an agent |
| `assert` | — | Control flow | Boolean assertion |
| `async` | — | Concurrency | Mark a function as a coroutine (see §29) |
| `await` | — | Concurrency | Suspend until a `Future` resolves (see §29) |
| `break` | `sal` | Control flow | Exit innermost loop |
| `const` | — | Bindings | Compile-time constant: `const N: T = EXPR`; requires a type annotation and a constant-foldable initializer (see §2.1 note) |
| `continue` | `sigue` | Control flow | Skip to next loop iteration |
| — | `da` | Functions | Spanish form of `return` |
| — | `di` | Statements | Print statement: `di expr` lowers to `print(expr)` |
| `else` | `sino` | Control flow | Alternative branch |
| `en` | — | Control flow | Spanish form of `in` |
| `enum` | — | Declarations | Algebraic data type |
| `export` | — | Modules | Re-export declaration |
| `extern` | — | Functions | FFI declaration |
| `false` | — | Literals | Boolean literal |
| `fn` | — | Functions | Function declaration |
| `for` | `cada` | Control flow | For-in loop |
| `if` | `si` | Control flow | Conditional branch |
| `impl` | — | Declarations | Method implementation block |
| `import` | `usa` | Modules | Module import |
| `in` | `en` | Control flow | For-loop iterable keyword |
| `input` | — | Agents | Channel declaration inside `agent` block |
| `let` | `pon` | Bindings | Immutable binding |
| `match` | — | Control flow | Pattern matching expression |
| `mut` | — | Bindings | Mutable binding modifier |
| `new` | — | Declarations | Struct construction |
| `none` | `nada` | Literals | `Option<T>::None` |
| `output` | — | Agents | Channel declaration inside `agent` block |
| `pass` | — | Statements | No-op statement; required for empty colon-block bodies (see §4.0) |
| `pipe` | — | Declarations | Pipeline declaration |
| `pub` | — | Visibility | Public visibility modifier |
| `return` | `da` | Functions | Return from function |
| `self` | `yo` | Functions | Method receiver |
| `signal` | — | Declarations | Reactive signal declaration |
| `spawn` | — | Concurrency | Agent spawn |
| `stream` | — | Declarations | Stream declaration |
| `struct` | — | Declarations | Struct declaration |
| `sync` | — | Concurrency | Agent/stream synchronization |
| `Tensor` | — | Types | Tensor type constructor (§7) |
| `trait` | `modo`, `way` | Declarations | Trait declaration |
| `true` | — | Literals | Boolean literal |
| `type` | `tipo` | Declarations | Type alias |
| `while` | `mien` | Control flow | While loop |
| `_` | — | Patterns | Wildcard pattern |

> **Cross-reference audit (v4.113.0).** Every row above has been
> checked against both lexer sources as of the v4.113.0 cut. If a
> future change adds or removes a keyword in one lexer, this table
> and the other lexer must be updated together; a mismatch is a
> bootstrap-breaking bug. The audit procedure is recorded in
> `docs/roadmap/v4/v4.113.0/artifacts/keyword-audit.md`.

#### Bindings and Mutability

| Keyword | Description |
|---|---|
| `let` | Declare an immutable binding. Also used at module scope: a top-level `let NAME: Type = value` declares a module-level immutable value visible to every function in the module. |
| `mut` | Declare a mutable variable binding: `let mut x = 0`. `let mut` is block-scoped and is not permitted at module scope (use `const` for module-level immutables, or wrap in `fn main()` for mutable state). The parser rejects module-level `let mut` with diagnostic E420. |

> **Note (v4.55.0, updated v4.129.0):** `const` is a Mapanare keyword.
> Its history is non-linear: v4.18.0 introduced it as a parser alias
> for module-level `let` with no additional semantics; v4.27.0
> removed that alias during post-review recovery because the feature
> was a shell; v4.55.0 reintroduced it as a real definition form
> (`ConstDef` in `mapanare/ast_nodes.py`, `const_def` rule in
> `mapanare/mapanare.lark`) with distinct semantics from module-level
> `let`:
>
> - Requires a type annotation and a constant-foldable initializer
>   (literals, other `const` references, and arithmetic on
>   constants). Non-constant initializers are rejected at compile
>   time with a diagnostic.
> - Registered under `SymbolKind.CONST` in the semantic checker,
>   distinct from `VARIABLE`; immutability is enforced.
> - Usable in tensor-shape positions, where `let`-bound values are
>   not.
>
> ```mn
> const MAX_RETRIES: Int = 3
> const TAU: Float = 2.0 * 3.141592653589793
> ```
>
> v4.126.0 fixed `is_definition_start` in the self-hosted parser
> (`mapanare/self/parser.mn`) to recognize `KW_CONST` at module
> scope; goldens `54_const_basic` and `58_const_scope` pass through
> both Python bootstrap and `mnc-stage1`.

#### Functions and Definitions

| Keyword | Description |
|---|---|
| `fn` | Define a function. |
| `return` | Return a value from a function. If omitted, the last expression is the return value. |
| `pub` | Mark a definition as publicly visible outside its module. |
| `self` | Reference to the current agent or struct instance within `impl` blocks. |
| `extern` | Declare a foreign function interface (FFI) binding. |

#### Agents and Concurrency

| Keyword | Description |
|---|---|
| `agent` | Define an agent (concurrent actor with typed input/output channels). |
| `spawn` | Create and start a new agent instance. Returns a handle to the running agent. |
| `sync` | Await and retrieve an asynchronous result from an agent output or stream. |

#### Reactive and Streaming

| Keyword | Description |
|---|---|
| `signal` | Declare a reactive signal binding. |
| `stream` | Declare a stream binding. |
| `pipe` | Define a named pipeline composing agents or functions via `|>`. |

#### Control Flow

| Keyword | Description |
|---|---|
| `if` | Conditional branch. |
| `else` | Alternative branch for `if`. |
| `match` | Pattern matching expression. Exhaustiveness is checked at compile time. |
| `for` | Loop over an iterable: `for x in items { }`. |
| `while` | Loop while a condition is true: `while cond { }`. |
| `in` | Used with `for` to specify the iterable. |
| `break` | Exit the innermost `for` or `while` loop immediately. |
| `continue` | Skip to the next iteration of the innermost `for` or `while` loop. |
| `assert` | Assert a boolean condition; abort with an error if false. |

#### Types and Data

| Keyword | Description |
|---|---|
| `type` | Define a type alias: `type Name = String`. |
| `struct` | Define a data structure with named fields. |
| `enum` | Define an algebraic data type (tagged union / sum type). |
| `impl` | Implement methods on a struct, enum, or agent. |
| `trait` | Define a trait (interface): a set of method signatures that types can implement. |
| `new` | Construct a struct instance: `new Point { x: 1.0, y: 2.0 }`. |

#### Modules

| Keyword | Description |
|---|---|
| `import` | Import definitions from another module. |
| `export` | Re-export definitions from the current module. |

#### Literals

| Keyword | Description |
|---|---|
| `true` | Boolean literal for true. |
| `false` | Boolean literal for false. |
| `none` | The `None` variant of `Option<T>`, representing absence of a value. |

#### Contextual Keywords

These identifiers are keywords only in specific grammar positions:

| Keyword | Context |
|---|---|
| `input` | Inside `agent` blocks — declares an input channel. |
| `output` | Inside `agent` blocks — declares an output channel. |
| `Tensor` | Type expressions — the tensor type constructor. |
| `any` | Type expressions — the dynamic type. |
| `_` | Pattern matching — wildcard pattern. |

#### Bilingual Keywords

> **v4.31.0 correction.** Earlier drafts listed `di` in the Contextual
> Keywords table with the description *"Bilingual alias for `let`"*.
> That was wrong on both counts. `di` is a **statement keyword** (not
> contextual — it is reserved unconditionally in every grammar
> position), and it is a **print alias**, not a `let` alias. It
> lowers through `di_stmt` to a `PrintStmt` in `parser.py:606`. The
> table below is the canonical bilingual keyword list — every
> English keyword with a Spanish alias is listed alongside its
> counterpart. Coral flagged the `di` mislabel five review cycles
> before v4.31.0; this release closes the carry-forward.

Mapanare supports a Spanish-language keyword layer in parallel with
the English layer. Both spellings lower to the same AST node, so a
single program can mix them. The table is exhaustive:

| English | Spanish | Role |
|---|---|---|
| `let` | `pon` | Local binding (`let x = 1` ≡ `pon x = 1`) |
| `return` | `da` | Return from a function |
| `self` | `yo` | Method receiver |
| `if` | `si` | Conditional branch |
| `else` | `sino` | Alternative branch |
| `for` | `cada` | For-loop |
| `while` | `mien` | While-loop |
| `in` | `en` | For-loop iterable binding |
| `type` | `tipo` | Type alias / tagged record |
| `trait` | `modo` | Trait declaration (also `way`) |
| `import` | `usa` | Module import |
| `none` | `nada` | `None` literal |
| `break` | `sal` | Loop break |
| `continue` | `sigue` | Loop continue |
| `print(...)` | `di <expr>` | Print expression (statement form) |

Keywords that currently only have an English spelling:

`fn`, `pub`, `agent`, `spawn`, `sync`, `signal`, `stream`, `pipe`,
`match`, `struct`, `enum`, `impl`, `export`, `extern`, `true`,
`false`, `new`, `input`, `output`, `assert`.

Also reserved by both lexers: `async`, `await` (hard keywords since
v4.68.0 / v4.72.0 — see §29 for the coroutine specification), `di`
(Spanish print statement, §9), `const` (compile-time constant — see the `const` note in
the *Bindings and Mutability* subsection below), `input`, `output`, `Tensor`, `_`.

The self-hosted lexer (`mapanare/self/lexer.mn`) treats both columns
as keywords. The Python bootstrap lexer is defined in
`mapanare/mapanare.lark` — each bilingual alias appears as a second
pattern on the same terminal (e.g. `KW_RETURN.2: /(?:return|da)(?![a-zA-Z0-9_])/`).
Section 2.1.1 above is the authoritative master list — whenever a
keyword is added or removed, both lexers, §2.1.1, and Appendix C
must be updated in the same commit.

### 2.2 Operators

#### Pipe Operator

| Operator | Name | Description |
|---|---|---|
| `\|>` | Pipe | Pass the result of the left-hand expression as the first argument to the right-hand function or agent. Enables left-to-right data flow. |

```mn
let result = data |> tokenize |> classify |> format
// Equivalent to: format(classify(tokenize(data)))
```

#### Type and Function Operators

| Operator | Name | Description |
|---|---|---|
| `->` | Return type | Annotates the return type of a function: `fn foo() -> Int`. |
| `=>` | Arrow | Used in lambda expressions and match arms: `(x) => x + 1` or `Some(v) => v`. |
| `::` | Namespace | Access a namespaced item: `Math::sqrt`, `Option::Some`. Also used for turbofish generic calls: `foo::<Int>(x)`. |
| `@` | Decorator | Apply a compile-time annotation or decorator to a definition. Also used for matrix multiplication on tensors: `a @ b`. |

#### Arithmetic Operators

| Operator | Name | Description |
|---|---|---|
| `+` | Add | Addition for numeric types, concatenation for strings. |
| `-` | Subtract | Subtraction. Also unary negation: `-x`. |
| `*` | Multiply | Multiplication. |
| `/` | Divide | Integer division truncates toward zero. For example, `-7 / 3` is `-2`. Floating-point operands use floating-point division. |
| `%` | Remainder | For integers, `a % b` equals `a - (a / b) * b`. A nonzero remainder has the dividend's sign, so `-7 % 3` is `-1`. |

For either integer operator, a zero divisor or the pair `(-9223372036854775808, -1)` is a runtime error. These checks also apply when an expression's result is unused.

#### Comparison Operators

| Operator | Name | Description |
|---|---|---|
| `==` | Equal | Structural equality. |
| `!=` | Not equal | Structural inequality. |
| `<` | Less than | Ordering comparison. |
| `>` | Greater than | Ordering comparison. |
| `<=` | Less or equal | Ordering comparison. |
| `>=` | Greater or equal | Ordering comparison. |

##### Chained Comparisons (v5.21.0)

Comparison operators chain Python-style: `0 < x < 10` means
`0 < x && x < 10`, with `x` evaluated exactly once. All six
comparison operators (`<`, `<=`, `>`, `>=`, `==`, `!=`) sit at
the same precedence level and freely chain in any combination.
The chain produces a single `Bool`.

```mn
let in_range: Bool = 0 <= x < 10              // half-open
let triple: Bool = a == b == c                // all equal
let mixed: Bool = 0 < x <= 10                 // both ends
```

Mixed-direction chains are legal but rare: `a < b > c` means
`a < b && b > c`. Each adjacent pair evaluates independently.

The middle term in a chain is bound to a synthesized local
before the `&&`-chain is built, so side-effecting expressions
run exactly once: `0 < f() < 10` calls `f()` once.

#### Logical Operators

| Operator | Name | Description |
|---|---|---|
| `&&` | Logical AND | Short-circuiting conjunction. |
| `\|\|` | Logical OR | Short-circuiting disjunction. |
| `!` | Logical NOT | Boolean negation. |

#### Assignment Operators

| Operator | Name | Description |
|---|---|---|
| `=` | Assign | Assign a value to a mutable binding. |
| `+=` | Add-assign | `x += 1` is equivalent to `x = x + 1`. |
| `-=` | Subtract-assign | Compound subtraction assignment. |
| `*=` | Multiply-assign | Compound multiplication assignment. |
| `/=` | Divide-assign | Compound division assignment. |

#### Other Operators

| Operator | Name | Description |
|---|---|---|
| `..` | Range | Create an exclusive range: `0..10`. |
| `..=` | Range inclusive | Create an inclusive range: `0..=10`. |
| `?` | Error propagation | Unwrap a `Result` or `Option`. If `Err` or `None`, return early from the enclosing function. Modeled after Rust's `?` operator. |
| `<-` | Send | Send a value into an agent's input channel: `agent.input <- value`. |

#### Operator Precedence (Highest to Lowest)

| Precedence | Operators |
|---|---|
| 1 (highest) | `::` `@` `.` |
| 2 | `!` `-` (unary) |
| 3 | `*` `/` `%` `@` (matmul) |
| 4 | `+` `-` |
| 5 | `..` `..=` |
| 6 | `\|>` |
| 7 | `<` `>` `<=` `>=` `==` `!=` (chainable) |
| 8 | `&&` |
| 9 | `\|\|` |
| 10 | `?` |
| 11 | `=` `+=` `-=` `*=` `/=` `<-` |
| 12 (lowest) | `=>` |

> v5.21.0 — comparison operators chain at a single precedence
> level. Pre-v5.21.0, `==`/`!=` sat at strictly lower precedence
> than ordering operators; `a == b < c` parsed as `a == (b < c)`.
> v5.21.0 merges them: the same expression now chains as
> `(a == b) && (b < c)`, matching Python.

### 2.3 Literals

#### Numeric Literals

```mn
let a: Int = 42
let b: Int = 1_000_000       // underscores for readability
let c: Float = 3.14
let d: Float = 1.0e-10       // scientific notation
let e: Int = 0xFF             // hexadecimal
let f: Int = 0b1010           // binary
let g: Int = 0o77             // octal
```

#### String Literals

```mn
let s = "hello, world"
let multi = "line one\nline two"
let interpolated = "value is ${x}"   // string interpolation
let multiline = """
    This is a multi-line
    string literal
"""
```

String interpolation with `${expr}` is supported in both regular and triple-quoted strings.
Any valid expression can appear inside `${...}`, including function calls and binary operations:

```mn
let name = "world"
print("Hello, ${name}!")
print("sum: ${a + b}")
print("length: ${len(items)}")
```

#### Character Literals

```mn
let c: Char = 'a'
let newline: Char = '\n'
let backslash: Char = '\\'
```

A `Char` literal is a single Unicode scalar value enclosed in single quotes. Escape sequences are supported: `\n`, `\t`, `\r`, `\\`, `\'`.

#### Boolean and None Literals

```mn
let t = true
let f = false
let absent: Option<Int> = none
```

### 2.4 Comments

<!-- pseudo -->
```mn
// Single-line comment

/* Multi-line
   block comment */

/// Doc comment — attached to the following definition
/// and available to tooling and documentation generators
```

Doc comments (`///`) are captured by the parser and associated with the following function, agent, struct, enum, trait, or type alias definition.

### 2.5 Identifiers

Identifiers start with a letter or underscore, followed by letters, digits, or underscores: `[a-zA-Z_][a-zA-Z0-9_]*`. Identifiers are case-sensitive.

---

## 3. Type System

### 3.1 Primitive Types

| Type | TypeKind | Description |
|---|---|---|
| `Int` | `INT` | 64-bit signed integer. |
| `Float` | `FLOAT` | 64-bit IEEE 754 floating-point number. |
| `Bool` | `BOOL` | Boolean value: `true` or `false`. |
| `String` | `STRING` | Immutable UTF-8 encoded string. |
| `Char` | `CHAR` | Single Unicode scalar value (code point). |
| `Void` | `VOID` | Unit type representing the absence of a value. Functions with no meaningful return value return `Void`. |

### 3.2 Generic Container Types

| Type | TypeKind | Description |
|---|---|---|
| `List<T>` | `LIST` | Dynamically-sized ordered collection of elements of type `T`. Arena-backed. |
| `Map<K, V>` | `MAP` | Hash map from keys of type `K` to values of type `V`. Keys must be hashable. Robin Hood hash table in native mode. |
| `Option<T>` | `OPTION` | A value that is either `Some(value)` or `None`. Represents the possible absence of a value without null pointers. |
| `Result<T, E>` | `RESULT` | A value that is either `Ok(value)` or `Err(error)`. Used for recoverable error handling. |
| `Signal<T>` | `SIGNAL` | Reactive container holding a value of type `T`. When the value changes, all dependents are notified and recomputed. |
| `Stream<T>` | `STREAM` | Asynchronous iterable producing values of type `T` over time. Supports backpressure. |
| `Channel<T>` | `CHANNEL` | Typed, bounded message channel for inter-agent communication. Carries values of type `T`. |
| `Tensor<T>[shape]` | `TENSOR` | N-dimensional array with element type `T` and compile-time verified shape. Example: `Tensor<Float>[3, 3]` is a 3x3 matrix of floats. |
| `Future<T>` | `FUTURE` | The pending result of an `async fn` call; resolved by `await` (inside another async context) or `block_on` (from synchronous code). Added v4.69.0; see §29. |

### 3.3 Compound / User-Defined Types

| Type | TypeKind | Description |
|---|---|---|
| `fn(A, B) -> C` | `FN` | Function type with parameter types and return type. Used for closures and function references. |
| `struct Name { ... }` | `STRUCT` | Named product type with typed fields. |
| `enum Name { ... }` | `ENUM` | Named sum type (tagged union) with variants. |
| `agent Name { ... }` | `AGENT` | Concurrent actor type with typed input/output channels. |
| `pipe Name { ... }` | `PIPE` | Named agent pipeline composition. |
| `type Name = ...` | `TYPE_ALIAS` | Type alias. |
| `trait Name { ... }` | `TRAIT` | Trait (interface) definition. |

### 3.4 Special Types

| Type | TypeKind | Description |
|---|---|---|
| `Range` | `RANGE` | Integer range created by `..` and `..=` operators. Used in `for` loops. |
| (type variable) | `TYPE_VAR` | Compiler-internal type variable for generic instantiation. |
| (unknown) | `UNKNOWN` | Compiler-internal placeholder for unresolved types. Compatible with all types during inference. |
| (builtin fn) | `BUILTIN_FN` | Compiler-internal type for builtin function references. |

### 3.5 Dynamic Type (`any`)

| Type | TypeKind | Description |
|---|---|---|
| `any` | `ANY` | Dynamic type — a boxed value that carries its runtime type tag. 24 bytes: `{i32 type_tag, i32 subtype, {ptr, i64} payload}`. |

The `any` type enables gradual typing: statically-typed code can interoperate with
dynamically-typed values at an explicit opt-in boundary.

#### Boxing and Unboxing

When a concrete value is assigned to an `any` variable, the compiler emits a
boxing call (`__mn_any_box_int`, `__mn_any_box_float`, `__mn_any_box_bool`,
`__mn_any_box_str`). The runtime type tag is stored alongside the payload.

```mn
let x: any = 42        // boxes Int → MnValue{tag=INT, payload=42}
let y: any = "hello"   // boxes String → MnValue{tag=STRING, payload=ptr}
```

#### Runtime Type Inspection

The `typeof` builtin returns the runtime type name as a `String`:

```mn
let x: any = 42
assert typeof(x) == "Int"
```

For concrete (non-`any`) types, `typeof` is resolved at compile time.

#### Compatibility Rules

- Any concrete type can be assigned to `any` (implicit boxing).
- `any` is compatible with all types for equality (`==`, `!=`) and comparison.
- Arithmetic on `any` values (`+`, `-`, `*`, `/`, `%`) is **rejected** at compile
  time with a clear error. Cast to a concrete type first.
- `any` values can be passed to functions expecting `any` parameters.

### 3.6 Type Inference Rules

Mapanare uses local type inference. The compiler infers types from the immediate context of each expression.

#### What is Inferred

- **Let bindings:** The type of a `let` binding is inferred from its initializer expression. An explicit annotation is optional.

  ```mn
  let x = 42              // inferred as Int
  let y = 3.14            // inferred as Float
  let z: String = "hello" // explicitly annotated
  let flag = true         // inferred as Bool
  ```

- **List element types:** Inferred from the first element. `[1, 2, 3]` is `List<Int>`.

- **Map key/value types:** Inferred from the first entry. `#{"a": 1}` is `Map<String, Int>`.

- **Lambda return types:** Inferred from the body expression. `(x) => x + 1` where `x: Int` returns `Int`.

- **Generic instantiation:** Generic type parameters are inferred at call sites from argument types. `identity(42)` infers `T = Int`.

#### What Must Be Annotated

- **Function parameters:** All function parameters require type annotations.

  ```mn
  fn add(a: Int, b: Int) -> Int:
      return a + b
  ```

- **Function return types:** Required when the function signature needs to be clear. Can be omitted if the return type is `Void`.

- **Ambiguous generics:** When the compiler cannot determine the type parameter from context, use the turbofish syntax:

  ```mn
  let result = decode::<MyStruct>(json_string)
  ```

#### Type Checking Rules

- If a `let` binding has both an annotation and an initializer, their types must be compatible. A mismatch is a compile-time error.
- Arithmetic operators require both operands to be the same numeric type (`Int` or `Float`). No implicit numeric coercion.
- Comparison operators (`==`, `!=`, `<`, `>`, `<=`, `>=`) require both operands to be the same type.
- The condition in `if`, `while`, and `assert` must be `Bool`.
- The `?` operator requires the enclosing function to return `Result` or `Option`.

### 3.7 Struct Types

Structs are product types -- named collections of fields.

```mn
struct Point:
    x: Float
    y: Float
```

#### Struct Construction

Structs are constructed using the `new` keyword followed by the struct name and field initializers:

```mn
let p = new Point { x: 1.0, y: 2.0 }
```

The `new` keyword is required for LALR grammar disambiguation (it distinguishes struct literals from blocks after `if`/`for`/`while`).

#### Field Shorthand (since v5.20.0)

When a field initializer's value is a local variable with the same name as the field, the colon and value can be omitted:

```mn
let x = 1.0
let y = 2.0
let p = new Point { x, y }              // = new Point { x: x, y: y }
let q = new Point { x: 99.0, y }        // mixed forms allowed
```

The shorthand is purely syntactic — IR is byte-identical to the long form.

#### Struct Update Syntax (since v5.20.0)

`..base` at the end of a struct literal copies any unmentioned fields from `base`. The base must be the same struct type.

```mn
let p1 = new Point { x: 1.0, y: 2.0 }
let p2 = new Point { x: 99.0, ..p1 }    // x=99, y=p1.y
let p3 = new Point { ..p1 }             // pure copy
```

Only one `..base` per literal is allowed; it must come last (after all explicit overrides). Override fields can appear in any order; `..base` always trails.

#### Destructuring in `let` (since v5.20.0)

A struct pattern in a `let` binding extracts fields into local variables:

```mn
let p = new Point { x: 1.0, y: 2.0 }
let Point { x, y } = p              // binds x and y
let Point { x, .. } = p             // binds only x (rest pattern)
let Point { mut x, y } = p          // x is mutable, y is not
let mut Point { x, y } = p          // both mutable
```

Nested struct patterns are supported. The outer field name is **not** bound when the colon-then-pattern form is used; only the leaf names are:

```mn
let Outer { inner: Inner { a }, b } = o   // binds a and b (NOT inner)
```

When the right-hand side is a bare identifier, the lowering is exactly equivalent to `let x = p.x; let y = p.y;`.

#### Methods via `impl`

```mn
impl Point:
    fn distance(self, other: Point) -> Float:
        let dx = self.x - other.x
        let dy = self.y - other.y
        return Math::sqrt(dx * dx + dy * dy)
```

#### Generic Structs

```mn
struct Pair<A, B>:
    first: A
    second: B
```

### 3.8 Enum Types (Algebraic Data Types)

Enums are sum types -- tagged unions where each variant can carry different data.

<!-- pseudo -->
```mn
enum Shape:
    Circle(Float)
    Rectangle(Float, Float)
    Triangle(Float, Float, Float)

fn area(shape: Shape) -> Float:
    match shape {
        Circle(r)          => 3.14159 * r * r,
        Rectangle(w, h)    => w * h,
        Triangle(a, b, c)  => {
            let s = (a + b + c) / 2.0
            return Math::sqrt(s * (s - a) * (s - b) * (s - c))
        },
    }
```

#### Variants

Each variant can carry zero or more values:

```mn
enum Token:
    Eof,                           // no data
    Number(Int),                   // one value
    Pair(String, Int),             // two values
```

#### Exhaustiveness

Match expressions on enums must be exhaustive -- every variant must be handled, or a wildcard `_` arm must be present. The compiler reports an error if a variant is missing and no wildcard is present.

#### Generic Enums

```mn
enum Either<A, B>:
    Left(A)
    Right(B)
```

### 3.9 Option and Result Types

#### Option<T>

`Option<T>` represents a value that may or may not be present. It replaces null pointers.

<!-- pseudo -->
```mn
let x: Option<Int> = Some(42)
let y: Option<Int> = none

match x:
    Some(v) => print("Got: ${v}")
    None    => print("Nothing")
```

`Option` values must be explicitly unwrapped before use. There is no implicit null.

**Construction:**
- `Some(value)` — wraps a value.
- `none` — the absent variant.

**Pattern matching:** See section 5 (Pattern Matching).

**Error propagation:** The `?` operator on an `Option<T>` unwraps `Some(v)` or returns `none` from the enclosing function (which must also return `Option`).

#### Result<T, E>

`Result<T, E>` represents an operation that can succeed with `Ok(value)` or fail with `Err(error)`. It is the primary error-handling mechanism.

<!-- pseudo -->
```mn
fn parse_int(s: String) -> Result<Int, String>:
    // ...

let result = parse_int("42")
match result:
    Ok(n)  => print("Parsed: ${n}")
    Err(e) => print("Error: ${e}")
```

**Construction:**
- `Ok(value)` — success variant.
- `Err(error)` — error variant.

**Error propagation:** The `?` operator provides concise error propagation:

```mn
fn process(s: String) -> Result<Int, String>:
    let n = parse_int(s)?    // returns Err early if parse fails
    return Ok(n * 2)
```

When `?` is applied to a `Result`, it unwraps `Ok(v)` for the expression's value or returns `Err(e)` from the enclosing function. The enclosing function must return a compatible `Result` type.

### 3.10 Agent Types

Agents have typed input and output channels that form their public interface.

```mn
agent Counter:
    input increment: Int
    output count: Int

    let mut state: Int = 0

    fn handle(increment: Int) -> Int:
        self.state += increment
        return self.state
```

When you `spawn` an agent, the returned handle exposes the input and output channels with their declared types. See section 9 (Agent Model) for full semantics.

### 3.11 Tensor Types

> **Status:** Stable on LLVM backend, in both the Python bootstrap
> and the self-hosted emitter (parity closed v5.6.0–v5.6.3, Sh.6).
> Tensor literals (v4.42.0; self-hosted v5.6.0), multi-dimensional
> indexing with bounds checking (v4.43.0; self-hosted v5.6.1),
> NumPy-style broadcasting (v4.44.0; self-hosted v5.6.2),
> reductions and slicing (v4.45.0; self-hosted v5.6.3).
> Drop-glue ownership tracking for tensor allocations
> (`emit_track_tensor`) closed v5.6.4 (Rt.06). All 5 tensor
> goldens (49/50/51/52/53) compile through `mnc-stage1` and
> produce byte-identical output to the Python bootstrap.
> GPU-accelerated when CUDA/Vulkan available; CPU fallback
> otherwise.

Tensors have their element type and shape verified at compile time. Tensor literals use the `Tensor<Type>[elements]` syntax with nested brackets for multi-dimensional data:

<!-- pseudo -->
```mn
let v: Tensor<Float>[3] = Tensor<Float>[1.0, 2.0, 3.0]           // 1D vector
let m: Tensor<Float>[2, 3] = Tensor<Float>[[1.0, 2.0, 3.0],      // 2D matrix
                                            [4.0, 5.0, 6.0]]
let t: Tensor<Int>[2, 2, 2] = Tensor<Int>[[[1, 2], [3, 4]],      // 3D tensor
                                           [[5, 6], [7, 8]]]
```

The parser infers the shape from nesting depth and per-level element counts. Jagged arrays (sibling sub-arrays with different lengths) are rejected at parse time with a diagnostic message. Elements must be scalars — nested tensor composition is not supported.

Tensor elements are accessed via multi-dimensional indexing (v4.43.0):

```mn
let m = Tensor<Float>[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
let x: Float = m[1, 2]    // 6.0 — row 1, column 2
m[0, 0] = 99.0            // write element

let v = Tensor<Int>[10, 20, 30]
let y: Int = v[1]          // 20 — single index for 1-D
```

The number of indices must equal the tensor's rank; under-rank and over-rank indexing are compile errors. Bounds are checked at runtime — out-of-bounds access aborts with a diagnostic message showing the offending index and tensor shape.

Shape mismatches are compile-time errors:

```mn
let a: Tensor<Float>[3] = [1.0, 2.0, 3.0]
let b: Tensor<Float>[4] = [1.0, 2.0, 3.0, 4.0]
let c = a + b   // COMPILE ERROR: shape mismatch [3] vs [4]
```

Binary operations follow NumPy-style broadcasting rules (v4.44.0). Dimensions are compared right-to-left; a dimension pair is compatible if both are equal or one is 1. Shorter shapes are left-padded with 1s:

```mn
let a = Tensor<Float>[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]   // [2, 3]
let b = Tensor<Float>[10.0, 20.0, 30.0]                      // [3]
let c = a + b       // Broadcast: [2, 3] + [3] -> [2, 3]

let d = a * 2.0     // Scalar broadcast: [2, 3] * scalar -> [2, 3]
```

Incompatible shapes produce a compile-time error with the offending dimension:

```mn
let x = Tensor<Float>[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]   // [2, 3]
let y = Tensor<Float>[[1.0, 2.0], [3.0, 4.0]]                // [2, 2]
let z = x + y   // COMPILE ERROR: shapes [2, 3] and [2, 2] are not
                 //   broadcast-compatible; dimension 1 differs: 3 vs 2
```

Matrix multiplication verifies dimensional compatibility:

<!-- pseudo -->
```mn
let a: Tensor<Float>[2, 3] = ...
let b: Tensor<Float>[3, 4] = ...
let c = a @ b   // Result: Tensor<Float>[2, 4] -- inner dimensions must match
```

Tensors support global reduction methods (v4.45.0):

```mn
let t = Tensor<Float>[1.0, 4.0, 2.0, 5.0, 3.0]
let s = t.sum()      // 15.0
let m = t.mean()     // 3.0
let hi = t.max()     // 5.0
let lo = t.min()     // 1.0
let imax = t.argmax()  // 3 (index of max element)
let imin = t.argmin()  // 0 (index of min element)
```

Tensor slicing extracts sub-tensors using range (`N..M`) and wildcard (`_`) syntax (v4.45.0). Slicing returns a copy:

```mn
let v = Tensor<Float>[10.0, 20.0, 30.0, 40.0, 50.0]
let s = v[1..3]   // Tensor<Float>[20.0, 30.0]

let m = Tensor<Float>[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]
let rows = m[0..2, _]   // First two rows, all columns -> [2, 3]
```

### 3.12 Type Aliases

```mn
type Name = String
type Matrix = Tensor<Float>[3, 3]
type Callback = fn(Int) -> Bool
```

Type aliases are transparent -- the alias name and the underlying type are interchangeable.

### 3.13 Function Types

Function types describe the signature of a callable value (function pointer or closure):

```mn
type Predicate = fn(Int) -> Bool
type Mapper = fn(String) -> String

fn apply(f: fn(Int) -> Int, x: Int) -> Int:
    return f(x)
```

---

## 4. Control Flow

### 4.0 Block Syntax

Mapanare accepts colon-style as **canonical** (since v5.19.0).
Brace-style is **soft-deprecated**: it parses but emits a
warning at parse time, and `mnc fmt` (no flag) auto-migrates
`{}` → `:` per file. Hard removal is scheduled for **v6.0**.
Both styles still produce identical AST and identical IR until
hard removal.

**Colon style** (canonical, since v5.14.0; default since v5.19.0):

```mn
fn factorial(n: Int) -> Int:
    if n <= 1:
        return 1
    else:
        return n * factorial(n - 1)
```

Rules for colon style:

- A line ending with `:` opens a block; the block extends across
  every following line at deeper indentation.
- Indentation is **4 spaces per level**. Tabs in indent are
  converted to 4 spaces by the formatter.
- Empty bodies require the `pass` keyword:
  ```mn
  fn empty():
      pass
  ```
- **Single-line colon blocks (since v5.48.0):** a statement-block
  opener followed by `: <body>` on the same line is accepted as
  long as `<body>` is a single statement. Supported heads: `fn`,
  `if`, `si`, `while`, `mien`, `for`, `cada`; with optional
  `pub`/`async`/`extern` modifier prefixes; plus continuations
  `else`, `sino`, `else if`, `sino si`. Examples:
  <!-- pseudo -->
  ```mn
  fn main(): print("hi")
  if total_size <= 16: return false
  si total_size <= 16: da false
  while ready(): break
  for x in xs: print(x)
  else: return fallback()
  sino: da fallback()
  ```
  Comma-body openers (`struct`, `enum`, `match`, `tipo`, `modo`,
  `way`) and block-only openers (`trait`, `impl`, `agent`) are
  excluded — their bodies need multi-line grammar.
- A single-line `if x: stmt` followed by an `else` continuation on
  a *separate* line does **not** chain — the brace stream emits
  the single-line as a fully-closed inline block. If the user
  wants a chain, they use multi-line on both branches. This
  matches the guard-clause / early-return pattern that dominates
  the audit at v5.48.0.
- **Match-arm statement shorthand (since v5.48.0):** match arms
  may use a bare statement keyword after `=>` instead of a brace
  block. Supported keywords: `return`, `da`, `break`, `sal`,
  `continue`, `sigue`, `pass`. Examples:
  ```mn
  match e:
      IntLit(n) => return n
      FloatLit(f) => da f
      _ => return 0
  ```
  Multi-statement bodies (`Pat => { let x = 1; return x }`) have
  no shorthand in v5.48.0 — keep them in brace form or expand to
  a multi-line colon arm body.

**Brace style** (legacy, soft-deprecated since v5.19.0; hard
removal at v6.0):

<!-- preserve-brace -->
```mn
fn factorial(n: Int) -> Int {
    if n <= 1 {
        return 1
    } else {
        return n * factorial(n - 1)
    }
}
```

Brace-syntax sources parse but the parser emits one warning
per file:

```
warning: <file>: uses deprecated {}-block syntax (N occurrences).
Run `mnc fmt <file>` to migrate. Hard removal in v6.0.
```

Set `MAPANARE_NO_BRACE_WARNING=1` to suppress the warning
(useful in CI scripts that already track the migration). Use
`mnc fmt --keep-braces` to preserve braces when running the
formatter. The default `mnc fmt <file>` auto-migrates to colon
style. Example invocations:

```bash
# Auto-migrate brace style to colon style (recommended):
mnc fmt src/main.mn

# Apply canonical formatting while keeping brace syntax (soak-window
# concession — useful for codebases that prefer to migrate later):
mnc fmt --keep-braces src/main.mn
```

As of v5.14.1, both compilers — the Python bootstrap and the native
`mnc-stage1` — fully support both syntaxes. Source is preprocessed
into brace form before tokenization on both sides; brace-only
sources hit a fast path with negligible overhead. The
`tests/bootstrap/test_indent_preprocessor.py` cross-bootstrap test
asserts byte-identical output between
`mapanare.parser._indent_to_braces` (Python) and
`runtime/native/mapanare_core.c::__mn_indent_to_braces` (C) on every
parseable golden. Mixing brace and colon in one source file is also
legal at parse time — only the colon-introduced blocks get rewritten.

### 4.1 If / Else

`if` is an expression — it evaluates to a value when both branches are present.

```mn
if condition:
    // then branch
else:
    // else branch
```

Chained conditions use `else if`:

```mn
if x > 10:
    print("big")
else if x > 0:
    print("small")
else:
    print("non-positive")
```

The condition must be of type `Bool`.

### 4.2 For Loop

Iterates over a range or iterable:

```mn
for i in 0..10:
    print("${i}")

for item in items:
    process(item)
```

The loop variable is immutable within the body. The iterable can be a `Range`, `List<T>`, `Stream<T>`, or `Map<K, V>` (iterates over entries).

For pure value-collection loops, prefer a comprehension:

```mn
let doubled: List<Int> = [x * 2 for x in xs]
let positive: List<Int> = [x for x in xs if x > 0]
let lookup:   Map<Int, Int> = #{ k: k * k for k in 0..10 }
```

### 4.3 While Loop

Loops while a condition is true:

```mn
fn main():
    let mut count = 0
    while count < 10:
        print("${count}")
        count += 1
```

The condition must be of type `Bool`. Evaluated before each iteration.

### 4.3.1 Conditional Binding (since v5.20.0)

Three refutable-binding forms make working with `Option`, `Result`,
and other tagged variants more concise than full `match`
expressions.

#### `if let`

`if let <pattern> = <scrutinee> { ... } [else { ... }]` runs the
then-block iff `scrutinee` matches `pattern`, binding any pattern
variables in the then-block scope. The optional else-block runs
when the pattern does not match.

```mn
if let Some(x) = opt:
    use(x)
else:
    fallback()
```

Equivalent to:

```mn
match opt:
    Some(x) => use(x),
    _       => fallback()
```

#### `while let`

`while let <pattern> = <scrutinee> { body }` re-evaluates
`scrutinee` each iteration; loops as long as the pattern matches,
exits otherwise.

```mn
while let Some(x) = pop():
    process(x)
```

Equivalent to:

```mn
while true:
    match pop():
        Some(x) => process(x),
        _       => break
```

#### `let else`

`let <pattern> = <scrutinee> else { ... }` is a refutable binding
where the else-block runs (and **must diverge**) when the pattern
fails. Pattern variables are bound for the rest of the surrounding
scope.

```mn
fn parse_pos(s: String) -> Result<Int, String>:
    let Some(n) = parse_int(s) else:
        return Err("not int")
    if n < 0:
        return Err("negative")
    return Ok(n)
```

The else block must end with a divergent statement (`return`,
`break`, `continue`, `panic(...)`, or a nested form where every
branch diverges). The function's implicit return at the tail does
**not** satisfy the divergence requirement — the else block must
itself end with an explicit divergent form. The compiler emits an
error if the else block can fall through.

In v5.20.0, `let else` patterns are restricted to constructor
patterns with 0 or 1 args (single identifier or wildcard) and
top-level wildcard patterns. Multi-binding patterns are deferred
to a future release.

### 4.4 Break

`break` exits the innermost `for` or `while` loop immediately:

```mn
for i in 0..100:
    if i > 10:
        break
```

### 4.5 Return

`return` exits the current function with a value:

```mn
fn double(x: Int) -> Int:
    return x * 2
```

`return` without a value returns `Void`. If omitted, the last expression in the function body is the implicit return value:

```mn
fn double(x: Int) -> Int:
    x * 2

// Or as a one-liner (function-init form, v5.15.0):
fn triple(x: Int) -> Int = x * 3
```

A function that declares a return type must give a value on every path. The
body has to end in a value, a `return`, a call to `panic`, a `while true` loop
with no `break`, or an `if`/`match` whose every branch does one of these.
Otherwise the compiler reports "'name' can end without returning a value of
type T". Each `return` must give a value of the declared type.

Assigning an element of a list parameter (`xs[i] = v`), or of a list reached
through one, changes the caller's list. A copy the caller made earlier with
`let` keeps its old elements. Growing the list (`push`), setting a field of a
struct parameter, or assigning a new value to a parameter changes only the
function's copy, and later writes through that parameter go to the copy.
When the same list is passed for two parameters, writes through one are not
seen through the other; do not rely on which of them reaches the caller.

The Python compiler follows the same rule in its LLVM, C and WebAssembly
backends, with and without optimization.

### 4.6 Match Expression

Pattern matching dispatches on the structure of a value. See section 5 (Pattern Matching) for full details.

<!-- pseudo -->
```mn
match value:
    Some(x) => print("got ${x}")
    None    => print("nothing")
```

### 4.7 Assert Statement

`assert` is a built-in statement that evaluates a boolean expression and aborts with an error if the result is `false`.

```mn
assert x > 0
assert len(items) == expected_count
assert result == 42, "Expected 42"
```

The optional second argument is an error message expression (typically a string). The compiler emits `assert` as an `Assert` MIR instruction, handled natively by both backends.

---

## 5. Pattern Matching

### 5.1 Syntax

<!-- pseudo -->
```mn
match expr:
    pattern1 => expr_or_block
    pattern2 => expr_or_block
    ...
```

Match arms are separated by commas. Each arm consists of a pattern, `=>`, and either an expression or a block.

**Statement shorthand (since v5.48.0):** an arm may use a bare
statement keyword after `=>` instead of wrapping it in a brace
block. Supported keywords: `return`, `da`, `break`, `sal`,
`continue`, `sigue`, `pass`. The shorthand is AST-equivalent to
the brace form because the preprocessor wraps the body in `{ ... }`
before parsing.

```mn
match err:
    BadUrl(s) => return -1
    Timeout(s) => da -2
    _ => break
```

Multi-statement bodies (`Pat => { let x = 1; return x }`) have no
shorthand in v5.48.0 — keep them in brace form or expand to a
multi-line colon arm body. Expression arms (`Pat => k = 1`,
`Pat => some_func()`) continue to parse through the existing
expression-arm path.

### 5.2 Pattern Kinds

| Pattern | Syntax | Matches |
|---|---|---|
| **Constructor** | `Name(p1, p2, ...)` | Enum variant with the given name, binding inner values to sub-patterns. |
| **Literal** | `42`, `3.14`, `"hello"`, `true`, `false` | Exact value match for integers, floats, strings, and booleans. |
| **Identifier** | `x` | Matches anything, binding the value to the name `x`. |
| **Wildcard** | `_` | Matches anything, discarding the value. |

### 5.3 Destructuring

Enum variants are destructured by their constructor pattern:

<!-- pseudo -->
```mn
enum Expr:
    Num(Int)
    Add(Int, Int)

match expr:
    Num(n)    => print("number: ${n}")
    Add(a, b) => print("sum: ${a + b}")
```

Nested destructuring is supported:

<!-- pseudo -->
```mn
match result:
    Ok(Some(v)) => print("got ${v}")
    Ok(None)    => print("ok but empty")
    Err(e)      => print("error: ${e}")
```

### 5.4 Exhaustiveness

The compiler checks that match expressions are exhaustive:

- For enum types, every variant must have a matching arm, OR a wildcard `_` arm must be present.
- For `Option<T>`, both `Some(...)` and `None` must be handled.
- For `Result<T, E>`, both `Ok(...)` and `Err(...)` must be handled.
- For `Bool`, both `true` and `false` must be handled, or a wildcard must be present.

A missing arm is a compile-time error.

### 5.5 Match Guards

A match arm can have an optional `if` guard between the pattern and `=>`:

<!-- pseudo -->
```mn
match n:
    x if x < 0 => "negative"
    0 => "zero"
    x if x > 0 => "positive"
    _ => "unreachable"
```

The guard expression must evaluate to `Bool`. If the guard is `false`, the match falls through to the next arm. Guards can reference names bound by the pattern (e.g., `Some(x) if x > 0`).

Guards do not affect exhaustiveness checking: a guarded arm's pattern counts toward coverage regardless of the guard's truth value.

### 5.6 Or-Patterns

A pattern can be a disjunction of alternatives separated by `|`:

<!-- pseudo -->
```mn
match token:
    Plus | Minus => "additive"
    Star | Slash | Mod => "multiplicative"
    Eof => "end"
    _ => "other"
```

All alternatives in an or-pattern must bind the same set of variable names. (The current implementation checks name-set equality only; type compatibility across alternatives is not yet enforced.) An or-pattern expands coverage: `A | B` covers both `A` and `B`.

Or-patterns can be combined with guards: `A | B if cond => body`. The guard applies to the whole arm (all alternatives), not to individual alternatives.

> **v5.7.0 (B closure).** The Python bootstrap's
> `_is_enum_variant_name` originally treated built-in `None` /
> `Some` / `Ok` / `Err` as fresh binding names rather than enum
> variants when checking or-pattern binding-set equality. The fix
> short-circuits these names to enum-variant resolution and
> resolves `Identifier("None")` to `Option` in both `_infer_expr`
> and `_lower_identifier`. This closes the last bootstrap gap
> for or-patterns over built-in variants and was the second of
> two v5.7.0 fixes that delivered the first 66/66 golden run
> in project history.

### 5.7 Match as Expression

When all arms produce a value, `match` is an expression:

<!-- pseudo -->
```mn
let name = match status {
    Ok(v) => v.name,
    Err(_) => "unknown",
}
```

### 5.8 The `?` Operator (Error Propagation)

The `?` operator propagates errors from `Result<T, E>` and unwraps `Option<T>`:

<!-- pseudo -->
```mn
fn parse_config(path: String) -> Result<Config, String>:
    let text = read_file(path)?
    let config = parse(text)?
    return Ok(config)
```

When applied to a `Result`, `?` returns the `Ok` value or early-returns the `Err`. When applied to an `Option`, `?` returns the `Some` value or early-returns `None`. The enclosing function must return a compatible `Result` or `Option` type.

---

## 6. Functions

### 6.1 Function Definition

```mn
fn name(param1: Type1, param2: Type2) -> ReturnType:
    // body
```

Functions can be marked `pub` for visibility outside the module:

```mn
pub fn add(a: Int, b: Int) -> Int:
    return a + b
```

#### One-liner sugar (v5.15.0 Te.2.D)

When the entire body is a single expression, the brace block can be
elided in favour of `= expr`:

```mn
fn double(x: Int) -> Int = x * 2
fn id<T>(y: T) -> T = y
pub fn pi() -> Float = 3.14159
```

`fn name(args) [-> RetType] = expr` is exactly equivalent to
`fn name(args) [-> RetType] { return expr }`. The block-form
last-expression-as-result rule (§4.5) is unrelated and continues to
work as before.

### 6.2 Generic Functions

```mn
fn identity<T>(x: T) -> T:
    return x

let a = identity(42)       // T = Int
let b = identity("hello")  // T = String
```

### 6.3 Closures and Lambdas

Lambda expressions create anonymous functions:

```mn
let double = (x) => x * 2
let add = (a, b) => a + b
```

Multi-parameter lambdas use tuple syntax on the left of `=>`:

```mn
let sum = (a, b) => a + b
```

#### Terse pipe-bar syntax (v5.15.0 Te.2.F)

The `|x| body` form is the canonical short syntax for lambdas:

```mn
let double = |x| x * 2
let add = |a, b| a + b
let answer = || 42
```

Single-arg, multi-arg, and zero-arg variants all use the pipe-bar
form — there is no bare-name shorthand (`x => body` style is
deliberately not introduced). The terse form lowers to the same
`LambdaExpr` AST node as `(x) => body` and is IR-equivalent modulo
SSA naming.

Note: Lambda parameter types are inferred from context. Type annotations on lambda parameters are not supported in the grammar — use a named function if explicit types are needed.

#### Capture Semantics

Closures capture variables from the enclosing scope:

<!-- pseudo -->
```mn
let offset = 10
let add_offset = (x) => x + offset
print(str(add_offset(5)))  // prints 15
```

**Implementation:** Closures with free variables are compiled as a pair: `{function_pointer, environment_struct_pointer}`. The environment struct contains the captured variables. Variables are captured by value (copy).

Closures without free variables are compiled as plain function pointers with no environment overhead.

#### Closure-Typed Parameters

Functions can accept closures (and named functions) as parameters
using function-type annotations:

```mn
fn apply(f: fn(Int) -> Int, x: Int) -> Int:
    return f(x)

let double = (x) => x * 2
let result = apply(double, 5)   // 10
```

> **v5.7.0 (Sh.7 closure).** Closure-typed function parameters
> are now supported in the self-hosted emitter, closing the
> final parity gap with the Python bootstrap. Four self-hosted
> changes shipped in v5.7.0:
>
> 1. `parser.mn`'s `FAT_ARROW` handler extracts multi-parameter
>    lambdas from `(a, b) => ...` syntax (was: only single
>    `Ident` left-hand side).
> 2. `lower.mn::lower_call_by_name` routes calls through fn-typed
>    locals via an indirect-call SSA name — when a callee
>    resolves to a function-typed binding, the lowerer emits
>    `Load` + `Call(dest, "%loaded_val", args)` rather than a
>    direct `@callee` reference.
> 3. `emit_llvm_ir.mn::emit_call_ir` / `emit_call_void`
>    recognise `%`-prefixed callees and emit `call <ret> %fn(...)`
>    without the `@` prefix.
> 4. `mir_opt.mn`'s `clone_instr_for_inline` and
>    `replace_uses_in_instr` rename `Call.fn_name` when it is
>    an SSA value (closes the inliner's dangling-reference
>    issue when fn-typed locals are inlined).

### 6.4 Decorators

Decorators are compile-time annotations applied to definitions:

```mn
@test
fn test_addition():
    assert 1 + 1 == 2

@supervised("one_for_one")
agent Worker:
    // ...
```

Built-in decorators:
- `@test` — marks a function as a test case. Run with
  `mapanare test <file.mn>` (Python bootstrap) or
  `mnc test <file.mn>` (native). Each `@test` function executes in
  its own subprocess so an `assert` failure surfaces as a single
  test FAIL instead of taking down the whole suite. Optional
  message form `assert COND, "msg"` is printed on failure. Stable
  since v5.13.1; CI smoke test at
  `tests/test_at_test_runtime.py` guards both runners against
  regression.
- `@supervised(strategy)` — configures agent restart policy.
- `@restart(policy, max, window)` — detailed restart configuration.
- `@allow(permission)` — security permission annotation.
- `@requires(condition)` constrains admissible inputs to a proved function.
- `@ensures(condition)` states a property of those inputs and the returned
  value, bound to `result`.

#### Function contracts

In v5.56.0, `prove` and `tool register` enforce these contracts explicitly.
Ordinary `check`, `run` and `build` commands leave them unchecked. The
native driver delegates proof commands to the Python companion.

Each supported function must have at least one postcondition. All conditions
are Boolean. Multiple requirements are conjoined and must be satisfiable.
For every admissible input, each reachable return must satisfy every
postcondition, every reached assertion must hold, and no reachable path may
fall through without returning. Specifications use mathematical integers.
Body arithmetic must fit in signed 64 bits at every step.

The [verified tools guide](guides/verified-tools.md) defines the accepted
expressions, resource limits and meaning of each proof outcome.

---

## 7. Trait System

### 7.1 Trait Declaration

A trait defines a set of method signatures that types can implement:

```mn
trait Display:
    fn to_string(self) -> String

trait Eq:
    fn eq(self, other: Self) -> Bool
```

Trait methods declare their signatures without bodies. The `self` parameter indicates the method receiver.

### 7.2 Trait Implementation

Types implement traits via `impl Trait for Type` blocks:

```mn
impl Display for Point:
    fn to_string(self) -> String:
        return "(${self.x}, ${self.y})"

impl Eq for Point:
    fn eq(self, other: Point) -> Bool:
        return self.x == other.x && self.y == other.y
```

The compiler verifies that all trait methods are implemented. Missing or extra methods are compile-time errors.

### 7.3 Builtin Traits

| Trait | Method | Signature | Description |
|---|---|---|---|
| `Display` | `to_string` | `(self) -> String` | Convert to human-readable string. |
| `Eq` | `eq` | `(self, other: Self) -> Bool` | Structural equality. |
| `Ord` | `cmp` | `(self, other: Self) -> Int` | Ordering comparison. Returns -1, 0, or 1. |
| `Hash` | `hash` | `(self) -> Int` | Hash value for use in maps/sets. |

### 7.4 Trait Bounds on Generics

Generic type parameters can be constrained with trait bounds:

```mn
fn print_value<T: Display>(x: T):
    print(x.to_string())
```

The bound `T: Display` means `T` must implement the `Display` trait.

**Worked example.** Define a trait, implement it for one type, then
write a generic function that operates on any type bound by that trait:

```mn
struct Score:
    n: Int

trait Comparable:
    fn compare(self, other: Self) -> Int

impl Comparable for Score:
    fn compare(self, other: Score) -> Int:
        return self.n - other.n

fn min<T: Comparable>(a: T, b: T) -> T:
    if a.compare(b) < 0:
        return a
    return b
```

Calling `min(Score { n: 3 }, Score { n: 7 })` monomorphizes to a
specialized `min<Score>` (see §13.4) and returns the lower-scored
value. Adding `impl Comparable for <other-type>` would let the same
`min` function work on that type without further changes — the trait
bound is the only contract `min` relies on. A complete runnable
version of this example lives at `examples/struct_ergo/generic_trait.mn`.

---

## 8. Module System

### 8.1 File-Based Modules

Each `.mn` file is a module. The module name is derived from the file path relative to the project root.

### 8.2 Imports

```mn
import encoding::json
import net::http {get, post}
import crypto
```

Import syntax:
- `import path::to::module` — imports the module, access via `module::item`.
- `import path::to::module {item1, item2}` — imports specific items into the local scope.
- Module paths use `::` as the separator.

### 8.3 Visibility

Definitions are private by default. The `pub` keyword makes a definition visible to other modules:

```mn
pub fn public_function() -> Int { return 42 }
fn private_function() -> Int { return 0 }

pub struct PublicStruct { field: Int }
```

### 8.4 Exports

The `export` keyword re-exports definitions:

```mn
export fn helper() -> Int { return 1 }
export name1, name2
```

### 8.5 Self-References

Within a multi-module compilation, `self::` refers to the current module:

```mn
import self::lexer
import self::parser
```

### 8.6 Circular Dependencies

The compiler detects circular imports and reports an error. Circular dependencies between modules are not allowed.

---

## 9. Agent Model

### 9.1 Overview

**Native support in 5.55.0.** Both LLVM compilers run local, stateless
workers with one input, one output and a matching `fn handle(x: T) -> U`.
Use `Int`, `Bool`, `Float` or `String` for portable messages. Bind
`spawn Name()` with `let` and use the handle within that function. The
worker processes messages in order. Each send copies the input, and
each `sync` consumes one reply. A worker permits up to 256 outstanding
requests. Sending beyond that limit or syncing without a pending request
is a runtime error. The creating function closes its workers on return
and discards unread messages. Receive all required replies before returning.

The following sections describe the wider language model. Stateful workers,
multiple channels, lifecycle hooks and supervision are outside this compiler
subset.

Agents are the fundamental concurrency primitive in Mapanare. They are concurrent actors that encapsulate state, communicate exclusively through typed message channels, and run independently of each other. There is no shared mutable state between agents.

### 9.2 Definition

```mn
agent MyAgent:
    input request: RequestType
    output response: ResponseType

    // Private state
    let mut counter: Int = 0

    // Handler: called when input is received
    fn handle(request: RequestType) -> ResponseType:
        self.counter += 1
        // process and return

    // Lifecycle hooks (optional)
    fn on_init() { }
    fn on_stop() { }
```

Agent members:
- `input name: Type` — declares a typed input channel.
- `output name: Type` — declares a typed output channel.
- `let [mut] name = expr` — declares internal state.
- `fn name(...) { ... }` — defines methods. The `handle` method processes incoming messages.

### 9.3 Spawning and Communication

```mn
let a = spawn MyAgent()           // create and start agent
a.request <- some_value            // send input
let result = sync a.response       // receive output (blocking)
```

- `spawn Name()` starts the agent on a thread of its own. Its state is set up
  and `on_init()` runs before it handles a message.
- `a.port <- value` puts a message on the agent's queue. The queue holds 256
  messages (64 on mobile targets); when it is full the sender waits for room.
  Sending to an agent that has stopped ends the program with an error.
- `a.port.try_send(value)` queues the message if there is room and returns
  `true`; it returns `false` when the queue is full or the agent has stopped.
- `sync a.output` waits for the agent's next reply. Replies come back in the
  order the messages were sent. Waiting on an agent that has stopped and has
  no replies left ends the program with an error.
- `a.output.recv_timeout(ms)` waits up to `ms` milliseconds and returns an
  `Option`: `None` on a timeout, or once the agent has stopped with no
  replies left.
- `a.stop()` stops the agent: it finishes the message in progress, drops the
  messages still queued, runs `on_stop()`, and ends. Replies it already
  produced can still be taken. `stop()` waits for the agent's thread.
- When the last reference to an agent goes away, the program waits for the
  agent to handle the messages already queued, then the agent stops.

### 9.4 Lifecycle

An agent is *running* from `spawn` until it stops, either through `stop()`
or because the last reference to it went away. `on_init()` runs when it
starts and `on_stop()` after its last message. Pausing an agent is not
implemented.

### 9.5 Typed Channels

Agent channels are typed. A message must have the type its input declares,
and a reply has the type of the output. Each agent has one bounded queue for
its inputs.

### 9.6 Backpressure

A full queue makes `<-` wait, and `try_send` lets the sender decide what to
do instead. `recv_timeout` bounds how long a receiver waits. Dropping
messages by policy is not implemented.

### 9.7 Supervision

> **Note:** Restart policies on `spawn` are planned and not implemented by
> either compiler. `stdlib/agent/supervisor.mn` provides supervision trees as
> a library (v5.42.0).

<!-- pseudo -->
```mn
let worker = spawn MyAgent() @restart("always", 3, 60)
```

| Policy | Behavior |
|---|---|
| `always` | Restart the agent on any failure, up to `max` times within `window` seconds. |
| `never` | Let the agent stay stopped on failure. |
| `transient` | Restart only on unexpected failures (not on normal exit). |

### 9.8 The Python Compiler's Subset

The native compiler (`mnc`) implements this whole section. The Python
compiler runs agents with one input, at most one output, no state, and a
single `handle` method that takes the message (no `self`). Messages and
replies must be `Int`, `Float`, `Bool` or `String`, and an agent supports
`<-`, `sync` and `stop()`. Anything else is refused with an error that ends
in "is not supported by the Python compiler; build with mnc".

---

## 10. Signal Model

### 10.1 Overview

**Native support in 5.55.0.** Both LLVM compilers support local `Int`,
`Float` and `Bool` sources and computed signals. A computation may use
scalar literals, operations and reads of other signals. You can update a
source through a local alias. The self-hosted compiler requires creation
outside loops in a function returning a scalar or nothing. You can read
and update those signals inside a loop. Keep handles within that function
so the runtime can release dependents before their sources on return.

Signals are reactive primitives that hold a value and automatically propagate changes to dependents. They enable declarative, reactive dataflow without manual event wiring.

### 10.2 Declaration

```mn
fn main():
    // Mutable signal: can be set directly
    let mut count = signal(0)

    // Computed signal: derived from other signals, read-only
    let doubled = signal { count.value * 2 }

    // Updating a signal
    count.value = 5
    print(doubled.value)   // prints 10
```

`signal(expr)` creates a mutable signal with an initial value. `signal { expr }` creates a computed signal that re-evaluates when its dependencies change.

### 10.3 Dependency Tracking

The compiler tracks which signals are read during the evaluation of a computed signal. When any dependency changes, the computed signal is marked dirty and recomputed on next access (lazy) or immediately (eager, configurable).

```mn
fn main():
    let mut a = signal(1)
    let mut b = signal(2)
    let sum = signal { a.value + b.value }

    a.value = 10
    print(sum.value)   // prints 12
```

### 10.4 Subscribers

Signals support subscriptions for side effects on change:

<!-- pseudo -->
```mn
let mut temperature = signal(20.0)

// Subscribe to changes
temperature.subscribe((t) => {
    print("Temperature changed to ${t}")
})
```

### 10.5 Batched Updates

> **Note:** The `batch` block syntax is not yet implemented in the compiler. Signal batching is handled automatically by the runtime (see `mn_signal_batch_begin`/`mn_signal_batch_end` in the C runtime). This section describes the planned language-level syntax.

Multiple signal updates within a `batch` block are coalesced into a single recomputation pass, avoiding intermediate recalculations:

<!-- pseudo -->
```mn
batch {
    x.value = 10
    y.value = 20
    z.value = 30
}
// Dependents recompute once, not three times
```

### 10.6 Propagation Order

Signal updates propagate in topological order of the dependency graph. If signal A depends on signals B and C, A is recomputed only after both B and C have been updated.

---

## 11. Stream Model

### 11.1 Overview

A stream is a lazy, finite sequence: a source and a chain of operations that
run only when something consumes the stream.

### 11.2 Declaration and Usage

```mn
fn main():
    let numbers: List<Int> = [1, 2, 3, 4, 5, 6]
    let s = stream(numbers).filter((n) => n % 2 == 0).map((n) => n * n)
    for value in s:
        print(str(value))
    let total = stream(numbers).fold(0, (acc, n) => acc + n)
    print(str(total))
```

`stream(x)` and `Stream::from(x)` make a stream from a `List`, a `Map` (its
keys) or a range.

### 11.3 Stream Operators

| Operator | Description |
|---|---|
| `map(fn)` | Transform each element. |
| `filter(fn)` | Keep elements for which `fn` returns `true`. |
| `take(n)` | Stop after the first `n` elements. |
| `skip(n)` | Skip the first `n` elements. |
| `collect()` | Consume the stream into a `List`. |
| `fold(init, fn)` | Consume the stream into one value. |
| `for_each(fn)` | Consume the stream, calling `fn` on each element. |

A `for` loop also consumes a stream. Elements are pulled one at a time, so a
chain does no more work than its consumer needs: `take(2)` after `filter`
stops calling the filter once two elements have passed.

`flat_map`, `chunk`, `zip`, `merge`, `scan`, `distinct`, `throttle` and
`debounce` are planned.

### 11.4 Evaluation

In the native compiler a stream is a recipe. The source, the functions and
the counts are evaluated once, where the stream is written; each time the
stream is consumed, the chain runs again from the start and reads the source
as it is then. A stream cannot leave the function that builds it.

Streams are pulled by their consumer, so there is no backpressure to
configure. Buffering strategies are planned for asynchronous sources.

### 11.5 Compilation

The native compiler compiles a whole chain into one loop, with no stream
object at run time. The Python compiler links the stages through the
runtime's stream engine. Neither changes the order in which elements reach
the functions.

### 11.6 The Python Compiler's Subset

The Python compiler supports streams of `Int`, `Float` or `Bool` made from a
list, with functions that are named or are lambdas that capture nothing. A
stream there is single-pass: it is used once, in the loop it was made in, and
it cannot be stored, passed to a function, returned or chosen by an `if` or
`match`. A stream of a list variable that may change (`let mut`, or part of
one) must be consumed in the statement that makes it. The Python compiler
also accepts pipe forms such as `xs |> stream() |> filter(f) |> collect`,
which the native compiler does not. Anything else is refused with an error
that ends in "is not supported by the Python compiler; build with mnc".

---

## 12. Pipe Definitions

> **Note:** Neither compiler can spawn a pipe yet. A pipe definition
> compiles, but `spawn` on a pipe is an error. The example shows the
> planned use.

Named pipelines compose agents into data-processing graphs:

<!-- pseudo -->
```mn
agent Tokenizer:
    input text: String
    output tokens: List<String>

    fn handle(text: String) -> List<String>:
        return text.split(" ")

agent Classifier:
    input tokens: List<String>
    output label: String

    fn handle(tokens: List<String>) -> String:
        if len(tokens) > 10:
            return "long"
        return "short"

pipe ClassifyText {
    Tokenizer |> Classifier
}

let pipeline = spawn ClassifyText()
pipeline.text <- "Mapanare is an AI-native programming language"
let label = sync pipeline.label
print(label)
```

The pipe chain connects the output of one agent to the input of the next. The pipeline itself is spawned and used like a single agent — input goes to the first agent; output comes from the last.

---

## 13. Generics

### 13.1 Declaration

Functions, structs, enums, and agents can be parameterized over types using angle-bracket syntax:

```mn
fn identity<T>(x: T) -> T:
    return x

struct Pair<A, B>:
    first: A
    second: B

enum Either<A, B>:
    Left(A)
    Right(B)
```

### 13.2 Type Parameter Constraints

Type parameters can have trait bounds:

```mn
fn max<T: Ord>(a: T, b: T) -> T:
    if a.cmp(b) > 0:
        return a
    return b
```

### 13.3 Instantiation

Generic types are instantiated either by inference or explicitly:

```mn
// Inferred: T = Int from argument type
let x = identity(42)

// Explicit via turbofish syntax
let y = identity::<String>("hello")
let data = decode::<MyStruct>(json_string)
```

The turbofish syntax `name::<Type>(args)` explicitly provides type arguments at a call site. It is required when the compiler cannot infer the type parameter from the arguments alone.

### 13.4 Monomorphization

In the LLVM backend, generics are monomorphized at compile time. Each unique instantiation of a generic function or type generates a specialized version. There is no runtime polymorphism for generics.

---

## 14. Builtin Functions

The following functions are available without import:

| Function | Signature | Description |
|---|---|---|
| `print(value)` | `(Any) -> Void` | Print a value to stdout with a trailing newline. |
| `println(value)` | `(Any) -> Void` | **Deprecated.** Alias for `print`. Use `print` instead. |
| `len(collection)` | `(List<T> \| String \| Map<K,V>) -> Int` | Return the number of elements or characters. |
| `str(value)` | `(Any) -> String` | Convert a value to its string representation. |
| `toString(value)` | `(Any) -> String` | Alias for `str()`. |
| `int(value)` | `(Float \| String) -> Int` | Convert to integer. |
| `float(value)` | `(Int \| String) -> Float` | Convert to float. |
| `Some(value)` | `(T) -> Option<T>` | Wrap a value in `Some`. |
| `Ok(value)` | `(T) -> Result<T, E>` | Wrap a value in `Ok`. |
| `Err(error)` | `(E) -> Result<T, E>` | Wrap an error in `Err`. |
| `signal(value)` | `(T) -> Signal<T>` | Create a mutable signal with an initial value. |
| `stream(value)` | `(T) -> Stream<T>` | Create a stream from a value. |
| `panic(message)` | `(String) -> Never` | Print `mapanare panic: ` and the message to stderr and exit with status 1. A function can define its own `panic`, which then takes precedence. |

---

## 15. String Methods

Strings support the following methods, all callable via dot syntax:

| Method | Signature | Description |
|---|---|---|
| `len()` | `() -> Int` | Return the byte length of the string. |
| `char_at(index)` | `(Int) -> String` | Return the character at the given index as a single-character string. |
| `byte_at(index)` | `(Int) -> Int` | Return an unsigned byte (0–255), or -1 if the index is negative or outside the byte length. |
| `substr(start, length)` | `(Int, Int) -> String` | Extract a substring starting at `start` with the given `length`. |
| `find(needle)` | `(String) -> Int` | Return the index of the first occurrence of `needle`, or -1 if not found. |
| `contains(needle)` | `(String) -> Bool` | Return `true` if the string contains `needle`. |
| `starts_with(prefix)` | `(String) -> Bool` | Return `true` if the string starts with `prefix`. |
| `ends_with(suffix)` | `(String) -> Bool` | Return `true` if the string ends with `suffix`. |
| `split(delimiter)` | `(String) -> List<String>` | Split the string by `delimiter` and return a list of parts. |
| `trim()` | `() -> String` | Remove leading and trailing whitespace. |
| `trim_start()` | `() -> String` | Remove leading whitespace. |
| `trim_end()` | `() -> String` | Remove trailing whitespace. |
| `to_upper()` | `() -> String` | Convert to uppercase. |
| `to_lower()` | `() -> String` | Convert to lowercase. |
| `replace(old, new)` | `(String, String) -> String` | Replace all occurrences of `old` with `new`. |

Example:

```mn
let s = "  Hello, World!  "
let trimmed = s.trim()              // "Hello, World!"
let upper = trimmed.to_upper()      // "HELLO, WORLD!"
let parts = trimmed.split(", ")     // ["Hello", "World!"]
let found = trimmed.contains("World") // true
let sub = trimmed.substr(0, 5)      // "Hello"
```

---

## 16. List Operations

### 16.1 List Literals

```mn
let nums: List<Int> = [1, 2, 3, 4, 5]
let empty: List<String> = []
```

The element type is inferred from the first element, or from the type annotation if the list is empty.

### 16.2 Indexing

```mn
let first = nums[0]      // get element at index (0-based)
```

Out-of-bounds access is a runtime error.

### 16.3 Operations

| Operation | Syntax | Description |
|---|---|---|
| Get element | `list[index]` | Access element by index (0-based). |
| Push | `list.push(value)` | Append an element to the end. Requires `let mut`. |
| Length | `len(list)` | Return number of elements. |
| Iteration | `for item in list { }` | Iterate over elements. |

### 16.4 List in LLVM Backend

Lists are implemented as arena-backed dynamic arrays. In native mode, `__mn_list_new(elem_size)` allocates, `__mn_list_push(list, elem)` appends, and `__mn_list_get(list, index)` retrieves.

### 16.5 List Comprehensions (v5.15.0 Te.2.B)

```mn
let doubled: List<Int> = [x * 2 for x in xs]
let evens:   List<Int> = [x for x in xs if x % 2 == 0]
let squares: List<Int> = [i * i for i in 0..10]
let nested:  List<Int> = [a * b for a in 1..4 for b in 1..4]
```

Each `for x in iter` clause introduces a binding visible to subsequent
clauses, the filters of its own clause, and the element expression.
Multiple `for` clauses produce the cartesian product. Multiple `if`
filters within a clause are conjunctive — the body runs only when all
filters are true.

A comprehension is sugar for the equivalent `let` + nested `for` +
`push` loop and emits identical IR modulo SSA naming. There is no
runtime overhead vs the manual form.

Pattern destructuring in iteration targets (`[(k, v) for ... in
items]`) is **not supported** in v5.15.0 (deferred to v5.20.0
Te.5). Single-identifier targets only.

---

## 17. Map Operations

### 17.1 Map Literals

Map literals use the `#{ }` syntax:

```mn
let ages = #{"Alice": 30, "Bob": 25}
let empty: Map<String, Int> = #{}
```

Key and value types are inferred from the first entry.

### 17.2 Indexing

```mn
let age = ages["Alice"]       // get value by key
```

### 17.3 Operations

| Operation | Syntax | Description |
|---|---|---|
| Get value | `map[key]` | Access value by key. |
| Set value | `map[key] = value` | Insert or update a key-value pair. Requires `let mut`. |
| Length | `len(map)` | Return number of entries. |
| Contains | `map.contains(key)` | Check if key exists. |
| Delete | `map.delete(key)` | Remove a key-value pair. |
| Iteration | `for entry in map { }` | Iterate over key-value pairs. |

### 17.4 Map in LLVM Backend

Maps are implemented as a Robin Hood hash table in the C runtime, type-erased via `i8*`. Key types must be hashable (primitives and strings). The map supports iteration via `__mn_map_iter_new()`, `__mn_map_iter_next()`, `__mn_map_iter_free()`.

### 17.5 Map Comprehensions (v5.15.0 Te.2.C)

```mn
let doubled: Map<Int, Int> = #{ k: k * 2 for k in 0..5 }
```

Same clause grammar as list comprehensions (§16.5). Lowers to
`let mut __m = #{}; for k in 0..5 { __m[k] = k * 2 }; __m`. Indexed
reads on the result require the user to annotate the binding with
`Map<K, V>` so the empty map's key/value types are inferred — this
is the same constraint as `let m: Map<Int, Int> = #{}` followed by
mutation, and v5.15.0 extends the `_lower_let` annotation-patching
path that v4.122.0 added for empty `List<T>` to also cover empty
`Map<K, V>`.

---

## 18. FFI (Foreign Function Interface)

### 18.1 C FFI

Declare external C functions using `extern "C"`:

```mn
extern "C" fn sqrt(x: Float) -> Float
extern "C" fn llabs(x: Int) -> Int
```

External functions can then be called directly:

```mn
let root = sqrt(2.0)
```

Link external libraries with the `--link-lib` flag:

```bash
mapanare build program.mn --link-lib m -o program
```

### 18.2 Python Interop

> **Note.** `extern "Python" fn` syntax was removed in v4.29.0 (the lexer rejects any non-`"C"` extern ABI). The canonical Python-interop path is `mapanare bind --lang python`, which compiles `.mn` → `.so` and emits a `ctypes` wrapper callable from CPython with typed argtypes/restype.

```bash
mapanare bind --lang python math_lib.mn -o math_lib.so
# Python:
#   from math_lib import add
#   assert add(3, 4) == 7
```

See §18.1 for C FFI details and §18.3 for calling conventions. The generated wrappers use the C ABI; Python-side bindings are `ctypes.CDLL` loads of the compiled shared library.

### 18.3 Calling Conventions

All FFI functions use the C calling convention. The two directions support
different types.

**Calling C from Mapanare (`extern "C"`).** Only these types have a defined
C form:

| Mapanare Type | C Type |
|---|---|
| `Int` | `int64_t` |
| `Float` | `double` |
| `Void` (result only) | `void` |

Other types can be written in an `extern "C"` declaration, but their form
belongs to the runtime and differs between the two backends, so do not pass
them to C code of your own:

- `Bool` is passed without the widening that C expects for `bool`. Pass an
  `Int` holding 0 or 1 instead.
- `String` is not a C string. It is the runtime's two-word string value
  (`const char *data`, then an `int64_t` whose low 63 bits are the length and
  whose top bit marks heap memory), and the text is not NUL-terminated. Only
  the runtime's own `__mn_*` functions accept it.
- Lists, maps, structs, enums, options and results are runtime values with
  no stable C layout.

**Calling Mapanare from another language (`mapanare bind`).** Exported
functions may take and return `Int` (`int64_t`), `Float` (`double`), `Bool`
(C `bool`), `Void`, `String` (the two-word value above) and structs of these
types. The generated Python wrapper converts strings to and from `str` and
frees every returned string with `__mn_str_free`. The generator refuses any
other type with an error instead of guessing a layout.

---

## 19. Error Model

### 19.1 Structured Diagnostics

All compiler and runtime errors use structured codes in the format `MN-X0000`:

| Prefix | Category | Example |
|---|---|---|
| `MN-P` | Parse errors | `MN-P0001` unexpected token |
| `MN-S` | Semantic errors | `MN-S0001` undefined variable |
| `MN-L` | MIR lowering errors | `MN-L0001` unsupported node |
| `MN-C` | Code generation errors | `MN-C0001` LLVM emit failure |
| `MN-R` | Runtime errors | `MN-R0001` agent mailbox full |
| `MN-T` | Tooling errors | `MN-T0001` test discovery failure |

### 19.2 Error Reporting

Compiler errors include:
- **Error code** (e.g., `MN-S0001`).
- **Source location** (file, line, column).
- **Span** highlighting the offending code.
- **Message** describing the error.
- **Notes** with additional context (e.g., "did you mean X?").

Errors are formatted in Rust-style with color-coded output:

```
error[MN-S0001]: undefined variable `foo`
  --> src/main.mn:5:12
   |
5  |     let x = foo + 1
   |             ^^^ not found in this scope
```

### 19.3 Recoverable vs Panic Errors

- **Recoverable errors** use `Result<T, E>` and the `?` operator. These are the standard error-handling mechanism for operations that can fail (I/O, parsing, network).
- **Panics** (`assert` failures, out-of-bounds access, division by zero) terminate the program immediately with an error message and stack trace. Panics are not catchable.

---

## 20. Testing

### 20.1 Built-in Test Runner

Mapanare includes a built-in test runner invoked via `mapanare test`. Test functions are marked with the `@test` decorator and use `assert` statements for verification.

### 20.2 Test Syntax

```mn
@test
fn test_addition():
    assert 1 + 1 == 2

@test
fn test_string_length():
    let s = "hello"
    assert len(s) == 5
```

**Rules:**

- Test functions must be decorated with `@test`.
- Test functions take no parameters and return `Void`.
- `assert <expr>` evaluates the expression; if it is `false`, the test fails with an `AssertionError` including the source location.
- The optional second argument to `assert` is a message: `assert x > 0, "x must be positive"`.
- Test functions are discovered automatically in `.mn` files.

### 20.3 Test Discovery and Execution

```bash
mapanare test                          # run all tests in current directory
mapanare test path/to/tests/           # run tests in a specific directory
mapanare test --filter "test_add"      # run tests matching a substring
```

The test runner:

1. Scans `.mn` files for functions decorated with `@test`.
2. Compiles each test file through the MIR pipeline.
3. Executes each test function in a subprocess.
4. Reports pass/fail results with file:line locations and durations.

---

## 21. Observability

### 21.1 Tracing

Mapanare supports OpenTelemetry-compatible distributed tracing for agent operations. Tracing is enabled via the `--trace` CLI flag.

```bash
mapanare run --trace program.mn              # console output
mapanare run --trace=otlp program.mn         # OTLP HTTP export
```

Traced operations:

| Operation | Span Name | Attributes |
|-----------|-----------|------------|
| Agent spawn | `agent.spawn` | `agent.name`, `agent.id` |
| Message send | `agent.send` | `agent.name`, `channel` |
| Message handle | `agent.handle` | `agent.name`, `duration_ms` |
| Agent stop | `agent.stop` | `agent.name`, `reason` |
| Agent pause/resume | `agent.pause`, `agent.resume` | `agent.name` |

Spans carry W3C Trace Context (`trace_id`, `span_id`, `parent_span_id`) and are exportable via OTLP HTTP/JSON to any OpenTelemetry-compatible backend (Jaeger, Zipkin, Grafana Tempo, etc.).

### 21.2 Metrics

Prometheus-format metrics are served via the `--metrics` flag:

```bash
mapanare run --metrics :9090 program.mn
```

Exposed metrics:

| Metric | Type | Description |
|--------|------|-------------|
| `mapanare_agent_spawns_total` | Counter | Total agents spawned |
| `mapanare_agent_messages_total` | Counter | Total messages sent |
| `mapanare_agent_errors_total` | Counter | Total agent errors |
| `mapanare_agent_stops_total` | Counter | Total agents stopped |
| `mapanare_agent_handle_duration_seconds` | Histogram | Message handling latency |

### 21.3 Debug Info (DWARF) — **deferred to v5.x**

> **v4.29.0 correction.** Earlier drafts of this section claimed that binaries
> compiled with `-g` / `--debug` contain DWARF debug metadata. That claim was
> aspirational: the MIR already threads `SourceSpan` per instruction, but
> `LLVMTextEmitter` never emitted a single `!DICompileUnit`, `!DISubprogram`,
> `!DILocation`, `!DILocalVariable`, or `DICompositeType` node. Thirty-plus
> tests in `tests/llvm/test_dwarf_debug_info.py` had been silently
> `pytest.mark.skip`'d since v4.2.0, and the v4.26.0 seven-reviewer panel
> (Rattler #4) flagged it as a core hollow-feature case.
>
> The claim is hereby struck. DWARF debug info emission is deferred to the
> v5.x line. Until it lands:
>
> - The `-g` / `--debug` flag is still accepted (for forward compatibility
>   with scripts and IDEs that pass it unconditionally).
> - Every use of the flag prints a loud stderr warning naming v5.x as the
>   tracking version. The emitted IR/binary contains no DWARF metadata.
> - Source-level debuggers (`gdb`, `lldb`) will show only machine-level
>   frames for Mapanare programs. Stack traces from the C runtime are
>   fully symbolic (the C runtime is built with `-g` by default).
>
> When v5.x picks this up, it will build on the existing `SourceSpan`
> infrastructure; see `tests/llvm/test_dwarf_debug_info.py` for the
> regression gate that currently pins "no DWARF metadata" so the next
> implementation cannot land silently.

---

## 22. Deployment

### 22.1 Supervision Trees

Agents can be organized into supervision trees with configurable restart strategies:

```mn
@supervised("one_for_one")
agent Worker:
    input task: String
    output result: String

    fn handle(task: String) -> String:
        return process(task)
```

| Strategy | Behavior |
|----------|----------|
| `one_for_one` | Restart only the failed agent |
| `one_for_all` | Restart all agents in the tree when one fails |
| `rest_for_one` | Restart the failed agent and all agents started after it |

### 22.2 Health Checks

Agent applications expose health and readiness endpoints:

- `/health` — liveness check (is the process running?)
- `/ready` — readiness check (are all agents initialized and running?)
- `/status` — detailed agent status (names, states, uptime)

### 22.3 Graceful Shutdown

On `SIGTERM`, the runtime:

1. Stops accepting new messages.
2. Drains in-flight messages from all agent mailboxes.
3. Calls `on_stop()` on each agent.
4. Exits cleanly within a configurable timeout (default: 30 seconds).

### 22.4 Deploy Scaffolding

```bash
mapanare deploy init                   # generate Dockerfile + config
```

Generates a multi-stage Dockerfile optimized for Mapanare agent applications.

---

## 23. GPU Computing

Mapanare provides GPU-accelerated tensor operations via built-in functions. GPU compute uses the CUDA Driver API loaded at runtime via `dlopen` — no SDK installation required. Programs degrade gracefully to CPU when no GPU is available.

```mn
fn main():
    si gpu_available():
        print("GPU: " + gpu_device_name())

        pon a: List<Float> = [1.0, 2.0, 3.0, 4.0]
        pon b: List<Float> = [5.0, 6.0, 7.0, 8.0]
        pon c: List<Float> = gpu_tensor_add(a, b)
        // c = [6.0, 8.0, 10.0, 12.0]
        print("c[0] = " + str(c[0]))
```

### 23.1 Built-in GPU Functions

| Function | Signature | Description |
|----------|-----------|-------------|
| `gpu_available()` | `() -> Bool` | True if a CUDA GPU was detected |
| `gpu_device_name()` | `() -> String` | Device name (e.g., "NVIDIA GeForce RTX 4090") |
| `gpu_device_memory()` | `() -> Int` | Total VRAM in bytes |
| `gpu_tensor_add(a, b)` | `(List<Float>, List<Float>) -> List<Float>` | Element-wise addition |
| `gpu_tensor_sub(a, b)` | `(List<Float>, List<Float>) -> List<Float>` | Element-wise subtraction |
| `gpu_tensor_mul(a, b)` | `(List<Float>, List<Float>) -> List<Float>` | Element-wise multiplication |
| `gpu_tensor_div(a, b)` | `(List<Float>, List<Float>) -> List<Float>` | Element-wise division |
| `gpu_tensor_matmul(a, b, m, n, k)` | `(List<Float>, List<Float>, Int, Int, Int) -> List<Float>` | Matrix multiply (M,K)@(K,N) |

All tensor operations fall back to CPU when no GPU is available. No code changes needed.

### 23.2 Supported Backends

| Backend | Library | Detection | Status |
|---------|---------|-----------|--------|
| CUDA | `libcuda.so` / `nvcuda.dll` | `dlopen` at runtime | Functional (v3.46.0) |
| Vulkan | `libvulkan.so` / `vulkan-1.dll` | `dlopen` at runtime | Infrastructure present, not exposed as builtins |
| Metal | macOS/iOS framework | Compile-time detection | Planned |

Built-in PTX kernels for CUDA cover `add`, `sub`, `mul`, `div`, `matmul` at float64 precision.

### 23.3 Note: @gpu Decorator (reserved, no semantics)

> **Status (v4.27.0):** The `@gpu` / `@cuda` / `@vulkan` decorators are
> accepted by the parser as ordinary decorator attributes but have **no
> compiler behaviour**: no kernel extraction, no PTX/SPIR-V emission, no
> dispatch routing. GPU compute in Mapanare goes through the
> `gpu_tensor_*` runtime builtins (see §23.1/23.2), which are the
> supported surface for CUDA and Vulkan. The `lower.py` handler that
> previously raised `NotImplementedError` when one of these decorators
> was encountered was removed in v4.27.0 as part of the post-review
> recovery — the decorator was never wired to the runtime and claiming it
> was "auto-kernel extraction" misled users.
>
> The decorator names remain reserved. A future release may revive them
> as the user-facing entry point to the runtime kernel infrastructure,
> but doing so will require an AST-level extractor and a real end-to-end
> pytest — not a parser alias.

---

## 24. WebAssembly Backend

Mapanare compiles to WebAssembly (WAT text format and `.wasm` binary) for browser and server-side execution.

### 24.1 Compilation

```bash
mapanare emit-wasm source.mn              # Emit WAT text format
mapanare emit-wasm --binary source.mn     # Emit .wasm binary (invokes wat2wasm)
```

### 24.2 Target Triples

| Triple | Environment |
|--------|-------------|
| `wasm32-unknown-unknown` | Browser (no system calls, JS host) |
| `wasm32-wasi` | Server-side (WASI preview 1 syscalls) |

### 24.3 Memory Model

WebAssembly output uses a linear memory model:

- **Bump allocator** for dynamic allocations within a single WASM memory.
- **Strings** are length-prefixed in linear memory.
- **Closures** use `call_indirect` with a function table for dispatch.

### 24.4 JS Bridge

The `stdlib/wasm/bridge.mn` module provides browser interop:

| Function | Description |
|----------|-------------|
| `js_call(fn_name, args)` | Call a JavaScript function by name |
| `dom_query(selector)` | Query a DOM element |
| `dom_set_text(element, text)` | Set text content of a DOM element |
| `dom_on(element, event, handler)` | Attach an event listener |
| `fetch(url)` | HTTP fetch (returns `Result<String, String>`) |
| `set_timeout(handler, ms)` | Schedule a delayed callback |
| `set_interval(handler, ms)` | Schedule a repeating callback |

### 24.5 WASI Support

The `stdlib/wasm/runtime.mn` module provides WASI syscall wrappers:

| Function | WASI Syscall |
|----------|-------------|
| `fd_write(fd, data)` | `fd_write` |
| `fd_read(fd, len)` | `fd_read` |
| `args()` | `args_sizes_get` + `args_get` |
| `environ()` | `environ_sizes_get` + `environ_get` |
| `clock_time()` | `clock_time_get` |
| `proc_exit(code)` | `proc_exit` |
| `random(len)` | `random_get` |

### 24.6 Unsupported Features

Signals compile to WASM with eager evaluation semantics, and signal
subscriptions fire synchronously. The WASM backend refuses agents and
streams, because it has no thread or queue for agents and its stream code has
not been verified to run. It also refuses maps, tensors, `await`, string
methods such as `to_upper`, turning a list, `Option` or `Result` into text,
and calls to C functions. The error names the feature and the function that
uses it; build a native program for those.

---

## 25. Mobile Cross-Compilation

Mapanare uses the same LLVM pipeline for mobile targets, with platform-specific target triples and runtime tuning.

### 25.1 Target Triples

| Triple | Platform |
|--------|----------|
| `aarch64-apple-ios17.0` | iOS ARM64 |
| `aarch64-linux-android34` | Android ARM64 |
| `x86_64-linux-android34` | Android emulator (x86_64) |

### 25.2 Building for Mobile

```bash
# iOS static library
mapanare build --target aarch64-apple-ios17.0 --lib app.mn

# Android shared library
mapanare build --target aarch64-linux-android34 --lib app.mn
```

The `--lib` flag produces a static archive (`.a`) for iOS or a shared library (`.so`) for Android, instead of a standalone executable. iOS linking uses `clang -target` or `libtool -static`; Android linking uses NDK clang with `-shared`.

### 25.3 Mobile Runtime Tuning

Mobile targets use smaller defaults to conserve memory and battery:

| Parameter | Desktop Default | Mobile Default | Compile-time Override |
|-----------|----------------|----------------|----------------------|
| Arena block size | 8 KB | 4 KB | `-DMAPANARE_DEFAULT_ARENA_BLOCK=4096` |
| Ring buffer slots | 1024 | 256 | `-DMAPANARE_DEFAULT_RING_CAPACITY=256` |
| Agent queue depth | 256 | 64 | `-DMAPANARE_DEFAULT_AGENT_QUEUE=64` |
| Signal batch interval | 16 ms | 1 ms | `-DMAPANARE_DEFAULT_BATCH_MS=1` |

All defaults are defined as `MAPANARE_DEFAULT_*` macros in `mapanare_platform.h` and can be overridden via compile-time `-D` flags. Platform detection is handled by `mapanare_platform.h` in the C runtime.

---

## 26. Example Programs

### Example 1: Hello World

The minimal Mapanare program. Top-level statements are automatically wrapped in `main`.

```mn
print("Hello, Mapanare!")
```

**Behavior:** Prints `Hello, Mapanare!` to standard output and exits.

### Example 2: Agent Definition

Demonstrates defining an agent with typed input and output channels, spawning it, sending a message, and synchronously receiving a result.

```mn
agent Greeter:
    input name: String
    output greeting: String

    fn handle(name: String) -> String:
        return "Hello, " + name + "!"

let greeter = spawn Greeter()
greeter.name <- "World"
let result = sync greeter.greeting
print(result)
```

**Behavior:** Spawns a `Greeter` agent, sends `"World"` to its `name` input channel, waits for the `greeting` output, and prints `Hello, World!`.

**Key concepts illustrated:**
- `agent` keyword defines a concurrent actor.
- `input` and `output` declare typed channels.
- `spawn` creates a running agent instance.
- `<-` sends a value into a channel.
- `sync` blocks until the output is available.
- Top-level statements are automatically wrapped in `fn main()` by the compiler.

### Example 3: Multi-Agent Pipeline

Demonstrates composing multiple agents into a named pipeline using the `pipe` keyword and `|>` operator.

```mn
agent Tokenizer:
    input text: String
    output tokens: List<String>

    fn handle(text: String) -> List<String>:
        return text.split(" ")

agent Classifier:
    input tokens: List<String>
    output label: String

    fn handle(tokens: List<String>) -> String:
        if len(tokens) > 10:
            return "long"
        return "short"

pipe ClassifyText {
    Tokenizer |> Classifier
}

let pipeline = spawn ClassifyText()
pipeline.text <- "Mapanare is an AI-native programming language"
let label = sync pipeline.label
print(label)
```

**Behavior:** Defines two agents (`Tokenizer` and `Classifier`), composes them into a pipeline called `ClassifyText`, feeds in a sentence, and prints the classification label `short`.

**Key concepts illustrated:**
- `pipe` defines a named agent pipeline.
- `|>` connects the output of one agent to the input of the next.
- The pipeline itself is spawned and used like a single agent.
- Input goes to the first agent in the chain; output comes from the last.

---

## 27. Stability

### 27.1 What Is Frozen

Starting with v1.0.0, the following are frozen and will not change without an RFC and deprecation cycle:

- **Syntax:** All grammar rules defined in this specification.
- **Semantics:** Type checking rules, operator behavior, control flow semantics.
- **Type system:** All 29 TypeKind variants and their behavior (see `mapanare/types.py::TypeKind`).
- **Builtin functions:** Names, signatures, and behavior of all builtin functions.
- **String methods:** All 15 methods and their signatures.
- **Agent model:** Spawn, send, sync semantics, lifecycle states.
- **Signal model:** Creation, computed, subscription, batched update semantics.
- **Stream operators:** All documented operators and their behavior.
- **Error codes:** Format (`MN-X0000`) and assigned codes.

### 27.2 What Can Still Change

The following areas may evolve without a breaking change:

- **Standard library additions:** New modules and functions can be added.
- **Optimizer improvements:** Better optimization passes and strategies.
- **New compilation targets:** Additional CPU architectures and platforms.
- **Tooling:** New CLI commands, LSP features, formatter improvements.
- **Performance:** Implementation changes that do not affect observable behavior.

### 27.3 Breaking Change Process

Any change to a frozen area requires:

1. **RFC:** A written proposal in `docs/rfcs/` following the RFC template.
2. **Deprecation warning:** The old behavior must emit a compiler warning for at least one minor version.
3. **Migration guide:** Instructions for updating affected code.
4. **Major version bump:** Breaking changes require a new major version.

**Worked example (v5.19.0 → v6.0).** Te.3 (`{}`-block soft-deprecation, v5.19.0)
demonstrates this cycle in v5: a parse-time warning starts at v5.19.0,
the formatter ships an auto-migration default at the same release, the
deprecation soaks for two release cycles, and hard removal lands at the
v6.0 major bump. See §4.0 for the user-facing migration path
(`mnc fmt <path>` to migrate; `mnc fmt --keep-braces` to format without
migrating; `MAPANARE_NO_BRACE_WARNING=1` to suppress the warning during
migration).

---

## 28. Standard Library

The standard library is written in Mapanare (`.mn`) and compiled via
LLVM. Modules live under `stdlib/` and are organized by domain. The
following sub-sections document public APIs for the modules with
stable, published surfaces. For the canonical list of shipped
modules, see the `stdlib/` directory.

**Domains currently covered:**

| Domain | Path prefix | Representative modules |
|---|---|---|
| Packed binary data | [`packed.mn`](guides/packed.md) | Little-endian unsigned 32-bit buffers, batched lower bounds and 8-bit grayscale filtering |
| Integer sorting | [`sort.mn`](guides/reductions.md) | `sort_ints(values: List<Int>) -> List<Int>` returns a fresh list in stable ascending signed order |
| Encoding | `encoding/` | `json`, `csv`, `toml`, `yaml` |
| Networking | `net/` | `http` (client), `http/server`, `websocket`, `http/session`, `http/sse` |
| Crypto | `crypto.mn` | SHA-1, SHA-256, HMAC, Base64, random, JWT |
| Text | `text/` | `regex` (PCRE2), `string_utils`, `text` |
| Database | `db/` | `sqlite`, `postgres`, `redis`, `embedded_kv`, `migrate`, `pool` |
| AI | `ai/` | `llm`, `embedding`, `rag`, `structured` |
| GPU | `gpu/` | `device`, `kernel`, `tensor` |
| Filesystem / system | `fs.mn`, `time.mn`, `log.mn`, `math.mn` | |
| Testing | `test/runner.mn` | built-in `@test` runner |
| WASM | `wasm/bridge.mn` | JS-interop bridge for the WASM backend |

The per-module subsections that follow describe the public API for
the most widely-used modules. New modules added after v4.129.0 should
be added to `stdlib/` and, if their API is intended as stable, get
a subsection here.

### JSON Module (`encoding/json`)

Types: `JsonValue` (enum: Null, Bool, Int, Float, Str, Array, Object), `JsonError`.

Functions:
- `decode(String) -> Result<JsonValue, JsonError>` — parse JSON string.
- `encode(JsonValue) -> String` — serialize to compact JSON.
- `encode_pretty(JsonValue, Int) -> String` — serialize with indentation.
- `stream_parse(String) -> Stream<JsonEvent>` — streaming parser.
- `validate(JsonValue, JsonSchema) -> Result<Bool, List<JsonError>>` — schema validation.

### CSV Module (`encoding/csv`)

Types: `CsvTable` (headers + rows), `CsvError`, `CsvConfig`.

Functions:
- `parse(String) -> Result<CsvTable, CsvError>` — parse CSV string.
- `parse_with(String, CsvConfig) -> Result<CsvTable, CsvError>` — parse with custom config.
- `to_string(CsvTable, String, String) -> String` — serialize to CSV string.
- `write(CsvTable, String) -> Result<Bool, CsvError>` — write to file.

### HTTP Client (`net/http`)

Types: `HttpMethod` (enum), `HttpRequest`, `HttpResponse`, `HttpError`, `HttpConfig`.

Functions:
- `get(String) -> Result<HttpResponse, HttpError>` — HTTP GET.
- `post(String, String) -> Result<HttpResponse, HttpError>` — HTTP POST.
- `put`, `delete`, `patch`, `head`, `options` — other methods.

### HTTP Server (`net/http/server`)

Types: `Route`, `Router`, `MatchResult`, `ServerConfig`.

Functions:
- `new_router() -> Router` — create router.
- `router_add_route(Router, String, String, String) -> Router` — add route.
- `match_route(String, String, String, String) -> MatchResult` — match request.
- `build_response(Int, Map<String, String>, String) -> String` — build HTTP response.

### WebSocket (`net/websocket`)

Types: `WsMessage` (enum: Text, Binary, Ping, Pong, Close), `WsConnection`, `WsError`, `WsFrame`.

Functions:
- `ws_connect(String) -> Result<WsConnection, WsError>` — connect to server.
- `ws_send(WsConnection, WsMessage)` — send message.
- `ws_recv(WsConnection) -> Result<WsMessage, WsError>` — receive message.
- `ws_close(WsConnection)` — close connection.

### Crypto (`crypto`)

Functions: SHA-1, SHA-256, HMAC, Base64 encode/decode, random bytes, JWT helpers. FFI to OpenSSL via `dlopen`.

### Regex (`text/regex`)

Functions: `regex_match`, `regex_search`, `regex_replace`, `regex_split`. Character classes, quantifiers, capture groups via PCRE2 FFI.

---

## 29. Futures and Async/Await

> **v4.72.0-v4.76.0 (Arc 9).** Async/await was implemented across arcs 8 and 9
> using LLVM switched-resume coroutines. See the [Coroutine Design Document](roadmap/v4/v4.67.0/DESIGN.md)
> for the full implementation spec. This section defines the user-visible semantics.
>
> **v4.115.0 status update.** Native file I/O and network I/O inside
> async pipelines were demonstrated end-to-end in
> `examples/async_file_io.mn` and `examples/async_http_demo.mn`. The
> async model is **cooperative, not preemptive**: async fns yield only
> at `await` points; synchronous runtime calls (`__mn_file_write`,
> `http_get`) block the current worker for their duration. Full
> non-blocking suspension is a v5.x target.
>
> **v5.5.4–v5.5.7 update (Sh.4 closure).** The self-hosted emitter
> now ships full LLVM-coroutine lowering for async fns:
> `presplitcoroutine` attribute + the
> `@llvm.coro.id/begin/save/suspend/end` pipeline (v5.5.4),
> scheduler-driven `AwaitSuspend` (v5.5.5), scheduler-driven
> `BlockOn` + main lifecycle (v5.5.6), and sanitizer-clean
> drop-glue / fixed-point hardening (v5.5.7). All 5 Sh.4 goldens
> (55_async_basic through 59_async_fanout) compile through
> `mnc-stage1` and execute correctly through the real LLVM
> coroutine ABI; valgrind / ASan / LSan / TSan all clean on
> the corpus. The Python bootstrap remains the canonical
> reference; both pipelines now match.

### 29.1 `async fn` -- Asynchronous Function Declaration

An `async fn` declares a function that can suspend and resume:

```mn
async fn fetch_data(url: String) -> String:
    let response = await http_get(url)
    return response.body
```

Semantics:

- The declared return type `T` is sugar for `Future<T>`. Calling an `async fn` does **not** execute the body -- it creates a suspended coroutine and returns a `Future<T>` handle immediately.
- The body executes when the returned future is driven by `await` (from another async context) or `block_on` (from synchronous code).
- An `async fn` may contain zero or more `await` expressions. An `async fn` with zero `await` points is valid -- it completes on first resume (single-step coroutine).
- `async fn` can call non-async functions freely. Non-async functions cannot use `await`.

### 29.2 `await expr` -- Suspension Point

```mn
let result = await some_async_fn(args)
```

`await` suspends the current coroutine until the operand future is ready.

- The operand must have type `Future<U>`. Type error otherwise.
- If the future is already `Ready`, the value is extracted immediately without suspending.
- If the future is `Pending`, the current coroutine suspends. The scheduler resumes it when the awaited future becomes `Ready`.
- The expression evaluates to type `U`.
- `await` is only valid inside `async fn` bodies. Using `await` outside an async context is a semantic error.

### 29.3 `Future<T>` -- The Future Type

`Future<T>` is a built-in generic type representing a value that may not be available yet.

**States:**

| State | Value | Meaning |
|-------|-------|---------|
| `Pending` | 0 | The coroutine has not yet produced a value. |
| `Ready` | 1 | The value is available. |

**LLVM representation:**

```llvm
%Future = type { i8, ptr }
; field 0: state (0 = Pending, 1 = Ready)
; field 1: payload pointer
;   Pending: ptr to the coroutine handle (for scheduler resume)
;   Ready:   ptr to the result value (heap-allocated T)
```

All `Future<T>` have the same LLVM type (`{i8, ptr}`) regardless of `T`, enabling a uniform scheduler queue.

**User-visible operations:**

| Operation | Context | Description |
|-----------|---------|-------------|
| `await future` | async fn body | Suspend until ready, extract `T` |
| `block_on(future)` | sync fn body | Run event loop until ready, return `T` |

No explicit `.poll()`, `.cancel()`, or `.then()` in v4.x. The scheduler is the sole driver.

### 29.4 `block_on(future)` -- Synchronous Driver

`block_on` is a built-in function that bridges synchronous and asynchronous code:

```mn
fn main():
    let result: Int = block_on(compute())
```

- Drives the event loop until the given future resolves.
- Returns the unwrapped value of type `T`.
- May only be called from synchronous functions. Calling `block_on` from inside an `async fn` will deadlock (the event loop is already running).

### 29.5 Coroutine Lifecycle

1. **Creation.** Calling an `async fn` allocates a coroutine frame on the heap and returns a `Future<T>` in `Pending` state.
2. **First resume.** The scheduler (or `block_on`) calls `llvm.coro.resume` on the coroutine handle. Execution begins at the function entry point.
3. **Suspension.** At each `await` point, if the operand future is `Pending`, the coroutine saves its state and returns to the scheduler.
4. **Resumption.** When the awaited future becomes `Ready`, the scheduler resumes the suspended coroutine. Execution continues after the `await` expression.
5. **Completion.** When the coroutine reaches a `return` statement (or the end of the body), it stores the result, transitions the future to `Ready`, and destroys the coroutine frame.

### 29.6 Memory Model

- **Frame allocation.** Each coroutine frame is heap-allocated via `malloc`. LLVM's CoroElide pass may promote this to a stack allocation when the future's lifetime is bounded by the caller.
- **Spilled variables.** Values whose definitions and uses span a suspension point are stored in the coroutine frame. The LLVM CoroSplit pass handles this automatically.
- **Result allocation.** The result value is heap-allocated when the future becomes `Ready`. The caller frees it after extracting the value via `await` or `block_on`.
- **Destruction.** `llvm.coro.destroy` is called when the future is consumed or goes out of scope. This runs the coroutine's cleanup path and frees the frame.

### 29.7 Interaction with Other Primitives

| Primitive | Interaction |
|-----------|-------------|
| Agents | Agents run on their own threads. `async fn` runs within the caller's event loop. No implicit agent spawning. |
| Signals | Signal reads inside `async fn` are synchronous (no suspension). |
| Streams | `for await` iterates over an async stream, suspending between elements — *planned (v5.x)*. The `for await` grammar is not yet tokenized; today, iterate synchronously over a `Stream<T>` and `await` individual async-fn calls inside the loop body. |
| Closures | Closures may capture variables from the enclosing `async fn`. Captured values that cross suspension points are spilled into the coroutine frame. |

---

## 30. Package Management

Mapanare ships a first-class package manager as part of the standard
toolchain. This section is normative: it defines the manifest schema,
install semantics, lockfile format, version-constraint grammar, and
registry protocol that a conforming Mapanare distribution MUST
implement. The user-facing guide lives at `docs/guides/packages.md`;
the reference implementation is `stdlib/pkg.py`.

### 30.1 `mapanare.toml` Manifest

Every Mapanare project is identified by a `mapanare.toml` file at its
root. The file is TOML (v1.0) with the following tables.

**`[package]` table** — project metadata.

| Field | Required | Type | Meaning |
|---|---|---|---|
| `name` | yes | String | Package name. Lowercase, alphanumeric + hyphens (`[a-z0-9][a-z0-9-]*`). |
| `version` | yes | String | Semver 2.0.0 version (`MAJOR.MINOR.PATCH`). |
| `description` | no | String | One-line summary. |
| `license` | no | String | SPDX license identifier. |
| `repository` | no | String | Source repository URL. |
| `authors` | no | List\<String\> | Author names or `"Name <email>"` entries. |
| `entry` | no | String | Entry-point `.mn` file. Default: `"main.mn"`. |
| `mapanare_version` | no | String | Semver constraint on the toolchain. Default: `">=0.2.0"`. |

**`[dependencies]` table** — runtime dependencies. Each entry is
`name = <spec>` where `<spec>` is either a constraint string (e.g.
`"^1.0.0"`) or an inline table `{ version = "...", git = "...",
branch = "..." }` for git-backed dependencies.

**`[dev-dependencies]` table** — same shape as `[dependencies]`, but
installed only when running tests or local development targets.

Example:

```toml
[package]
name = "myapp"
version = "0.1.0"
description = "Example"
license = "MIT"
entry = "main.mn"

[dependencies]
json = "^1.0.0"
http-server = { version = "~2.0.0" }

[dev-dependencies]
mn_test = "*"
```

Unknown keys MUST be ignored, not rejected, to permit forward
compatibility with future extensions.

### 30.2 Version Constraints

Dependency specifications use a subset of the semver-range syntax:

| Syntax | Meaning |
|---|---|
| `^X.Y.Z` | Compatible: `>= X.Y.Z, < (X+1).0.0` (when `X>0`). |
| `~X.Y.Z` | Patch-only: `>= X.Y.Z, < X.(Y+1).0`. |
| `>=X.Y.Z` | Minimum version. |
| `>=X.Y.Z,<A.B.C` | Range. |
| `X.Y.Z` | Exact (pinned). |
| `*` | Any published version. |

Resolution strategy is **greedy latest-satisfying**: for each direct
dependency, the resolver selects the highest published version that
satisfies the constraint. There is no SAT solver. Transitive
dependency resolution is deferred; in v5.3.x, a package's
`[dependencies]` table is read but nested resolution across the
full graph is **not guaranteed** — projects that require it must
flatten dependencies manually or wait for a future spec revision.

If two constraints in the same manifest select incompatible versions
for the same package, installation MUST fail with a diagnostic.

### 30.3 `mapanare install` Semantics

The command `mapanare install [<name>[@<version>]]` performs:

1. **Manifest load.** Parse `mapanare.toml` at the working directory.
   Error if absent (unless a name argument was provided).
2. **Lock consultation.** If `mapanare.lock` exists and is consistent
   with the manifest, use the pinned versions recorded there. The
   lockfile is authoritative over the manifest when both are present.
3. **Resolution.** For each unresolved dependency, query the registry
   for the highest version satisfying the constraint (§30.2).
4. **Download.** Fetch the `.tar.gz` archive from the registry's
   download endpoint (§30.5).
5. **Integrity check.** Compute SHA-256 of the archive bytes. Compare
   against the `integrity` field returned by the registry. On
   mismatch, abort with no files written.
6. **Extract.** Unpack into `mn_modules/<name>-<version>/`. Existing
   directories for the same `<name>-<version>` are replaced
   atomically (write-then-rename).
7. **Lock update.** Write resolved versions and integrity hashes to
   `mapanare.lock`.

**Install-time scripts are not supported.** Packages MUST NOT execute
arbitrary code during install. The installer only unpacks files and
writes the lockfile.

**Side effects are confined to** the current project directory
(`mn_modules/`, `mapanare.lock`) and `~/.mapanare/cache/` for
downloaded archives.

### 30.4 `mapanare.lock` Lockfile

The lockfile is JSON with the following shape:

```json
{
  "lockfile_version": 1,
  "packages": [
    {
      "name": "json",
      "version": "1.0.0",
      "git": "https://mapanare.dev/api/packages/json/1.0.0/download",
      "commit": "sha256:abc123...",
      "integrity": "sha256:def456..."
    }
  ]
}
```

**Fields:**

| Field | Required | Meaning |
|---|---|---|
| `lockfile_version` | yes | Format version. Current: `1`. |
| `packages` | yes | Array of locked entries. |
| `packages[].name` | yes | Package name. |
| `packages[].version` | yes | Resolved version (exact). |
| `packages[].git` | yes | Download URL used at install time. |
| `packages[].commit` | yes | Archive content hash (SHA-256). |
| `packages[].integrity` | yes | Subresource-Integrity-style hash. |

The lockfile SHOULD be committed to version control. When present,
subsequent `mapanare install` invocations MUST reproduce the same
resolution (subject to the registry still serving the pinned
versions). A lockfile whose `lockfile_version` is higher than the
installer supports MUST cause the install to abort with a diagnostic
rather than silently downgrade.

### 30.5 Registry API

The default registry is `https://mapanare.dev`. The base URL is
overridable via the `MAPANARE_REGISTRY_URL` environment variable.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/packages` | none | List all packages (paginated). |
| `GET` | `/api/packages?q=<term>` | none | Search by name/keyword. |
| `GET` | `/api/packages/{name}` | none | Package metadata + version list. |
| `GET` | `/api/packages/{name}/{version}` | none | Version details + integrity hash. |
| `GET` | `/api/packages/{name}/{version}/download` | none | Download `.tar.gz` archive. |
| `POST` | `/api/packages` | token | Publish a new version. |

**Authentication.** Publish requests carry a bearer token obtained
via GitHub OAuth (`mapanare login`) or provided inline
(`--token <value>` / `MAPANARE_TOKEN` env var). Tokens are stored at
`~/.mapanare/token`.

**Publish payload.** A `.tar.gz` archive containing `mapanare.toml`,
all `.mn` source files, and `README.md` / `LICENSE` if present.
Excluded: `mn_modules/`, hidden directories, `__pycache__/`,
`node_modules/`.

**Idempotency.** Publishing the same `(name, version)` twice MUST
be rejected by the registry. New versions bump semver per the
publisher's chosen level (`--minor`, `--major`, default `--patch`).

### 30.6 Security Model

- **SHA-256 integrity** on every download; mismatches abort install.
- **No install-time code execution.** Packages declare data and
  sources, not build actions.
- **Sandboxed module path.** Installed packages live under
  `mn_modules/` relative to the project root; resolution never
  escapes this directory.
- **Token storage.** Tokens are stored with user-only permissions
  (`0600`) under `~/.mapanare/`. They are never written to
  `mapanare.toml` or `mapanare.lock`.

### 30.7 Out of Scope for v5.x

The following are not specified by v5.3.3 and remain open for a
future revision: full transitive resolution with conflict detection,
version yanking, private registries, vendoring, cryptographic
signatures beyond SHA-256, and offline-first mirror support.
Implementations MAY experiment with these but MUST NOT rely on
them in documented behavior.

---

## Appendix A: Grammar Summary (EBNF Sketch)

This is a simplified sketch of the grammar. The authoritative grammar is in `mapanare/mapanare.lark`.

```ebnf
program        = { import_decl | definition | statement } ;
definition     = fn_def | agent_def | struct_def | enum_def
               | type_alias | pipe_def | impl_def | trait_def
               | impl_trait_def | export_def | extern_fn_def
               | decorated_def | doc_commented_def ;

fn_def         = ["pub"] "fn" IDENT ["<" type_params ">"]
                 "(" [params] ")" ["->" type] block ;
extern_fn_def  = "extern" STRING "fn" IDENT ["::" IDENT]
                 "(" [params] ")" ["->" type] ;
agent_def      = ["pub"] "agent" IDENT "{" { agent_member } "}" ;
struct_def     = ["pub"] "struct" IDENT ["<" type_params ">"]
                 "{" { field_def } "}" ;
enum_def       = ["pub"] "enum" IDENT ["<" type_params ">"]
                 "{" { variant } "}" ;
pipe_def       = ["pub"] "pipe" IDENT "{" pipe_chain "}" ;
impl_def       = "impl" IDENT "{" { fn_def } "}" ;
trait_def      = ["pub"] "trait" IDENT "{" { trait_method } "}" ;
impl_trait_def = "impl" IDENT "for" IDENT "{" { fn_def } "}" ;
import_decl    = "import" path [ "{" names "}" ] ;
export_def     = "export" ( definition | "{" names "}" ) ;
decorated_def  = { decorator } definition ;
decorator      = "@" IDENT [ "(" args ")" ] ;
doc_commented_def = { "///" text } definition ;

agent_member   = "input" IDENT ":" type
               | "output" IDENT ":" type
               | let_binding
               | fn_def ;

pipe_chain     = IDENT { "|>" IDENT } ;

type_expr      = fn_type | tensor_type | generic_type | named_type ;
generic_type   = IDENT "<" type_expr { "," type_expr } ">" ;
tensor_type    = "Tensor" "<" type_expr ">" "[" expr { "," expr } "]" ;
fn_type        = "fn" "(" [ type_expr { "," type_expr } ] ")" "->" type_expr ;

statement      = let_binding | assignment | expr | for_loop
               | while_loop | if_expr | match_expr | return_stmt
               | break_stmt | assert_stmt ;
let_binding    = "let" ["mut"] IDENT [":" type] "=" expr ;
for_loop       = "for" IDENT "in" expr block ;
while_loop     = "while" expr block ;
return_stmt    = "return" [expr] ;
break_stmt     = "break" ;
assert_stmt    = "assert" expr ["," expr] ;

expr           = assign_expr "=>" expr                    (* lambda *)
               | assign_expr ;
assign_expr    = or_expr [ ("=" | "+=" | "-=" | "*=" | "/=") assign_expr ]
               | or_expr "<-" assign_expr ;
or_expr        = and_expr { "||" and_expr } ;
and_expr       = eq_expr { "&&" eq_expr } ;
eq_expr        = cmp_expr { ("==" | "!=") cmp_expr } ;
cmp_expr       = pipe_expr { ("<" | ">" | "<=" | ">=") pipe_expr } ;
pipe_expr      = range_expr { "|>" range_expr } ;
range_expr     = add_expr [ (".." | "..=") add_expr ] ;
add_expr       = mul_expr { ("+" | "-") mul_expr } ;
mul_expr       = unary_expr { ("*" | "/" | "%" | "@") unary_expr } ;
unary_expr     = ("-" | "!") unary_expr | postfix_expr ;
postfix_expr   = atom_expr { call | method_call | field_access | index | "?" } ;

atom_expr      = INT | FLOAT | STRING | CHAR | "true" | "false" | "none"
               | "spawn" IDENT "(" [args] ")"
               | "sync" postfix_expr
               | "signal" "(" expr ")" | "signal" block
               | "stream" "(" expr ")"
               | if_expr | match_expr
               | "new" IDENT "{" { field_init } "}"
               | IDENT "::" "<" type_args ">" "(" [args] ")"  (* turbofish *)
               | IDENT "::" IDENT                              (* namespace *)
               | "self"
               | IDENT
               | "[" [expr { "," expr }] "]"                   (* list *)
               | "#{" [expr ":" expr { "," expr ":" expr }] "}" (* map *)
               | "(" expr ")"
               | "(" expr "," expr { "," expr } ")"           (* tuple *)
               ;
```

---

## Appendix B: Compilation Pipeline

### Overview

The Mapanare compiler uses a multi-stage pipeline with an intermediate representation (MIR) between the AST and final code emission:

```
.mn source --> Lexer --> Parser --> AST --> Semantic Analysis --> MIR Lowering --> MIR Optimizer --> Emitter
                                                                                                    |--> LLVM IR --> Native Binary
                                                                                                    |--> C Source  --> gcc/clang --> Native Binary
                                                                                                    +--> WebAssembly (WAT/WASM)
```

### MIR (Mid-level Intermediate Representation)

MIR is a typed, SSA-based intermediate representation that sits between the AST and code emission. It was introduced in v0.6.0 to decouple frontend analysis from backend code generation.

**Key properties:**

- **SSA form:** Each temporary is assigned exactly once. Phi nodes merge values at control-flow join points.
- **Typed:** Every instruction carries type information from the semantic checker.
- **Basic blocks:** Code is organized into basic blocks with explicit terminators (branch, switch, return, jump).
- **Three-address form:** Operations use `%temp = op(arg1, arg2)` style instructions.

**Instruction categories:**

| Category | Instructions |
|----------|-------------|
| **Arithmetic** | `Add`, `Sub`, `Mul`, `Div`, `Mod`, `Neg` |
| **Comparison** | `Eq`, `Ne`, `Lt`, `Le`, `Gt`, `Ge` |
| **Logic** | `And`, `Or`, `Not` |
| **Memory** | `Alloca`, `Load`, `Store`, `FieldGet`, `FieldSet` |
| **Control** | `Branch`, `Jump`, `Switch`, `Return`, `Phi` |
| **Calls** | `Call`, `CallBuiltin`, `CallMethod` |
| **Types** | `StructInit`, `EnumInit`, `EnumTag`, `Cast` |
| **Agents** | `AgentSpawn`, `AgentSend`, `AgentSync` |
| **Signals** | `SignalInit`, `SignalGet`, `SignalSet`, `SignalComputed`, `SignalSubscribe` |
| **Streams** | `StreamOp` (map, filter, take, skip, collect, fold) |
| **Closures** | `ClosureCreate`, `ClosureCall`, `EnvLoad` |
| **Strings** | `InterpConcat` |

**MIR optimizer passes:**

Optimization level (`-O0` through `-O3`) gates which passes run.
`-O0` runs no passes; `-O2` is the default for `build`. See
`mapanare/mir_opt.py` for the canonical pass list.

Always-on (at `-O1` and above):

- Constant folding and propagation
- Dead code elimination
- Copy propagation
- Basic block merging
- Unreachable block removal
- Auto-StringBuilder rewrite for loop-accumulated string concat
  (v4.108.0)

Higher-level passes exist in `mir_opt.py` (strength reduction, small-
function inlining, LICM, escape analysis, string-concat rewrite).
Some are enabled only in the Python bootstrap and were disabled in
the self-hosted compiler at v4.111.0 as zero-ROI; see
`docs/roadmap/v4/v4.109.0/OPT_ROI_ANALYSIS.md` for the forensics.
LLVM's own optimization pipeline handles most lowering-friendly
rewrites at `-O2`.

> **Note (v4.58.0):** A Python source emitter
> (`mapanare/emit_python_mir.py`) existed historically as a
> legacy transpiler target. It was removed in v4.58.0. A
> regression test at `tests/test_python_emitter_deleted.py`
> prevents reintroduction.

### LLVM Native Backend

The LLVM emitter (`mapanare/emit_llvm_text.py`) translates MIR to
LLVM IR, producing native machine code. This is the production
backend.

- Agent spawn/send/sync codegen backed by the C runtime thread pool and ring buffers.
- Compile-time tensor shape verification (element-wise ops and matmul via runtime calls).
- Arena-based memory management with `MnString` bitfield heap tagging (no garbage collector; v4.100.0 removed the older tagged-pointer UB).
- Ahead-of-time compilation for deployment.
- Cross-compilation to Linux x64, macOS ARM64, Windows x64.

### C Backend (v3.0.0+)

The C emitter (`mapanare/emit_c.py`) translates MIR to portable C
source. `gcc` or `clang` then produces the native binary. The C
backend is a fallback when the LLVM toolchain is unavailable and
the primary path for platforms where the LLVM IR → object-code
route is unreliable. It shares the runtime (`libmapanare_rt.a`)
with the LLVM backend.

### WebAssembly Backend (v2.0.0+)

The WASM emitter (`mapanare/emit_wasm.py`) translates MIR to
WebAssembly text format (WAT). The `wasm_linker.py` module
links multi-module WAT into a single `.wasm` for browser or WASI
targets. See §24.

### 3-stage fixed point

The self-hosted compiler reaches a 3-stage fixed point: `stage2.ll`
and `stage3.ll` are identical in every respect the compiler controls
— same IR instructions, same block order, same metadata graph, same
line count.

- **v4.134.0:** strict byte-identical — stage2 and stage3 shared md5
  `0c00ad07fee94f98bb350b359395843b`.
- **v4.139.0–present (Dr.1):** *near fixed point* — the
  `__MN_VERSION__` build-time substitution introduces a bounded
  4-line version-metadata diff (`!"__MN_VERSION__"` vs the live
  version), so md5s differ by construction but the IR is otherwise
  identical.
- **v5.6.4–v5.6.10 (regression window):** stage3.ll regressed to
  empty / segfault under several v5.6.x emitter changes; tracked
  as Ve.1 / Ve.3 / Ve.4 in `docs/known_issues.md`.
- **v5.6.11 (Ve.4 CLOSED):** full self-compile fixed-point
  restored to **NEAR** (4 diff lines / 217,273 = 0.002%, all
  VERSION metadata). Restoration delivered by 14 LOC across
  `emit_index_get` / `emit_index_set` — load `list.elem_size`
  at runtime and stride GEP by `idx * elem_size` instead of a
  constant 8-byte stride. SROA still elides the runtime load
  for known-constant elem_size.
- **v5.7.0 (66/66 goldens):** stage2.ll = 217,879 lines /
  943 defines; fixed-point preserved at NEAR; goldens harness
  reaches **66/66 — first time in project history** with the
  Sh.7 closure (closure-typed parameters) and the B closure
  (or-pattern + identifier `None`).

The 4-line diff is a build-time artifact, not semantic codegen drift.
See `docs/roadmap/v4/v4.142.0/FIXEDPOINT_STATUS.md` and
`docs/roadmap/v5/v5.6.11/SESSION_REPORT.md` for full provenance.
`scripts/verify_fixed_point.sh` reproduces the result.
`DIFF_THRESHOLD=100` in the verifier script gates the acceptable
bound.

### Native goldens

The native goldens harness (`scripts/test_native.py`) compares
`mnc-stage1` output against the Python bootstrap on a corpus of
66 representative programs. Current pass rate: **66/66 (v5.7.0)**.
This is the first 100% native pass in project history and closes
the v4.x → v5.x parity arc; every test in the corpus that defines
"self-hosting" now passes through `mnc-stage1`.

---

## Appendix C: Reserved Keywords

This appendix lists identifiers reserved *for future use*. They are
not currently tokenized by either lexer but are treated as reserved
by convention so that future language changes will not break existing
code. For the complete list of identifiers that are **already**
tokenized and enforced as keywords today, see §2.1.1
*Reserved Keyword Master List*.

> **v4.72.0-v4.76.0 update:** `async` and `await` are now real keywords
> with full LLVM coroutine lowering (switched-resume ABI). See section
> 29 for the specification. They are no longer listed in the reserved
> table below.

| Reserved | Potential Future Use |
|---|---|
| `yield` | Generator / coroutine yield |
| `macro` | Compile-time macro system |
| `where` | Generic constraint clauses |
| `use` | Path shortening |
| `as` | Type casting / import renaming |
| `static` | Module-level mutable state |
| `unsafe` | Escape hatch for memory safety |
| `move` | Explicit ownership transfer |
| `ref` | Reference binding in patterns |
| `loop` | Infinite loop construct |
| `super` | Parent module reference |
| `crate` | Root module reference |
| `mod` | Module declaration |
| `dyn` | Dynamic dispatch |
| `box` | Heap allocation |

Note: These keywords are not currently enforced by the parser. They are reserved by convention to prevent user code from using names that may become keywords in future versions.

---

## Appendix D: Error Code Registry

See section 19.1 for the error code format. The complete registry of assigned error codes:

### Parse Errors (MN-P)

| Code | Description |
|---|---|
| `MN-P0001` | Unexpected token |
| `MN-P0002` | Unterminated string literal |
| `MN-P0003` | Invalid numeric literal |
| `MN-P0004` | Unexpected end of input |

### Semantic Errors (MN-S)

| Code | Description |
|---|---|
| `MN-S0001` | Undefined variable |
| `MN-S0002` | Type mismatch |
| `MN-S0003` | Undefined function |
| `MN-S0004` | Wrong number of arguments |
| `MN-S0005` | Assignment to immutable variable |
| `MN-S0006` | Undefined type |
| `MN-S0007` | Duplicate definition |
| `MN-S0008` | Missing trait method implementation |
| `MN-S0009` | Non-exhaustive match |
| `MN-S0010` | Invalid `?` operator context |

### Lowering Errors (MN-L)

| Code | Description |
|---|---|
| `MN-L0001` | Unsupported AST node in lowering |

### Code Generation Errors (MN-C)

| Code | Description |
|---|---|
| `MN-C0001` | LLVM IR emission failure |
| `MN-C0002` | Linking failure |

### Runtime Errors (MN-R)

| Code | Description |
|---|---|
| `MN-R0001` | Agent mailbox full |
| `MN-R0002` | Index out of bounds |
| `MN-R0003` | Division by zero |
| `MN-R0004` | Assert failure |
| `MN-R0005` | Stack overflow |

### Tooling Errors (MN-T)

| Code | Description |
|---|---|
| `MN-T0001` | Test discovery failure |
| `MN-T0002` | Benchmark failure |
