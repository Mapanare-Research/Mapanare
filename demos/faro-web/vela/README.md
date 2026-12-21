# Local Vela photo desk

The demo builds the sibling Vela desktop with Mapanare's split-window geometry and runs an independent Vela data directory. Faro and the official PhotoCraft 0.23.1 web editor open on separate loopback origins. Faro starts a disposable FTP server with a sample named `Sierra.png`.

Double-click a PNG in Faro, or focus its file row and press **Enter**. Edit the active layer in PhotoCraft and use **File → Export → Quick Export as PNG**. Choose **Save copy to Faro** in the lower-right corner of the editor. Faro writes a uniquely named PNG beside the source and refreshes the listing. The PNG contains the composited image. The editor receives the selected file and a reply channel scoped to that file's folder. Faro retains the connection credentials.

The Faro menu at the left of the file toolbar contains **New connection…**. PhotoCraft uses its own menu across the top of its window. The selected docked window’s minimize, maximize or restore, and close controls live in Vela’s system bar. Floating windows retain a draggable title bar.

## Authoring the desktop in Mapanare

Edit `desktop_appearance` in `shell.mn` to change the system bar height, its background, and the window corners. For example, `theme_value("window-radius", "0px")` gives every app square corners. The same file defines the window title policy, Faro connection menu, and PNG activation rule. Edit `layout.mn` to change the split geometry. Rebuild with the three build commands below, then reload the desk. The browser runs both Mapanare modules as WebAssembly. Faro and PhotoCraft explicitly tell Vela when their own menu can serve as the title row. This works even for PhotoCraft's menu, which is drawn into a canvas.

Faro’s file pane in Vela runs `file-pane.mn`. Its `draw_file_row` declares the visible fields for Details, List, and Grid. The module filters the directory, orders files and folders, handles click and keyboard selection, and chooses whether to navigate, open the editor, or download. To change the desktop’s Details layout, edit the field order in that function and rebuild. The column headings and rows follow the same template.

The browser host draws the fields using Faro’s icons and inline editor, supplies locale-aware text comparison, and passes input to WebAssembly. The toolbar, dialogs, transfer queue and host still use React. PhotoCraft runs the Rust editor and the local gateway handles FTP/SFTP. The integration adds hooks to the local web build of Faro’s file UI. The build checks each source insertion point against the sibling checkout.

## Run locally

Use sibling Mapanare, Vela and Faro checkouts with their existing demo/developer dependencies. Build Faro’s native worker, transfer policy and frontend following the parent README. From Mapanare on Windows, prepare and launch the desk:

```powershell
New-Item -ItemType Directory -Force demos/faro-web/build/vela
gh release download v0.23.1 --repo storytold/photocraft -p photocraft-web-0.23.1.zip --dir demos/faro-web/build/vela --skip-existing
wsl bash demos/faro-web/vela/build-layout.sh
node demos/faro-web/vela/build-desk.mjs
node demos/faro-web/build.mjs
..\vela\.venv\Scripts\python.exe demos/faro-web/vela/local.py
```

Open [the desk](http://127.0.0.1:65441/) after the launcher prints its ready URL. Its three loopback ports are 65441–65443. The launcher verifies the release archive digest and mirrors the bundled eframe helper at the relative path imported by this release. Set `FARO_PYTHON` to a Python with pyftpdlib if Faro's local test environment is elsewhere. Closing the launcher ends the sample FTP session and releases its files. Download any copies you want to keep first.

With the two windows side by side, run `node demos/faro-web/vela/verify.mjs`. To use another desk, pass its ID as the final argument. The test opens a separate Chrome profile, verifies the three file views, sorting, filtering, folder navigation and range selection, then opens the PNG with Enter. It inverts the layer in PhotoCraft, saves a copy through Faro, checks every downloaded pixel and reopens the result with a double-click. A screenshot of both windows is saved in `build/vela/round-trip.png`.
