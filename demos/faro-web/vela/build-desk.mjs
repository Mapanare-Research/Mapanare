// Build the sibling Vela dashboard with its real splitBounds callers using Mapanare.
import path from "node:path";
import { copyFile, readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const here = import.meta.dirname;
const web = path.resolve(here, "../../../../vela/web");
const load = createRequire(path.join(web, "package.json"));
const vite = path.dirname(load.resolve("vite/package.json"));
const { build } = await import(pathToFileURL(path.join(vite,"dist/node/index.js")).href);
const out = path.resolve(here, "../build/vela");
const wasm = (await readFile(path.join(out, "layout.wasm"))).toString("base64");
const host = await readFile(path.join(here, "desk.js"), "utf8");
const shellBytes = (await readFile(path.join(out,"shell.wasm"))).toString("base64");
const shellRuntime = await readFile(path.join(here,"shell-runtime.js"),"utf8");
const frameBar = await readFile(path.join(here,"frame-bar.js"),"utf8");
const chromeCss = await readFile(path.join(here,"frame-bar.css"),"utf8");
function replaceOnce(source, old, next) {
  if (source.split(old).length !== 2) throw Error("Vela source changed near " + old);
  return source.replace(old,next);
}
const plugin = {
  name: "mapanare-vela-split",
  enforce: "pre",
  resolveId(id) {
    if (id === "virtual:vela-frame-bar" || id === "virtual:vela-shell") return "\0" + id;
  },
  load(id) {
    if (id === "\0virtual:vela-frame-bar") return frameBar;
    if (id === "\0virtual:vela-shell") return shellRuntime +
      '\nexport const shell=startShell(Uint8Array.from(atob("' + shellBytes + '"), c=>c.charCodeAt(0)));';
  },
  transformIndexHtml() { return [{tag:"style",children:chromeCss,injectTo:"head"}]; },
  transform(source, id) {
    const file = id.replaceAll("\\", "/");
    if (file.endsWith("/web/src/main.jsx")) return host + "\n" + source;
    if (file.endsWith("/shell/TopBar.jsx"))
      return replaceOnce(source,'<div className="topbar-rail">','<div className="topbar-rail"><div id="vela-window-controls" />');
    if (file.endsWith("/desktops/WindowFrame.jsx")) {
      let component = replaceOnce(source,'aria-labelledby={titleId}','aria-label={title}');
      component = replaceOnce(component,'<header\n        className="window-bar"',
        '<FrameBar frame={frame} placed={placed} selected={selected}><header\n        className="window-bar"');
      component = replaceOnce(component,'</header>','</header></FrameBar>');
      return 'import {FrameBar} from "virtual:vela-frame-bar";\n' + component;
    }
    if (!file.endsWith("/web/src/desktops/window-state.js")) return;
    const start = source.indexOf("export function splitBounds(area, ratio, side, gutter = 8) {");
    const end = source.indexOf("\n}", start);
    if (start < 0 || end < 0 || !source.slice(start, end).includes("usable - MIN_WIDTH"))
      throw Error("Review the updated Vela splitBounds implementation before building.");
    const kernel = `
const wasmBytes = Uint8Array.from(atob("${wasm}"), c => c.charCodeAt(0));
const layout = new WebAssembly.Instance(new WebAssembly.Module(wasmBytes)).exports;
export function splitBounds(area, ratio, side, gutter = 8) {
  const width = BigInt(Math.round(area.width)), gap = BigInt(gutter);
  const left = layout.left_width(width, ratio, gap);
  const primary = side === 'primary';
  return {x: primary ? 0 : Number(layout.right_x(left, gap)), y: 0,
    width: Number(primary ? left : layout.right_width(width, left, gap)),
    height: Number(layout.pane_height(BigInt(Math.round(area.height))))};
}`;
    return source.slice(0,start) + kernel + source.slice(end+2);
  }
};
await build({root:web, configFile:path.join(web,"vite.config.js"), plugins:[plugin],
             build:{outDir:path.join(out,"desk"),emptyOutDir:true}});
// Keep the Mapanare desktop available when rebuilding the local dashboard.
try {
  await copyFile(path.resolve(here, "../../../build/vela-shell/Vela.html"),
                 path.join(out, "desk/assets/vela-shell.html"));
} catch (error) {
  if (error.code !== "ENOENT") throw error;
}
