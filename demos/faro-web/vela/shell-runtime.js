// Browser primitives used by the compiled Mapanare desktop.
export function startShell(bytes) {
  let items;
  const decoder = new TextDecoder();
  const readText = (pointer, length) =>
    decoder.decode(new Uint8Array(instance.exports.memory.buffer, pointer, Number(length)));
  const instance = new WebAssembly.Instance(new WebAssembly.Module(bytes), {env: {
    menu_command(id, pointer, length) {
      items.push({id:Number(id), label:readText(pointer,length)});
      return 0n;
    },
    theme_value(name, nameLength, value, valueLength) {
      document.documentElement.style.setProperty("--vela-" + readText(name,nameLength), readText(value,valueLength));
      return 0n;
    },
  }});
  const wasm = instance.exports;
  return {
    applyAppearance() { wasm.desktop_appearance(); },
    chrome(placed, hasTitle, selected) {
      return Number(wasm.window_chrome(BigInt(placed),BigInt(hasTitle),BigInt(selected)));
    },
    opensInEditor(entry) {
      return wasm.file_action(BigInt(/\.png$/i.test(entry.name)),BigInt(entry.kind === "file"),1n) === 1n;
    },
    connectionMenu(connected) {
      items = [];
      wasm.faro_menu(BigInt(connected));
      return items;
    },
  };
}
