// node bench/few.mjs      searches that end after a few hits: -n1, -n5 and -n20, against git
//
// Outside of the chart. Run it after bench/run.mjs, which builds the program and makes the repositories, and with the same
// GIT. The words are those of the benchmark. Prints the table for DESIGN.md. Nothing is printed for a repository where an
// output differs from git's.
//
// With BUSY=4 that many programs keep a core busy all the while, as on a computer where others are at work. Then each search runs
// eleven times, and the table shows the median and the ninth: a program that waits for a helper without a core has a long tail.
// ONLY=express,git picks repositories, and RARE=0 leaves out the rare word, for which git needs minutes in the large ones.
import { spawn, spawnSync } from "node:child_process";
import { rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { REPOS, prepare, searches } from "./repos.mjs";

const data = path.join(path.dirname(fileURLToPath(import.meta.url)), ".data");
const exe = process.env.PICKAXE ?? path.join(data, "pickaxe");
const git = path.resolve(process.env.GIT ?? "git");
const env = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE|LC_|LANG|TZ)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: "/dev/null", LC_ALL: "C", TZ: "UTC", PICKAXE_NO_GIT: "1",
  PATH: path.dirname(git) + path.delimiter + process.env.PATH,
};
const only = process.env.ONLY?.split(",");
const busy = Number(process.env.BUSY ?? 0);
const rounds = busy ? 11 : 7;

const time = (cmd, args, cwd, more) => {
  const start = process.hrtime.bigint();
  const r = spawnSync(cmd, args, { cwd, env: { ...env, ...more }, maxBuffer: 1 << 30 });
  const ms = Number(process.hrtime.bigint() - start) / 1e6;
  if (r.status !== 0) throw new Error(`${cmd} ${args.join(" ")}: exit ${r.status} ${r.stderr}`);
  return { ms, out: r.stdout };
};
const median = (list) => list.sort((a, b) => a - b)[list.length >> 1];
const ninth = (list) => list.sort((a, b) => a - b)[Math.min(8, list.length - 1)];
const show = (ms) => (ms < 9.95 ? `${ms.toFixed(1)} ms` : ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

const others = Array.from({ length: busy }, () => spawn(process.execPath, ["-e", "for (;;);"], { stdio: "ignore" }));
process.on("exit", () => others.forEach((p) => p.kill()));
console.log("| Repository | Search | Hits | git | No index | With one |\n|---|---|---|---|---|---|");
for (const repo of REPOS.filter((r) => !only || only.includes(r.name))) {
  const cwd = await prepare(repo, data);
  const cache = path.join(data, "cache", `few-${repo.name}`);
  rmSync(cache, { recursive: true, force: true });
  const all = searches(repo, cwd, data);
  time(exe, all.absent, cwd, { PICKAXE_CACHE_DIR: cache, PICKAXE_BACKGROUND: "wait" });
  // What is noted about git is there after the first search, whether or not there may be an index.
  const bare = path.join(data, "cache", "bare");
  time(exe, all.file, cwd, { PICKAXE_CACHE_DIR: bare, PICKAXE_NO_INDEX: "1" });
  const word = all.common.find((a) => a.startsWith("-S")).slice(2);
  const kinds = {
    "common, `-S`": all.common,
    "common, `-G`": all.common.map((a) => (a.startsWith("-S") ? `-G${word}` : a)),
    "rare, `-S`": all.rare,
    "rare, `-G`": all.regex,
    "common, one file": all.file,
    "common, small folder": all.small,
    "common, large folder": all.folder,
  };
  const rows = [];
  for (const [name, args] of Object.entries(kinds)) {
    if (name.startsWith("rare") && process.env.RARE === "0") continue;
    let hits = Infinity;
    for (const [i, n] of [1, 5, 20].entries()) {
      // With fewer hits than were wanted before, every larger limit is the same search.
      if (hits < [0, 1, 5][i]) continue;
      const wanted = [args[0], `-n${n}`, ...args.slice(1)];
      const modes = { git: [git, ["-c", "core.deltaBaseCacheLimit=2g", ...wanted], {}], none: [exe, wanted, { PICKAXE_NO_INDEX: "1", PICKAXE_CACHE_DIR: bare }], index: [exe, wanted, { PICKAXE_CACHE_DIR: cache }] };
      const times = { git: [], none: [], index: [] };
      let answer;
      for (let round = 0; round < rounds; round++) {
        for (const [who, [cmd, a, more]] of Object.entries(modes)) {
          if (times[who][0] > 10000 || (times[who][0] > 1000 && round > 2)) continue; // what takes git long needs no more rounds
          const { ms, out } = time(cmd, a, cwd, more);
          answer ??= out;
          if (!out.equals(answer)) throw new Error(`parity failed: ${repo.name} ${wanted.join(" ")}`);
          times[who].push(ms);
        }
      }
      hits = answer.toString("latin1").split("\n").length - 1;
      const [g, a, b] = [median(times.git), median(times.none), median(times.index)];
      const mark = (x) => (x > g ? `${show(x)}, git is ${(x / g).toFixed(1)}x as fast` : show(x));
      const tail = (list) => (busy ? ` / ${show(ninth(list))}` : "");
      rows.push(`| ${repo.name} | ${name}, \`-n${n}\` | ${hits} | ${show(g)}${tail(times.git)} | ${mark(a)}${tail(times.none)} | ${mark(b)}${tail(times.index)} |`);
    }
  }
  console.log(rows.join("\n"));
}
process.exit(0);
