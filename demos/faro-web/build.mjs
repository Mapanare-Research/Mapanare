import path from "node:path";
import { copyFile, mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { existsSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { buildEditor } from "./desktop-editor.mjs";
import { faroFileUi } from "./vela/faro-file-ui.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const faro = path.resolve(here, "../../../Faro");
const load = createRequire(path.join(faro, "package.json"));
await buildEditor(load("typescript"), faro, path.join(here, "build"));
const { build } = await import(pathToFileURL(path.join(path.dirname(load.resolve("vite/package.json")), "dist/node/index.js")).href);
const { default: theme } = await import(pathToFileURL(path.join(faro, "tailwind.config.js")).href);
const alias = [
  { find: "virtual:faro-file-pane", replacement: path.join(here,"vela/file-pane-host.tsx") },
  { find: "@", replacement: path.join(faro, "src") },
  { find: "@faro/file-ui", replacement: path.join(faro, "packages/file-ui/src/index.ts") },
  { find: "faro-theme", replacement: path.join(faro, "src/styles.css") },
  { find: "faro-mark", replacement: path.join(faro, "src-tauri/icons/64x64.png") },
  ...["react", "react-dom/client", "lucide-react"].map(name => ({
    find: new RegExp("^" + name + "$"), replacement: load.resolve(name)
  })),
];
await build({
  root: here, configFile: false, publicDir: false, resolve: { alias },
  css: { postcss: { plugins: [
    load("tailwindcss")({ ...theme, content: [path.join(faro,"packages/file-ui/src/**/*.{ts,tsx}"), path.join(here,"build/desktop-editor.tsx"),path.join(here,"new-connection.tsx")].map(p => p.replaceAll("\\","/")) }),
    load("autoprefixer")()
  ] } },
  esbuild: { jsx: "automatic", jsxImportSource: "react" },
  plugins: [faroFileUi(), {
    name: "workspace-react-runtime",
    resolveId(id) {
      if (id === "react/jsx-runtime") return load.resolve(id);
    }
  }],
  build: { outDir: path.join(here, "dist"), emptyOutDir: true },
});
await mkdir(path.join(here, "dist"), { recursive: true });
await copyFile(path.join(here, "build/policy.wasm"), path.join(here, "dist/policy.wasm"));
const shell = path.join(here,"build/vela/shell.wasm");
if (existsSync(shell)) await copyFile(shell,path.join(here,"dist/shell.wasm"));
const pane = path.join(here,"build/vela/file-pane.wasm");
if (existsSync(pane)) await copyFile(pane,path.join(here,"dist/file-pane.wasm"));
