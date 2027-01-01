// node bench/usual.mjs      searches that end after a few hits, in repositories as people have them, against git
//
// The benchmark's repositories are packed the way git likes best, and few are. These are made from them:
//   cloned      git's own, as pulls leave it: no commit-graph, four packs, the newest commits as loose objects, 500 branches
//   generated   express with 200 commits on top that all change a bundle of 4 MB, every seventh a merge, a merge at the tip,
//               and dates that run backwards now and then
// Outside of the chart. Run it like bench/few.mjs. Prints a table; an output that differs from git's ends it.
import { spawnSync } from "node:child_process";
import { closeSync, existsSync, openSync, renameSync, rmSync, writeSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { rng } from "./harness.mjs";
import { REPOS, prepare, searches } from "./repos.mjs";

const data = path.join(path.dirname(fileURLToPath(import.meta.url)), ".data");
const exe = process.env.PICKAXE ?? path.join(data, "pickaxe");
const git = path.resolve(process.env.GIT ?? "git");
const rounds = Number(process.env.ROUNDS ?? 7);
const env = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE|LC_|LANG|TZ)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: "/dev/null", LC_ALL: "C", TZ: "UTC", PICKAXE_NO_GIT: "1",
  PATH: path.dirname(git) + path.delimiter + process.env.PATH,
};
const run = (cmd, args, options = {}) => {
  const r = spawnSync(cmd, args, { env, maxBuffer: 1 << 30, ...options });
  if (r.status !== 0) throw new Error(`${cmd} ${args.slice(0, 5).join(" ")}: exit ${r.status} ${r.stderr}`);
  return r.stdout;
};

/** Makes a repository once, under another name until it is whole. */
function make(name, build) {
  const dir = path.join(data, `${name}.git`);
  if (existsSync(dir)) return dir;
  console.error(`preparing ${name}`);
  rmSync(`${dir}.part`, { recursive: true, force: true });
  run(git, ["init", "-q", "--bare", `${dir}.part`]);
  const here = (args, input) => run(git, ["-C", `${dir}.part`, ...args], typeof input === "number" ? { stdio: [input, "pipe", "pipe"] } : { input });
  here(["symbolic-ref", "HEAD", "refs/heads/bench"]);
  here(["config", "gc.auto", "0"]);
  build(here);
  renameSync(`${dir}.part`, dir);
  return dir;
}

const cloned = (from) => (git) => {
  const rand = rng(20261228);
  const steps = [8000, 2000, 300, 25, 0].map((n) => run("git", ["-C", from, "rev-parse", `bench~${n}`]).toString().trim());
  steps.forEach((id, i) => {
    const pack = run("git", ["-C", from, "pack-objects", "--revs", "--stdout", "-q"], { input: `${id}\n${i ? `^${steps[i - 1]}\n` : ""}` });
    git(i + 1 < steps.length ? ["index-pack", "--stdin"] : ["unpack-objects", "-q"], pack);
    git(["update-ref", "refs/heads/bench", id]);
  });
  const commits = git(["rev-list", "--max-count=20000", "bench"]).toString().trim().split("\n");
  git(["update-ref", "--stdin"], Array.from({ length: 500 }, (_, i) => `create refs/heads/topic/${i} ${commits[Math.floor(rand() * commits.length)]}\n`).join(""));
};

const generated = (from) => (git) => {
  const rand = rng(20261229);
  git(["fetch", "-q", "--no-tags", from, "refs/heads/bench:refs/heads/bench"]);
  // It all comes to 800 MB, so it goes by way of a file.
  const file = path.join(data, "generated.import");
  const fd = openSync(file, "w");
  const put = (name, text) => writeSync(fd, `M 100644 inline ${name}\ndata ${Buffer.byteLength(text)}\n${text}\n`);
  const bundle = Array.from({ length: 40000 }, (_, i) => `var m${i}=${Math.floor(rand() * 1e9).toString(36)};/* module ${i}, written by the build, do not edit: ${Math.floor(rand() * 1e9).toString(36)} */`);
  const helper = ["'use strict'", ""];
  let date = 1 + Number(git(["log", "-1", "--format=%ct", "bench"]));
  const commit = (n, more, name) => {
    // Some clocks are wrong.
    writeSync(fd, `commit refs/heads/bench\nmark :${n}\ncommitter Dev <dev@example.com> ${(date += 600) - (rand() < 0.05 ? 90000 : 0)} +0000\ndata 7\nchange\n${more}`);
    for (let k = 0; k < 3; k++) bundle[Math.floor(rand() * bundle.length)] = `var n${n}=${k};/* changed by build ${n} */`;
    put("dist/bundle.js", bundle.join("\n"));
    if (rand() < 0.2) helper.push(`exports.f${n} = function f${n} () { return ${n} }`);
    else helper[1] = `// revision ${n}`;
    put(name, helper.join("\n") + "\n");
  };
  let n = 1;
  let tip = "refs/heads/bench^0";
  let merged = false;
  while (n < 200 || !merged) {
    merged = n % 7 === 0;
    if (n % 7 !== 0) { commit(n, `from ${tip}\n`, "lib/helper.js"); tip = `:${n++}`; continue; }
    commit(n, `from ${tip}\n`, "lib/side.js");
    commit(n + 1, `from ${tip}\nmerge :${n}\n`, "lib/helper.js");
    tip = `:${n + 1}`;
    n += 2;
  }
  closeSync(fd);
  git(["fast-import", "--quiet", "--force"], openSync(file));
  rmSync(file);
};

const time = (cmd, args, cwd, more) => {
  const start = process.hrtime.bigint();
  const out = run(cmd, args, { cwd, env: { ...env, ...more } });
  return { ms: Number(process.hrtime.bigint() - start) / 1e6, out };
};
const median = (list) => list.sort((a, b) => a - b)[list.length >> 1];
const show = (ms) => (ms < 9.95 ? `${ms.toFixed(1)} ms` : ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

const [express, , ] = REPOS;
const large = REPOS[1];
const bases = { cloned: [large, cloned], generated: [express, generated] };
console.log("| Repository | Search | git | No index | With one |\n|---|---|---|---|---|");
for (const [name, [repo, build]] of Object.entries(bases)) {
  if (process.env.ONLY && !process.env.ONLY.split(",").includes(name)) continue;
  const from = await prepare(repo, data);
  const all = searches(repo, from, data);
  const cwd = make(name, build(from));
  const cache = path.join(data, "cache", `usual-${name}`);
  rmSync(cache, { recursive: true, force: true });
  run(exe, all.absent, { cwd, env: { ...env, PICKAXE_CACHE_DIR: cache, PICKAXE_BACKGROUND: "wait" } });
  // Notes about git, and no index.
  const bare = path.join(data, "cache", "usual-bare");
  run(exe, ["log", "-1", "-Sx", "--", all.file.at(-1)], { cwd, env: { ...env, PICKAXE_CACHE_DIR: bare } });
  const word = all.common[1].slice(2);
  const paths = { file: all.file.at(-1), "small folder": all.small.at(-1), folder: all.folder.at(-1) };
  const wanted = [];
  for (const n of [1, 5, 20]) for (const look of ["-S", "-G"]) wanted.push([`\`${look}\`, \`-n${n}\``, ["log", `${look}${word}`, `-n${n}`, "--oneline"]]);
  for (const [what, at] of Object.entries(paths)) {
    const label = `${what} \`${at}\``;
    for (const n of [1, 5]) wanted.push([`\`-S\`, \`-n${n}\`, ${label}`, ["log", `-S${word}`, `-n${n}`, "--oneline", "--", at]]);
    wanted.push([`\`-S\`, \`\\| head -5\`, ${label}`, ["log", `-S${word}`, "--oneline", "--", at], "| head -5"]);
  }
  wanted.push(["`-S`, `-n5 -p`", ["log", `-S${word}`, "-n5", "-p"]]);
  if (name === "cloned") wanted.push(["`-S`, `-n5 --all`", ["log", `-S${word}`, "-n5", "--all", "--oneline"]]);
  wanted.push(["`-S`, `\\| head -5`", ["log", `-S${word}`, "--oneline"], "| head -5"]);
  for (const [label, args, pipe] of wanted) {
    const modes = { git: [git, {}], none: [exe, { PICKAXE_CACHE_DIR: bare, PICKAXE_NO_INDEX: "1" }], index: [exe, { PICKAXE_CACHE_DIR: cache }] };
    const times = { git: [], none: [], index: [] };
    let answer;
    for (let round = 0; round < rounds; round++) {
      for (const [who, [cmd, more]] of Object.entries(modes)) {
        if (times[who][0] > 3000) continue;
        const quoted = `'${cmd}' ${args.map((a) => `'${a}'`).join(" ")} ${pipe}`;
        const { ms, out } = pipe ? time("/bin/sh", ["-c", quoted], cwd, more) : time(cmd, args, cwd, more);
        answer ??= out;
        if (!out.equals(answer)) throw new Error(`parity failed: ${name} ${args.join(" ")}`);
        times[who].push(ms);
      }
    }
    const [g, a, b] = [median(times.git), median(times.none), median(times.index)];
    const mark = (x) => (x > g ? `${show(x)}, git is ${(x / g).toFixed(1)}x as fast` : `${show(x)}, ${(g / x).toFixed(1)}x`);
    console.log(`| ${name} | ${label} | ${show(g)} | ${mark(a)} | ${mark(b)} |`);
  }
}
