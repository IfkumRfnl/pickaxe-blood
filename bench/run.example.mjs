// The benchmark of ms-blood, as an example. Rename to run.mjs and adapt: pinned upstream, corpus, contenders.
// Each contender is a program with two modes, `verify FILES...` and `time FILES... PASSES`.
// See bench/main.blood and bench/rival.mjs in github.com/IfkumRfnl/ms-blood.
// node bench/run.mjs      builds, checks parity against upstream, times, writes results.json
import { execSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { bench, fetchOnce, rng } from "./harness.mjs";

const UPSTREAM = "4ff48cec099f0514c3e9bbca18706c9c21122bfb";
const dir = path.dirname(fileURLToPath(import.meta.url));
const data = path.join(dir, ".data");
const exe = path.join(data, process.platform === "win32" ? "ms-bench.exe" : "ms-bench");
const blood = process.env.BLOOD ?? "blood";
const sh = (cmd, args) => execSync([cmd, ...args].map((s) => `"${s}"`).join(" "), { cwd: path.dirname(dir), encoding: "utf8" });
const has = (cmd) => { try { return sh(cmd, ["--version"]).trim(); } catch { return null; } };

mkdirSync(data, { recursive: true });
await fetchOnce(`https://raw.githubusercontent.com/vercel/ms/${UPSTREAM}/src/index.ts`, path.join(data, "upstream.ts"));
sh(blood, ["build", "ms_bench.main", "-o", exe]);

// The kind of strings people put in config files, plus a few that must be refused.
const rand = rng(20261226);
const pick = (xs) => xs[Math.floor(rand() * xs.length)];
const units = ("ms msec msecs millisecond milliseconds s sec secs second seconds m min mins minute minutes " +
  "h hr hrs hour hours d day days w week weeks mo month months y yr yrs year years").split(" ");
const strings = Array.from({ length: 100_000 }, () => {
  const r = rand();
  if (r < 0.03) return pick(["soon", "1.", "10-.5", "1 fortnight", "-", "1e3", "2 days ago"]);
  const whole = Math.floor(10 ** (rand() * 4));
  const number = r < 0.25 ? `${whole}.${1 + Math.floor(rand() * 99)}` : `${whole}`;
  const unit = r > 0.93 ? "" : pick(units);
  const cased = rand() < 0.08 ? unit.toUpperCase() : unit;
  return `${rand() < 0.08 ? "-" : ""}${number}${unit && rand() < 0.5 ? " " : ""}${cased}`;
});
// Durations spread evenly over the units, from 1 ms to about 30 years, one in 20 with a fraction.
const numbers = Array.from({ length: 100_000 }, () => {
  const x = 10 ** (rand() * 12);
  return (rand() < 0.08 ? -1 : 1) * (rand() < 0.05 ? Number(x.toFixed(2)) : Math.round(x));
});
const files = ["strings.txt", "numbers.txt"].map((f) => path.join(data, f));
writeFileSync(files[0], strings.join("\n") + "\n");
writeFileSync(files[1], numbers.join("\n") + "\n");

const rival = path.join(dir, "rival.mjs");
const contenders = [
  { name: "ms-blood", version: sh(blood, ["--version"]).split(" (")[0], cmd: exe, args: [] },
  { name: "vercel/ms on Node", version: `Node ${process.version}`, cmd: process.execPath, args: [rival] },
];
const bun = has("bun");
if (bun) contenders.push({ name: "vercel/ms on Bun", version: `Bun ${bun}`, cmd: process.env.BUN ?? "bun", args: [rival] });

bench({ dir, title: "ms-blood", contenders, files, notes: ["100,000 strings and 100,000 numbers per pass, one thread"] });
