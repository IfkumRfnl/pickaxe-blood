// node bench/forms.mjs REPO... [options]      every usual way to write `git log -S`, against git: where is git still faster?
//
//   --program P --git G     the two programs (default: PICKAXE or pickaxe, GIT or git)
//   --against P             an older build of the program in the place of git: what has become slower?
//   --only RE               only forms that match
//   --words common,rare     which words (default common; there are common, medium, rare), --look S,G (default S)
//   --index full,none       with a full index, without one, or both (default)
//   --rounds N              how often a form is run where git looks ahead (default 7)
//   --locale NAME           LC_ALL (default C)
//   --all                   print every form, not only those where git is ahead
//   --time S                end after so many seconds (default 50); with --json FILE the next run goes on where this one has ended
//   --cache DIR             keep the indexes there for the next run, apart for each build of the program; else they are made anew
//   --json FILE             everything that was measured; what is in there already is not measured again
//
// Each form runs once with both programs. Where git is ahead, or nearly, it runs again, in turns, and the median counts: until the
// last byte and until the first one. Outputs and exit codes are compared, except where git was stopped because it took far longer.
// Only what is more than noise is printed: a tenth and a millisecond. With the reason, where the program hands the search to git.
// A form that makes git stop with an error here, as it names a revision that this repository has not, is no search and does not count.
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { settled } from "./harness.mjs";

const argv = process.argv.slice(2);
const take = (name, usual) => {
  const i = argv.indexOf(name);
  return i < 0 ? usual : argv.splice(i, 2)[1];
};
const flag = (name) => argv.includes(name) && Boolean(argv.splice(argv.indexOf(name), 1));
const which = (name) => (name.includes("/") || name.includes("\\") ? path.resolve(name) : name);
const exe = which(take("--program", process.env.PICKAXE ?? "pickaxe"));
const git = which(take("--git", process.env.GIT ?? "git"));
const against = take("--against", "");
const only = new RegExp(take("--only", ""));
const words = take("--words", "common").split(",");
const looks = take("--look", "S").split(",");
const states = take("--index", "full,none").split(",");
const rounds = Number(take("--rounds", 7));
const locale = take("--locale", "C");
const json = take("--json", "");
const all = flag("--all");
const seconds = Number(take("--time", 50));
const keep = take("--cache", "");

// The settings of nobody. Git for Windows cannot open the device that is always empty.
const nothing = path.join(mkdtempSync(path.join(os.tmpdir(), "pickaxe-nothing-")), "config");
writeFileSync(nothing, "");
// For -O.
const order = path.join(path.dirname(nothing), "order");
writeFileSync(order, "test*\n*.md\nsrc/*\nlib/*\n");
process.on("exit", () => rmSync(path.dirname(nothing), { recursive: true, force: true }));

const base = {
  ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(GIT_|PICKAXE|LC_|LANG|TZ|COLUMNS|TERM$|PAGER)/.test(k))),
  GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: nothing, LC_ALL: locale, TZ: "UTC",
};
if (path.isAbsolute(git)) base.PATH = path.dirname(git) + path.delimiter + process.env.PATH;
const said = (dir, ...args) => spawnSync(git, ["-C", dir, ...args], { env: base, maxBuffer: 1 << 30 }).stdout.toString("latin1");
const lines = (text) => text.split("\n").filter(Boolean);

/** Words, people and paths of a repository, by rules. */
function about(dir) {
  const count = (list) => { const m = new Map(); for (const x of list) m.set(x, (m.get(x) ?? 0) + 1); return m; };
  const sorted = (m) => [...m].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1));
  // The words that the newest 400 commits have added, by the number of commits.
  const patches = said(dir, "log", "--no-merges", "-n400", "--format=%x00", "-p", "-U0", "--no-ext-diff", "--no-textconv").split("\0").slice(1);
  const added = patches.map((p) => new Set(lines(p.slice(0, 200_000)).filter((l) => /^\+(?!\+\+ )/.test(l) && l.length < 400).join("\n").match(/[A-Za-z_][A-Za-z0-9_]{3,24}/g) ?? []));
  const by = sorted(count(added.flatMap((s) => [...s])));
  const near = (n, from) => (by.filter(([, k]) => k === n)[from] ?? by.at(-1))[0];
  const people = sorted(count(lines(said(dir, "log", "--no-merges", "-n3000", "--format=%an")))).filter(([n]) => /^[\w .-]{4,}$/.test(n));
  const files = count(lines(said(dir, "log", "--no-merges", "-n1000", "--format=", "--name-only")).filter((f) => /^[\w./-]+$/.test(f)));
  const here = new Set(lines(said(dir, "ls-tree", "-r", "--name-only", "HEAD")));
  const file = sorted(files).find(([f]) => here.has(f) && /\.(c|h|js|ts|tsx|rs|rb|sh|blood|py|md)$/.test(f))[0];
  const tops = sorted(count([...here].filter((f) => f.includes("/")).map((f) => f.split("/")[0])));
  const folders = sorted(count([...here].flatMap((f) => { const p = path.posix.dirname(f); return p === "." ? [] : [p]; }))).filter(([, n]) => n >= 8 && n <= 60);
  const busy = sorted(new Map(folders.map(([f]) => [f, sorted(files).reduce((sum, [name, n]) => sum + (path.posix.dirname(name) === f ? n : 0), 0)])));
  const ext = path.extname(file);
  return {
    common: "error", medium: near(6, 0), rare: near(1, 7),
    author: people[0]?.[0] ?? "nobody", quiet: (people.find(([, n]) => n <= 3) ?? people.at(-1))?.[0] ?? "nobody",
    file, folder: tops[0]?.[0] ?? ".", small: busy[0]?.[0] ?? tops.at(-1)?.[0] ?? ".", ext,
    merge: said(dir, "log", "--merges", "-n1", "--format=%H").trim(),
    // The newest merge with a file that is like that of no parent.
    solved: said(dir, "log", "--merges", "-n300", "--format=%x00%H", "--cc", "--no-renames").split("\0").find((m) => m.includes("\ndiff --cc "))?.slice(0, 40),
    dates: lines(said(dir, "log", "-n400", "--format=%ct")).map(Number),
  };
}

/** The forms. `w` is -S or -G with its word. */
function formsOf(w, x) {
  const day = (n) => new Date(x.dates[Math.min(n, x.dates.length - 1)] * 1000).toISOString().slice(0, 10);
  const o = "--oneline";
  const list = [
    // As people and their agents type it.
    [w, "-n1"], [w, "-n3"], [w, "-n20"], [w, o, "-n5"], [w, "--format=%h %ad %s", "--date=short", "-n5"], [w, "--format=%H", "-n3"], [w, "--all", o, "-n5"], [w, "--format=%h %ad %an %s", "--date=iso", "-n3"],
    [w, o, "-n5", "--", x.file], [w, o, "-n5", "--", x.small], [w, o, "-n5", "--", x.folder], [w, o, "|head -5"], [w, "--format=%h %ad %s", "--date=short", "|head -5"], [w, o, "--all", "|head -5"], [w, o, "--", x.file, "|head -5"], [w, "-p", "|head -20"],
    [w, "-p", "-n1"], [w, "-p", "-n5"], [w, "--stat", "-n3"], [w, "--name-only", "-n3"], [w, "--name-status", "-n3"], [w, "-i", "-n3"], [w, "--reverse", o, "HEAD~30.."],
    // Which commits: messages and people.
    [w, "-n3", `--author=${x.author}`], [w, "-n1", `--author=${x.author}`], [w, "-n20", `--author=${x.author}`], [w, "-n3", `--author=${x.quiet}`], [w, "-n3", "--author=nobodyhere"], [w, "-n3", `--committer=${x.author}`],
    [w, "-n3", "--grep=fix"], [w, "-n3", "--grep=fix", "-i"], [w, "-n3", "-E", "--grep=fix|bug"], [w, "-n3", "-F", "--grep=fix("], [w, "-n3", "--invert-grep", "--grep=fix"], [w, "-n3", "--color=always", "--grep=fix"], [w, "-n3", "--color=always", `--author=${x.author}`, "-p"], [w, "-n3", "--grep=fix", `--author=${x.author}`], [w, "-n3", "--all-match", "--grep=fix", "--grep=the"],
    [w, "-n3", "--grep=fix", "--all"], [w, "-n3", `--author=${x.author}`, "-p"], [w, "-n3", `--author=${x.author}`, "--stat"], [w, "-n3", `--author=${x.author}`, "--", x.file], [w, "-n3", `--author=${x.author}`, "--", x.folder], [w, `--author=${x.author}`, o, "HEAD~50.."],
    [w, `--author=${x.author}`, o, "|head -5"], [w, "--grep=fix", o, "|head -5"], [w, "-n3", "-P", "--grep=fix\\b"], [w, "-n3", "-P", "--grep=(?i)\\bfix(es|ed)?\\b.*\\w$"], [w, "-n20", "-P", "--grep=^\\w+: .*\\d", o], [w, o, "-P", "--grep=\\bfix\\b", "|head -5"], [w, "-n3", "-P", "--author=^\\w+ \\w"], [w, "-n3", "--color=always", "-P", "--grep=\\bfix\\b"], [w, "-n1", "--color=always", "--grep=fix.*e"], [w, "-n3", "--color=always", "-E", "--grep=fix|bug"], [w, "-n3", "--color=always", `--author=${x.author.slice(0, 2)}.*${x.author.slice(-1)}`], [w, "-n3", "--color=always", "-P", "--grep=fix(?=es)"], [w, "-n3", `--author=${x.author}`, "--reverse"], [w, "-n3", "--no-merges", `--author=${x.author}`], [w, "--author=nobodyhere", o, "HEAD~200.."],
    // By what has changed.
    [w, "-n3", "--diff-filter=A"], [w, "-n1", "--diff-filter=A", o], [w, "-n3", "--diff-filter=M"], [w, "-n3", "--diff-filter=D"], [w, "-n3", "--diff-filter=d"], [w, "-n3", "--diff-filter=AM", "--name-status"], [w, "-n3", "--diff-filter=R"], [w, "--diff-filter=A", o, "|head -5"], [w, "-n3", "--diff-filter=A", "--", x.folder], [w, "-n3", "--diff-filter=A*", "--name-status"], [w, "-n3", "-p", `-O${order}`], [w, "-n1", "--stat", `-O${order}`], [w, "-n3", "-p", "-D"], [w, "-n3", "-p", "--line-prefix=> "], [w, "-n3", "--graph", "--line-prefix=> "],
    // Stretches.
    [w, o, "HEAD~5.."], [w, o, "HEAD~30.."], [w, o, "HEAD~200.."], [w, o, "HEAD~3..."], [w, o, "HEAD~20...HEAD~5"], [w, "HEAD^!"], [w, "HEAD^@", "-n2"], [w, "HEAD^-"], [w, "HEAD", "^HEAD~8"], [w, "-n3", "--not", "HEAD~20", "--not", "HEAD"], [w, "-n3", "HEAD~100"],
    [w, o, "--reverse", "HEAD~5.."], [w, o, "--reverse", "HEAD~200.."], [w, "-p", "HEAD~5.."], [w, o, "HEAD~5..", "--", x.folder], [w, o, "HEAD~20...", "--", x.folder], [w, "-n3", "--reverse"], [w, "-n3", "--skip=5"],
    [w, "-n3", "--branches"], [w, "-n3", "--tags"], [w, "-n3", "--remotes"], [w, "-n3", "--glob=heads/*"], [w, "-n3", "--branches=m*"], [w, "-n3", "--remotes=origin/m*"], [w, "-n3", "--exclude=refs/remotes/*", "--all"], [w, "-n3", "HEAD", "--not", "--remotes"],
    // Names and limits that few people know of.
    [w, "-n1", ":/fix"], [w, "-n3", ":/fix"], [w, "-n1", ":/nothing like it"], [w, "-n3", ":/nothing like it"], [w, "-n1", "HEAD^{/fix}"], [w, "-n3", "HEAD^{/fix}"], [w, "-n1", "HEAD@{yesterday}"], [w, "-n3", "HEAD@{yesterday}"], [w, "-n1", "HEAD@{1.week.ago}.."], [w, "-n3", "HEAD@{1.week.ago}.."],
    [w, "-n1", "HEAD~3^{commit}"], [w, "-n3", "HEAD~3^{commit}"], [w, "-n1", "--max-parents=1"], [w, "-n3", "--max-parents=1"], [w, "-n1", "--min-parents=2"], [w, "-n3", "--min-parents=2"], [w, "-n1", "--no-walk"], [w, "-n3", "--no-walk"], [w, "-n1", "--reflog"], [w, "-n3", "--reflog"],
    [w, "-n1", "--default", "HEAD~5"], [w, "-n3", "--default", "HEAD~5"], [w, "-n1", "--encoding=UTF-8"], [w, "-n3", "--encoding=UTF-8"], [w, "-n1", "--all", "--single-worktree"], [w, "-n3", "--all", "--single-worktree"], [w, "-n1", `--max-age=${x.dates[50]}`], [w, "-n3", `--max-age=${x.dates[50]}`], [w, "-n1", `--min-age=${x.dates[50]}`], [w, "-n3", `--min-age=${x.dates[50]}`],
    [w, "-n1", `--since-as-filter=${day(50)}`], [w, "-n3", `--since-as-filter=${day(50)}`], [w, "-n1", "--end-of-options", "HEAD~3"], [w, "-n3", "--end-of-options", "HEAD~3"],
    // Dates.
    [w, o, `--since=${day(20)}`], [w, o, "--since=2.weeks"], [w, o, "--since=1 month ago"], [w, o, "--since=yesterday"], [w, "-n3", `--until=${day(100)}`], [w, o, `--after=${day(60)}`, `--before=${day(30)}`], [w, o, `--since=${day(20)} 12:00`], [w, o, "--reverse", `--since=${day(20)}`],
    [w, "-n3", "--since=1.year"], [w, "-n3", `--since=@${x.dates[50]}`], [w, "-n3", `--since=${day(200)}`, `--author=${x.author}`], [w, o, "--since=3.days", "--all"],
    // What is shown, and how.
    [w, "-n3", "--raw"], [w, "-n3", "--numstat", "--summary"], [w, "-n3", "--shortstat"], [w, "-n3", "--patch-with-stat"], [w, "-n3", "-p", "-U0"], [w, "-n3", "-p", "--color=always"], [w, "-n3", "-p", "--color=always", "--color-moved"], [w, "-n1", "-p", "--color=always", "--color-moved=dimmed-zebra", "--color-moved-ws=allow-indentation-change"], [w, "-n3", "-p", "-M20%"], [w, "-n3", "--no-renames", "--name-status"], [w, "-n3", "-z", "--name-only"], [w, "-n3", "--pickaxe-all", "--name-only"],
    [w, "-n3", "--pickaxe-regex"], [w, "-n3", "--decorate"], [w, "-n3", "--format=%an%d"], [w, "-n3", "--no-merges"], [w, "-n3", "--merges"], [w, "-n3", "--first-parent"], [w, "-n3", "--first-parent", "-m"], [w, "-n3", "-p", "--word-diff"], [w, "-n3", "-p", "--color-words"], [w, "-n3", "-p", "--word-diff=porcelain"], [w, "-n3", "-p", "--word-diff-regex=[a-z]+"], [w, "-n20", "-p", "--word-diff"], [w, "-n3", "-p", "-W"],
    [w, "-n3", "--dirstat"], [w, "-n3", "--format=%(trailers)"], [w, "-n3", "--format=%(trailers:key=Signed-off-by)"], [w, "--format=%h%(trailers:key=Co-authored-by,valueonly,separator=%x2C)", "HEAD~200.."], [w, "-n3", "--format=%h%n%N"], [w, "-n3", "--notes"], [w, "-n3", "--no-notes"], [w, "-n3", "-p", "-w"], [w, "-n3", "-p", "-b"], [w, "-n3", "-p", "--ignore-blank-lines"], [w, "-n3", "-p", "--submodule"], [w, "-n3", "-p", "-C"], [w, "-n3", "-C", "-C", "--name-status"],
    [w, "-n3", "-p", "-R"], [w, "-n3", "--cc"], [w, "-n3", "-c"], [w, "-n3", "-m"], [w, "-n3", "-m", "-p"], [w, "-n3", "-p", "--binary"], [w, "-n3", "-p", "--full-index"], [w, "-n3", "-p", "--histogram"], [w, "-n3", "-p", "--relative"], [w, "-n3", "--exit-code"], [w, "-n3", "-p", "--ext-diff"],
    [w, "-n3", "--parents", o], [w, "-n3", "--children", o], [w, "-n3", "--left-right", "HEAD~4..."], [w, "-n3", "--source", "--all"], [w, "-n3", "--cherry-pick", "HEAD~4..."], [w, "-n3", "--boundary", "HEAD~20.."], [w, "-n3", "-p", "--output-indicator-new=>"], [w, "-n3", "--stat", "--graph", o],
    [w, "-n3", "-p", "-W", "-w"], [w, "-n3", "-p", "--ignore-space-at-eol"], [w, "-n3", "-p", "-I^\\s*//"], [w, "-n3", "--stat", "-w"], [w, "-n3", "--name-only", "-w"], [w, "-n3", "--stat", "-R"], [w, "-n3", "--dirstat=lines,0"], [w, "-n3", "--dirstat=files"], [w, "-n3", "-q"],
    [w, "-n3", "-p", `--relative=${x.folder}`], [w, "-n3", "--stat", `--relative=${x.small}`], [w, "-n3", "--no-diff-merges"], [w, "-n3", "--diff-merges=first-parent", "--stat"], [w, "-n20", "-m", "--stat"], [w, "-n20", "--cc"], [w, o, "-m", "HEAD~30.."], [w, o, "--cc", "HEAD~30.."],
    // Refs, notes and submodules.
    [w, "-n3", "--decorate", "--clear-decorations"], [w, "-n3", o, "--decorate", "--decorate-refs=tags"], [w, "-n3", "--format=%h%d", "--decorate-refs-exclude=refs/remotes/*"], [w, "-n3", "--notes=*"], [w, "-n3", "--ignore-submodules"], [w, "-n3", "-p", "--ignore-submodules=dirty"],
    // How commits hang together.
    [w, "--boundary", "-n3"], [w, o, "--boundary", "HEAD~5.."], [w, o, "--boundary", "HEAD~200.."], [w, o, "--boundary", "HEAD~20...HEAD~5"], [w, o, "--boundary", "HEAD~30..", "--reverse"], [w, o, "--boundary", "--graph", "HEAD~30.."], [w, o, "--boundary", "--graph", "-n5"], [w, "--boundary", "-p", "HEAD~20.."],
    [w, o, "--boundary", "HEAD~100..", "--", x.folder], [w, o, "--boundary", "-n5", "--", x.small], [w, o, "--boundary", `--since=${day(20)}`], [w, o, "--boundary", "--all", "-n5"], [w, "--boundary", "--first-parent", "-n3"], [w, o, "--boundary", "HEAD~100..", "|head -5"],
    [w, "--children", "-n3"], [w, o, "--children", "HEAD~30.."], [w, o, "--children", "HEAD~200..", "--", x.folder], [w, o, "--children", "-n5", "--", x.file], [w, o, "--children", "--all", "-n5"], [w, o, "--children", `--since=${day(20)}`], [w, o, "--children", "--reverse", "HEAD~30.."],
    [w, o, "--ancestry-path", "HEAD~5.."], [w, o, "--ancestry-path", "HEAD~200.."], [w, o, "--ancestry-path=HEAD~3", "HEAD~50.."], [w, o, "--ancestry-path", "HEAD~200..", "--", x.folder], [w, "--ancestry-path", "-p", "HEAD~30..", "--reverse"], [w, o, "--ancestry-path", "--graph", "HEAD~30.."], [w, "-n3", "--ancestry-path=HEAD~3"],
    [w, "--simplify-merges", "-n3"], [w, o, "--simplify-merges", "HEAD~200..", "--", x.folder], [w, o, "--simplify-merges", "-n5", "--", x.small], [w, o, "--simplify-merges", "--", x.file, "|head -5"], [w, o, "--simplify-merges", "--graph", "HEAD~100..", "--", x.folder], [w, o, "--simplify-merges", "--", x.file],
    [w, o, "--simplify-by-decoration", "|head -5"], [w, o, "--simplify-by-decoration", "HEAD~300.."], [w, o, "--simplify-by-decoration", "--graph", "-n3"], [w, "-n3", "--simplify-by-decoration", "--", x.folder], [w, o, "--simplify-by-decoration", "--all", "-n5"], [w, "--simplify-by-decoration", "--stat", "-n2"],
    [w, "-n1", "--show-signature"], [w, "-n3", "--show-signature"], [w, "-n20", o, "--show-signature"], [w, "-n3", "-p", "--show-signature"], [w, "-n3", "--merges", "-m", "--show-signature"], [w, "-n5", "--format=%h %G? %s"], [w, "--format=%h %G? %GS", "|head -5"],
    // The order, and other walks.
    [w, "-n3", "--graph"], [w, "-n3", "--graph", o], [w, o, "--graph", "|head -5"], [w, "-n3", "--graph", "--grep=fix", o], [w, "-n1", "--graph", `--author=${x.author}`], [w, o, "--graph", "--grep=fix", "|head -5"], [w, o, "--graph", `--author=${x.author}`, "HEAD~100.."], [w, "-n3", "--graph", "--grep=fix", "--", x.folder], [w, "-n3", "--parents", "--grep=fix", o], [w, "-n3", "--graph", "--follow", "--", x.file], [w, "-n3", "--graph", "-m", "--stat"], [w, o, "--graph", "--left-right", "HEAD~20...HEAD~5"], [w, o, "--graph", "--all", "-n5"], [w, "-n3", "--topo-order"], [w, "-n3", "--date-order"], [w, "-n3", "--author-date-order"], [w, "-n3", "-g"], [w, "-g", o], [w, "-g", o, "|head -5"], [w, "-n3", "-g", "-p"], [w, "-n3", "-g", "--all"], [w, "-n3", "-g", "HEAD@{1}"], [w, "-n3", "-g", "--date=iso", "--format=%h %gd %gs"], [w, "-n3", "-g", "--grep-reflog=commit"],
    [w, "-n3", "-g", `--author=${x.author}`], [w, "-n3", "-g", "--", x.file], [w, "-n3", "-g", "--", x.folder], [w, "-n3", "--simplify-by-decoration"],
    // Some lines of a file, or a function.
    [w, "-n3", `-L1,5:${x.file}`], [w, "-n1", `-L1,40:${x.file}`], [w, o, `-L1,40:${x.file}`], [w, o, "-s", `-L1,40:${x.file}`], [w, "-n3", `-L/./,+60:${x.file}`], [w, "-n3", `-L:.:${x.file}`], [w, o, "-s", `-L:.:${x.file}`], [w, o, `-L1,40:${x.file}`, "|head -5"],
    [w, o, `-L1,40:${x.file}`, "HEAD~30.."], [w, o, `-L1,40:${x.file}`, `--since=${day(100)}`], [w, "-n3", `-L1,40:${x.file}`, `--author=${x.author}`], [w, o, "--reverse", "-s", `-L1,40:${x.file}`], [w, "-n3", "--name-only", `-L1,40:${x.file}`], [w, o, "-s", "--first-parent", `-L1,40:${x.file}`], [w, "-n3", "--word-diff", `-L1,40:${x.file}`],
    [w, "-n3", "--follow", "--", x.file], [w, "-n3", "--full-history", "--", x.file], [w, "-n3", "--simplify-merges", "--", x.file], [w, "-n3", "--ancestry-path", "HEAD~30.."], [w, "-n3", "--full-diff", "--", x.file], [w, "-n3", "--", ":!docs"], [w, "-n3", "--", `*${x.ext}`], [w, "-n3", "--", ":(glob)**/*.md"],
  ];
  // Merges beside all of their parents.
  list.push([w, "-n3", "--cc", "--first-parent"], [w, "-n3", "-c", "--stat", "--raw"], [w, "-n3", "--cc", "-R"], [w, "-n3", "--cc", "-C"], [w, "-n3", "-c", "--pickaxe-all", "--name-status"], [w, "-n20", "-c", "-p", "--combined-all-paths"], [w, "-n5", "--cc", "--merges", o], [w, "-n3", "--cc", "--diff-filter=M"], [w, "-n3", "--graph", "--cc", "-p"], [w, "-n3", "--line-prefix=> ", "-c", "-p"]);
  if (x.solved) list.push(["-G.", "-n1", "--cc", "-p", x.solved], ["-G.", "-n1", "-c", "--raw", "--stat", x.solved], [w, "-n3", "--cc", "-p", x.solved], [w, "-c", "-p", "--pickaxe-all", "-n1", x.solved]);
  if (x.merge) list.push([w, "-p", `${x.merge}^!`], [w, o, `${x.merge}^1..${x.merge}`], [w, o, `${x.merge}^1...${x.merge}^2`]);
  return list;
}

/** Runs one search; the time until the first byte and until the end in ms. A `|head -5` at the end is a pipe of its own. */
function once(cmd, args, cwd, env, limit) {
  const pipe = args.at(-1).startsWith("|") ? args.at(-1) : "";
  const own = pipe ? args.slice(0, -1) : args;
  const [file, rest] = pipe ? ["sh", ["-c", `"$0" "$@" ${pipe}`, cmd, ...own]] : [cmd, own];
  return new Promise((done, fail) => {
    const start = process.hrtime.bigint();
    const ms = () => Number(process.hrtime.bigint() - start) / 1e6;
    let first = -1, late = false, err = "";
    const sum = createHash("sha256");
    const p = spawn(file, rest, { cwd, env, stdio: ["ignore", "pipe", "pipe"], detached: Boolean(pipe) });
    const timer = setTimeout(() => { late = true; try { pipe ? process.kill(-p.pid, "SIGKILL") : p.kill("SIGKILL"); } catch { /* gone */ } }, limit);
    p.stdout.on("data", (d) => { if (first < 0) first = ms(); sum.update(d); });
    p.stderr.on("data", (d) => { err += d; });
    p.on("error", fail);
    p.on("close", (code) => { clearTimeout(timer); const all = ms(); done({ all, first: first < 0 ? all : first, late, err, answer: `${code} ${sum.digest("hex")}` }); });
  });
}

const median = (list) => [...list].sort((a, b) => a - b)[list.length >> 1];
const num = (x) => (x < 9.95 ? x.toFixed(1) : String(Math.round(x))).padStart(6);
const ahead = (ours, theirs) => ours > theirs * 1.1 && ours - theirs > 1;
const record = json && existsSync(json) ? JSON.parse(readFileSync(json, "utf8")) : [];
const done = new Set(record.map((r) => `${r.repo} ${r.form}`));
const began = Date.now();
let wrong = 0, left = 0;
const stopped = new Set();
const other = against ? which(against) : "";
for (const dir of argv.map((d) => path.resolve(d))) {
  const x = about(dir);
  const temp = keep ? path.resolve(keep, path.basename(dir)) : mkdtempSync(path.join(process.env.FORMS_TMP ?? os.tmpdir(), "forms-"));
  const env = {};
  for (const who of ["ours", ...(other ? ["other"] : [])]) for (const state of states) {
    const program = who === "ours" ? exe : other;
    const build = keep && existsSync(program) ? createHash("sha256").update(readFileSync(program)).digest("hex").slice(0, 12) : who;
    const cache = path.join(temp, build, state);
    const there = existsSync(path.join(cache, "whole"));
    mkdirSync(cache, { recursive: true });
    env[who + state] = { ...base, PICKAXE_CACHE_DIR: cache, ...(state === "none" ? { PICKAXE_NO_INDEX: "1" } : {}) };
    // The index as one search of the whole history leaves it, and what is noted about git.
    if (there) continue;
    for (const refs of state === "none" ? [["-1"]] : [["--all"], []]) spawnSync(program, ["log", "-Szq_no_such_word", ...refs], { cwd: dir, env: { ...env[who + state], PICKAXE_BACKGROUND: "wait" }, maxBuffer: 1 << 30 });
    writeFileSync(path.join(cache, "whole"), "");
  }
  const rows = [];
  const name = dir === process.cwd() ? path.basename(process.cwd()) : path.basename(dir);
  for (const look of looks) for (const word of words) for (const form of formsOf(`-${look}${x[word]}`, x)) {
    // That file has another name each time, and what has been measured is known by this.
    const label = form.join(" ").replace(order, "ORDER");
    if (!only.test(label) || done.has(`${name} ${label}`)) continue;
    if (Date.now() - began > seconds * 1000) { left++; continue; }
    const times = {};
    let answer = null, reason = null;
    const run = async (who, state, limit) => {
      const args = ["log", ...form];
      const r = who === "git" ? await once(git, args, dir, base, limit) : await once(who === "ours" ? exe : other, args, dir, env[who + state], limit);
      if (who !== "git") settled(env[who + state].PICKAXE_CACHE_DIR);
      const t = (times[who + (who === "git" ? "" : state)] ??= { all: [], first: [], late: false });
      if (r.late) { t.late = true; t.all.push(limit); t.first.push(limit); return r; }
      t.all.push(r.all); t.first.push(r.first);
      // Of what `head` cut off nobody knows who ended how.
      const got = form.at(-1).startsWith("|") ? r.answer.split(" ")[1] : r.answer;
      if (answer === null) answer = got;
      else if (answer !== got) { wrong++; console.log(`DIFFERENT in ${path.basename(dir)}: git log ${label}   (${who} ${state})`); }
      return r;
    };
    const rival = other ? "other" : "git";
    let slowest = 0;
    for (const s of states) slowest = Math.max(slowest, (await run("ours", s, 3000)).all);
    // Whoever takes three times as long has lost, and need not be waited for.
    const limit = Math.max(slowest * 3, 400);
    for (const s of other ? states : [""]) await run(rival, s, limit);
    if (!other && answer?.startsWith("128 ")) { stopped.add(label); record.push({ repo: name, form: label, stops: true }); continue; }
    const key = (s) => (other ? `other${s}` : "git");
    const close = (s) => times["ours" + s].all[0] > times[key(s)].all[0] * 0.9 || times["ours" + s].first[0] > times[key(s)].first[0] * 0.9;
    if (states.some(close)) for (let k = 1; k < rounds; k++) {
      for (const s of other ? states : [""]) await run(rival, s, limit * 2);
      for (const s of states) await run("ours", s, 3000);
    }
    for (const s of states) {
      const [a, g] = [times["ours" + s], times[key(s)]];
      const row = { repo: name, form: label, index: s, git: [median(g.all), median(g.first)], ours: [median(a.all), median(a.first)], late: g.late, lost: a.late, runs: a.all.length };
      row.behind = !g.late && (ahead(row.ours[0], row.git[0]) || ahead(row.ours[1], row.git[1]));
      if (row.behind || all) {
        reason ??= (await once(exe, ["log", ...form.filter((f) => !f.startsWith("|"))], dir, { ...env["ours" + s], PICKAXE_NO_GIT: "1" }, 2000)).err.match(/handed to git: (.*)/)?.[1] ?? "";
        row.why = reason;
      }
      rows.push(row);
      record.push(row);
    }
  }
  if (json) { for (const r of record) if (r.repo === name && r.git && !rows.includes(r) && only.test(r.form)) rows.push(r); }
  const shown = rows.filter((r) => r.behind || all).sort((a, b) => b.ours[0] / b.git[0] - a.ours[0] / a.git[0]);
  const behind = rows.filter((r) => r.behind).length;
  console.log(`\n${path.basename(dir)}: ${other ? "the other" : "git"} is ahead in ${behind} of ${rows.length}   (medium ${x.medium}, rare ${x.rare}, ${x.author}, ${x.quiet}, ${x.file}, ${x.small})`);
  for (const r of shown) console.log(`${(r.ours[0] / r.git[0]).toFixed(2).padStart(6)}  ${r.form.padEnd(58)} ${r.index}  ${other ? "other" : "git"} ${num(r.git[0])} /${num(r.git[1])}${r.late ? "+" : " "}  ours ${num(r.ours[0])} /${num(r.ours[1])}${r.lost ? "+" : " "} ${r.why ? `-> git: ${r.why}` : ""}`);
  if (!keep) rmSync(temp, { recursive: true, force: true });
}
if (json) writeFileSync(json, JSON.stringify(record, null, 1));
if (stopped.size) console.log(`${stopped.size} forms are no search here, as git stops with an error: ${[...stopped].join("; ")}`);
if (left) console.log(`${left} forms are left: run it again with the same --json FILE`);
process.exit(wrong ? 1 : 0);
