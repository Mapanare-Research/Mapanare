import {useEffect, useRef} from "react";
import {startShell} from "./shell-runtime.js";
import type {DirEntry} from "@faro/file-ui";

export const deskOrigin = "http://127.0.0.1:65441";
export const inPhotoDesk = location.origin === "http://127.0.0.1:65442" && parent !== window;
export let desktopShell: ReturnType<typeof startShell>;
export async function loadDesktopShell() {
  const res=await fetch("/shell.wasm");
  if (!res.ok) throw Error("The Vela shell module could not load.");
  desktopShell=startShell(await res.arrayBuffer());
  parent.postMessage({kind:"vela-app-title-row"},deskOrigin);
}
const limit = 16 * 1024 * 1024;
const png = [137,80,78,71,13,10,26,10];

export function usePhotoEditor({read, write, report}: {
  read:(entry:DirEntry)=>Promise<Blob>;
  write:(path:string, file:File)=>Promise<void>; report:(text:string)=>void;
}) {
  const port = useRef<MessagePort | null>(null);
  const mounted = useRef(false);
  const opening = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; port.current?.close(); };
  }, []);
  return async function open(entry:DirEntry) {
    if (opening.current) return;
    opening.current = true;
    try {
      const blob = await read(entry);
      if (!mounted.current) return;
      if (blob.size > limit) throw Error("Choose a PNG up to 16 MiB.");
      const channel = new MessageChannel();
      port.current?.close();
      port.current = channel.port1;
      let saving = false;
      channel.port1.onmessage = async ({data}) => {
        if (data.error) { report(String(data.error)); return; }
        if (saving || !(data.png instanceof Blob) || data.png.size > limit) return;
        saving = true;
        try {
          const bytes = new Uint8Array(await data.png.slice(0,8).arrayBuffer());
          if (!png.every((v,i)=>v===bytes[i])) throw Error("The export is not a PNG.");
          const suffix = "-edited-" + crypto.randomUUID().slice(0,8) + ".png";
          const target = entry.path.replace(/\.png$/i,suffix);
          const name = entry.name.replace(/\.png$/i,suffix);
          await write(target,new File([data.png],name,{type:"image/png"}));
          channel.port1.postMessage({saved:name});
        } catch (error) { channel.port1.postMessage({error:(error as Error).message}); }
        finally { saving=false; }
      };
      parent.postMessage({kind:"faro-open-png",file:new File([blob],entry.name,{type:"image/png"})}, deskOrigin,[channel.port2]);
    } catch (error) { report((error as Error).message); }
    finally { opening.current = false; }
  };
}
