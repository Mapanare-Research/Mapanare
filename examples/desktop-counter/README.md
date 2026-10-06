# Desktop counter

This second app uses the same `desktop::window` module, Win32 host, C runtime, and `scripts/build_desktop.ps1` path as the calculator. Its UI and counter behavior are entirely in `main.mn`; there is no counter-specific C code.

From the repository root on Windows, with a Windows GNU Clang toolchain and a freshly built Windows self-hosted compiler:

```powershell
./examples/desktop-counter/build.ps1 -SelfHostedCompiler ./build/mnc-stage1-win64.exe -Clang "C:\path\to\llvm-mingw\bin\clang.exe" -RunSmoke
```

Omit `-SelfHostedCompiler` if a Python environment with Mapanare is available. The smoke checks increment, decrement, reset, and clean shutdown. The module API and limitations are documented in `stdlib/desktop/README.md`.
