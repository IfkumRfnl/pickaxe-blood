// The shared benchmark harness of the bloodbath ports, changed for whole programs. Needs only Node.
//
// The rules it enforces:
//   parity           no timing is recorded unless every output and exit code is identical, in every run
//   interleaved      contenders take turns (A B, B A, ...), so drift hits all of them
//   all cores        nobody is pinned: using the whole machine is part of what is compared
//   warm cache       the repository is read once before anything is timed
//   honest summary   median over the rounds, with the 25th and 75th percentile next to it. Several
//                    searches are put together by their geometric mean: one that got twice as slow
//                    counts the same whether it takes a minute or a millisecond
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { closeSync, existsSync, openSync, readFileSync, readSync, readdirSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const quantile = (sorted, q) => {
  const i = (sorted.length - 1) * q;
  const lo = Math.floor(i);
  return sorted[lo] + (sorted[Math.ceil(i)] - sorted[lo]) * (i - lo);
};

/** Reads every file once, so that nobody pays for the disk. */
function warm(at) {
  const buffer = Buffer.alloc(1 << 22);
  for (const f of readdirSync(at, { recursive: true, withFileTypes: true })) {
    if (!f.isFile()) continue;
    const fd = openSync(path.join(f.parentPath, f.name), "r");
    while (readSync(fd, buffer) > 0);
    closeSync(fd);
  }
}

/** Waits until nobody writes an index in this cache folder any more: the search that is measured next is to have the machine for itself. */
export function settled(cache) {
  const busy = (dir) => { try { return readFileSync(path.join(cache, dir, "later"), "latin1") === "at it"; } catch { return false; } };
  const nap = new Int32Array(new SharedArrayBuffer(4));
  while (existsSync(cache) && readdirSync(cache).some(busy)) Atomics.wait(nap, 0, 0, 5);
}

/** What a program takes: the most memory it held, in MB, all of it and without what is only mapped files, and its time and that of its cores, in ms. Linux only. */
function memory(cmd, args, options) {
  if (process.platform !== "linux") return undefined;
  const script = `
import os, re, subprocess, sys, time
begun = time.perf_counter()
p = subprocess.Popen(sys.argv[1:], stdout=subprocess.DEVNULL)
own = 0
while p.poll() is None:
    try: own = max(own, int(re.search(r"RssAnon:\\s*(\\d+)", open(f"/proc/{p.pid}/status").read()).group(1)))
    except (OSError, AttributeError): pass
    time.sleep(0.002)
took = time.perf_counter() - begun
import resource
r = resource.getrusage(resource.RUSAGE_CHILDREN)
print(r.ru_maxrss // 1024, own // 1024, round(took * 1000), round((r.ru_utime + r.ru_stime) * 1000))`;
  const r = spawnSync("python3", ["-c", script, cmd, ...args], { ...options, encoding: "utf8" });
  const [all, own, ms, cores] = r.stdout.trim().split(" ").map(Number);
  return { all, own, ms, cores };
}

/**
 * groups: [{ name, cwd, contenders, parts, sizes, first }], in every group the port first and the
 * original second. A part is a set of searches with the contenders' modes for it:
 *   { name, searches: { name: args }, modes: [{ workload, env, before, after, prepare, aside }], rounds: [port, original] }
 * `before` runs before every search and `after` after it, and `prepare` is the environment of one untimed search before a round.
 * `keep` names a file where the times of an original that takes many minutes are kept between runs.
 */
export function benchPrograms({ dir, title, contenders, groups, notes = [] }) {
  const workloads = [];
  const answers = createHash("sha256");
  let bytes = 0;
  for (const g of groups) {
    console.log(`\n${g.name}`);
    warm(g.cwd);
    const own = [];
    for (const part of g.parts) {
      const names = Object.keys(part.searches);
      const expected = new Map(); // search -> sha256 of the output and exit code
      const times = new Map(); // "contender/mode" -> search -> ns of each round
      const kept = part.keep && existsSync(part.keep) ? JSON.parse(readFileSync(part.keep, "utf8")) : {};
      const note = (key, name, ns) => {
        if (!times.has(key)) times.set(key, new Map(names.map((n) => [n, []])));
        times.get(key).get(name).push(ns);
      };
      const check = (c, workload, name, sha, length) => {
        if (!expected.has(name)) {
          expected.set(name, sha);
          answers.update(sha);
          bytes += length;
        } else if (expected.get(name) !== sha) {
          throw new Error(`parity failed, nothing is recorded: ${g.name}, ${c.name} (${workload}), ${part.searches[name].join(" ")}`);
        }
      };
      const once = (c, mode, name) => {
        const key = `${c.name}/${mode.workload}`;
        const id = part.searches[name].join(" ");
        if (c.keep && kept[id]) { check(c, mode.workload, name, kept[id].sha, 0); note(key, name, kept[id].ns); return; }
        const start = process.hrtime.bigint();
        const r = spawnSync(c.cmd, [...(c.args ?? []), ...part.searches[name]], { cwd: g.cwd, env: mode.env, maxBuffer: 1 << 30 });
        const ns = Number(process.hrtime.bigint() - start);
        if (r.error) throw r.error;
        const sha = createHash("sha256").update(r.stdout).update(String(r.status)).digest("hex");
        if (r.status !== 0) throw new Error(`${c.name} ${id}\nexit ${r.status}\n${r.stderr}`);
        check(c, mode.workload, name, sha, r.stdout.length);
        note(key, name, ns);
        if (c.keep && part.keep) { kept[id] = { ns, sha }; writeFileSync(part.keep, JSON.stringify(kept, null, 2)); }
      };
      const [port, original] = g.contenders;
      const sides = [{ ...port, modes: part.modes, rounds: part.rounds[0] }, { ...original, modes: [{ workload: "both", env: original.env }], rounds: part.rounds[1], keep: Boolean(part.keep) }];
      for (let round = 0; round < Math.max(...part.rounds); round++) {
        for (const c of round % 2 ? [...sides].reverse() : sides) {
          if (round >= c.rounds) continue;
          for (const mode of c.modes) {
            // The index as one search of the whole history leaves it.
            if (mode.prepare) spawnSync(c.cmd, part.searches[names[0]], { cwd: g.cwd, env: mode.prepare, maxBuffer: 1 << 30 });
            for (const name of names) {
              mode.before?.();
              once(c, mode, name);
              mode.after?.();
            }
          }
        }
      }
      const summary = (name, key) => {
        const by = [...times.get(key).values()];
        // One sample is one round: the geometric mean over its searches.
        const s = by[0].map((_, i) => Math.exp(by.reduce((sum, t) => sum + Math.log(t[i]), 0) / by.length)).sort((x, y) => x - y);
        return { name, ns: quantile(s, 0.5), p25: quantile(s, 0.25), p75: quantile(s, 0.75), samples: s.length };
      };
      const each = (key) => Object.fromEntries([...times.get(key)].map(([n, t]) => [n, Math.round(quantile([...t].sort((x, y) => x - y), 0.5) / 1e4) / 100]));
      for (const mode of part.modes) {
        if (mode.aside) continue;
        const results = [summary(contenders[0].name, `${port.name}/${mode.workload}`), summary(contenders[1].name, `${original.name}/both`)];
        const w = { name: `${g.name}, ${part.name}${mode.workload}`, unit: "ns/search", results, speedup: results[1].ns / results[0].ns };
        workloads.push(w);
        own.push(w);
        for (const r of w.results) console.log(`  ${w.name.padEnd(36)} ${r.name.padEnd(10)} ${(r.ns / 1e6).toFixed(1).padStart(10)} ms   p25 ${(r.p25 / 1e6).toFixed(1)}  p75 ${(r.p75 / 1e6).toFixed(1)}   ${(r.ns / w.results[0].ns).toFixed(1)}x`);
      }
      const last = own.at(-1);
      last.searches = Object.fromEntries(names.map((n) => [n, part.searches[n].join(" ")]));
      last.ms = Object.fromEntries([...times.keys()].map((k) => [k.replace("/both", ""), each(k)]));
      console.table(last.ms);
    }
    const [port, original] = g.contenders;
    // A search without an index, the process that writes one, a search that does both, and one that finds it.
    const steps = g.steps();
    const mb = {};
    for (const [name, { args, env, before }] of Object.entries(steps)) { before?.(); mb[name] = memory(port.cmd, args, { cwd: g.cwd, env }); }
    const { args } = steps.first;
    if (g.gitMemory) mb.git = memory(original.cmd, [...original.args, ...args], { cwd: g.cwd, env: original.env });
    Object.assign(own[0], { sizes: g.sizes(), memory: mb });
    console.log(`  index ${(own[0].sizes.index / 1e6).toFixed(1)} MB, repository ${(own[0].sizes.repository / 1e6).toFixed(1)} MB; memory ${JSON.stringify(mb)}`);
  }

  const report = {
    title,
    date: new Date().toISOString().slice(0, 10),
    machine: { cpu: os.cpus()[0].model.trim(), cores: os.cpus().length, os: `${os.type()} ${os.release()}`, arch: os.arch() },
    contenders,
    source: sourceHash(path.dirname(dir)),
    parity: { sha256: answers.digest("hex"), bytes },
    method: { rounds: groups.flatMap((g) => g.parts.map((p) => `${g.name}, ${p.name || "whole history"}: pickaxe ${p.rounds[0]}, git ${p.rounds[1]}`)), notes },
    workloads,
  };
  writeFileSync(path.join(dir, "results.json"), JSON.stringify(report, null, 2) + "\n");
  return report;
}

/** A digest of the port's Blood code, without tests and examples. bloodbath's gate uses it to spot stale results. */
export function sourceHash(root) {
  const files = readdirSync(root, { recursive: true })
    .map((f) => f.replaceAll("\\", "/"))
    .filter((f) => f.endsWith(".blood") && !f.endsWith("_tests.blood") && !/(^|\/)\.|^example\//.test(f))
    .sort();
  const hash = createHash("sha256");
  for (const f of files) hash.update(f + "\n" + readFileSync(path.join(root, f), "utf8").replaceAll("\r\n", "\n"));
  return hash.digest("hex");
}

/** A small seeded generator, so every machine gets the same corpus. */
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
