/**
 * What a program compiled by mapanare/emit_wasm.py needs from its host.
 */

/** The decimal digits of |value|, and whether they end in an exact half. */
function roundHalfEven(rounded, exact) {
  // JavaScript rounds an exact half away from zero, C rounds it to the even
  // digit. `exact` has enough digits to show an exact half as 5000...
  const tail = exact.slice(rounded.length);
  const lastDigitIsOdd = Number(rounded.at(-1)) % 2 === 1;
  return lastDigitIsOdd && /^50*$/.test(tail) ? exact.slice(0, rounded.length) : rounded;
}

function notFinite(value) {
  if (Number.isNaN(value)) return "nan";
  return value > 0 ? "inf" : "-inf";
}

/** The text that C's "%g" gives, which is what str(Float) uses. */
export function formatShort(value) {
  if (!Number.isFinite(value)) return notFinite(value);
  const sign = value < 0 || Object.is(value, -0) ? "-" : "";
  const size = Math.abs(value);
  if (size === 0) return `${sign}0`;

  const [exactDigits, exactExponent] = size.toExponential(100).split("e");
  let [digits, exponent] = size.toExponential(5).split("e");
  if (exponent === exactExponent) digits = roundHalfEven(digits, exactDigits);

  exponent = Number(exponent);
  const trim = (text) => text.replace(/\.?0+$/, "");
  if (exponent < -4 || exponent >= 6) {
    const power = String(Math.abs(exponent)).padStart(2, "0");
    return `${sign}${trim(digits)}e${exponent < 0 ? "-" : "+"}${power}`;
  }
  const plain = digits.replace(".", "");
  if (exponent < 0) return `${sign}${trim(`0.${"0".repeat(-exponent - 1)}${plain}`)}`;
  const whole = plain.slice(0, exponent + 1);
  const rest = plain.slice(exponent + 1);
  return sign + (rest ? trim(`${whole}.${rest}`) : whole);
}

/** The text that C's "%f" gives, which is what print(Float) uses. */
export function formatFixed(value) {
  if (!Number.isFinite(value)) return notFinite(value);
  const sign = value < 0 || Object.is(value, -0) ? "-" : "";
  const size = Math.abs(value);
  if (size >= 1e21) return `${sign}${BigInt(size)}.000000`;
  return sign + roundHalfEven(size.toFixed(6), size.toFixed(60));
}

/**
 * The imports of a compiled program.
 *
 * @param {(text: string) => void} write - Gets the program's output
 * @param {() => WebAssembly.Memory} memory - Gives the program's own memory
 */
export function createHost(write, memory) {
  const decoder = new TextDecoder();
  const encoder = new TextEncoder();
  // Memory can move when it grows, so every access makes a new view.
  const read = (ptr, len) => decoder.decode(new Uint8Array(memory().buffer, ptr, len));

  return {
    env: {
      console_log_str: (ptr, len) => write(read(ptr, len)),
      console_log_i32: (value) => write(String(value)),
      console_log_i64: (value) => write(String(value)),
      console_log_f64: (value) => write(formatFixed(value)),
      console_log_bool: (value) => write(value ? "true" : "false"),
      console_log_newline: () => write("\n"),
      format_f64(value, ptr) {
        const text = encoder.encode(formatShort(value));
        new Uint8Array(memory().buffer, ptr, text.length).set(text);
        return text.length;
      },
      abort(ptr, len) {
        throw new Error(read(ptr, len));
      },
    },
  };
}
