# Windows desktop lifecycle check

`window_lifecycle.mn` opens 100 windows in one process. The PowerShell driver closes each window, checks that the next window appears with the expected label, and compares private memory and handle counts between cycles 5 and 99. It fails if memory rises by more than 1 MiB or handles by more than four.

From the repository root, with a fresh Windows `mnc-stage1.exe` and Windows GNU Clang:

```powershell
./scripts/build_desktop.ps1 -Source ./tests/desktop/window_lifecycle.mn -Name desktop-lifecycle -SelfHostedCompiler ./build/mnc-stage1-win64.exe -Clang "C:\path\to\llvm-mingw\bin\clang.exe"
./tests/desktop/window_lifecycle.ps1 -Executable ./build/desktop-lifecycle.exe
```

On the current branch, both the self-hosted and Python-bootstrap builds passed 100 cycles with zero measured private-memory and handle growth after warm-up. This checks sequential windows in one process; it does not establish multi-window support, long-run stability, or behavior on a clean Windows machine.
