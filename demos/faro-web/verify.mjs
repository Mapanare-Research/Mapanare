import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { access, mkdir, mkdtemp, readFile, rm, utimes, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const here = path.dirname(fileURLToPath(import.meta.url));
const load = createRequire(path.resolve(here, "../../../Faro/package.json"));
const puppeteer = load("puppeteer-core");
const base = new URL(process.argv[2] || "http://127.0.0.1:65431");
assert.equal(base.hostname, "127.0.0.1");
const scratch = await mkdtemp(path.join(os.tmpdir(), "faro-web-check-"));
const workerName = process.platform === "win32" ? "faro-web-ftp.exe" : "faro-web-ftp";
let worker = path.join(here, "build/rust/debug", workerName);
try { await access(worker); } catch { worker = path.join(here, "target/debug", workerName); }
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",
  headless: true,
});
const id = randomUUID().slice(0, 8);
const folder = "/faro-check-" + id;
const name = "Round trip " + id + ".bin";
const file = path.join(scratch, name);
const remote = folder + "/" + name;
const downloads = path.join(scratch, "downloads");
const errors = [];
const hash = bytes => createHash("sha256").update(bytes).digest("hex");
const uploaded = Buffer.from(Array.from({ length: 65537 }, (_, i) => (i * 37 + 11) % 256));
const other = Buffer.from([255, 0, 10, 13, 1, 9]);
async function api(op, params, method = "GET") {
  const res = await fetch(base.origin + "/api/" + op + "?" + new URLSearchParams(params), {
    method, headers: { "X-Faro-Web": "1" }
  });
  assert.equal(res.status, 200, await res.clone().text());
  return res;
}
let madeFolder = false;
try {
  const page = await browser.newPage();
  page.on("pageerror", e => errors.push(e.message));
  await page.setViewport({ width: 1200, height: 760 });
  await mkdir(downloads);
  const cdp = await page.createCDPSession();
  await cdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  assert.equal((await (await api("session", {})).json()).fixture, true, "Tests require the disposable FTP account");
  await api("mkdir", { path: folder }, "POST");
  madeFolder = true;
  await page.goto(base.href);
  const pane = '[data-file-pane="remote"]';
  async function openRow(name) {
    const cell = await page.waitForSelector(pane + " ::-p-text(" + name + ")");
    await cell.click({ count: 2 });
  }
  await openRow(folder.slice(1));
  await page.waitForSelector('[data-file-path="' + folder + '"]');

  const cases = [];
  for (const exists of [false, true]) for (const policy of ["0", "1", "2"]) {
    for (const [src, dest] of [[0,0], [3,0], [-1,0], [1700000002,1700000000],
      [1700000002001,1700000000], [1700000001999,1700000000], [1700000003,1700000000000],
      [1700000000,1700000003000], [100000000000,99999999999], [99999999999,100000000000],
      [100000000001,100000000000], [-100000000000,-99999999999]]) cases.push([exists,policy,src,dest]);
  }
  const oracle = spawnSync(worker, ["oracle"], { input: JSON.stringify(cases), encoding: "utf8" });
  assert.equal(oracle.status, 0, oracle.stderr);
  const decisions = await page.evaluate(async cases => {
    const { instance } = await WebAssembly.instantiate(await (await fetch("/policy.wasm")).arrayBuffer());
    return cases.map(([exists, policy, src, dest]) =>
      ["copy","skip","overwrite"][Number(instance.exports.transfer_action(exists ? 1n : 0n, BigInt(policy), BigInt(src), BigInt(dest)))]);
  }, cases);
  assert.deepEqual(decisions, JSON.parse(oracle.stdout));

  async function choose(state) {
    const count = await page.$$eval(".record", rows => rows.length);
    const chooser = page.waitForFileChooser();
    await page.click('button[title^="Upload files"]');
    await (await chooser).accept([file]);
    await page.waitForFunction((count, state) => {
      const rows = document.querySelectorAll(".record");
      if (rows.length === count + 1 && rows[0].innerText.includes("Failed")) throw Error(document.querySelector(".issue")?.textContent);
      return rows.length === count + 1 && rows[0].innerText.includes(state);
    }, {}, count, state);
  }
  await writeFile(file, uploaded);
  await choose("Uploaded");
  await openRow(name);
  const saved = path.join(downloads, name);
  for (let i = 0; i < 100; i++) {
    try { await access(saved); break; } catch { await delay(100); }
  }
  assert.deepEqual(await readFile(saved), uploaded);
  await writeFile(file, other);
  await choose("Skipped");
  await page.select(".policy select", "1");
  await utimes(file, 1_700_000_000, 1_700_000_000);
  await choose("Skipped");
  assert.deepEqual(Buffer.from(await (await api("download", {path:remote})).arrayBuffer()), uploaded);
  await utimes(file, 2_050_000_000, 2_050_000_000);
  await choose("Replaced");
  assert.deepEqual(Buffer.from(await (await api("download", {path:remote})).arrayBuffer()), other);
  await page.select(".policy select", "2");
  await writeFile(file, uploaded);
  await choose("Replaced");
  assert.deepEqual(Buffer.from(await (await api("download", {path:remote})).arrayBuffer()), uploaded);
  const rows = (await (await api("list", {path:folder})).json()).entries;
  assert.deepEqual(rows.map(r => r.name), [name]);
  assert.deepEqual(errors, []);
  await page.screenshot({ path: path.join(here,"build/verified-browser.png") });
  console.log(JSON.stringify({ nativeRustVsBrowserWasm: cases.length, bytes: uploaded.length,
    sha256: hash(uploaded), downloadSha256: hash(await readFile(saved)), verified: ["directory navigation","browser picker upload","browser download","skip existing","replace if newer","always replace"], pageErrors: errors }));
} finally {
  try {
    if (madeFolder) {
      const rows = (await (await api("list", {path:folder})).json()).entries;
      if (rows.some(row => row.path === remote)) await api("remove", {path:remote}, "POST");
      await api("remove", {path:folder}, "POST");
    }
  } finally {
    await browser.close();
    await rm(scratch, {recursive:true, force:true});
  }
}
