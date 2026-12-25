/**
 * Loads the built site in a real browser and runs every example.
 *
 * Usage: npm run build && npm run check
 *
 * Uses the Chrome or Edge that is installed; set PLAYGROUND_BROWSER to a
 * Playwright channel name to choose. The page gets Pyodide from its CDN and
 * lark from PyPI, as visitors do, so the check needs a network connection.
 */

import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { EXAMPLES } from "../src/examples.js";
import { EXPECTED_OUTPUT } from "./expected-output.js";

const DIST = fileURLToPath(new URL("../dist", import.meta.url));
// GitHub Pages serves the site below the repository's name, which breaks
// addresses that only work at the root.
const BASE = "/Mapanare/";
const CHANNELS = process.env.PLAYGROUND_BROWSER
  ? [process.env.PLAYGROUND_BROWSER]
  : ["chrome", "msedge"];

const LOAD_TIMEOUT = 120_000;
const RUN_TIMEOUT = 30_000;

const CONTENT_TYPES = {
  ".css": "text/css",
  ".html": "text/html",
  ".js": "text/javascript",
};

/** Programs that must fail, with a part of the message that they must show. */
const FAILING_PROGRAMS = [
  ["a syntax error", "fn main( {", "playground.mn:1:"],
  ["a type error", 'fn main() {\n    let x: Int = "text"\n}', "playground.mn:2:"],
  ["a runtime error", "fn main() {\n    let items = [1]\n    print(items[5])\n}", "Runtime error: "],
  ["an unsupported feature", 'fn main() {\n    let ages = #{"Ana": 3}\n    print(ages["Ana"])\n}', "not supported"],
];

async function serve() {
  const server = createServer(async (request, response) => {
    const { pathname } = new URL(request.url, "http://localhost");
    try {
      if (!pathname.startsWith(BASE)) throw new Error("outside the site");
      const name = decodeURIComponent(pathname.slice(BASE.length)) || "index.html";
      const file = normalize(join(DIST, name));
      if (!file.startsWith(DIST + sep)) throw new Error("outside the site");
      const body = await readFile(file);
      const type = CONTENT_TYPES[extname(file)] ?? "application/octet-stream";
      response.writeHead(200, { "Content-Type": type }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return server;
}

async function launch() {
  const problems = [];
  for (const channel of CHANNELS) {
    try {
      return await chromium.launch({ channel });
    } catch (error) {
      problems.push(`${channel}: ${error.message.split("\n")[0]}`);
    }
  }
  throw new Error(`No browser could be started.\n${problems.join("\n")}`);
}

/**
 * The first visit installs a service worker, which then reloads the page. Doing
 * that in a page of its own keeps the reload from interrupting a check.
 */
async function installServiceWorker(context, address) {
  const page = await context.newPage();
  await page.goto(address);
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
  await page.close();
}

/** Click Run, and return what the finished program left on the page. */
async function runProgram(page) {
  await page.click("#btn-run");
  await page.waitForSelector("#output .out-info, #output .out-warn", { timeout: RUN_TIMEOUT });
  return page.evaluate(() => {
    const text = (selector) =>
      [...document.querySelectorAll(selector)].map((element) => element.textContent).join("");
    return {
      ok: document.querySelector("#output .out-info") !== null,
      stdout: text("#output .out-stdout"),
      stderr: text("#output .out-error"),
    };
  });
}

async function check(page, address) {
  const failures = [];
  const report = (name, problem) => {
    console.log(`${problem ? "FAIL" : "ok  "}  ${name}`);
    if (problem) failures.push(`${name}: ${problem}`);
  };

  await page.goto(address);
  await page.waitForSelector("#status.ready, #status.error", { timeout: LOAD_TIMEOUT });
  if (await page.$("#status.error")) {
    return [`the page did not start: ${await page.textContent("#output")}`];
  }
  report("the page starts", null);

  for (const [index, { name }] of EXAMPLES.entries()) {
    await page.selectOption("#examples", String(index));
    const { ok, stdout, stderr } = await runProgram(page);
    const right = ok && stderr === "" && stdout === EXPECTED_OUTPUT[name];
    report(name, right ? null : `printed ${JSON.stringify(stdout + stderr)}`);
  }

  for (const [name, code, message] of FAILING_PROGRAMS) {
    await page.evaluate((insert) => {
      const { view } = window.__mnPlayground;
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert } });
    }, code);
    const { ok, stderr } = await runProgram(page);
    const right = !ok && stderr.includes(message);
    report(name, right ? null : `ok=${ok}, showed ${JSON.stringify(stderr)}`);
  }
  return failures;
}

const server = await serve();
let failures;
try {
  const browser = await launch();
  try {
    const address = `http://localhost:${server.address().port}${BASE}`;
    const context = await browser.newContext();
    await installServiceWorker(context, address);
    const page = await context.newPage();
    page.on("console", (message) => {
      if (message.type() === "error") console.log(`console: ${message.text()}`);
    });
    failures = await check(page, address);
  } finally {
    await browser.close();
  }
} finally {
  server.close();
  server.closeAllConnections();
}

if (failures.length > 0) {
  console.error(`\n${failures.length} failed:\n${failures.join("\n")}`);
  process.exitCode = 1;
}
