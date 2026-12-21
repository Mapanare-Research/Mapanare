# Faro web workspace

This browser port uses the server controls from Faro's New Connection editor, its React file pane and its Rust FTP and SFTP libraries. A Mapanare function compiled to WebAssembly makes the browser's upload conflict decision. The native worker checks the current directory again before writing. The HTTP host starts a worker for each operation.

Open [the local workspace](http://127.0.0.1:65431/). Use **Upload** to select files, double-click a folder to navigate, or double-click a file to download. **Existing files** controls whether to skip, replace if newer, or always replace. The default workspace has a temporary FTP account and keeps its files for the lifetime of the service. Individual transfers support files up to 16 MiB. The pane also supports creating directories, renaming entries, and removing files and empty directories.

## Build and run

Use sibling checkouts named Mapanare and Faro. Faro needs its npm dependencies installed. The Wasm build uses Mapanare's Python environment, Clang 18 and wasm-ld on Linux or WSL. The FTP worker uses a native Rust toolchain. From the Mapanare checkout run:

~~~sh
bash demos/faro-web/build-wasm.sh
cargo build --locked --manifest-path demos/faro-web/Cargo.toml
node demos/faro-web/build.mjs
python -m pip install pyftpdlib
python demos/faro-web/serve.py
~~~

On Windows, run the first command in WSL and the remaining commands on Windows. The gateway also discovers a worker built using '--target-dir demos/faro-web/build/rust'.

## Use your own server

Open **New connection**. Choose **FTP**, **FTPS** or **SFTP**, enter the hostname, port and username, and choose a starting folder. SFTP accepts a password or a private key file with an optional passphrase. **Test connection** verifies login and access to the starting folder. **Connect** opens it in Faro. For a new SSH host, compare the displayed SHA-256 fingerprint with the server administrator's fingerprint. **Accept once** approves this connection. **Trust & save** remembers the fingerprint for that hostname and port in the browser.

A connected tab keeps an opaque handle across refreshes. The local gateway holds the credentials in memory and rechecks the SSH fingerprint on each connection. Disconnecting, replacing the connection, restarting the gateway, or an hour of inactivity releases the session credentials. The desktop keychain and SSH agent are outside this port.

To choose a default upstream at startup, set FARO_WEB_FTP_USER and FARO_WEB_FTP_PASS in the gateway environment and supply its hostname.

~~~sh
python demos/faro-web/serve.py --ftp-host files.example.org --ftp-port 21
~~~

The startup option defaults to explicit FTPS with hostname and certificate verification. The gateway accepts system trust roots and an optional private CA supplied through FARO_WEB_FTP_CA_PEM. For a plain FTP endpoint use '--protocol ftp'. Browser-selected connections have their own credentials and destination.

The development gateway listens on loopback. For a shared host, the [hosted deployment guide](deploy/DEPLOY.md) covers the separate HTTPS gateway, browser sessions, upstream access rules and packaging. The hosted workspace opens New Connection for each visitor and accepts public upstream addresses. You can build the package locally without deploying it.

## Verify

Run `python demos/faro-web/verify_connections.py` with the gateway running and asyncssh and pyftpdlib installed. It opens the New Connection form in Chrome and exercises both transports against local servers, including a rejected login, SSH host-key approval, password and encrypted-key authentication, transfer byte comparison, reload, and disconnect.

With the disposable workspace running, 'node demos/faro-web/verify.mjs' exercises Faro's upload picker, downloads the saved file through Chrome, checks its bytes, and compares browser Wasm decisions against native Rust taken from Faro's copy planner. Set CHROME_PATH on systems where Chrome is installed in a different location. The test creates a uniquely named scratch folder and removes it on completion.

'python demos/faro-web/verify_ftps.py' starts a separate TLS-only server with a temporary CA, checks rejection of an untrusted certificate, and compares uploaded and downloaded bytes. It uses pyftpdlib, pyOpenSSL and cryptography.

## Code reused

- `desktop-editor.mjs` builds the web dialog from the JSX in Faro's `ProfileEditor.tsx` and `HostKeyModal.tsx`. The web controller supplies the file picker, test and connect actions.
- `src/sftp.rs` uses Faro's russh, russh-keys and russh-sftp libraries. Its worker opens only the SFTP subsystem.

- Faro's 'packages/file-ui/src/components/FilePane.tsx' renders the file browser using its existing FileSystemAdapter contract.
- 'build.rs' extracts the listing types and parsers from Faro's 'src-tauri/src/remotefs' and the copy decision from 'src-tauri/src/copyto.rs' at build time. The build fails if it cannot locate these source definitions.
- 'policy.mn' is a hand port of the timestamp normalization and per-file overwrite rule. 'build-wasm.sh' compiles it with Mapanare.
- 'src/main.rs' opens passive FTP and explicit FTPS sessions through Faro's copy of suppaftp. Uploads stage bytes under a temporary name and verify the size before publication. FTP provides limited coordination with other clients writing the same names.
