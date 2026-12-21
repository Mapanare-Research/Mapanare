const frame = document.querySelector("iframe");
const status = document.querySelector("output");
const save = document.querySelector("button");
let current;
let exported;
let busy = false;
let dismiss;
parent.postMessage({kind:"vela-app-title-row"},"http://127.0.0.1:65441");

// The editor's Rust export appends an anchor containing the encoded file, then clicks it.
frame.addEventListener("load", () => {
  frame.contentDocument.addEventListener("click", async event => {
    const a = event.target.closest?.("a[download]");
    if (!current || !a || !/\.png$/i.test(a.download) || !a.href.startsWith("blob:" + location.origin + "/")) return;
    event.preventDefault();
    const job = current;
    try {
      const blob = await (await fetch(a.href)).blob();
      if (job !== current) return;
      if (blob.size > 16 * 1024 * 1024) throw Error("This PNG exceeds Faro’s 16 MiB file limit.");
      exported = blob;
      clearTimeout(dismiss);
      status.textContent = a.download;
      save.hidden = false;
    } catch (error) { status.textContent = error.message; }
  }, true);
});

window.addEventListener("message", async event => {
  if (event.origin !== "http://127.0.0.1:65441" || event.source !== parent ||
      event.data?.kind !== "faro-open-png" || event.ports.length !== 1) return;
  const file = event.data.file, channel = event.ports[0];
  if (!(file instanceof File) || file.size > 16 * 1024 * 1024 || !/\.png$/i.test(file.name)) return;
  current?.close();
  clearTimeout(dismiss);
  current = channel;
  exported = undefined;
  busy = false;
  save.hidden = true;
  save.disabled = false;
  status.textContent = "Opening " + file.name + "…";
  channel.onmessage = ({data}) => {
    busy = false;
    save.disabled = false;
    if (data.saved) {
      save.hidden=true; exported=undefined; status.textContent="Saved in Faro: " + data.saved;
      dismiss=setTimeout(()=>{status.textContent="";},5000);
    }
    else if (data.error) status.textContent=data.error;
  };
  try {
    const deadline = Date.now() + 60000;
    while (!frame.contentDocument?.querySelector("canvas") || frame.contentDocument.querySelector("#photocraft_loading")) {
      if (Date.now() > deadline) throw Error("PhotoCraft did not finish starting. Check WebGPU or WebGL2 availability.");
      if (current !== channel) return;
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    const win = frame.contentWindow, canvas=frame.contentDocument.querySelector("canvas");
    const transfer = new win.DataTransfer();
    transfer.items.add(file);
    // Drop at the menu strip so PhotoCraft opens a new document even when another is active.
    for (const type of ["dragenter","dragover","drop"]) {
      canvas.dispatchEvent(new win.DragEvent(type,{bubbles:true,cancelable:true,clientX:2,clientY:2,dataTransfer:transfer}));
    }
    canvas.focus();
    frame.title = "PhotoCraft editor — " + file.name;
    status.textContent = "";
  } catch (error) { status.textContent=error.message; channel.postMessage({error:error.message}); }
});
save.addEventListener("click", () => {
  if (!exported || !current || busy) return;
  busy=true; save.disabled=true; status.textContent="Saving a new copy in Faro…";
  current.postMessage({png:exported});
});
