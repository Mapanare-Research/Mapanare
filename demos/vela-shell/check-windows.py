"""Exercise the real Windows controls of a private Vela process."""

import ctypes as ct
import subprocess
import time
from ctypes import wintypes as win
from pathlib import Path

exe = Path(__file__).resolve().parents[2] / "build/vela-shell/Vela.exe"
ui = ct.WinDLL("user32", use_last_error=True)
callback = ct.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)


def api(name, result, *args):
    fn = getattr(ui, name)
    fn.restype, fn.argtypes = result, args
    return fn


enum = api("EnumWindows", win.BOOL, callback, win.LPARAM)
owner = api("GetWindowThreadProcessId", win.DWORD, win.HWND, ct.POINTER(win.DWORD))
child = api("GetDlgItem", win.HWND, win.HWND, ct.c_int)
message = api("SendMessageW", ct.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
show_style = api("GetWindowLongW", win.LONG, win.HWND, ct.c_int)
post = api("PostMessageW", win.BOOL, win.HWND, win.UINT, win.WPARAM, win.LPARAM)


def caption(hwnd):
    size = message(hwnd, 0x000E, 0, 0) + 1  # WM_GETTEXTLENGTH
    text = ct.create_unicode_buffer(size)
    message(hwnd, 0x000D, size, ct.addressof(text))
    return text.value


startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = 4  # show without activating
process = subprocess.Popen([str(exe)], startupinfo=startup)
frame = None
try:

    @callback
    def find_frame(hwnd, _):
        global frame
        pid = win.DWORD()
        owner(hwnd, ct.byref(pid))
        if pid.value == process.pid and caption(hwnd) == "Vela":
            frame = hwnd
            return False
        return True

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and process.poll() is None:
        enum(find_frame, 0)
        if frame and child(frame, 100):
            break
        time.sleep(0.05)
    assert frame and child(frame, 100), f"Native shell did not open (exit {process.poll()})"

    def click(number, label):
        button = child(frame, number)
        assert button and caption(button) == label, f"Missing {label} control"
        message(button, 0x00F5, 0, 0)  # BM_CLICK

    sample = ct.create_unicode_buffer("Desk one — Δ")
    message(child(frame, 100), 0x000C, 0, ct.addressof(sample))
    click(3, "Desk 2")
    click(1, "Applications")
    click(4, "Notes")
    assert caption(child(frame, 101)) == ""
    click(1, "Applications")
    click(5, "Appearance")
    click(8, "Coast")
    click(6, "Close")
    assert not show_style(child(frame, 101), -16) & 0x10000000
    click(2, "Desk 1")
    assert caption(child(frame, 100)) == sample.value
    assert show_style(child(frame, 100), -16) & 0x10000000
    print("Windows GUI passed: app launcher, both desks, palette and Unicode note retention")
finally:
    if frame:
        post(frame, 0x0010, 0, 0)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.terminate()
        process.wait()
