# Windows desktop window module

`desktop::window` is a small public Mapanare API for native Windows examples. It is backed by `runtime/desktop/host_win32.c`. An application imports the functions it uses:

```mapanare
import desktop::window { open, label, button, set_text, next_event }

fn main():
    if open("Example", 300, 180) == 0:
        return
    label(100, "Ready", 20, 20, 250, 40)
    button(1, "Go", 20, 80, 100, 40)
    let mut running: Bool = true
    while running:
        let event: Int = next_event()
        if event < 0:
            running = false
        if event == 1:
            set_text(100, "Clicked")
```

`open`, `label`, `button`, and `set_text` return `1` on success and `0` on failure. `next_event` blocks until a button is clicked or a key is typed. It returns the button ID for a click, `1024 + ASCII code` for printable ASCII keys, Backspace (`8`), Enter (`13`), or Escape (`27`), and `-1` after the window closes. `key_code(event)` returns that ASCII code or `-1` for a button or close event, so apps need not decode the offset themselves. Control IDs must be unique integers from 0 through 255. Coordinates and sizes use pixels. Text is copied from UTF-8 Mapanare strings into Windows Unicode controls, so the host does not retain application string pointers.

Build from the repository root with a Windows-target compiler and a Windows GNU Clang toolchain:

```powershell
./scripts/build_desktop.ps1 -Source ./examples/desktop-counter/main.mn -Name desktop-counter -SelfHostedCompiler ./build/mnc-stage1-win64.exe -Clang "C:\path\to\llvm-mingw\bin\clang.exe"
./build/desktop-counter.exe
```

Omit `-SelfHostedCompiler` to emit IR with the Python bootstrap. The script links the shared host and Mapanare C runtime and writes `build/<name>.exe`. The calculator and counter examples include app-specific `build.ps1 -RunSmoke` wrappers and automated GUI tests.

This initial API supports one window at a time with labels, buttons, and basic ASCII key events. It has no text field, Unicode text-input method support, layout manager, theme, accessibility layer, or installer. The current host uses the process message queue and must run on the UI thread. The `tests/desktop/window_lifecycle.ps1` check passed 100 sequential windows in one process with flat memory and handles. A one-hour soak and clean-machine validation remain gates before treating this as a stable SDK.
