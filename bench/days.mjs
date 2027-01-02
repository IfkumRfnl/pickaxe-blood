// node bench/days.mjs REPO... [options]      searches one after the other, as on a working day: what does each leave for the next one?
//
//   --program P --git G     the two programs (default: PICKAXE or pickaxe, GIT or git)
//   --against P             an older build of the program as well, with an index of its own
//   --time S                so many seconds for each repository (default 120)
//   --seed N                other searches (default 1)
//   --hurry                 the next search begins at once, while the index of the one before may still be written
//
// Each other tool here times a search that finds no index or a whole one. What people have is something in between: the index that their
// last few searches have left. So every program begins each day without one for this repository, and keeps what it writes until the evening, which is after
// eight searches: words that are common or rare, all hits, a few, `| head -5`, the last 200 commits, the last weeks, one author, and half
// of them in a folder or a file. A third of them go where the search before went, in the same folder, file or stretch of the history, as
// somebody does who is looking for something there. Nobody asks the next question before the index is there that the last one has left to
// another process: that takes less time than to read an answer. Outputs are compared.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { settled } from "./harness.mjs";

const argv = process.argv.slice(2);
const take = (name, usual) => {
  const i = argv.indexOf(name);
  return i < 0 ? usual : argv.splice(i, 2)[1];
};
const which = (name) => (name.includes("/") || name.includes("\\") ? path.resolve(name) : name);
const git = which(take("--git", process.env.GIT ?? "git"));
const programs = { git, pickaxe: which(take("--program", process.env.PICKAXE ?? "pickaxe")) };
const older = take("--against", "");
if (older) programs.older = which(older);
const seconds = Number(take("--time", 120));
const hurry = argv.includes("--hurry");
if (hurry) argv.splice(argv.indexOf("--hurry"), 1);
let state = Number(take("--seed", 1)) >>> 0;
const random = () => {
  state = (state + 0x6d2b79f5) >>> 0;
  let t = Math.imul(state ^ (state >>> 15), state | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
};
const any = (list) => list[Math.floor(random() * list.length)];

// The settings of nobody. Git for Windows cannot open the device that is always empty.
const nothing = path.join(mkdtempSync(path.join(os.tmpdir(), "pickaxe-nothing-")), "config");
writeFileSync(nothing, "");
process.on("exit", () => rmSync(path.dirname(nothing), { recursive: true, force: true }));

const base = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE|LC_|LANG|TZ|COLUMNS|TERM$|PAGER)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: nothing, LC_ALL: "C", TZ: "UTC",
};
if (path.isAbsolute(git)) base.PATH = path.dirname(git) + path.delimiter + process.env.PATH;
const said = (dir, ...args) => spawnSync(git, ["-C", dir, ...args], { env: base, maxBuffer: 1 << 30 }).stdout.toString("latin1");
const lines = (text) => text.split("\n").filter(Boolean);
const count = (list) => { const m = new Map(); for (const x of list) m.set(x, (m.get(x) ?? 0) + 1); return m; };

/** Another repository, for a first search there: which git it is the program asks once on each machine, and not each morning. */
const other = mkdtempSync(path.join(os.tmpdir(), "pickaxe-other-"));
process.on("exit", () => rmSync(other, { recursive: true, force: true }));
said(other, "init", "-q");
said(other, "-c", "user.name=N", "-c", "user.email=n@example.com", "commit", "-q", "--allow-empty", "-m", "m");

/** Words, people, files and folders that the newest commits are about. */
function about(dir) {
  const patches = said(dir, "log", "--no-merges", "-n300", "--format=", "-p", "-U0", "--no-ext-diff", "--no-textconv").slice(0, 20_000_000);
  const words = count(lines(patches).filter((l) => /^[+-]/.test(l) && l.length < 300).join("\n").match(/[A-Za-z_][A-Za-z0-9_]{2,20}/g) ?? []);
  const here = new Set(lines(said(dir, "ls-tree", "-r", "--name-only", "HEAD")));
  const files = [...count(lines(said(dir, "log", "--no-merges", "-n1000", "--format=", "--name-only")))].filter(([f]) => here.has(f) && /^[\w./-]+$/.test(f)).sort((a, b) => b[1] - a[1]).slice(0, 300).map(([f]) => f);
  const folders = [...new Set(files.flatMap((f) => f.split("/").slice(0, -1).map((_, i, p) => p.slice(0, i + 1).join("/"))))];
  const dates = lines(said(dir, "log", "-n300", "--format=%ct")).map(Number);
  return {
    common: [...words].sort((a, b) => b[1] - a[1]).slice(0, 200).map(([w]) => w), rare: [...words].filter(([, n]) => n === 2).map(([w]) => w),
    people: lines(said(dir, "log", "-n300", "--format=%an")).filter((n) => /^[\w .-]+$/.test(n)), files, folders,
    // A young history may not go back that far.
    stretches: ["HEAD~200", "HEAD~1000"].filter((c) => said(dir, "rev-parse", "-q", "--verify", c)).map((c) => `${c}..`),
    since: [14, 60, 210].map((days) => new Date((dates[0] - days * 86400) * 1000).toISOString().slice(0, 10)),
  };
}

function draw(x, last) {
  const args = [`-${any(["S", "S", "S", "G"])}${any(random() < 0.7 || !x.rare.length ? x.common : x.rare)}`];
  const again = (last.place || last.stretch) && random() < 0.3;
  const kind = again && last.stretch ? "again" : any(["all", "all", "-n1", "-n5", "-n20", "-p -n3", "| head -5", ...x.stretches, "--author", "--since"]);
  if (/^-/.test(kind) && !kind.startsWith("--")) args.push(...kind.split(" "));
  else if (kind.startsWith("HEAD~")) args.push(kind);
  else if (kind === "again") args.push(last.stretch);
  else if (kind === "--author") args.push("-n3", `--author=${any(x.people)}`);
  else if (kind === "--since") args.push(`--since=${any(x.since)}`);
  const stretch = args.find((a) => /^HEAD~|^--since/.test(a)) ?? "";
  args.push("--oneline");
  const where = again ? "again" : any(["whole", "whole", "folder", "folder", "file"]);
  const place = where === "again" ? last.place : where === "folder" && x.folders.length ? any(x.folders) : where === "file" && x.files.length ? any(x.files) : "";
  if (place) args.push("--", place);
  return { args, first: kind === "| head -5" ? 5 : 0, where: place || again ? where : "whole", place, stretch };
}

/** Milliseconds until the first byte and the last one, and what was said. With `first`, whoever reads leaves after so many lines. */
const run = (exe, dir, args, first, cache) => new Promise((done, failed) => {
  const begun = process.hrtime.bigint();
  const ms = () => Number(process.hrtime.bigint() - begun) / 1e6;
  const p = spawn(exe, ["-C", dir, "log", ...args], { env: cache ? { ...base, PICKAXE_CACHE_DIR: cache } : base, stdio: ["ignore", "pipe", "ignore"] });
  let [soon, n] = [0, 0];
  const text = [];
  p.on("error", failed);
  p.stdout.on("data", (d) => {
    soon ||= ms();
    text.push(d);
    if (first) { for (const b of d) if (b === 10) n += 1; if (n >= first) p.stdout.destroy(); }
  });
  p.on("close", (code) => {
    const all = Buffer.concat(text).toString("latin1");
    done({ last: ms(), soon: soon || ms(), said: first ? all.split("\n").slice(0, first).join("\n") : `${all}\n${code}` });
  });
});

const names = Object.keys(programs);
const mean = (list) => Math.exp(list.reduce((s, v) => s + Math.log(v), 0) / list.length);
const behind = (row, name, k) => row[name][k] > row.git[k] * 1.1 && row[name][k] > row.git[k] + 1;
let wrong = 0;
for (const repo of argv) {
  const dir = path.resolve(repo);
  const x = about(dir);
  const rows = [];
  const until = Date.now() + seconds * 1000;
  let days = 0;
  for (; Date.now() < until; days += 1) {
    const home = mkdtempSync(path.join(os.tmpdir(), "pickaxe-day-"));
    for (const n of names) if (n !== "git") spawnSync(programs[n], ["-C", other, "log", "-Sm"], { env: { ...base, PICKAXE_CACHE_DIR: path.join(home, n) } });
    let last = {};
    for (let i = 0; i < 8; i += 1) {
      const { args, first, where, place, stretch } = draw(x, last);
      const row = { i, where, what: args.join(" ") + (first ? ` | head -${first}` : "") };
      // In any order, as whoever comes first brings what the others read into the caches.
      for (const name of names.map((n) => [random(), n]).sort((a, b) => a[0] - b[0]).map(([, n]) => n)) row[name] = await run(programs[name], dir, args, first, name === "git" ? "" : path.join(home, name)).then((r) => { if (!hurry && name !== "git") settled(path.join(home, name)); return r; });
      if (names.some((n) => row[n].said !== row.git.said)) { wrong += 1; console.log(`WRONG: git log ${row.what}`); }
      for (const n of names) delete row[n].said;
      rows.push(row);
      last = { place, stretch };
    }
    for (const n of names) settled(path.join(home, n));
    rmSync(home, { recursive: true, force: true });
  }
  console.log(`\n${path.basename(dir)}: ${days} days, ${rows.length} searches`);
  const tell = (title, list) => {
    if (!list.length) return;
    const cells = names.filter((n) => n !== "git").map((n) => `${n} ${mean(list.map((r) => r.git.last / r[n].last)).toFixed(2)}x, first line ${mean(list.map((r) => r.git.soon / r[n].soon)).toFixed(2)}x, git ahead ${list.filter((r) => behind(r, n, "last")).length} and ${list.filter((r) => behind(r, n, "soon")).length}`);
    console.log(`  ${title.padEnd(10)} ${String(list.length).padStart(4)} | ${cells.join(" | ")}${older ? ` | time of the older one: ${mean(list.map((r) => r.pickaxe.last / r.older.last)).toFixed(2)}, first line ${mean(list.map((r) => r.pickaxe.soon / r.older.soon)).toFixed(2)}` : ""}`);
  };
  tell("all", rows);
  for (const w of ["whole", "folder", "file", "again"]) tell(w, rows.filter((r) => r.where === w));
  for (const i of [0, 1, 2, 7]) tell(`search ${i + 1}`, rows.filter((r) => r.i === i));
  for (const rival of names.filter((n) => n !== "pickaxe")) {
    console.log(`  furthest behind ${rival}:`);
    for (const r of [...rows].sort((a, b) => b.pickaxe.last / b[rival].last - a.pickaxe.last / a[rival].last).slice(0, Number(process.env.WORST ?? 5))) console.log(`    ${(r.pickaxe.last / r[rival].last).toFixed(2)}  ${names.map((n) => `${n} ${r[n].soon.toFixed(0)}/${r[n].last.toFixed(0)}`).join(", ")} ms   ${r.i + 1}: ${r.what}`);
  }
}
if (wrong) process.exitCode = 1;
