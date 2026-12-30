// node bench/stretch.mjs      searches of a part of the history, against git: the last 10, 100 and 1,000 commits of a branch, as `main..topic`
// is one, and commits by one author, with a word in the message or with deleted files, where git may drop what was found
//
// Outside of the chart. Run it after bench/run.mjs, which builds the program and makes the repositories, and with the same GIT. The
// words are those of the benchmark. Prints the table for DESIGN.md. Nothing is printed for a repository where an output differs from git's.
import { spawnSync } from "node:child_process";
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
const rounds = 7;

const time = (cmd, args, cwd, more) => {
  const start = process.hrtime.bigint();
  const r = spawnSync(cmd, args, { cwd, env: { ...env, ...more }, maxBuffer: 1 << 30 });
  const ms = Number(process.hrtime.bigint() - start) / 1e6;
  if (r.status !== 0) throw new Error(`${cmd} ${args.join(" ")}: exit ${r.status} ${r.stderr}`);
  return { ms, out: r.stdout };
};
const median = (list) => list.sort((a, b) => a - b)[list.length >> 1];
const show = (ms) => (ms < 9.95 ? `${ms.toFixed(1)} ms` : ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

console.log("| Repository | Which commits | Search | Hits | git | No index | With one |\n|---|---|---|---|---|---|---|");
for (const repo of REPOS.filter((r) => r.url && (!only || only.includes(r.name)))) {
  const cwd = await prepare(repo, data);
  const cache = path.join(data, "cache", `stretch-${repo.name}`);
  rmSync(cache, { recursive: true, force: true });
  const all = searches(repo, cwd, data);
  time(exe, all.absent, cwd, { PICKAXE_CACHE_DIR: cache });
  // What is noted about git is there after the first search, whether or not there may be an index.
  const bare = path.join(data, "cache", "bare");
  time(exe, all.file, cwd, { PICKAXE_CACHE_DIR: bare, PICKAXE_NO_INDEX: "1" });
  const word = (args) => args.find((a) => a.startsWith("-S"));
  const rows = [];
  const ask = (label, name, wanted) => {
    const modes = { git: [git, {}], none: [exe, { PICKAXE_NO_INDEX: "1", PICKAXE_CACHE_DIR: bare }], index: [exe, { PICKAXE_CACHE_DIR: cache }] };
    const times = { git: [], none: [], index: [] };
    let answer;
    for (let round = 0; round < rounds; round++) {
      for (const [who, [cmd, more]] of Object.entries(modes)) {
        if (times[who][0] > 10000 || (times[who][0] > 1000 && round > 2)) continue; // what takes git long needs no more rounds
        const { ms, out } = time(cmd, wanted, cwd, more);
        answer ??= out;
        if (!out.equals(answer)) throw new Error(`parity failed: ${repo.name} ${wanted.join(" ")}`);
        times[who].push(ms);
      }
    }
    const hits = answer.toString("latin1").split("\n").length - 1;
    const [g, a, b] = [median(times.git), median(times.none), median(times.index)];
    const mark = (x) => (x > g ? `${show(x)}, git is ${(x / g).toFixed(1)}x as fast` : show(x));
    rows.push(`| ${repo.name} | ${label} | ${name} | ${hits} | ${show(g)} | ${mark(a)} | ${mark(b)} |`);
  };
  const [common, rare] = [word(all.common), word(all.rare)];
  for (const n of [10, 100, 1000]) {
    const range = `bench~${n}..bench`;
    const commits = `the last ${time(git, ["rev-list", "--count", "--no-merges", range], cwd, {}).out.toString().trim()}`;
    ask(commits, "common, `-S`", ["log", common, "--oneline", range]);
    ask(commits, "common, `-G`", ["log", common.replace("-S", "-G"), "--oneline", range]);
    ask(commits, "rare, `-S`", ["log", rare, "--oneline", range]);
  }
  ask("the last 100, backwards", "common, `-S`", ["log", common, "--oneline", "--reverse", "bench~100..bench"]);
  ask("two sides", "common, `-S`", ["log", common, "--oneline", "bench~60...bench~40"]);
  // Whoever has written most of the last thousand commits, and somebody in the middle of that list.
  const names = time(git, ["shortlog", "-sn", "--no-merges", "bench~1000..bench"], cwd, {}).out.toString().trim().split("\n").map((l) => l.replace(/^\s*\d+\s+/, "")).filter((l) => /^[\w .-]+$/.test(l));
  for (const [who, name] of [["the busiest author", names[0]], ["another author", names[names.length >> 1]]]) {
    ask(`${who}, \`-n3\``, "common, `-S`", ["log", common, "--oneline", "-n3", `--author=${name}`, "bench"]);
    ask(`${who}, \`-n3\``, "rare, `-S`", ["log", rare, "--oneline", "-n3", `--author=${name}`, "bench"]);
  }
  ask("`--grep=fix -n3`", "common, `-S`", ["log", common, "--oneline", "-n3", "--grep=fix", "bench"]);
  ask("`--diff-filter=D -n3`", "common, `-S`", ["log", common, "--oneline", "-n3", "--diff-filter=D", "bench"]);
  console.log(rows.join("\n"));
}
