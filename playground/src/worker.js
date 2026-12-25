/**
 * Compiles and runs Mapanare programs away from the page's main thread.
 *
 * The compiler is written in Python and runs in Pyodide. It turns a program
 * into WebAssembly text, wabt turns the text into a module, and the browser
 * runs the module.
 *
 * Messages:
 *   { type: "init" }                -> load the compiler
 *   { type: "run", code: string }   -> compile and run a program
 *
 * Responses:
 *   { type: "ready" }
 *   { type: "stdout", text: string }
 *   { type: "stderr", text: string }
 *   { type: "done", ok: boolean, elapsed: number }
 *   { type: "error", message: string }   -> the compiler could not be loaded
 */

import createWabt from "wabt";
// Written by scripts/bundle_compiler.py. The build fails when it is missing.
import compilerUrl from "../generated/compiler.zip?url";
import { createHost } from "./host.js";

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
const LARK = "lark==1.3.1";
const COMPILER_DIR = "/compiler";

// Output waits here, because a message for each printed word is slow.
const OUTPUT_LIMIT = 64 * 1024;

let compile = null;
let wabt = null;

/** The text of anything that was thrown. Not everything has a message. */
function describe(error) {
  return error?.message || String(error);
}

async function fetchCompiler() {
  const response = await fetch(compilerUrl);
  if (!response.ok) {
    throw new Error(`${response.url} answered ${response.status} ${response.statusText}`);
  }
  return response.arrayBuffer();
}

async function load() {
  const { loadPyodide } = await import(/* @vite-ignore */ `${PYODIDE_URL}pyodide.mjs`);
  const [pyodide, archive, assembler] = await Promise.all([
    loadPyodide({ indexURL: PYODIDE_URL }),
    fetchCompiler(),
    createWabt(),
  ]);
  await pyodide.loadPackage("micropip", { messageCallback: () => {} });
  await pyodide.pyimport("micropip").install(LARK);

  pyodide.unpackArchive(archive, "zip", { extractDir: COMPILER_DIR });
  pyodide.pyimport("sys").path.insert(0, COMPILER_DIR);
  const compiler = pyodide.pyimport("playground");

  wabt = assembler;
  compile = (code) => {
    const result = compiler.compile_program(code);
    try {
      return { wat: result.get("wat"), error: result.get("error") };
    } finally {
      result.destroy();
    }
  };
  // The first compilation also builds the parser, which takes a few seconds.
  const { error } = compile("fn main() {\n}\n");
  if (error) throw new Error(error);
}

function assemble(wat) {
  const module = wabt.parseWat("playground.wat", wat, {});
  try {
    module.validate();
    return module.toBinary({}).buffer;
  } finally {
    module.destroy();
  }
}

async function execute(binary) {
  let waiting = "";
  const flush = () => {
    if (waiting) self.postMessage({ type: "stdout", text: waiting });
    waiting = "";
  };
  const write = (text) => {
    waiting += text;
    if (waiting.length >= OUTPUT_LIMIT) flush();
  };

  let instance = null;
  const imports = createHost(write, () => instance.exports.memory);
  ({ instance } = await WebAssembly.instantiate(binary, imports));
  try {
    instance.exports._start();
  } finally {
    flush();
  }
}

async function run(code) {
  const start = performance.now();
  const finish = (ok) =>
    self.postMessage({ type: "done", ok, elapsed: performance.now() - start });
  const fail = (text) => {
    self.postMessage({ type: "stderr", text: `${text}\n` });
    finish(false);
  };

  let binary;
  try {
    const { wat, error } = compile(code);
    if (error) return fail(error);
    binary = assemble(wat);
  } catch (error) {
    return fail(`The compiler failed: ${describe(error)}`);
  }
  try {
    await execute(binary);
  } catch (error) {
    return fail(`Runtime error: ${describe(error)}`);
  }
  return finish(true);
}

self.onmessage = async ({ data }) => {
  if (data.type === "init") {
    try {
      await load();
      self.postMessage({ type: "ready" });
    } catch (error) {
      console.error(error);
      self.postMessage({
        type: "error",
        message: `Could not load the compiler: ${describe(error)}`,
      });
    }
  } else if (data.type === "run") {
    await run(data.code);
  }
};
