// The repositories and the searches of the benchmark. Everything is fixed by the pinned commits: the
// texts follow from a rule, which was written down before anything was timed.
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { rng } from "./harness.mjs";

export const REPOS = [
  { name: "express", url: "https://github.com/expressjs/express", commit: "43fca52d28a422c8be48fd489cbd4f2d6152bab6" },
  { name: "git", url: "https://github.com/git/git", commit: "dec13ab65fd1479d0d70a320aeac692fd289dcf2" },
  { name: "rust", url: "https://github.com/rust-lang/rust", commit: "6f5af70d544a37fcfaffeca6e18b7dd13ba9deaf" },
  { name: "snapshots", base: "git", folder: "rust", snapshots: 3000 },
];

// GIT is the git that is measured. One built from source may lack https, so GIT_FETCH can name another.
const git = (dir, args, input) => {
  const program = (args[0] === "fetch" && process.env.GIT_FETCH) || process.env.GIT || "git";
  const r = spawnSync(program, ["-C", dir, ...args], { input, maxBuffer: 1 << 30, stdio: ["pipe", "pipe", "pipe"] });
  if (r.status !== 0) throw new Error(`git ${args.slice(0, 3).join(" ")}: ${r.stderr}`);
  return r.stdout;
};

/** Makes a bare repository once, the way git likes it best: one pack, and a commit-graph with changed paths. */
export async function prepare(repo, data) {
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
    await snapshots(part, repo.snapshots, path.join(data, `${repo.folder}.git`));
  }
  git(part, ["repack", "-adq"]);
  git(part, ["commit-graph", "write", "--reachable", "--changed-paths"]);
  git(part, ["pack-refs", "--all"]);
  renameSync(part, dir);
  return dir;
}

const lines = (buffer) => buffer.toString("latin1").split("\n").filter(Boolean);
const FOLDER = 25493;

/**
 * What tools that save the working tree leave behind: thousands of refs in a namespace of their own, each a commit
 * whose parent is the commit that was checked out. Of 60, in an order drawn by a seeded generator:
 *   14 change nothing, 14 change one or two files, 10 have the files of another commit (39 to 450 differ),
 *   22 add a folder of 25,493 files (taken from rust) that is nearly the same each time, and change one file.
 * Before them, 54 commits on the branch bring what a project with machine learning in it has: 10 models in 53 versions of
 * 1 to 100 MB, 496 MB together, and 300 pictures of 2 to 60 KB. A model is a short list of names, then its numbers: nearly
 * random bytes with zeros among them. The next version of one has the same names and other numbers.
 */
async function snapshots(dir, count, rust) {
  const rand = rng(20261226);
  const some = (n) => Math.floor(rand() * n);
  const words = [...new Set(git(dir, ["grep", "-IhoE", "[A-Za-z_]{4,16}", "refs/heads/bench", "--", "*.c"]).toString("latin1").split("\n"))].filter(Boolean);
  // The numbers of a seeded generator, four bytes at a time. In a model they are floats around zero, of which one in sixteen
  // is zero itself.
  const noise = (bytes, model) => {
    const out = Buffer.alloc(bytes);
    for (let i = 0; i + 4 <= bytes; i += 4) {
      const x = Math.floor(rand() * 2 ** 32);
      if (model && x % 16 === 0) continue;
      out.writeUInt32LE(model ? ((x & 0x807fffff) | ((118 + (x >>> 23) % 8) << 23)) >>> 0 : x, i);
    }
    return out;
  };
  const model = (names, bytes) => {
    const head = Buffer.from(JSON.stringify(Object.fromEntries(names.map((name, i) => [name, { dtype: "F32", shape: [names.length, 256], data_offsets: [i * 1024, (i + 1) * 1024] }]))));
    const size = Buffer.alloc(8);
    size.writeUInt32LE(head.length);
    return Buffer.concat([size, head, noise(bytes - head.length - 8, true)]);
  };
  // What a PNG begins with. The rest is packed, so it looks like chance.
  const picture = (bytes) => Buffer.concat([Buffer.from("89504e470d0a1a0a0000000d49484452000002000000020008060000", "hex"), noise(bytes, false)]);

  // The folder: the first files below tests/ in rust, as one tree.
  const env = { ...process.env, GIT_INDEX_FILE: path.join(dir, "folder-index") };
  const inRust = (args, input) => {
    const r = spawnSync(process.env.GIT ?? "git", ["-C", rust, ...args], { input, env, maxBuffer: 1 << 30 });
    if (r.status !== 0) throw new Error(`git ${args[0]}: ${r.stderr}`);
    return r.stdout;
  };
  const entries = lines(inRust(["ls-tree", "-r", "refs/heads/bench", "--", "tests/"])).slice(0, FOLDER);
  inRust(["update-index", "--index-info"], Buffer.from(entries.join("\n") + "\n", "latin1"));
  const who = { GIT_AUTHOR_NAME: "Snapshot", GIT_AUTHOR_EMAIL: "snapshot@example.com", GIT_COMMITTER_NAME: "Snapshot", GIT_COMMITTER_EMAIL: "snapshot@example.com", GIT_AUTHOR_DATE: "1700000000 +0000", GIT_COMMITTER_DATE: "1700000000 +0000" };
  Object.assign(env, who);
  const folder = inRust(["write-tree"]).toString().trim();
  const carrier = inRust(["commit-tree", folder, "-m", "folder"]).toString().trim();
  rmSync(env.GIT_INDEX_FILE);
  inRust(["update-ref", "refs/folder", carrier]);
  git(dir, ["fetch", "-q", "--no-tags", rust, "refs/folder:refs/folder"]);
  inRust(["update-ref", "-d", "refs/folder"]);
  const work = Array.from({ length: 60 }, () => entries[some(entries.length)].split("\t")[1]);

  const importer = spawn(process.env.GIT ?? "git", ["-C", dir, "fast-import", "--quiet", "--force"], { stdio: ["pipe", "inherit", "inherit"] });
  const done = new Promise((yes, no) => importer.on("close", (code) => (code ? no(new Error(`fast-import: ${code}`)) : yes())));
  const put = async (...parts) => { for (const p of parts) if (!importer.stdin.write(p)) await once(importer.stdin, "drain"); };
  const file = async (name, data) => put(`M 100644 inline ${name}\ndata ${data.length}\n`, data, "\n");
  let date = 1 + Number(git(dir, ["log", "-1", "--format=%ct", "refs/heads/bench"]));
  let first = true;
  const onBranch = async (files) => {
    await put(`commit refs/heads/bench\ncommitter Data <data@example.com> ${date++} +0000\ndata 5\ndata\n${first ? "from refs/heads/bench^0\n" : ""}`);
    first = false;
    for (const [name, data] of files) await file(name, data);
  };
  await onBranch(Array.from({ length: 300 }, (_, i) => [`pictures/${String(i).padStart(3, "0")}.png`, picture(2000 + some(58000))]));
  // Megabytes, how many models of that size, and how many versions of each.
  for (const [size, count, versions] of [[100, 1, 1], [45, 1, 3], [20, 1, 6], [8, 2, 5], [3, 2, 6], [1.2, 3, 0]]) {
    for (let k = 0; k < count; k++) {
      const names = Array.from({ length: 40 + some(200) }, (_, i) => `layers.${i}.${words[some(words.length)]}.weight`);
      for (let v = 0; v < (versions || 6 + k); v++) await onBranch([[`models/${size}m-${k}.safetensors`, model(names, size * 1e6)]]);
    }
  }
  await put("checkpoint\n\n");

  // The snapshots, on the newest 1,500 commits of the original's main line.
  const main = lines(git(dir, ["rev-list", "--first-parent", "--max-count=1500", "refs/heads/bench"])).reverse();
  const tree = new Map(lines(git(dir, ["log", "--no-walk", "--stdin", "--format=%H %T"], Buffer.from(main.join("\n") + "\n"))).map((l) => l.split(" ")));
  const states = new Map();
  for (let i = 0; i < count; i++) {
    const at = Math.floor((i * main.length) / count);
    const base = main[at];
    const kind = some(60);
    await put(`commit refs/snapshots/s${String(i).padStart(5, "0")}\ncommitter Snapshot <snapshot@example.com> ${date + i * 60} +0000\ndata 9\nsnapshot\nfrom ${base}\n`);
    if (kind < 14) continue;
    if (kind < 38 && kind >= 28) {
      for (let tries = 0; tries < 20; tries++) {
        const other = main[Math.max(0, at - 1 - some(60))];
        const n = lines(git(dir, ["diff-tree", "-r", "--name-only", base, other])).length;
        if (n >= 39 && n <= 450) { await put(`M 040000 ${tree.get(other)} \n`); break; }
      }
      continue;
    }
    if (kind >= 38) {
      await put(`M 040000 ${folder} snapshot-worktree\n`);
      for (let k = 0; k < 3; k++) states.set(work[some(work.length)], i);
      for (const [name, version] of states) await file(`snapshot-worktree/${name}`, Buffer.from(`// work in progress ${version}\nfn changed_${version % 97}() {}\n`));
    }
    const files = lines(git(dir, ["ls-tree", "-r", "--format=%(objectname) %(path)", base])).filter((l) => /\.(c|h|sh|txt|adoc)$/.test(l));
    for (let k = kind >= 38 ? 0 : some(2); k >= 0; k--) {
      const [id, name] = files[some(files.length)].split(" ");
      const text = git(dir, ["cat-file", "blob", id]).toString("latin1").split("\n");
      text.splice(some(text.length), 0, `work in progress ${i} ${k}`);
      await file(name, Buffer.from(text.join("\n"), "latin1"));
    }
  }
  importer.stdin.end();
  await done;
  git(dir, ["update-ref", "-d", "refs/folder"]);
}

const WORD = "[A-Za-z_][A-Za-z0-9_]{7,39}";

/**
 * common    the word of 8 to 40 letters that is in the most files of the pinned tree
 * rare      one drawn from the words that are there exactly once, by a seeded generator
 * absent    a word that is nowhere
 * recent    the first word added by the newest commit that adds one its parent does not have
 * regex     -G with the rare word's halves and `.*` in between
 * folder    the common word again, within the top folder with the most files
 * file      and within the source file that the newest 1,000 commits changed most often, of those that hold it
 * small     and within the folder of 10 to 100 files whose source files they changed most often
 * newest    the newest five hits of the common word, with -S and with -G
 * stretch   the common word in the newest 200 commits of the main line and what they brought in
 * month     and in the 30 days before the newest commit
 * author    the newest five hits by whoever has the most of the newest 1,000 commits
 * message   the newest five hits whose message has the word "fix"
 *
 * The repository with snapshots has the texts and paths of the one it is made from. There, all searches
 * are over all refs, and the last two also over the main line alone.
 */
export function searches(repo, dir, data) {
  if (repo.base) return withSnapshots(searches(REPOS.find((r) => r.name === repo.base), dir, data));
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
    const holds = lines(git(dir, ["grep", "-IlF", common, "refs/heads/bench"])).map((l) => l.slice("refs/heads/bench:".length));
    const all = lines(git(dir, ["ls-tree", "-r", "--name-only", "refs/heads/bench"]));
    const parents = (f) => f.split("/").slice(0, -1).map((_, i, a) => a.slice(0, i + 1).join("/"));
    const count = (names) => { const m = new Map(); for (const n of names) m.set(n, (m.get(n) ?? 0) + 1); return m; };
    const sizes = count(all.flatMap(parents));
    const held = new Set([...holds, ...holds.flatMap(parents)]);
    const changed = { file: [], small: [] };
    for (const c of git(dir, ["log", "--no-merges", "--max-count=1000", "--format=%x00", "--name-only", "refs/heads/bench"]).toString("latin1").split("\0")) {
      const names = lines(Buffer.from(c, "latin1")).filter((f) => /\.(c|h|js|rs)$/.test(f) && held.has(f));
      changed.file.push(...names);
      changed.small.push(...new Set(names.flatMap(parents).filter((d) => sizes.get(d) >= 10 && sizes.get(d) <= 100)));
    }
    writeFileSync(file, JSON.stringify({ common, rare, absent: "zq_no_such_word", recent, folder: most(folders), file: most(count(changed.file)), small: most(count(changed.small)) }, null, 2) + "\n");
  }
  const t = JSON.parse(readFileSync(file, "utf8"));
  if (!t.author) {
    const names = git(dir, ["log", "--max-count=1000", "--format=%an", "refs/heads/bench"]).toString().trim().split("\n");
    const count = new Map();
    for (const name of names) count.set(name, (count.get(name) ?? 0) + 1);
    t.author = [...count].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))[0][0];
    t.month = new Date((Number(git(dir, ["log", "-1", "--format=%ct", "refs/heads/bench"])) - 30 * 86400) * 1000).toISOString().slice(0, 10);
    writeFileSync(file, JSON.stringify(t, null, 2) + "\n");
  }
  const show = ["--format=%h %ad %s", "--date=short"];
  const half = t.rare.length >> 1;
  return {
    common: ["log", `-S${t.common}`, ...show],
    rare: ["log", `-S${t.rare}`, ...show],
    absent: ["log", `-S${t.absent}`, ...show],
    recent: ["log", `-S${t.recent}`, ...show],
    regex: ["log", `-G${t.rare.slice(0, half)}.*${t.rare.slice(half)}`, ...show],
    folder: ["log", `-S${t.common}`, ...show, "--", t.folder],
    file: ["log", `-S${t.common}`, ...show, "--", t.file],
    small: ["log", `-S${t.common}`, ...show, "--", t.small],
    newest: ["log", `-S${t.common}`, "-n5", ...show],
    "newest, -G": ["log", `-G${t.common}`, "-n5", ...show],
    stretch: ["log", `-S${t.common}`, ...show, "HEAD~200.."],
    month: ["log", `-S${t.common}`, ...show, `--since=${t.month}`],
    author: ["log", `-S${t.common}`, "-n5", `--author=${t.author}`, ...show],
    message: ["log", `-S${t.common}`, "-n5", "--grep=fix", ...show],
  };
}

const withSnapshots = (all) => {
  const out = Object.fromEntries(Object.entries(all).map(([name, [log, ...args]]) => [name, [log, "--all", ...args]]));
  return { ...out, "file, main line": all.file, "small, main line": all.small };
};
