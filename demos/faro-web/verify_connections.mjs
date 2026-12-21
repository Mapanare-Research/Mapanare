import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { readFile, unlink } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";

const here = path.dirname(fileURLToPath(import.meta.url));
const load = createRequire(path.resolve(here,"../../../Faro/package.json"));
const browser = await load("puppeteer-core").launch({headless:true,executablePath:process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe"});
const env = process.env;
const url = env.FARO_WEB_TEST_URL || "http://127.0.0.1:65431/";
assert.equal(new URL(url).hostname,"127.0.0.1");
const file=path.join(env.TEST_ROOT,"round-trip.bin");
const download=path.join(env.TEST_ROOT,"downloads","round-trip.bin");
const dlg='[role=dialog]';
const errors=[];
try {
  const page = await browser.newPage();
  page.on("pageerror",e=>errors.push(e.message));
  page.setDefaultTimeout(12000);
  await page.setViewport({width:1220,height:790});
  const dev=await page.createCDPSession();
  await dev.send("Browser.setDownloadBehavior",{behavior:"allow",downloadPath:path.dirname(download)});
  await page.goto(url);
  async function button(text) {
    const el=await page.waitForFunction(label=>Array.from(document.querySelectorAll("button")).find(b=>b.offsetWidth>0 && !b.disabled && b.textContent.trim()===label),{},text);
    await el.asElement().click();
  }
  async function fill(selector,value) {
    const el=await page.waitForSelector(dlg+" "+selector);
    await el.focus(); await page.keyboard.down("Control"); await page.keyboard.press("a"); await page.keyboard.up("Control"); await el.type(value);
  }
  async function enter(proto,key=false) {
    await button("New connection"); await button(proto);
    await fill('input[placeholder="my-prod-box"]',"My "+proto);
    await fill('input[placeholder="example.com"]',"127.0.0.1");
    await fill('input[type=number]',env["TEST_"+proto]);
    await fill('input[placeholder="'+(proto==="SFTP"?"root":"anonymous")+'"]',env.TEST_USER);
    await fill('input[placeholder="'+(proto==="SFTP"?".":"/")+'"]',"/inbox");
    if (key) {
      await page.select(dlg+" select","key");
      await (await page.$(dlg+' input[type=file]')).uploadFile(path.join(env.TEST_ROOT,"client.key"));
    }
    await fill('input[type=password]',key?env.TEST_PHRASE:env.TEST_PASS);
  }
  async function state(message) {
    await page.waitForFunction(s=>document.querySelector(".dialog-status")?.textContent.includes(s),{},message);
  }
  async function mounted(proto) {
    await page.waitForFunction(p=>document.querySelector("h1")?.textContent==="My "+p,{},proto);
    await page.waitForSelector('[data-file-path="/inbox"] ::-p-text('+proto.toLowerCase()+'.txt)');
  }
  async function transfer() {
    const chooser=page.waitForFileChooser();
    await page.click('button[title^="Upload files"]'); await (await chooser).accept([file]);
    await page.waitForFunction(()=>document.querySelector(".record")?.textContent.includes("Uploaded"));
    const row=await page.waitForSelector('[data-file-pane] ::-p-text(round-trip.bin)');
    await row.click({count:2});
    const source=await readFile(file);
    let data;
    for(let i=0;i<100;i++){
      try { data=await readFile(download); if (data.length===source.length) break; }
      catch(error){ if (error.code!=="ENOENT" && error.code!=="EBUSY") throw error; }
      await delay(100);
    }
    assert.ok(data?.equals(source),"Completed browser download differs from the uploaded file");
    await unlink(download);
  }
  await enter("FTP");
  await fill('input[type=password]',"invalid");
  await button("Test connection");
  await page.waitForFunction(()=>document.querySelector(".dialog-status")?.textContent.length>0);
  assert.ok(!await page.$(".dialog-status.success"));
  await fill('input[type=password]',env.TEST_PASS); await button("Test connection"); await state("Connection works");
  await button("Connect"); await mounted("FTP"); await transfer();
  const ftpId=await page.evaluate(()=>sessionStorage.getItem("faro.web.connection"));
  await page.reload(); await mounted("FTP");
  await enter("SFTP"); await button("Connect");
  await page.waitForSelector("::-p-text(Unknown host)");
  assert.ok((await page.evaluate(()=>document.body.innerText)).includes(env.TEST_PIN));
  await button("Reject"); await state("rejected");
  await button("Connect"); await button("Trust & save"); await mounted("SFTP"); await transfer();
  const stale=await fetch(new URL("/api/list?path=/",url),{headers:{"X-Faro-Web":"1","X-Faro-Connection":ftpId}});
  assert.equal(stale.status,410);
  const second=await browser.newPage(); await second.goto(url);
  await second.waitForSelector("h1"); assert.notEqual(await second.$eval("h1",el=>el.textContent),"My SFTP");
  await second.close();
  async function disconnect() {
    await button("Disconnect");
    await page.waitForFunction(()=>!sessionStorage.getItem("faro.web.connection") && document.querySelector("h1")?.textContent==="FTP workspace");
  }
  await disconnect(); await enter("SFTP",true);
  await button("Test connection"); await state("Connection works"); await button("Connect"); await mounted("SFTP");
  await disconnect(); await button("New connection");
  await page.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations !== Infinity).map(a=>a.finished.catch(()=>{}))));
  await page.screenshot({path:path.join(here,"build/new-connection.png")});
  assert.deepEqual(errors,[]);
  console.log("Passed: FTP login failure and recovery, FTP and SFTP browser upload/download, initial folder, host-key rejection and trust, encrypted SSH key, reload, disconnect, and tab isolation.");
} finally { await browser.close(); }
