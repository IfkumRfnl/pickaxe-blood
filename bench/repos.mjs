// The repositories and the searches of the benchmark. Everything is fixed by the pinned commits: the
// texts follow from a rule, which was written down before anything was timed.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { rng } from "./harness.mjs";

export const REPOS = [
  { name: "express", url: "https://github.com/expressjs/express", commit: "43fca52d28a422c8be48fd489cbd4f2d6152bab6" },
  { name: "git", url: "https://github.com/git/git", commit: "dec13ab65fd1479d0d70a320aeac692fd289dcf2" },
  { name: "rust", url: "https://github.com/rust-lang/rust", commit: "6f5af70d544a37fcfaffeca6e18b7dd13ba9deaf" },
  { name: "snapshots", base: "git", snapshots: 3000 },
];

// GIT is the git that is measured. One built from source may lack https, so GIT_FETCH can name another.
const git = (dir, args, input) => {
  const program = (args[0] === "fetch" && process.env.GIT_FETCH) || process.env.GIT || "git";
  const r = spawnSync(program, ["-C", dir, ...args], { input, maxBuffer: 1 << 30, stdio: ["pipe", "pipe", "pipe"] });
  if (r.status !== 0) throw new Error(`git ${args.slice(0, 3).join(" ")}: ${r.stderr}`);
  return r.stdout;
};

/** Makes a bare repository once, the way git likes it best: one pack, and a commit-graph with changed paths. */
export function prepare(repo, data) {
  const dir = path.join(data, `${repo.name}.git`);
  if (existsSync(dir)) return dir;
  const part = `${dir}.part`;
  rmSync(part, { recursive: true, force: true });
  git(data, ["init", "-q", "--bare", part]);
  git(part, ["symbolic-ref", "HEAD", "refs/heads/bench"]);
  console.log(`preparing ${repo.name}`);
  if (repo.url) {
    git(part, ["fetch", "-q", "--no-tags", repo.url, `${repo.commit}:refs/heads/bench`]);
  } else {
    git(part, ["fetch", "-q", "--no-tags", path.join(data, `${repo.base}.git`), "refs/heads/bench:refs/heads/bench"]);
    git(part, ["fast-import", "--quiet"], snapshots(part, repo.snapshots));
  }
  git(part, ["repack", "-adq"]);
  git(part, ["commit-graph", "write", "--reachable", "--changed-paths"]);
  git(part, ["pack-refs", "--all"]);
  renameSync(part, dir);
  return dir;
}

/** What tools that save the working tree leave behind: commits without parents, each a whole tree with a few files being worked on. */
function snapshots(dir, count) {
  const rand = rng(20261226);
  const commits = git(dir, ["rev-list", "--first-parent", `--max-count=${count}`, "refs/heads/bench"]).toString().trim().split("\n").reverse();
  const out = [];
  for (let i = 0; i < count; i++) {
    const base = commits[Math.floor((i * commits.length) / count)];
    const files = git(dir, ["ls-tree", "-r", "--format=%(objectmode) %(objectname) %(path)", base]).toString().trim().split("\n")
      .filter((l) => l.startsWith("100644") && /\.(c|h|sh|txt|adoc)$/.test(l));
    const head = `commit refs/snapshots/s${String(i).padStart(5, "0")}\ncommitter Snapshot <snapshot@example.com> ${1700000000 + i * 600} +0000\ndata 9\nsnapshot\n`;
    out.push(Buffer.from(`${head}M 040000 ${git(dir, ["rev-parse", `${base}^{tree}`]).toString().trim()} \n`));
    for (let k = 0; k < 3; k++) {
      const [mode, id, file] = files[Math.floor(rand() * files.length)].split(" ");
      const lines = git(dir, ["cat-file", "blob", id]).toString("latin1").split("\n");
      lines.splice(Math.floor(rand() * lines.length), 0, `work in progress ${i} ${k}`);
      const text = Buffer.from(lines.join("\n"), "latin1");
      out.push(Buffer.from(`M ${mode} inline ${file}\ndata ${text.length}\n`), text, Buffer.from("\n"));
    }
  }
  return Buffer.concat(out);
}

const WORD = "[A-Za-z_][A-Za-z0-9_]{7,39}";

/**
 * common    the word of 8 to 40 letters that is in the most files of the pinned tree
 * rare      one drawn from the words that are there exactly once, by a seeded generator
 * absent    a word that is nowhere
 * recent    the first word added by the newest commit that adds one its parent does not have
 * regex     -G with the rare word's halves and `.*` in between
 * folder    the common word again, within the top folder with the most files
 */
export function searches(repo, dir, data) {
  const file = path.join(data, `${repo.name}.json`);
  if (!existsSync(file)) {
    const inFiles = new Map(), times = new Map(), folders = new Map();
    let last = "", seen = new Set();
    for (const line of git(dir, ["grep", "-IozE", WORD, "refs/heads/bench"]).toString("latin1").split("\n")) {
      const cut = line.lastIndexOf("\0");
      if (cut < 0) continue;
      const [name, word] = [line.slice(0, cut), line.slice(cut + 1)];
      if (name !== last) [last, seen] = [name, new Set()];
      times.set(word, (times.get(word) ?? 0) + 1);
      if (!seen.has(word)) inFiles.set(word, (inFiles.get(word) ?? 0) + 1);
      seen.add(word);
    }
    for (const name of git(dir, ["ls-tree", "-r", "--name-only", "refs/heads/bench"]).toString().split("\n")) {
      const top = name.split("/")[0];
      if (top !== name) folders.set(top, (folders.get(top) ?? 0) + 1);
    }
    const most = (map) => [...map].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))[0][0];
    const once = [...times].filter(([, n]) => n === 1).map(([w]) => w).sort();
    const common = most(inFiles);
    const rare = once[Math.floor(rng(20261226)() * once.length)];
    let recent;
    for (const c of git(dir, ["rev-list", "--no-merges", "--max-count=500", "refs/heads/bench"]).toString().trim().split("\n")) {
      const added = git(dir, ["show", "--format=", "--unified=0", "--no-ext-diff", c]).toString("latin1").split("\n").filter((l) => /^\+(?!\+\+ )/.test(l));
      const words = [...new Set(added.join("\n").match(new RegExp(`(?<![A-Za-z0-9_])${WORD}(?![A-Za-z0-9_])`, "g")) ?? [])];
      recent = words.find((w) => spawnSync(process.env.GIT ?? "git", ["-C", dir, "grep", "-qF", w, `${c}^`]).status === 1);
      if (recent) break;
    }
    writeFileSync(file, JSON.stringify({ common, rare, absent: "zq_no_such_word", recent, folder: most(folders) }, null, 2) + "\n");
  }
  const t = JSON.parse(readFileSync(file, "utf8"));
  const show = ["--format=%h %ad %s", "--date=short"];
  const where = repo.snapshots ? ["--all"] : [];
  const half = t.rare.length >> 1;
  return {
    common: ["log", ...where, `-S${t.common}`, ...show],
    rare: ["log", ...where, `-S${t.rare}`, ...show],
    absent: ["log", ...where, `-S${t.absent}`, ...show],
    recent: ["log", ...where, `-S${t.recent}`, ...show],
    regex: ["log", ...where, `-G${t.rare.slice(0, half)}.*${t.rare.slice(half)}`, ...show],
    folder: ["log", ...where, `-S${t.common}`, ...show, "--", t.folder],
  };
}
