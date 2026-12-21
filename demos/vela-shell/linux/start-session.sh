#!/bin/sh
set -eu
export GDK_BACKEND=x11
export LIBGL_ALWAYS_SOFTWARE=1
export XDG_CURRENT_DESKTOP=Vela
xset s off
xset -dpms 2>/dev/null || true
if xrandr | grep -q '^Virtual-1 connected' && xrandr | grep -q '1920x1080'; then
    xrandr --output Virtual-1 --mode 1920x1080
fi
openbox --config-file /opt/vela-desktop/openbox.xml &
wm=$!
trap 'kill "$wm" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do
    if wmctrl -m 2>/dev/null | grep -q Openbox; then break; fi
    sleep .1
done
wmctrl -n 2
wmctrl -s 0
python3 /opt/vela-desktop/session.py
