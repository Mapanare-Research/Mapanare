// Add the Mapanare renderer at Faro's existing FilePane boundaries. Keep its
// filesystem adapter, toolbar, dialogs, drag/drop, rename and thumbnail widgets.
export function faroFileUi() {
  return {
    name:"vela-mapanare-faro-pane", enforce:"pre",
    transform(source,id) {
      if (!id.replaceAll("\\","/").endsWith("/packages/file-ui/src/components/FilePane.tsx")) return;
      source = source.replaceAll("\r\n","\n");
      function replaceOne(anchor, replacement) {
        if (source.split(anchor).length !== 2) throw Error("Review Faro FilePane integration near " + anchor);
        source = source.replace(anchor,()=>replacement);
      }
      const before = (anchor, addition) => replaceOne(anchor,addition + "\n" + anchor);
      before("  const { fs, settings, iconFor }", "  const editFile = useFileEditor();");
      before("    const q = filter.trim().toLowerCase();",
        "    if (filePane) return filePane.list(entries,filter,showHiddenFiles,sortField,sortDirection,opensAsFolder);");
      before('      if (e.key === "ArrowDown" || e.key === "ArrowUp")',
        "      if (filePane?.key(e,visible,anchor,setSelected,setAnchor,scrollToIdx)) return;");
      before("    if (e.shiftKey && anchor)", "    if (filePane) return filePane.click(visible,anchor,entry,e,setSelected,setAnchor);");
      before("    if (opensAsFolder(entry)) {\n      onPathChange(entry.path);", `    if (filePane) {
      switch (filePane.open(entry,opensAsFolder(entry))) {
        case 1: onPathChange(entry.path); break;
        case 2: editFile?.(entry); break;
        default: onTransfer?.([entry]);
      }
      return;
    }`);
      // Context-menu Download is always an explicit transfer, even for a PNG.
      const download = "onClick: () => onRowActivate(single),";
      replaceOne(download,"onClick: () => opensAsFolder(single) ? onRowActivate(single) : onTransfer?.([single]),");
      const columnStart = "const visibleCols = (";
      replaceOne(columnStart,'const visibleCols = filePane ? filePane.columns("details",showModified,showPermsCol) : (');
      before('    : [\n        "minmax(0,1fr)",',
        '    : filePane ? visibleCols.map(id=>({name:"minmax(0,1fr)",modified:"7.5rem",size:"5.5rem",perms:"5.5rem"})[id]).join(" ")');
      before('  if (viewMode === "grid") {', `  if (filePane) {
    const icon = viewMode !== "grid" ? rowThumb : canThumb && sessionId
      ? <Thumbnail sessionId={sessionId} entry={entry} load={loadThumb!} size={56} fallback={glyph(30)}/>
      : glyph(30);
    const attributes = {...rowProps};
    if (filePane.open(entry,opensAsFolder(entry)) === 2)
      attributes["aria-description"] = "Open in PhotoCraft with Enter or double-click";
    return <FileRow attributes={attributes} view={viewMode} template={cols}
      className={cn(pad,sel,stateCls)} fields={filePane.columns(viewMode,showModified,showPermsCol)}
      content={{
        name:<>{icon}{nameEl("mn-file-name")}</>,
        modified:fmtMtime(entry.modified),
        size:sizeEl(""),
        perms:formatMode(entry.mode),
      }}/>;
  }`);
      return 'import {filePane, FileRow, useFileEditor} from "virtual:faro-file-pane";\n' + source;
    },
  };
}
