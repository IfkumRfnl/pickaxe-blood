// node bench/run.mjs      builds, runs every search with every contender, writes results.json
//
//   GIT=/path/to/git        the git to measure, "git" by default; it should be a current release
//   GIT_FETCH=/path/to/git  another one for the downloads, for a git built without https
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { benchPrograms, settled } from "./harness.mjs";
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
const groups = [];
for (const repo of REPOS.filter((r) => !only || only.includes(r.name))) {
  const cwd = await prepare(repo, data);
  const cache = path.join(data, "cache", repo.name);
  const withIndex = { ...env, PICKAXE_CACHE_DIR: cache };
  // The search ends when the index is there.
  const writing = { ...withIndex, PICKAXE_BACKGROUND: "wait" };
  const alone = { ...env, PICKAXE_CACHE_DIR: path.join(data, "cache", "none"), PICKAXE_NO_INDEX: "1" };
  const forget = () => rmSync(cache, { recursive: true, force: true });
  const all = searches(repo, cwd, data);
  const pick = (names) => Object.fromEntries(Object.entries(all).filter(([n]) => names.includes(n)));
  const whole = ["common", "rare", "absent", "recent", "regex", "folder"];
  // The usual setup of someone who has searched nothing but single files, folders and branches here so far. A search of a branch may leave a
  // small index of its commits.
  const bare = { ...env, PICKAXE_CACHE_DIR: path.join(data, "cache", "bare") };
  spawnSync(exe, ["log", "-1", "-Sx", "--", all.file.at(-1)], { cwd, env: bare });
  const paths = (name, searches) => ({ name: `${name}, `, searches, rounds: [15, repo.snapshots ? 5 : 15], modes: [{ workload: "no index", env: bare }, { workload: "with index", env: withIndex }] });
  groups.push({
    name: repo.name,
    cwd,
    contenders: [{ name: "pickaxe", cmd: exe }, { name: "git", cmd: gitCommand, args: ["-c", "core.deltaBaseCacheLimit=2g"], env }],
    parts: [
      { name: "", searches: pick(whole), modes: [
        { workload: "first", env: withIndex, before: forget, after: () => settled(cache) },
        { workload: "later", env: withIndex, prepare: writing },
        // The same with everything in one process, and without any index.
        { workload: "first, writing it itself", env: { ...withIndex, PICKAXE_BACKGROUND: "0" }, before: forget, aside: true },
        { workload: "no index", env: alone, aside: true },
        // git takes minutes per search in rust and with all the snapshots. One round of it is enough, and is kept for the runs after that.
      ], rounds: [5, repo.name === "express" ? 5 : repo.name === "git" ? 3 : 1], keep: (repo.snapshots || repo.name === "rust") && path.join(data, `git-${repo.name}.json`) },
      { name: "newest five, ", searches: pick(["newest", "newest, -G"]), rounds: [15, repo.snapshots ? 5 : 15], modes: [{ workload: "no index", env: { ...bare, PICKAXE_NO_INDEX: "1" } }, { workload: "with index", env: withIndex }] },
      // A part of all branches is most of them where there are thousands, and git takes minutes again.
      { ...paths("a part of it", pick(["stretch", "month", "author", "message"])), rounds: [15, repo.snapshots ? 1 : 15], keep: repo.snapshots && path.join(data, `git-${repo.name}-part.json`) },
      paths("one file", pick(["file"])),
      paths("small folder", pick(["small"])),
      ...(repo.snapshots ? [paths("one file, main line", pick(["file, main line"])), paths("small folder, main line", pick(["small, main line"]))] : []),
    ],
    steps: () => ({
      first: { args: all.absent, env: { ...alone, PICKAXE_CACHE_DIR: cache }, before: forget },
      index: { args: ["--write-index", "-C", cwd, ...all.absent], env: withIndex },
      both: { args: all.absent, env: { ...withIndex, PICKAXE_BACKGROUND: "0" }, before: forget },
      later: { args: all.absent, env: withIndex },
    }),
    gitMemory: !repo.snapshots,
    sizes: () => ({ repository: size(cwd), packs: size(path.join(cwd, "objects/pack")), index: size(cache) }),
  });
}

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
    "first: the index does not exist. Another process writes it once the answer is there, and the next search is not begun before that has ended. later: it exists",
    "first, writing it itself: the same with PICKAXE_BACKGROUND=0, where the search ends when the index is there. With packs of a gigabyte and more, as in rust, that is how it is anyway",
    "a part of it, one file, small folder: with no more of an index than these searches leave themselves, which is none or a small one of the newest commits, and with the one that a search of the whole history has left",
    "newest five: the common word with -n5, once with -S and once with -G",
    "a part of it: the common word in the newest 200 commits, in the last 30 days, and its newest five hits by one author and with a word in the message",
    "a workload of several searches is their geometric mean",
    "in rust and with all 3,000 snapshots git ran each search of the whole history once, in the first of the three runs, and with the snapshots those of a part of it as well",
  ],
});
