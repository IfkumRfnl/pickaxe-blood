// node bench/head.mjs      searches without a limit that are read by `| head -5` and `| head -20`, against git
//
// Outside of the chart, like few.mjs, and with the same words. The shell waits for all programs of a pipeline, so what
// counts is when the search has ended, not when its lines are there.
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

const time = (lines, cmd, args, cwd, more) => {
  const start = process.hrtime.bigint();
  const r = spawnSync("bash", ["-c", `"$0" "$@" | head -n ${lines}`, cmd, ...args], { cwd, env: { ...env, ...more } });
  return { ms: Number(process.hrtime.bigint() - start) / 1e6, out: r.stdout };
};
const median = (list) => list.sort((a, b) => a - b)[list.length >> 1];
const show = (ms) => (ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

console.log("| Repository | Search | git | No index | With one |\n|---|---|---|---|---|");
for (const repo of REPOS.filter((r) => !only || only.includes(r.name))) {
  const cwd = await prepare(repo, data);
  const cache = path.join(data, "cache", `head-${repo.name}`);
  const bare = path.join(data, "cache", "bare");
  rmSync(cache, { recursive: true, force: true });
  const all = searches(repo, cwd, data);
  time(5, exe, all.absent, cwd, { PICKAXE_CACHE_DIR: cache, PICKAXE_BACKGROUND: "wait" });
  time(5, exe, all.file, cwd, { PICKAXE_CACHE_DIR: bare, PICKAXE_NO_INDEX: "1" });
  const word = all.common.find((a) => a.startsWith("-S")).slice(2);
  const wanted = [["`-S`", all.common], ["`-G`", all.common.map((a) => (a.startsWith("-S") ? `-G${word}` : a))], ["one file", all.file], ["small folder", all.small], ["large folder", all.folder]];
  for (const [name, args] of wanted) {
    for (const lines of args.includes("--") ? [5] : [5, 20]) {
      const modes = { git: [git, {}], none: [exe, { PICKAXE_NO_INDEX: "1", PICKAXE_CACHE_DIR: bare }], index: [exe, { PICKAXE_CACHE_DIR: cache }] };
      const times = { git: [], none: [], index: [] };
      let answer;
      for (let round = 0; round < 9; round++) {
        for (const [who, [cmd, more]] of Object.entries(modes)) {
          const { ms, out } = time(lines, cmd, args, cwd, more);
          answer ??= out;
          if (!out.equals(answer) || out.length === 0) throw new Error(`parity failed: ${repo.name} ${args.join(" ")} | head -n ${lines}`);
          times[who].push(ms);
        }
      }
      const [g, a, b] = [median(times.git), median(times.none), median(times.index)];
      const mark = (x) => (x > g ? `${show(x)}, git is ${(x / g).toFixed(1)}x as fast` : show(x));
      console.log(`| ${repo.name} | common, ${name}, \`\\| head -${lines}\` | ${show(g)} | ${mark(a)} | ${mark(b)} |`);
    }
  }
}
