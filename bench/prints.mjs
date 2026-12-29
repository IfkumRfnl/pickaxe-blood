// node bench/prints.mjs      searches that show the files of their hits, against git
//
// The common word with -n1, -n5 and -n20 and the rare one without a limit, with -S and -G, each with -p, --stat, --name-only and
// `-p --stat`, on the four repositories, with an index and without. Outside of the chart. Run it like bench/few.mjs, after
// bench/run.mjs. Prints the table for DESIGN.md. Nothing is printed for a repository where an output differs from git's.
//
// BUSY=4 as in few.mjs: that many programs keep a core busy all the while, and the table shows the median of eleven runs and the ninth.
// ONLY=express,git picks repositories, and RARE=0 leaves out the rare word, for which git needs minutes. Where it needs more than
// one, only the first way to show the hits is timed: each of them is the same search again.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { REPOS, prepare, searches } from "./repos.mjs";

const data = path.join(path.dirname(fileURLToPath(import.meta.url)), ".data");
const exe = process.env.PICKAXE ?? path.join(data, "pickaxe");
const git = path.resolve(process.env.GIT ?? "git");
const env = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE|LC_|LANG|TZ|COLUMNS)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: "/dev/null", LC_ALL: "C", TZ: "UTC", PICKAXE_NO_GIT: "1",
  PATH: path.dirname(git) + path.delimiter + process.env.PATH,
};
const only = process.env.ONLY?.split(",");
const busy = Number(process.env.BUSY ?? 0);
const rounds = Number(process.env.ROUNDS ?? (busy ? 11 : 7));
const SHOWN = [["-p"], ["--stat"], ["--name-only"], ["-p", "--stat"]];

const time = (cmd, args, cwd, more) => {
  const start = process.hrtime.bigint();
  const r = spawnSync(cmd, args, { cwd, env: { ...env, ...more }, maxBuffer: 1 << 30 });
  const ms = Number(process.hrtime.bigint() - start) / 1e6;
  if (r.status !== 0) throw new Error(`${cmd} ${args.join(" ")}: exit ${r.status} ${r.stderr}`);
  return { ms, sha: createHash("sha256").update(r.stdout).digest("hex") };
};
const sorted = (list) => [...list].sort((a, b) => a - b);
const median = (list) => sorted(list)[list.length >> 1];
const ninth = (list) => sorted(list)[Math.min(8, list.length - 1)];
const show = (ms) => (ms < 9.95 ? `${ms.toFixed(1)} ms` : ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

// What takes git a minute is timed once, and kept for the next run on this machine.
const kept = path.join(data, "git-prints.json");
const known = existsSync(kept) ? JSON.parse(readFileSync(kept, "utf8")) : {};

const others = Array.from({ length: busy }, () => spawn(process.execPath, ["-e", "for (;;);"], { stdio: "ignore" }));
process.on("exit", () => others.forEach((p) => p.kill()));
console.log("| Repository | Search | Shown | git | No index | With one |\n|---|---|---|---|---|---|");
let lost = 0;
for (const repo of REPOS.filter((r) => !only || only.includes(r.name))) {
  const cwd = await prepare(repo, data);
  const cache = path.join(data, "cache", `prints-${repo.name}`);
  const bare = path.join(data, "cache", "bare");
  rmSync(cache, { recursive: true, force: true });
  const all = searches(repo, cwd, data);
  time(exe, all.absent, cwd, { PICKAXE_CACHE_DIR: cache });
  // What is noted about git is there after the first search, whether or not there may be an index.
  time(exe, all.file, cwd, { PICKAXE_CACHE_DIR: bare, PICKAXE_NO_INDEX: "1" });
  const word = all.common.find((a) => a.startsWith("-S")).slice(2);
  const scope = all.common.filter((a) => a === "--all");
  const wanted = [];
  for (const look of ["-S", "-G"]) for (const n of [1, 5, 20]) wanted.push([`common, \`${look}\`, \`-n${n}\``, ["log", ...scope, `${look}${word}`, `-n${n}`]]);
  if (process.env.RARE !== "0" && !busy) {
    const rare = all.rare.find((a) => a.startsWith("-S")).slice(2);
    wanted.push(["rare, `-S`", ["log", ...scope, `-S${rare}`]], ["rare, `-G`", ["log", ...scope, all.regex.find((a) => a.startsWith("-G"))]]);
  }
  const rows = [];
  for (const [name, args] of wanted) {
    let long = false;
    for (const shown of SHOWN) {
      if (long) break;
      const a = [...args, ...shown];
      const id = `${repo.name} ${a.join(" ")}`;
      const modes = { git: [git, ["-c", "core.deltaBaseCacheLimit=2g", ...a], {}], none: [exe, a, { PICKAXE_NO_INDEX: "1", PICKAXE_CACHE_DIR: bare }], index: [exe, a, { PICKAXE_CACHE_DIR: cache }] };
      const times = { git: [], none: [], index: [] };
      let answer;
      if (known[id]) { times.git.push(known[id].ms); answer = known[id].sha; }
      for (let round = 0; round < rounds; round++) {
        for (const [who, [cmd, list, more]] of Object.entries(modes)) {
          if (times[who][0] > 5000 || (times[who][0] > 1000 && round > 2)) continue; // what takes long needs no more rounds
          const { ms, sha } = time(cmd, list, cwd, more);
          answer ??= sha;
          if (sha !== answer) throw new Error(`parity failed: ${id} (${who})`);
          times[who].push(ms);
          if (who === "git" && ms > 5000) { known[id] = { ms, sha }; writeFileSync(kept, JSON.stringify(known, null, 2)); }
        }
      }
      const [g, x, y] = [median(times.git), median(times.none), median(times.index)];
      long = g > 60000;
      const mark = (t) => { if (t > g) lost++; return t > g ? `${show(t)}, git is ${(t / g).toFixed(1)}x as fast` : `${show(t)}, ${g / t < 99.5 ? (g / t).toFixed(1) : Math.round(g / t)}x`; };
      const tail = (list) => (busy ? ` / ${show(ninth(list))}` : "");
      rows.push(`| ${repo.name} | ${name} | \`${shown.join(" ")}\` | ${show(g)}${tail(times.git)} | ${mark(x)}${tail(times.none)} | ${mark(y)}${tail(times.index)} |`);
    }
  }
  console.log(rows.join("\n"));
}
console.error(lost ? `git wins ${lost} times` : "git wins nothing");
process.exit(0);
