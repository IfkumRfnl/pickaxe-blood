// Writes src/heads_patterns.blood: the patterns of git's built-in diff drivers, with the releases that
// have them. Usage: node tools/heads.mjs GIT_REPOSITORY LAST_RELEASE     as in: heads.mjs ../git 2.98
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";

const [repository, last] = process.argv.slice(2);
const git = (...args) => execFileSync("git", ["-C", repository, ...args], { encoding: "latin1", maxBuffer: 1 << 26 });
const FIRST = 46;
const known = Number(last.split(".")[1]);

// The arguments of every PATTERNS(...) and IPATTERN(...), strings joined and comments left out.
function drivers(source) {
  const found = [];
  let at = source.indexOf("builtin_drivers[] = {");
  const end = source.indexOf("#undef PATTERNS", at);
  let call = null;
  while (at < end) {
    if (source.startsWith("/*", at)) at = source.indexOf("*/", at) + 2;
    else if (!call) {
      const m = /^(I?)PATTERNS?\(/.exec(source.slice(at, at + 10));
      if (m) call = { fold: m[1] === "I", args: [""] };
      at += m ? m[0].length : 1;
    } else if (source[at] === '"') {
      let text = "";
      for (at++; source[at] !== '"'; at++) {
        if (source[at] !== "\\") { text += source[at]; continue; }
        const c = source[++at];
        if (c === "x") { text += String.fromCharCode(parseInt(source.slice(at + 1, at + 3), 16)); at += 2; continue; }
        if (!'nt\\"'.includes(c)) throw new Error(`an escape that is not known: \\${c}`);
        text += { n: "\n", t: "\t" }[c] ?? c;
      }
      call.args[call.args.length - 1] += text;
      at++;
    } else {
      if (source[at] === ",") call.args.push("");
      if (source[at] === ")") { found.push({ name: call.args[0], fold: call.fold, text: call.args[1] }); call = null; }
      at++;
    }
  }
  return found;
}

const rows = new Map();
for (let minor = FIRST; minor <= known; minor++) {
  const tag = `v2.${minor}.0`;
  if (!git("tag", "--list", tag).trim()) continue;
  for (const d of drivers(git("show", `${tag}:userdiff.c`))) {
    const list = rows.get(d.name) ?? rows.set(d.name, []).get(d.name);
    const same = list.at(-1);
    if (same && same.text === d.text && same.fold === d.fold) same.to = minor;
    else list.push({ ...d, from: minor, to: minor });
  }
}
const quoted = (s) => `"${s.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, "\\n").replace(/\t/g, "\\t").replace(/\$/g, "$$$$")}"`;
const lines = [...rows.values()].flat().sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : a.from - b.from));
writeFileSync(
  new URL("../src/heads_patterns.blood", import.meta.url),
  `/// The built-in diff drivers of git (userdiff.c) from 2.${FIRST} to 2.${known}. Written by tools/heads.mjs: do not edit.
namespace pickaxe

/// The first and the last release whose drivers are known here.
priv const HEADS_FIRST: u32 = ${2000 + FIRST}
priv const HEADS_LAST: u32 = ${2000 + known}

/// What a driver looks for, in the releases \`from\` to \`to\`.
priv struct HeadPattern { name: str, from: u32, to: u32, fold: bool, text: str }

priv const HEAD_PATTERNS: [HeadPattern; ${lines.length}] = [
${lines.map((d) => `    HeadPattern { name: ${quoted(d.name)}, from: ${2000 + d.from}, to: ${2000 + d.to}, fold: ${d.fold}, text: ${quoted(d.text)} },`).join("\n")}
]
`,
  "latin1",
);
