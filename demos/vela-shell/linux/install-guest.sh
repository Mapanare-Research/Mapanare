#!/bin/sh
# Run inside the dedicated Multipass guest, from the transferred bundle.
set -eu
test "$(id -u)" = 0
test "$(hostname -s)" = vela-mapanare
id vela >/dev/null 2>&1 || useradd --create-home --shell /bin/bash vela
install -d /opt/vela-desktop /etc/lightdm/lightdm.conf.d
install -m 0644 libvela-desktop.so session.py /opt/vela-desktop/
install -m 0755 start-session.sh /opt/vela-desktop/
python3 - <<'PY'
from pathlib import Path
import xml.etree.ElementTree as ET
ns = 'http://openbox.org/3.4/rc'
ET.register_namespace('', ns)
tree = ET.parse('/etc/xdg/openbox/rc.xml')
apps = tree.find(f'{{{ns}}}applications')
app = ET.SubElement(apps, f'{{{ns}}}application', {'class':'*', 'type':'normal'})
ET.SubElement(app, f'{{{ns}}}decor').text = 'no'
ET.SubElement(app, f'{{{ns}}}maximized').text = 'no'
tree.write('/opt/vela-desktop/openbox.xml', encoding='utf-8')
PY
cat >/usr/share/xsessions/vela.desktop <<'EOF'
[Desktop Entry]
Name=Vela
Exec=/opt/vela-desktop/start-session.sh
TryExec=/opt/vela-desktop/start-session.sh
Type=Application
DesktopNames=Vela
EOF
cat >/etc/lightdm/lightdm.conf.d/90-vela.conf <<'EOF'
[Seat:*]
autologin-user=vela
autologin-session=vela
user-session=vela
autologin-user-timeout=0
allow-guest=false
xserver-allow-tcp=false
EOF
systemctl enable lightdm
systemctl set-default graphical.target
# Hyper-V's EFI framebuffer initially reports 1024x768. The guest uses its
# matching hyperv_drm driver for the two large native application windows.
modinfo hyperv_drm >/dev/null
printf '%s\n' hyperv_drm >/etc/modules-load.d/vela-display.conf
cat >/etc/default/grub.d/91-vela-display.cfg <<'EOF'
GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT video=Virtual-1:1920x1080"
EOF
update-grub
