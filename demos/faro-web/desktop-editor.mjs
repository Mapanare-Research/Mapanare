// Lift the desktop dialog's JSX and controls from the sibling Faro checkout.
// Only the host-specific controller, key picker and footer belong to the web app.
import path from "node:path";
import { mkdir, readFile, writeFile } from "node:fs/promises";

export async function buildEditor(ts, faro, dir) {
  async function source(file) {
    return ts.createSourceFile(file, await readFile(path.join(faro, "src/components", file), "utf8"),
      ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  }
  const editor = await source("ProfileEditor.tsx");
  const trust = await source("HostKeyModal.tsx");
  function find(root, predicate, label) {
    function visit(n) {
      return predicate(n) ? n : ts.forEachChild(n, visit);
    }
    const result = visit(root);
    if (!result) throw Error("Faro editor source changed: " + label);
    return result;
  }
  function declaration(root, name) {
    return find(root, n => ts.isFunctionDeclaration(n) && n.name?.text === name, name);
  }
  function variable(name) {
    return find(editor, n => ts.isVariableDeclaration(n) && n.name.getText() === name, name);
  }
  const component = declaration(editor, "ProfileEditor");
  const dialog = find(component, n => ts.isJsxElement(n) && n.openingElement.getText().includes('role="dialog"'), "dialog");
  const nav = find(dialog, n => ts.isJsxElement(n) && n.openingElement.tagName.getText() === "nav", "protocol rail");
  const close = find(dialog, n => ts.isJsxElement(n) && n.openingElement.getText().includes('aria-label="Close"'), "title bar");
  function field(value) {
    const input = find(component, n => ts.isJsxSelfClosingElement(n) && n.tagName.getText() === "input"
      && n.attributes.properties.some(a => a.name?.getText() === "value" && a.initializer?.getText() === "{" + value + "}"), value);
    let node = input.parent;
    while (!(ts.isJsxElement(node) && node.openingElement.tagName.getText() === "Field")) node = node.parent;
    return node;
  }
  const password = find(component, n => ts.isJsxSelfClosingElement(n) && n.tagName.getText() === "PasswordInput"
    && n.getText().includes("value={password}"), "password field").parent;
  const controls = ["Field","PasswordInput","ProtocolButton","protocolHint"].map(n => declaration(editor,n).getText());
  const shell = [
    'export function DesktopFrame({protocol,onProtocolChange,onClose,children,footer,blocked}) {',
    'const panelRef=useRef(null), titleId=useId(), profile=null, builtinApps={};',
    'useDialog(panelRef,{onClose,enabled:!blocked});',
    'return (', dialog.parent.openingElement.getText(), dialog.openingElement.getText(),
    nav.getText().replace("PROTOCOL_GROUPS.map", 'PROTOCOL_GROUPS.filter(g=>g.label==="Servers").map'),
    close.parent.parent.openingElement.getText(), close.parent.getText(),
    '<div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>{footer}</div></div></div>); }'
  ];
  const fields = [
    'export function ServerFields({model,authField,keyField}) {',
    'const {protocol,name,setName,host,setHost,port,setPort,setPortTouched,username,setUsername,password,setPassword,defaultRemotePath,setDefaultRemotePath,auth}=model;',
    'const isFtp=protocol!=="sftp", isSftp=!isFtp, isS3=false, isObject=false, reach="direct", cfRoute=false;',
    'return <>', field("name").getText(), field("host").parent.getText(), field("username").getText(),
    '{isSftp && authField}{auth==="key" && isSftp ? keyField : (', password.getText(), ')}',
    field("defaultRemotePath").getText(), '</>; }'
  ];
  const content = [
    'import React,{useId,useRef,useState} from "react";',
    'import {Eye,EyeOff,Wand2,Check,X,ShieldCheck,ShieldAlert,KeyRound} from "lucide-react";',
    'import {BrandIcon,protocolIcon} from "@/lib/brandIcons";',
    'import {PROTOCOL_LABEL,PROTOCOL_DEFAULT_PORT} from "@/lib/types";',
    'import {cn} from "@/lib/cn"; import {generatePassword} from "@/lib/password";',
    'import {ConnectionHelp} from "@/components/ui/ConnectionHelp"; import {useDialog} from "@faro/file-ui";',
    'const ' + variable("PROTOCOL_GROUPS").getText() + ';',
    'const ' + variable("inputCls").getText() + ';', ...controls, 'export {Field, PasswordInput,inputCls};',
    ...shell, ...fields, declaration(trust,"FingerprintRow").getText(),
    'export ' + declaration(trust,"HostKeyDialog").getText().replaceAll("~/.ssh/known_hosts", "this browser's saved host keys"),
  ];
  await mkdir(dir, {recursive:true});
  await writeFile(path.join(dir, "desktop-editor.tsx"), content.join("\n"));
}
