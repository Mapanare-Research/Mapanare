"""Check actual X11 windows inside the disposable guest's graphical session."""

import os
import subprocess
import time
from pathlib import Path


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def windows():
    result = {}
    listing = subprocess.run(["wmctrl", "-lpGx"], capture_output=True, text=True)
    for line in listing.stdout.splitlines():
        wid, desk, pid, x, y, w, h, wm_class, *_ = line.split()
        if wm_class.lower() == "vela.vela":
            result["Vela"] = (wid, int(desk), int(x), int(y), int(w), int(h))
        elif wm_class.lower() == "xclock.xclock":
            result["xclock"] = (wid, int(desk), int(x), int(y), int(w), int(h))
        elif int(pid) > 0:
            try:
                binary = Path(os.readlink(f"/proc/{pid}/exe")).name
            except (FileNotFoundError, PermissionError):
                continue
            if binary in ("faro", "photocraft"):
                result.setdefault(binary, (wid, int(desk), int(x), int(y), int(w), int(h)))
    return result


def wait_for(check, seconds=30):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = windows()
        if check(result):
            return result
        time.sleep(0.25)
    raise RuntimeError(f"Unexpected window geometry: {windows()}")


def pair(items):
    if not {"Vela", "faro", "photocraft"} <= items.keys():
        return False
    _, _, _, _, desktop_w, desktop_h = items["Vela"]
    _, fd, fx, fy, fw, fh = items["faro"]
    _, pd, px, py, pw, ph = items["photocraft"]
    return (
        fd == pd == 0
        and 0 <= fx < fx + fw <= px
        and px + pw <= desktop_w
        and 50 <= fy == py
        and fy + fh <= desktop_h
        and py + ph <= desktop_h
    )


def click(x, y):
    run("xdotool", "mousemove", str(x), str(y), "click", "1")
    # Let Tk map the launcher buttons and Openbox apply the requested window moves.
    time.sleep(0.4)


if __name__ == "__main__":
    initial = wait_for(pair)
    width = initial["Vela"][4]
    click(180, 24)  # Desk 2
    click(width - 58, 24)
    click(width - 100, 76)  # Notes gives this desk a known starting view on repeated checks.
    wait_for(lambda ws: all(ws.get(k, (None, 0))[1] == 1 for k in ("faro", "photocraft")))
    click(width - 58, 24)
    click(width - 100, 244)  # The third registered app, Clock.
    clock = wait_for(
        lambda ws: ws.get("xclock", (None, -1))[1] == 0 and ws["xclock"][4] >= width - 16
    )
    click(width - 58, 24)
    click(width - 100, 160)  # Add Faro beside Clock using the generic tiler.
    wait_for(
        lambda ws: ws.get("faro", (None, -1))[1] == 0
        and ws["xclock"][2] + ws["xclock"][4] <= ws["faro"][2]
    )
    click(width - 58, 24)  # Open the Mapanare launcher and choose its pair action.
    click(width - 100, 286)
    final = wait_for(pair)
    assert initial["faro"][0] == final["faro"][0]
    assert initial["photocraft"][0] == final["photocraft"][0]
    click(111, 24)  # Return to the original workspace.
    wait_for(pair)
    print("Boot ID", Path("/proc/sys/kernel/random/boot_id").read_text().strip())
    print("Vela session running on", run("hostname"), run("uname", "-r"))
    for app, data in final.items():
        print(app, data)
    print("Registered Clock launched and tiled", clock["xclock"])
