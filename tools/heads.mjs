// Writes src/heads_patterns.blood and src/words_patterns.blood: the patterns of git's built-in diff drivers for the head of a hunk
// and for a word, with the releases that have them. Usage: node tools/heads.mjs GIT_REPOSITORY LAST_RELEASE     as in: heads.mjs ../git 2.98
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
      if (source[at] === ")") { found.push({ name: call.args[0], fold: call.fold, text: call.args[1], word: call.args[2] }); call = null; }
      at++;
    }
  }
  return found;
}

// What git puts behind each pattern for a word: the second is for a locale with characters of several bytes.
const ENDS = ['.word_regex = wrx "|[^[:space:]]|[\\xc0-\\xff][\\x80-\\xbf]+"', '.word_regex_multi_byte = wrx "|[^[:space:]]"'];

const heads = new Map();
const words = new Map();
// Adds what a release has: to the row before when nothing has changed.
function add(rows, name, row, minor) {
  const list = rows.get(name) ?? rows.set(name, []).get(name);
  const last = list.at(-1);
  if (last && last.text === row.text && last.fold === row.fold) last.to = minor;
  else list.push({ name, ...row, from: minor, to: minor });
}
for (let minor = FIRST; minor <= known; minor++) {
  const tag = `v2.${minor}.0`;
  if (!git("tag", "--list", tag).trim()) continue;
  const source = git("show", `${tag}:userdiff.c`);
  for (const end of ENDS) if (source.split(end).length !== 3) throw new Error(`${tag} ends a pattern for a word in another way`);
  for (const d of drivers(source)) {
    add(heads, d.name, { text: d.text, fold: d.fold }, minor);
    add(words, d.name, { text: d.word }, minor);
  }
}
const special = { "\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", $: "$$" };
const quoted = (s) => `"${s.replace(/[\\"\n\t$]/g, (c) => special[c]).replace(/[\x00-\x1f\x7f]/g, (c) => `\\u{${c.charCodeAt(0).toString(16)}}`)}"`;
const sorted = (rows) => [...rows.values()].flat().sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : a.from - b.from));
const write = (name, text) => writeFileSync(new URL(`../src/${name}.blood`, import.meta.url), text, "latin1");

const headLines = sorted(heads);
write(
  "heads_patterns",
  `/// The built-in diff drivers of git (userdiff.c) from 2.${FIRST} to 2.${known}. Written by tools/heads.mjs: do not edit.
namespace pickaxe

/// The first and the last release whose drivers are known here.
priv const HEADS_FIRST: u32 = ${2000 + FIRST}
priv const HEADS_LAST: u32 = ${2000 + known}

/// What a driver looks for, in the releases \`from\` to \`to\`.
priv struct HeadPattern { name: str, from: u32, to: u32, fold: bool, text: str }

priv const HEAD_PATTERNS: [HeadPattern; ${headLines.length}] = [
${headLines.map((d) => `    HeadPattern { name: ${quoted(d.name)}, from: ${2000 + d.from}, to: ${2000 + d.to}, fold: ${d.fold}, text: ${quoted(d.text)} },`).join("\n")}
]
`,
);

const wordLines = sorted(words);
write(
  "words_patterns",
  `/// What a word is to the built-in diff drivers of git (userdiff.c) from 2.${FIRST} to 2.${known}. Written by tools/heads.mjs: do not edit.
namespace pickaxe

/// In the releases \`from\` to \`to\`. What git puts behind all of them is in \`words.blood\`.
priv struct WordPattern { name: str, from: u32, to: u32, text: str }

priv const WORD_PATTERNS: [WordPattern; ${wordLines.length}] = [
${wordLines.map((d) => `    WordPattern { name: ${quoted(d.name)}, from: ${2000 + d.from}, to: ${2000 + d.to}, text: ${quoted(d.text)} },`).join("\n")}
]
`,
);
