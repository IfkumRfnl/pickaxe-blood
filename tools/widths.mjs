// Writes src/widths.blood from git's unicode-width.h: node tools/widths.mjs PATH_TO_GIT_SOURCE
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const text = readFileSync(join(process.argv[2], "unicode-width.h"), "utf8");
const table = (name) => {
  const body = text.slice(text.indexOf(`${name}[]`));
  const numbers = body.slice(0, body.indexOf("};")).match(/0x[0-9a-f]+/gi).map((n) => n.toLowerCase());
  const lines = [];
  for (let i = 0; i < numbers.length; i += 10) lines.push("    " + numbers.slice(i, i + 10).join(", ") + ",");
  lines[0] = lines[0].replace(",", "u32,");
  return `[u32; ${numbers.length}] = [\n${lines.join("\n")}\n]\n`;
};
writeFileSync(
  new URL("../src/widths.blood", import.meta.url),
  `/// Characters that are not one column wide, from git's unicode-width.h. Written by tools/widths.mjs.
namespace pickaxe

/// Ranges of combining characters, first and last in turn.
priv const WIDTH_ZERO: ${table("zero_width")}
/// Ranges of wide characters.
priv const WIDTH_DOUBLE: ${table("double_width")}`,
);
