# Windows desktop calculator spike

This is the first desktop application prototype for Mapanare. The window layout, button labels, event handling, and arithmetic live in `main.mn`. It imports the shared `desktop::window` module, backed by `runtime/desktop/host_win32.c`. No application-specific arithmetic is implemented in C. The same module and host also build the desktop counter example.

The prototype currently performs integer addition, subtraction, multiplication, and division, plus clear and backspace. Digits, operators, Enter, Escape, and Backspace work from the keyboard. It detects division by zero. It does not yet implement decimals, checked overflow, accessibility, themes, persistence, or an installer. This is an interaction and FFI milestone, not a finished calculator or stable desktop SDK.

## Build and run on Windows

From the repository root, with a Python environment containing Mapanare and an x86_64 Windows GNU Clang toolchain:

```powershell
./examples/desktop-calculator/build.ps1 -Clang "C:\path\to\llvm-mingw\bin\clang.exe" -RunSmoke
./build/desktop-calculator.exe
```

`build.ps1` calls the shared `scripts/build_desktop.ps1` path to emit Windows LLVM IR, link the Win32 host and Mapanare C runtime, and optionally run `smoke.ps1`. The output is under the ignored `build/` directory. The smoke opens the app, checks button arithmetic, clear, division by zero, keyboard arithmetic, backspace, and clean shutdown. It runs with a hidden process window and uses Win32 messages, so it can run unattended.

With a freshly built Windows `mnc-stage1.exe`, the same build can use the self-hosted compiler:

```powershell
./examples/desktop-calculator/build.ps1 -SelfHostedCompiler "C:\path\to\mnc-stage1.exe" -Clang "C:\path\to\llvm-mingw\bin\clang.exe" -RunSmoke
```

If Python is available only under WSL, emit the IR there first:

```bash
python -m mapanare emit-llvm examples/desktop-calculator/main.mn \
  --target x86_64-windows-gnu -o build/desktop-calculator.ll
```

Then link and test in PowerShell:

```powershell
./examples/desktop-calculator/build.ps1 -SkipEmit -Clang "C:\path\to\llvm-mingw\bin\clang.exe" -RunSmoke
```

The GNU-target compiler must be used for linking this GNU-target IR. Generated programs link against `runtime/native/mapanare_core.c`; users of the resulting executable do not need Python or the Mapanare compiler installed.

Run the repeated-event check against either build:

```powershell
./examples/desktop-calculator/stress.ps1 -Executable ./build/desktop-calculator.exe
```

It performs 100,000 state changes by alternating Clear and 7, checks every display update, and records private memory and Windows handles after warm-up. It fails if private memory grows by more than 1 MiB or the handle count grows by more than four. The shared host also passed the 100-window lifecycle check in `tests/desktop/`; neither check replaces a one-hour soak.

## Portable preview bundle

After building the executable, make a local ZIP:

```powershell
./examples/desktop-calculator/package.ps1 -Version 0.1.0
```

This writes `build/mapanare-calculator-0.1.0-win-x64.zip` with the executable and a short user README, and prints its SHA-256 hash. The packaged executable passed the GUI smoke after extraction into a separate directory. This is a portable preview; an installer, clean-machine validation, and long-running stability checks are still ahead.
## Findings and next steps

- The previously available Windows `mnc-stage1.exe` identifies itself as 5.54.0 and crashed with status `0xC0000374` while emitting this example. A fresh Win64 compiler built from this branch emits valid IR, and its calculator executable passes the GUI smoke. The old binary's crash remains unexplained, so do not use it as evidence about the current compiler.
- The Python emitter originally declared `extern "C"` String parameters as Win64 pointer arguments but called them as first-class `{ptr, i64}` values. The accompanying compiler fix routes extern calls through its existing target ABI path. The resulting IR assembles, links, and runs the GUI smoke; `tests/ffi/test_extern_win64_abi.py` covers both the ordinary Call and MIR ExternCall paths.
- The self-hosted semantic checker now registers external function declarations, and the self-hosted LLVM emitter routes declared C calls through the same target-aware ABI path. A fresh Win64 compiler emits `ptr` arguments for `String` host calls and the resulting calculator passes the GUI smoke.
- The host copies UTF-8 Mapanare strings into Windows UTF-16 controls during each call. This avoids retaining a pointer to a temporary Mapanare string. The self-hosted emitter initially placed fixed-size stack allocations inside the event loop: the default-stack executable overflowed shortly after 40,000 state changes and private memory rose with each cycle. Moving those slots to the function entry block made the same executable pass 100,000 changes with flat private memory and handles. The shared host also passed 100 sequential window opens and closes with zero measured memory and handle growth; a one-hour soak remains outstanding.
- The host is a platform proof. The proposed app SDK can put a webview renderer behind the same kind of Mapanare-facing event API, add layout/state components, and package applications without exposing native code to the app author.

The complete sequence and release gates are in `docs/roadmap/DESKTOP_APP_RESTART_PLAN.md`.
