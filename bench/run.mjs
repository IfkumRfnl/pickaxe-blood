// node bench/run.mjs      builds, runs every search with every contender, writes results.json
//
//   GIT=/path/to/git        the git to measure, "git" by default; it should be a current release
//   GIT_FETCH=/path/to/git  another one for the downloads, for a git built without https
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { benchPrograms } from "./harness.mjs";
import { REPOS, prepare, searches } from "./repos.mjs";

const dir = path.dirname(fileURLToPath(import.meta.url));
const data = path.join(dir, ".data");
const exe = path.join(data, process.platform === "win32" ? "pickaxe.exe" : "pickaxe");
const blood = process.env.BLOOD ?? "blood";
const git = path.resolve(process.env.GIT ?? "git");
const gitCommand = process.env.GIT ? git : "git";
mkdirSync(data, { recursive: true });
const built = spawnSync(blood, ["build", "pickaxe.main", "-o", exe], { cwd: path.dirname(dir), encoding: "utf8", shell: process.platform === "win32" });
if (built.status !== 0) throw new Error(built.stdout + built.stderr);

// The same environment for all: no configuration but the repository's own, no locale, no time zone.
const env = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE_|LC_|LANG|TZ)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: process.platform === "win32" ? "NUL" : "/dev/null", LC_ALL: "C", TZ: "UTC",
};
if (process.env.GIT) env.PATH = path.dirname(git) + path.delimiter + process.env.PATH;
// Handing a search to git would make the comparison one of git with git.
env.PICKAXE_NO_GIT = "1";

const size = (at) => statSync(at).isDirectory() ? readdirSync(at).reduce((sum, f) => sum + size(path.join(at, f)), 0) : statSync(at).size;
const only = process.env.ONLY?.split(",");
const groups = REPOS.filter((r) => !only || only.includes(r.name)).map((repo) => {
  const cwd = prepare(repo, data);
  const cache = path.join(data, "cache", repo.name);
  const withIndex = { ...env, PICKAXE_CACHE_DIR: cache };
  const forget = () => rmSync(cache, { recursive: true, force: true });
  // git takes minutes per search in the two big ones, and one round of it is enough to see the difference.
  const long = repo.name === "rust" || repo.name === "snapshots";
  return {
    name: repo.name,
    cwd,
    searches: searches(repo, cwd, data),
    contenders: [
      { name: "pickaxe", rounds: 5, modes: [
        { workload: "first", env: withIndex, before: forget },
        { workload: "later", env: withIndex },
        { workload: "no index", env: { ...env, PICKAXE_NO_INDEX: "1" }, aside: true },
      ], cmd: exe },
      { name: "git", rounds: long ? 1 : repo.name === "git" ? 3 : 5, modes: [{ workload: "both", env }], cmd: gitCommand, args: ["-c", "core.deltaBaseCacheLimit=2g"] },
    ],
    sizes: () => ({ repository: size(cwd), index: size(cache) }),
  };
});

const version = (cmd, args) => execFileSync(cmd, args, { encoding: "utf8", env, shell: process.platform === "win32" }).trim().split(" (")[0];
benchPrograms({
  dir,
  title: "pickaxe",
  contenders: [
    { name: "pickaxe", version: version(blood, ["--version"]) },
    { name: "git log", version: version(gitCommand, ["--version"]) },
  ],
  groups,
  notes: [
    "whole programs, from start to exit, with their output read through a pipe",
    "every contender may use all cores; git's search uses one",
    "git runs with core.deltaBaseCacheLimit=2g, which makes it 18% faster on git/git than its default",
    "packed into one pack, with a commit-graph that has changed-path filters, everything in the page cache",
    "first: the index does not exist, and building and saving it counts. later: it does",
  ],
});
