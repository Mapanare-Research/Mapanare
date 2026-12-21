import React, { useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowDownLeft, ArrowUpRight, ArrowLeftRight, Check, CircleAlert, Folder, HardDrive, LoaderCircle, Network, Server, SlidersHorizontal } from "lucide-react";
import { FilePane, FileUiProvider, fmtSize, joinPath } from "@faro/file-ui";
import type { DirEntry, DirectoryListing, FileSystemAdapter, PaneDensity, PaneViewMode, SortField, SortDirection } from "@faro/file-ui";
import logo from "faro-mark";
import "faro-theme";
import "./workspace.css";
import {NewConnection, type Session} from "./new-connection";
import {desktopShell, inPhotoDesk, loadDesktopShell, usePhotoEditor} from "./vela/PhotoAction";
import {FileEditor, loadFilePane} from "./vela/file-pane-host";

async function request(op: string, params: Record<string, string>, method = "GET", body?: File, id = "") {
  const res = await fetch("/api/" + op + "?" + new URLSearchParams(params), {
    method, body, headers: { "X-Faro-Web": "1", "X-Faro-Connection":id }, cache: "no-store",
  });
  if (!res.ok) throw new Error((await res.json()).error ?? "Request failed");
  return res;
}

function filesystem(id: string): FileSystemAdapter {
  const send = (op:string, params:Record<string,string>) => request(op,params,"POST",undefined,id);
  const browse = async (path:string):Promise<DirectoryListing> => (await request("list",{path},"GET",undefined,id)).json();
  return {
  browseDirectory: (_, path) => browse(path),
  async listDirectory(_, path) {
    const result = await browse(path);
    if (result.skippedEntries) throw new Error("Directory listing is incomplete");
    return result.entries;
  },
  capabilities: async () => ({ canChmod: false, canSymlink: false, canRename: true, hasDirectories: true }),
  rename: async (_, from, to) => { await send("rename", { path: from, to }); },
  mkdir: async (_, path) => { await send("mkdir", { path }); },
  remove: async (_, path) => { await send("remove", { path }); },
  chmod: async () => { throw new Error("FTP permissions are unavailable in this workspace"); },
  };
}

type Action = (exists: bigint, policy: bigint, source: bigint, destination: bigint) => bigint;
type Activity = { id: string; name: string; direction: "Upload" | "Download"; size: number; state: string; time: string; error?: boolean };

function Workspace({ decide, session,onNew,onDisconnect }: { decide: Action; session: Session; onNew:()=>void; onDisconnect:()=>Promise<void> }) {
  const [path, setPath] = useState(session.path || "/");
  const [policy, setPolicy] = useState("0");
  const [token, refresh] = useState(0);
  const [sortField, setSortField] = useState<SortField>("name");
  const [sortDirection, setSortDirection] = useState<SortDirection>("asc");
  const [paneViewMode, setPaneViewMode] = useState<PaneViewMode>("details");
  const [paneDensity, setPaneDensity] = useState<PaneDensity>("comfortable");
  const [hidden, setHidden] = useState(false);
  const [activity, setActivity] = useState<Activity[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const queue = useRef(Promise.resolve());
  const [connected, setConnected] = useState("Connecting");
  const [issue, setIssue] = useState("");
  const settings = { sortField, setSortField, sortDirection, setSortDirection, paneViewMode, setPaneViewMode, paneDensity, setPaneDensity, showHiddenFiles: hidden };
  const fs = useMemo(()=>filesystem(session.id || ""),[session.id]);
  const adapter = useMemo(() => ({ ...fs, browseDirectory: async (handle: string, dir: string) => {
    try { const listing = await fs.browseDirectory!(handle,dir); setConnected("Connected"); return listing; }
    catch (error) { setConnected("Unavailable"); throw error; }
  } }), [fs]);
  const pending = activity.some(row=>row.state==="Queued" || row.state==="Transferring");

  function enqueue<T>(direction: Activity["direction"], name: string, size: number, work: () => Promise<T>, success?:string):Promise<T> {
    const id = crypto.randomUUID();
    const time = new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    setActivity(rows => [{ id, direction, name, size, time, state: "Queued" }, ...rows]);
    function update(state: string, error = false) {
      setActivity(rows => rows.map(row => row.id === id ? { ...row, state, error } : row));
    }
    const result = queue.current.then(async () => {
      update("Transferring");
      const value = await work();
      update(success ?? String(value));
      return value;
    });
    queue.current = result.then(() => {}, error => {
      update("Failed", true);
      setIssue(name + " — " + String(error.message));
    });
    return result;
  }

  function upload(files: File[]) {
    for (const file of files) {
      enqueue("Upload", file.name, file.size, async () => {
        if (file.size > 16 * 1024 * 1024) throw new Error("Maximum file size is 16 MiB");
        const entries = await fs.listDirectory("ftp", path);
        const current = entries.find(entry => entry.name === file.name);
        if (current && current.kind !== "file") throw new Error("A folder or link has this name");
        const action = decide(current ? 1n : 0n, BigInt(policy), BigInt(file.lastModified), BigInt(current?.modified ?? 0));
        if (action === 1n) return "Skipped";
        const result = await (await request("upload", { path: joinPath(path, file.name), policy, modified: String(file.lastModified) }, "POST", file, session.id)).json();
        refresh(i => i + 1);
        return result.action === "skip" ? "Skipped" : result.action === "overwrite" ? "Replaced" : "Uploaded";
      });
    }
  }

  function download(entries: DirEntry[]) {
    for (const entry of entries) enqueue("Download", entry.name, entry.size, async () => {
      if (entry.kind !== "file") throw new Error("Open the folder and select a file to download");
      const blob = await (await request("download", { path: entry.path }, "GET", undefined, session.id)).blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = entry.name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      return "Downloaded";
    });
  }
  const openPhoto = usePhotoEditor({
    read:entry=>enqueue("Download",entry.name,entry.size,
      async ()=>(await request("download",{path:entry.path},"GET",undefined,session.id)).blob(),"Downloaded"),
    write:(path,file)=>enqueue("Upload",file.name,file.size,async ()=>{
      const result=await (await request("upload",{path,policy:"0",modified:String(file.lastModified)},"POST",file,session.id)).json();
      if (result.action==="skip") throw Error("Copy name already exists. Try saving again.");
      refresh(i=>i+1);
    },"Uploaded"), report:setIssue,
  });
  const appMenu=inPhotoDesk && <details className="faro-menu" onBlur={event=>{
    if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open=false;
  }} onKeyDown={event=>{
    if (event.key==="Escape") { event.currentTarget.open=false; event.currentTarget.querySelector("summary")?.focus(); }
  }}>
    <summary aria-label="Faro menu"><img src={logo} alt=""/>Faro <span aria-hidden="true">▾</span></summary>
    <div className="faro-menu-items"><small>{session.name || session.host} · {connected}</small>
      {desktopShell.connectionMenu(Boolean(session.id)).map(({id,label}:{id:number;label:string})=>
        <button key={id} disabled={pending} onClick={event=>{
          event.currentTarget.closest("details")!.open=false;
          if(id===1) onNew();
          if(id===2) void onDisconnect().catch(error=>setIssue(error.message));
        }}>{label}</button>)}
    </div>
  </details>;
  return <div className={inPhotoDesk ? "workspace in-vela" : "workspace"}>
    {!inPhotoDesk && <><header className="appbar"><img src={logo} alt="" /><strong>Faro</strong><span className="app-divider"/><span>Web workspace</span>
      <button className="new-server" onClick={onNew} disabled={pending}>New connection</button></header>
    <aside className="rail"><div className="rail-label">Connections</div>
      <button className="connection" onClick={() => { setPath(session.path || "/"); refresh(i => i+1); }}><Server size={17}/><span>{session.name || session.protocol + " workspace"}</span></button>
      <div className="rail-bottom"><Network size={14}/> {session.hosted ? "Hosted session" : "Local session"}</div>
    </aside></>}
    <main className="workarea">
      {!inPhotoDesk && <section className="viewhead"><div className="server-mark"><HardDrive size={22}/></div>
        <div><h1>{session.name || session.protocol + " workspace"}</h1><p>{session.id ? session.protocol + " · " : ""}{session.host}{session.port ? " · " + session.port : ""}</p></div>
        <span className="connection-state"><i data-on={connected==="Connected"}/>{connected}</span>
        {session.id && <button className="disconnect" disabled={pending} onClick={()=>onDisconnect().catch(e=>setIssue(e.message))}>Disconnect</button>}
      </section>}
      <div className="pane-wrap"><FileEditor.Provider value={inPhotoDesk ? openPhoto : null}>
      <FileUiProvider fs={adapter} settings={settings}><FilePane
        paneId="remote" title={inPhotoDesk ? "Faro" : "Remote files"} sessionId="ftp" path={path} onPathChange={setPath}
        transferLabel="Download" onTransfer={download} toolbarActions={appMenu} reloadToken={token} onUpload={() => input.current?.click()} />
      </FileUiProvider></FileEditor.Provider></div>
      <input ref={input} aria-label="Choose files to upload" type="file" multiple hidden onChange={e => {
        upload(Array.from(e.target.files ?? [])); e.target.value = "";
      }}/>
      <section className="activity"><div className="activity-head"><ArrowLeftRight size={15}/><h2>Transfers</h2>
        <span className="count">{activity.length}</span><label className="policy"><SlidersHorizontal size={13}/> Existing files
          <select value={policy} onChange={e => setPolicy(e.target.value)}><option value="0">Skip</option><option value="1">Replace if newer</option><option value="2">Always replace</option></select>
        </label></div>
        {issue && <div className="issue" role="alert">{issue} <button onClick={() => setIssue("")}>Dismiss</button></div>}
        <div className="history" role="log" aria-live="polite">{activity.length === 0 ? <p className="empty">{inPhotoDesk ? "No transfers yet." : "No transfers yet. Upload a file or double-click one to download."}</p>
          : activity.map(row => <div className="record" key={row.id}>{row.direction === "Upload" ? <ArrowUpRight size={16}/> : <ArrowDownLeft size={16}/>}
            <strong title={row.name}>{row.name}</strong><span className="bytes">{fmtSize(row.size)}</span><span className="result" data-error={!!row.error}>
            {row.error ? <CircleAlert size={13}/> : ["Transferring","Queued"].includes(row.state) ? <LoaderCircle size={13}/> : <Check size={13}/>}
            {row.state}</span><time>{row.time}</time></div>)}</div>
      </section>
    </main>
    <footer className="statusbar"><Folder size={12}/><span>{path}</span><label><input type="checkbox" checked={hidden} onChange={e => setHidden(e.target.checked)}/> Show hidden files</label></footer>
  </div>;
}

const root = createRoot(document.getElementById("root")!);
function App({decide,initial,fallback}: {decide:Action; initial:Session; fallback:Session}) {
  const [session,setSession]=useState(initial);
  const [editing,setEditing]=useState(Boolean(initial.hosted && !initial.id));
  async function disconnect() {
    await request("disconnect",{},"POST",undefined,session.id);
    sessionStorage.removeItem("faro.web.connection");
    setSession(fallback);
  }
  function activate(next:Session) {
    if (session.id) void request("disconnect",{},"POST",undefined,session.id).catch(()=>{});
    sessionStorage.setItem("faro.web.connection",next.id!);
    setSession(next); setEditing(false);
  }
  return <>{session.hosted && !session.id
    ? <main className="hosted-start"><img src={logo} alt=""/><h1>Faro</h1><p>Connect to your FTP or SFTP server to transfer files.</p><button className="new-server" onClick={()=>setEditing(true)}>New connection</button></main>
    : <Workspace key={session.id || "default"} decide={decide} session={session} onNew={()=>setEditing(true)} onDisconnect={disconnect}/>}
    {editing && <NewConnection hosted={fallback.hosted} onClose={()=>setEditing(false)} onConnect={activate}/>}</>;
}
async function start() {
  if (inPhotoDesk) await Promise.all([loadDesktopShell(),loadFilePane()]);
  const response = await fetch("/policy.wasm");
  if (!response.ok) throw new Error("Transfer policy could not be loaded");
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer());
  const fallback: Session = await (await request("session", {})).json();
  const id=sessionStorage.getItem("faro.web.connection");
  let initial=fallback;
  if (id) {
    const res=await fetch("/api/session", {headers:{"X-Faro-Web":"1","X-Faro-Connection":id}});
    if (res.ok) initial={...await res.json(),id};
    else if (res.status===410) sessionStorage.removeItem("faro.web.connection");
    else throw Error("Could not restore the active connection");
  }
  root.render(<App decide={instance.exports.transfer_action as Action} initial={initial} fallback={fallback}/>);
}
start().catch(error => root.render(<p role="alert">Faro could not start. {error.message}</p>));
