import React, {createContext, useContext} from "react";
import type {DirEntry, PaneViewMode, SortDirection, SortField} from "@faro/file-ui";
import {desktopShell} from "./PhotoAction";

export const FileEditor = createContext<((entry:DirEntry) => void) | null>(null);
export const useFileEditor = () => useContext(FileEditor);
type Column = "name" | "modified" | "size" | "perms";
type Routine = (...args:bigint[]) => bigint;
type Exports = Record<"list_files" | "order_files" | "draw_file_row" | "click_selection" |
  "move_cursor" | "key_selection" | "open_entry", Routine> & {memory:WebAssembly.Memory};
type SetSelection = React.Dispatch<React.SetStateAction<Set<string>>>;
const movementKeys = ["ArrowUp","ArrowDown","Home","End"];
const viewNumber = {details:0n,list:1n,grid:2n};

export let filePane: ReturnType<typeof createPane> | undefined;

export async function loadFilePane() {
  const response = await fetch("/file-pane.wasm");
  if (!response.ok) throw Error("Could not load the Mapanare file pane");
  filePane = createPane(await response.arrayBuffer());
}

function createPane(bytes:ArrayBuffer) {
  let source:DirEntry[] = [];
  let included:DirEntry[] = [];
  let query = "";
  let selectedIndices:number[] = [];
  let fields:Column[] = [];
  const decoder = new TextDecoder();
  const templates = new Map<string,Column[]>();
  const instance = new WebAssembly.Instance(new WebAssembly.Module(bytes), {env:{
    hidden_entry: (index:bigint) => BigInt(source[Number(index)].name.startsWith(".")),
    matches_filter: (index:bigint) => BigInt(source[Number(index)].name.toLowerCase().includes(query)),
    include_entry(index:bigint) { included.push(source[Number(index)]); return 0n; },
    select_index(index:bigint) { selectedIndices.push(Number(index)); return 0n; },
    cell(pointer:number, length:bigint) {
      fields.push(decoder.decode(new Uint8Array(wasm.memory.buffer,pointer,Number(length))) as Column);
      return 0n;
    },
  }});
  const wasm = instance.exports as Exports;

  function applySelection(operation:bigint, rows:DirEntry[], setSelected:SetSelection) {
    const paths = selectedIndices.map(i=>rows[i].path);
    selectedIndices = [];
    if (operation === 0n || operation === 3n) { setSelected(new Set(paths)); return; }
    setSelected(previous => {
      const next = new Set(previous);
      for (const path of paths) {
        if (operation === 1n && next.has(path)) next.delete(path);
        else next.add(path);
      }
      return next;
    });
  }

  return {
    list(entries:DirEntry[], filter:string, hidden:boolean, field:SortField, direction:SortDirection, isFolder:(entry:DirEntry)=>boolean) {
      source = entries;
      included = [];
      query = filter.trim().toLowerCase();
      wasm.list_files(BigInt(entries.length),BigInt(hidden));
      source = [];
      const result = included;
      included = [];
      return result.sort((a,b) => {
        const comparison = field === "name" ? a.name.localeCompare(b.name) : (a[field] ?? 0) - (b[field] ?? 0);
        return Number(wasm.order_files(BigInt(isFolder(a)),BigInt(isFolder(b)),BigInt(Math.sign(comparison)),BigInt(direction==="desc")));
      });
    },
    columns(view:PaneViewMode, modified:boolean, perms:boolean) {
      const key = [view,modified,perms].join("/");
      if (!templates.has(key)) {
        fields = [];
        wasm.draw_file_row(viewNumber[view], BigInt(modified), BigInt(perms));
        templates.set(key,fields);
      }
      return templates.get(key)!;
    },
    click(rows:DirEntry[], anchor:string|null, entry:DirEntry, event:React.MouseEvent, setSelected:SetSelection, setAnchor:(path:string)=>void) {
      const index = rows.indexOf(entry);
      if (index < 0) return;
      const operation = wasm.click_selection(BigInt(rows.findIndex(row=>row.path===anchor)),BigInt(index),
        BigInt(event.shiftKey),BigInt(event.ctrlKey || event.metaKey));
      applySelection(operation,rows,setSelected);
      if (operation !== 3n) setAnchor(entry.path);
    },
    key(event:KeyboardEvent, rows:DirEntry[], anchor:string|null, setSelected:SetSelection, setAnchor:(path:string)=>void, scroll:(index:number)=>void) {
      const key = movementKeys.indexOf(event.key);
      if (key < 0) return false;
      event.preventDefault();
      const current = rows.findIndex(row=>row.path===anchor);
      const index = Number(wasm.move_cursor(BigInt(rows.length),BigInt(current),BigInt(key)));
      if (index >= 0) {
        applySelection(wasm.key_selection(BigInt(index),BigInt(event.shiftKey)),rows,setSelected);
        setAnchor(rows[index].path);
        scroll(index);
      }
      return true;
    },
    open(entry:DirEntry, folder:boolean) {
      return Number(wasm.open_entry(BigInt(folder),BigInt(desktopShell.opensInEditor(entry))));
    },
  };
}

type RowProps = {
  attributes: React.HTMLAttributes<HTMLDivElement>;
  view: PaneViewMode;
  template: string;
  className: string;
  fields: Column[];
  content: Record<Column,React.ReactNode>;
};

export function FileRow({attributes, view, template, className, fields, content}:RowProps) {
  return <div {...attributes} className={className + " mn-file-row"} data-view={view}
    style={view === "details" ? {gridTemplateColumns:template} : undefined}>
    {fields.map(field=><span key={field} data-field={field}>{content[field]}</span>)}
  </div>;
}
