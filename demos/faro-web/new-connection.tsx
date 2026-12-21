import React, { useRef, useState } from "react";
import { PROTOCOL_DEFAULT_PORT } from "@/lib/types";
import { DesktopFrame, Field, HostKeyDialog, inputCls, PasswordInput, ServerFields } from "./build/desktop-editor";

export type Session = { fixture: boolean; host: string; protocol: string; name?: string; path?: string; id?: string; hosted?:boolean };
type Protocol = "sftp" | "ftp" | "ftps";
type Trust = { fingerprint: string; keyType: string; storedFingerprint?: string; kind: "unknown" | "mismatch"; host: string; port: number };

export function NewConnection({ onClose, onConnect, hosted=false }: { onClose: () => void; onConnect: (session: Session) => void; hosted?: boolean }) {
  const [protocol, setProtocol] = useState<Protocol>("sftp");
  const [host, setHost] = useState("");
  const [port, setPort] = useState(22);
  const [portTouched, setPortTouched] = useState(false);
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [auth, setAuth] = useState("password");
  const [file, setFile] = useState<File | null>(null);
  const [phrase, setPhrase] = useState("");
  const [defaultRemotePath, setDefaultRemotePath] = useState(".");
  const [busy, setBusy] = useState<"test" | "connect" | null>(null);
  const [status, setStatus] = useState<{ok:boolean; message:string} | null>(null);
  const [prompt, setPrompt] = useState<Trust | null>(null);
  const pendingTrust = useRef<((choice:string)=>void) | null>(null);
  const accepted = useRef(new Map<string,string>());
  const submitting = useRef(false);
  const isKey = protocol === "sftp" && auth === "key";
  const valid = host.trim() && username.trim() && port > 0 && port <= 65535 && (!isKey || file);
  function choose(p: Protocol) {
    if (submitting.current) return;
    if (!portTouched) setPort(PROTOCOL_DEFAULT_PORT[p]);
    setProtocol(p); setStatus(null);
  }
  async function submit(op: "test" | "connect") {
    if (!valid || submitting.current) return;
    submitting.current = true;
    setBusy(op); setStatus(null);
    try {
      if (isKey && file!.size > 16384) throw Error("Choose a private key file up to 16 KiB.");
      const server = host.trim().toLowerCase().replace(/^\[(.*)\]$/, "$1");
      const pinId = "faro.web.hostKey." + JSON.stringify([server,port]);
      let pin = protocol === "sftp" ? accepted.current.get(pinId) || localStorage.getItem(pinId) || "" : "";
      const body = {name, host:server, port, protocol, username:username.trim(), path:defaultRemotePath,
        auth:isKey ? "key" : "password", ...(isKey ? {privateKey:await file!.text(),passphrase:phrase} : {password})};
      async function send() {
        const res = await fetch("/api/" + op, { method:"POST", headers:{"Content-Type":"application/json","X-Faro-Web":"1"},
          body:JSON.stringify({...body,hostKey:pin}), cache:"no-store" });
        return {res, data:await res.json()};
      }
      let {res,data} = await send();
      let savePin = false;
      if (res.status === 428 && protocol === "sftp") {
        const fingerprint = data.hostKey;
        const choice = await new Promise<string>(resolve => {
          pendingTrust.current = resolve;
          setPrompt({host:server,port,fingerprint,keyType:data.algorithm,storedFingerprint:pin || undefined,kind:pin ? "mismatch" : "unknown"});
        });
        if (choice === "reject") throw Error("SSH host key rejected.");
        pin = fingerprint;
        savePin = choice === "trust";
        ({res,data} = await send());
      }
      if (!res.ok) throw Error(data.error || (res.status === 428 ? "SSH host key changed during verification." : "Connection failed."));
      if (protocol === "sftp" && pin) {
        accepted.current.set(pinId,pin);
        if (savePin) localStorage.setItem(pinId,pin);
      }
      if (op === "connect") onConnect(data);
      else setStatus({ok:true,message:"Connection works"});
    } catch (error) { setStatus({ok:false,message:(error as Error).message}); }
    finally { submitting.current = false; setBusy(null); }
  }
  const close = () => { if (!submitting.current) onClose(); };
  const model = {protocol,name,setName,host,setHost,port,setPort,setPortTouched,username,setUsername,password,setPassword,defaultRemotePath,setDefaultRemotePath,auth};
  const authField = <Field label="Authentication"><select value={auth} onChange={e => setAuth(e.target.value)} className={inputCls}>
    <option value="password">Password</option><option value="key">Private key file</option></select></Field>;
  const keyField = <><Field label="Private key file"><input type="file" className={inputCls}
    onChange={e => setFile(e.target.files?.[0] ?? null)}/></Field>
    <Field label="Key passphrase"><PasswordInput value={phrase} onChange={setPhrase} generate={false}/></Field></>;
  const footer = <><div aria-live="polite" role="status" className={status?.ok ? "dialog-status success" : "dialog-status"}>
    {status?.message}</div><div className="dialog-actions">
    <button disabled={!valid || !!busy} onClick={() => submit("test")}>{busy === "test" ? "Testing…" : "Test connection"}</button>
    <button disabled={!!busy} onClick={close}>Cancel</button>
    <button className="btn-accent" disabled={!valid || !!busy} onClick={() => submit("connect")}>{busy === "connect" ? "Connecting…" : "Connect"}</button>
    </div></>;
  return <><DesktopFrame protocol={protocol} onProtocolChange={choose} onClose={close} blocked={!!prompt} footer={footer}>
    {hosted && <p className="connection-notice">Faro’s hosted gateway uses your credentials to reach your server. {protocol==="ftp" ? "Plain FTP sends credentials and files unencrypted between the gateway and your server." : "The connection to your server is encrypted."}</p>}
    <form onSubmit={e=>{e.preventDefault(); submit("connect");}} onChange={()=>setStatus(null)}>
      <fieldset disabled={!!busy}><ServerFields model={model} authField={authField} keyField={keyField}/>
        <button type="submit" hidden disabled={!valid || !!busy}>Connect</button>
      </fieldset>
    </form>
  </DesktopFrame>{prompt && <HostKeyDialog event={prompt} onRespond={(choice:string) => {
    setPrompt(null); pendingTrust.current?.(choice); pendingTrust.current=null;
  }}/>}</>;
}
