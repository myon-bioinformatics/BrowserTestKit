#!/usr/bin/env node
/** Encode RGBA frames to GIF89a via PySaiyanWeBoo's gif.js Encoder (no DOM, no Playwright).
 *
 * stdin JSON: { gifJs, width, height, colors?, maxBytes?, comment?, frames:[{delayMs, rgbaB64}] }
 * stdout JSON: { gifB64, report }
 */
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";

const input = JSON.parse(readFileSync(0, "utf8"));
if (!input.gifJs || !input.width || !input.height || !Array.isArray(input.frames) || !input.frames.length) {
  console.error("encode_gif_node: need gifJs, width, height, frames[]");
  process.exit(2);
}
const require = createRequire(import.meta.url);
const { Encoder } = require(input.gifJs);
const enc = new Encoder({ width: input.width, height: input.height });
for (const frame of input.frames) {
  const rgba = Buffer.from(frame.rgbaB64, "base64");
  if (rgba.length !== input.width * input.height * 4) {
    console.error(`frame rgba length ${rgba.length} != ${input.width * input.height * 4}`);
    process.exit(2);
  }
  enc.add({ data: new Uint8ClampedArray(rgba.buffer, rgba.byteOffset, rgba.byteLength) }, frame.delayMs || 0, {
    group: frame.group || 0,
  });
}
const { bytes, report } = enc.encode({
  colors: input.colors || 255,
  maxBytes: input.maxBytes || 0,
  comment: input.comment || "",
});
const out = { gifB64: Buffer.from(bytes).toString("base64"), report };
if (input.out) writeFileSync(input.out, bytes);
process.stdout.write(JSON.stringify(out));
