import assert from "node:assert/strict";
import path from "node:path";
import {pathToFileURL} from "node:url";
import {createRequire} from "node:module";

const root=path.resolve(import.meta.dirname,"../..");
const load=createRequire(path.resolve(root,"../Faro/package.json"));
const browser=await load("puppeteer-core").launch({headless:true,
  executablePath:process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe"});
try {
  const page=await browser.newPage(), errors=[], network=[];
  page.on("pageerror",error=>errors.push(error.message));
  page.on("request",request=>{if (/^https?:/.test(request.url())) network.push(request.url());});
  const click=label=>page.click('::-p-xpath(//button[normalize-space(.)="'+label+'"])');
  const note=()=>page.$eval("textarea",el=>el.value);
  const sky=()=>page.$eval("main > div",el=>el.style.backgroundColor);
  await page.goto(pathToFileURL(path.join(root,"build/vela-shell/Vela.html")).href);
  await page.waitForSelector("textarea");
  await page.focus("textarea");
  await page.keyboard.sendCharacter("Desk one — Δ");
  const dusk=await sky();
  await click("Desk 2"); await click("Applications"); await click("Notes");
  assert.equal(await note(),"");
  await click("Applications"); await click("Appearance"); await click("Coast");
  assert.notEqual(await sky(),dusk);
  await click("Close"); await click("Desk 1");
  assert.equal(await note(),"Desk one — Δ");
  await page.setViewport({width:375,height:540});
  await click("Applications"); await click("Appearance"); await click("Dusk");
  assert.equal(await sky(),dusk);
  await page.evaluate(()=>{ window.open=url=>{window.lastLaunch=url;}; });
  for (const [name, url] of [["Faro","http://127.0.0.1:65442/"],
                             ["PhotoCraft","http://127.0.0.1:65443/editor/"],
                             ["Clock","http://127.0.0.1:65444/vela-clock.html"]]) {
    await click("Applications"); await click(name);
    assert.equal(await page.evaluate(()=>window.lastLaunch),url);
  }
  assert.deepEqual(network,[]); assert.deepEqual(errors,[]);
  console.log("Offline browser passed: launcher, both desks, palette, resize and Unicode note retention");
  if (process.argv.includes("--apps")) {
    await page.setViewport({width:1920,height:1080});
    await page.goto("http://127.0.0.1:65441/assets/vela-shell.html?pair=1");
    const faro=await page.waitForFrame(f=>f.url()==="http://127.0.0.1:65442/");
    const editor=await page.waitForFrame(f=>f.url()==="http://127.0.0.1:65443/editor/");
    await faro.waitForSelector("[data-file-pane]");
    await editor.waitForFunction(()=>document.querySelector("canvas") && !document.querySelector("#photocraft_loading"),{timeout:60000});
    const bounds=()=>page.$$eval("main > iframe:not([hidden])",frames=>frames.map(f=>{
      const {x,y,width,height}=f.getBoundingClientRect();return {name:f.title,x,y,width,height};
    }));
    const pair=await bounds();
    assert.equal(pair.length,2); assert.equal(pair[0].name,"Faro"); assert.equal(pair[1].name,"PhotoCraft");
    assert.ok(pair[0].x+pair[0].width<=pair[1].x && pair[0].y===pair[1].y);
    await click("Desk 2"); assert.equal((await bounds()).length,0);
    await click("Applications"); await click("Clock");
    const clock = await page.waitForFrame(f=>f.url()==="http://127.0.0.1:65444/vela-clock.html");
    await clock.waitForFunction(()=>Boolean(document.querySelector("time")?.dateTime));
    assert.deepEqual((await bounds()).map(frame=>frame.name),["Clock"]);
    const before=await clock.$eval("time",el=>el.dateTime);
    await clock.waitForFunction(previous=>document.querySelector("time").dateTime !== previous,{},before);
    await click("Applications"); await click("Faro");
    const alternate=await bounds();
    assert.deepEqual(alternate.map(frame=>frame.name).sort(),["Clock","Faro"]);
    const left=alternate.find(f=>f.name==="Clock"), right=alternate.find(f=>f.name==="Faro");
    assert.ok(left.x+left.width<=right.x);
    await click("Desk 1"); assert.deepEqual(await bounds(),pair);
    assert.ok(!editor.detached && !faro.detached);
    await faro.click('.mn-file-row[data-path="/Sierra.png"]',{clickCount:2});
    const wrapper=editor.parentFrame();
    await wrapper.waitForFunction(()=>document.querySelector("iframe").title==="PhotoCraft editor — Sierra.png");
    await click("Desk 2"); assert.deepEqual(await bounds(),alternate);
    assert.ok(!clock.detached);
    await click("Desk 1");
    assert.deepEqual(errors,[]);
    console.log("Live browser pair",JSON.stringify(pair),"and registered Clock passed");
  }
} finally { await browser.close(); }
