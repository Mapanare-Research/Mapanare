import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import path from "node:path";
import {setTimeout as pause} from "node:timers/promises";
const here=import.meta.dirname;
const output=path.resolve(here,"../build/vela");
const load=createRequire(path.resolve(here,"../../../../Faro/package.json"));
const hub="http://127.0.0.1:65441", gateway="http://127.0.0.1:65442";
const browser=await load("puppeteer-core").launch({headless:true,
  executablePath:process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",
  args:["--enable-unsafe-swiftshader","--disable-webgpu"]});
const page=await browser.newPage();
async function download(name) {
  const res=await fetch(gateway+"/api/download?"+new URLSearchParams({path:"/"+name}),{headers:{"X-Faro-Web":"1"}});
  assert.equal(res.status,200);
  return Buffer.from(await res.arrayBuffer());
}
const hash=data=>createHash("sha256").update(data).digest("hex");
async function key(...keys) {
  for (const k of keys.slice(0,-1)) await page.keyboard.down(k);
  await page.keyboard.press(keys.at(-1));
  for (const k of keys.slice(0,-1).reverse()) await page.keyboard.up(k);
  await pause(300);
}
try {
  page.on("pageerror",e=>console.error("Browser:",e.message));
  await page.setViewport({width:1920,height:1040,deviceScaleFactor:1});
  const session=await (await fetch(hub+"/api/session",{headers:{"X-Vela-Bootstrap":"1"}})).json();
  const desk=await (await fetch(hub+"/api/desktops",{headers:{Authorization:"Bearer "+session.token}})).json();
  const original=await download("Sierra.png");
  await page.goto(hub+"/desktops/"+encodeURIComponent(process.argv[2] || desk.defaultId));
  const faro=await page.waitForFrame(f=>f.url()===gateway+"/",{timeout:35000});
  const photo=await page.waitForFrame(f=>f.url()==="http://127.0.0.1:65443/",{timeout:30000});
  const editor=await page.waitForFrame(f=>f.url().includes(":65443/editor/"));
  await editor.waitForFunction(()=>document.querySelector("canvas") && !document.querySelector("#photocraft_loading"),{timeout:60000});
  if(await page.$(".welcome-close")) await page.click(".welcome-close");
  await page.waitForFunction(()=>document.querySelectorAll(".window-frame iframe[data-app-title-row]").length===2 &&
    document.querySelector("#vela-window-controls .window-controls") && !document.querySelector(".window-frame .window-bar"));
  const shellStyle = await page.evaluate(() => ({
    radius:getComputedStyle(document.querySelector(".window-frame")).borderTopLeftRadius,
    declaredRadius:document.documentElement.style.getPropertyValue("--vela-window-radius"),
    barHeight:getComputedStyle(document.querySelector(".topbar")).height,
    declaredHeight:document.documentElement.style.getPropertyValue("--vela-bar-height"),
  }));
  assert.ok(shellStyle.declaredRadius && shellStyle.declaredHeight);
  assert.equal(shellStyle.radius,shellStyle.declaredRadius);
  assert.equal(shellStyle.barHeight,shellStyle.declaredHeight);
  assert.equal(await faro.$(".appbar,.viewhead"),null);
  assert.equal(await photo.$eval("aside",el=>el.getBoundingClientRect().height),0);
  await faro.click("summary[aria-label='Faro menu']");
  await faro.click("::-p-text(New connection…)");
  await faro.waitForSelector('[role="dialog"]');
  await faro.click("::-p-text(Cancel)");
  const row = ".mn-file-row";
  await faro.waitForSelector(row+'[data-path="/Sierra.png"]');
  const columnNames = () => faro.$$eval('.mn-file-row[data-path="/Sierra.png"] > [data-field]',cells=>cells.map(cell=>cell.dataset.field));
  assert.deepEqual(await columnNames(),["name","modified","size"]);
  await faro.click('button[title="Grid view"]');
  assert.deepEqual(await columnNames(),["name"]);
  await faro.click('button[title="List view"]');
  assert.deepEqual(await columnNames(),["name","size"]);
  await faro.click('button[title="Details view"]');
  const names = () => faro.$$eval(".mn-file-row",nodes=>nodes.map(n=>n.dataset.path));
  const initial = await names();
  await faro.click('[data-col="name"] button');
  const descending = await names();
  assert.ok(descending.indexOf("/releases") < descending.indexOf("/assets"));
  assert.ok(descending.indexOf("/assets") < descending.indexOf("/Sierra.png"));
  await faro.click('[data-col="name"] button');
  assert.deepEqual(await names(),initial);
  await faro.click(row+'[data-path="/assets"]',{count:2});
  await faro.waitForSelector(row+'[data-path="/assets/palette.json"]');
  await faro.focus("[data-file-pane]");
  await key("Backspace");
  await faro.waitForSelector(row+'[data-path="/Sierra.png"]');

  await faro.click(row+'[data-path="/assets"]');
  await page.keyboard.down("Shift");
  try { await faro.click(row+'[data-path="/README.md"]'); } finally { await page.keyboard.up("Shift"); }
  const selected = () => faro.$$eval('.mn-file-row[aria-selected="true"]',nodes=>nodes.map(n=>n.dataset.path));
  assert.deepEqual(await selected(),initial.slice(initial.indexOf("/assets"),initial.indexOf("/README.md")+1));
  await page.keyboard.down("Control");
  try { await faro.click(row+'[data-path="/README.md"]'); } finally { await page.keyboard.up("Control"); }
  assert.ok(!(await selected()).includes("/README.md"));
  await key("End");
  assert.deepEqual(await selected(),[initial.at(-1)]);
  await key("Home");
  await key("Shift","ArrowDown");
  assert.deepEqual(await selected(),initial.slice(0,2));

  await faro.type('[aria-label="Filter this folder"]',"SiErRa.pNg");
  assert.deepEqual(await names(),["/Sierra.png"]);
  await faro.focus("[data-file-pane]");
  await key("Home");
  await key("Enter");
  await photo.waitForFunction(()=>document.querySelector("iframe").title==="PhotoCraft editor — Sierra.png",{timeout:10000});
  await faro.click('button[title="Clear filter"]');
  await pause(900);
  const bounds=await page.$$eval("iframe.window-frame-app",nodes=>nodes.map(n=>{
    const {x,y,width,height}=n.getBoundingClientRect();return {title:n.title,x,y,width,height};
  }));
  assert.equal(bounds.length,2);
  const [left,right]=bounds.sort((a,b)=>a.x-b.x);
  assert.equal(left.title,"Faro");assert.equal(right.title,"PhotoCraft");
  assert.ok(right.x>=left.x+left.width-1 && Math.abs(right.y-left.y)<2);
  console.log("Vela windows:",bounds);
  // Invert the active raster layer through PhotoCraft's own shortcut.
  await editor.focus("canvas");
  await key("Control","i");
  // Invoke the editor's PNG encoder through its command palette.
  const canvas=await editor.$("canvas");
  const box=await canvas.boundingBox();
  // Use the magnifier next to the workspace selector in PhotoCraft 0.23.1.
  await page.mouse.click(box.x+box.width-159,box.y+16);
  await pause(400);
  await page.keyboard.type("quick export as png",{delay:35});
  await pause(400);
  await page.screenshot({path:path.join(output,"editor-command.png")});
  await key("Enter");
  await photo.waitForSelector("button:not([hidden])",{timeout:8000});
  await photo.click("button");
  await photo.waitForFunction(()=>document.querySelector("output").textContent.startsWith("Saved in Faro:"),{timeout:10000});
  const name=(await photo.$eval("output",el=>el.textContent)).split(": ")[1];
  await faro.waitForSelector("::-p-text("+name+")");
  const records=await faro.$$eval(".record",rows=>rows.map(row=>row.innerText));
  assert.ok(records.some(row=>row.includes("Sierra.png") && row.includes("Downloaded")));
  assert.ok(records.some(row=>row.includes(name) && row.includes("Uploaded")));
  const copy=await download(name);
  assert.equal(hash(await download("Sierra.png")),hash(original));
  const metrics=await page.evaluate(async ([a,b])=>{
    async function pixels(encoded){
      const img=await createImageBitmap(new Blob([Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))],{type:"image/png"}));
      const ctx=new OffscreenCanvas(img.width,img.height).getContext("2d");
      ctx.drawImage(img,0,0);return {w:img.width,h:img.height,p:ctx.getImageData(0,0,img.width,img.height).data};
    }
    const src=await pixels(a), dst=await pixels(b);
    let mismatches=0;
    for(let i=0;i<src.p.length;i+=4) {
      if(dst.p[i]!==255-src.p[i] || dst.p[i+1]!==255-src.p[i+1] ||
         dst.p[i+2]!==255-src.p[i+2] || dst.p[i+3]!==src.p[i+3]) mismatches++;
    }
    return {source:[src.w,src.h],copy:[dst.w,dst.h],mismatches};
  },[original.toString("base64"),copy.toString("base64")]);
  console.log(name,metrics,"Original SHA-256",hash(original),"Copy SHA-256",hash(copy));
  assert.deepEqual(metrics.source,[320,200]);assert.deepEqual(metrics.copy,metrics.source);
  assert.equal(metrics.mismatches,0);
  await writeFile(path.join(output,"Sierra.png"),original);
  await writeFile(path.join(output,name),copy);
  await page.screenshot({path:path.join(output,"round-trip.png")});
  await faro.click('.mn-file-row[data-path="/'+name+'"]',{count:2});
  await photo.waitForFunction(expected=>document.querySelector("iframe").title==="PhotoCraft editor — "+expected,{},name);
} catch(error) {
  console.error("Frames",page.frames().map(f=>f.url()));
  console.error("Desk",(await page.evaluate(()=>document.body.innerText)).slice(0,900));
  await page.screenshot({path:path.join(output,"verification-state.png")});
  throw error;
} finally {await browser.close();}
