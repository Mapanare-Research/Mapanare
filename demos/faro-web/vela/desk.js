import {shell} from "virtual:vela-shell";
import {writeLocal} from "./storage.js";

shell.applyAppearance();
// On a cold deep link Vela's default-desk effect can race the route's select
// effect. Seed the requested desk before React mounts either one.
const linkedDesk = location.pathname.match(/^\/desktops\/([a-f0-9]{32})\/?$/);
if (linkedDesk) writeLocal("vela:selected-desktop", linkedDesk[1]);

// Only the two windows installed on this demo desk can exchange an image and a reply port.
window.addEventListener("message", event => {
  if (event.data?.kind === "vela-app-title-row") {
    const appId = {"http://127.0.0.1:65442":"faro","http://127.0.0.1:65443":"photocraft"}[event.origin];
    if (!appId) return;
    const frame = document.querySelector('iframe.window-frame-app[src="/apps/' + appId + '/"]');
    if (frame && frame.contentWindow === event.source) frame.setAttribute("data-app-title-row","");
    return;
  }
  if (event.origin !== "http://127.0.0.1:65442" || event.data?.kind !== "faro-open-png") return;
  const pane = id => document.querySelector('iframe.window-frame-app[src="/apps/' + id + '/"]')?.contentWindow;
  if (event.source !== pane("faro") || event.ports.length !== 1) return;
  const photo = pane("photocraft");
  const reply = event.ports[0];
  if (!photo) {
    reply.postMessage({error:"Open the PhotoCraft window on this desk first."});
    return;
  }
  photo.postMessage({kind:"faro-open-png",file:event.data.file}, "http://127.0.0.1:65443", [reply]);
});
