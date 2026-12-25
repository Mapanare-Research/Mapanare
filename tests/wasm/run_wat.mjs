/**
 * Assembles and runs WebAssembly text, with the playground's own wabt and host.
 *
 * Reads {name: wat} as JSON from stdin, and writes {name: {output, error}}.
 */

import { readFileSync } from "node:fs";
import createWabt from "../../playground/node_modules/wabt/index.js";
import { createHost } from "../../playground/src/host.js";

const wabt = await createWabt();
const results = {};
for (const [name, wat] of Object.entries(JSON.parse(readFileSync(0, "utf8")))) {
  let output = "";
  let error = null;
  try {
    const module = wabt.parseWat(`${name}.wat`, wat, {});
    module.validate();
    const { buffer } = module.toBinary({});
    let instance = null;
    const imports = createHost((text) => (output += text), () => instance.exports.memory);
    ({ instance } = await WebAssembly.instantiate(buffer, imports));
    instance.exports._start();
  } catch (problem) {
    error = problem.message;
  }
  results[name] = { output, error };
}
process.stdout.write(JSON.stringify(results));
