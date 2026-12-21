# Vela desktop in Mapanare

On Windows, run `demos/vela-shell/linux/open-vm.ps1` to open the installed Ubuntu guest in Hyper-V. It signs into Vela and starts native Faro 1.4.19 and PhotoCraft 0.23.1 side by side. **Applications → Tile Faro + PhotoCraft** opens the pair from either workspace.

The same source produces `build/vela-shell/Vela.exe`, `libvela-desktop.so`, and `Vela.html`. The HTML includes WebAssembly and its built-in apps work offline. With the local Faro/PhotoCraft demo services running, open [the tiled browser desktop](http://127.0.0.1:65441/assets/vela-shell.html?pair=1). The desktop build copies the export to the existing Vela dashboard’s assets when that dashboard has been built. The web apps trust this loopback origin for embedding and image handoff. A standalone copy of the HTML can launch that local tiled desk from its Applications menu.

`desktop.mn` defines the system bar, workspaces, launcher, app selection and tile geometry. `vela_action` handles user commands and `vela_draw` describes the screen. The Linux build uses native machine code with a Tk/X11 host and Openbox. LightDM starts that session at boot under the unprivileged `vela` account. The browser host implements the same window placement with live app frames. The Windows executable uses Win32 controls and opens external apps through the system browser.

Each desk retains its note until the session closes. Appearance changes the palette across desks. In the guest, the Faro and PhotoCraft commands launch installed Linux binaries and preserve their windows across workspace switches. PhotoCraft uses Mesa software rendering in this VM.

## Register an app

`apps.mn` lists the apps in launcher order. For an installed Linux app with a local web version, add the next index to `visit_app`. Clock is the working example.

```mapanare
if index == 2:
    return application(query, "Clock", "xclock", "http://127.0.0.1:65444/vela-clock.html", 160)
```

The last argument is the minimum window width in pixels. The Linux host uses the executable name as the X11 window class. Use `configured_app` for a different class, a distinct standalone web URL, or a PNG transfer role. Faro supplies the file and PhotoCraft receives it. The browser checks the sending window and its declared origin before forwarding the transfer.

After rebuilding, open **Desk 2 → Applications → Clock**, then choose **Applications → Faro** to tile them. Desk 1 retains the photo workspace. Linux uses Ubuntu's `xclock` from `x11-apps`. The browser version shows the local time and date. Serve the exported files for Clock with `python -m http.server 65444 --bind 127.0.0.1 --directory build/vela-shell` alongside the local Faro and PhotoCraft services.

## Build and check

From the Mapanare repository root on Windows with the development WSL environment:

```powershell
wsl bash demos/vela-shell/build.sh
python demos/vela-shell/check-windows.py
node demos/vela-shell/check-browser.mjs
node demos/vela-shell/check-browser.mjs --apps
```

The build uses the repository’s Python bootstrap compiler, Clang 18, wasm-ld and MinGW-w64. It also accepts the repository’s local LLVM-MinGW bundle. The native check uses Windows and the Python standard library. The offline browser check uses the sibling Faro checkout’s puppeteer-core and local Chrome.

## Recreate the Linux guest

On a machine with Windows Hyper-V, Multipass using its Hyper-V driver, GitHub CLI and the development WSL toolchain, run `demos/vela-shell/linux/new-vm.ps1`. It downloads the two pinned releases, verifies their SHA-256 digests and provisions a new `vela-mapanare` guest with 2 vCPUs, 4 GB RAM and a 14 GB virtual disk. The Hyper-V display and guest graphics driver are configured for 1920×1080. The script leaves an existing VM with that name intact.

To verify the graphical session, run the following with the VM running and the tiled workspace visible. It exercises desktop switching and the launcher with real pointer input and checks the positions and process identities of the resulting windows.

```powershell
multipass exec vela-mapanare --working-directory /home/ubuntu/vela-session -- sudo install -m 0644 check-session.py /opt/vela-desktop/
multipass exec vela-mapanare -- sudo -u vela env DISPLAY=:0 XAUTHORITY=/home/vela/.Xauthority python3 /opt/vela-desktop/check-session.py
```
