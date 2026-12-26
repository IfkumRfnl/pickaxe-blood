// The shared benchmark harness of the bloodbath ports, changed for whole programs. Needs only Node.
//
// The rules it enforces:
//   parity           no timing is recorded unless every output and exit code is identical, in every run
//   interleaved      contenders take turns (A B, B A, ...), so drift hits all of them
//   all cores        nobody is pinned: using the whole machine is part of what is compared
//   warm cache       the repository is read once before anything is timed
//   honest summary   median over the rounds, with the 25th and 75th percentile next to it
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { closeSync, openSync, readFileSync, readSync, readdirSync, writeFileSync } from "node:fs";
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

/**
 * groups: [{ name, cwd, searches: { name: args }, contenders, sizes }], in every group the port
 * first and the original second. A contender has modes; "first" ones start with `before`, "later"
 * ones after one search that is not timed, and "both" stands for the two of them.
 */
export function benchPrograms({ dir, title, contenders, groups, notes = [] }) {
  const workloads = [];
  const answers = createHash("sha256");
  let bytes = 0;
  for (const g of groups) {
    console.log(`\n${g.name}`);
    warm(g.cwd);
    const names = Object.keys(g.searches);
    const expected = new Map(); // search -> sha256 of the output and exit code
    const times = new Map(); // "contender/mode" -> search -> ns of each round
    const once = (c, mode, name, record = true) => {
      const start = process.hrtime.bigint();
      const r = spawnSync(c.cmd, [...(c.args ?? []), ...g.searches[name]], { cwd: g.cwd, env: mode.env, maxBuffer: 1 << 30 });
      const ns = Number(process.hrtime.bigint() - start);
      if (r.error) throw r.error;
      const sha = createHash("sha256").update(r.stdout).update(String(r.status)).digest("hex");
      if (r.status !== 0) throw new Error(`${c.name} ${g.searches[name].join(" ")}\nexit ${r.status}\n${r.stderr}`);
      if (!expected.has(name)) {
        expected.set(name, sha);
        answers.update(sha);
        bytes += r.stdout.length;
      } else if (expected.get(name) !== sha) {
        throw new Error(`parity failed, nothing is recorded: ${g.name}, ${c.name} (${mode.workload}), ${g.searches[name].join(" ")}`);
      }
      if (!record) return;
      const key = `${c.name}/${mode.workload}`;
      if (!times.has(key)) times.set(key, new Map(names.map((n) => [n, []])));
      times.get(key).get(name).push(ns);
    };
    const rounds = Math.max(...g.contenders.map((c) => c.rounds));
    for (let round = 0; round < rounds; round++) {
      for (const c of round % 2 ? [...g.contenders].reverse() : g.contenders) {
        if (round >= c.rounds) continue;
        for (const mode of c.modes) {
          if (mode.workload === "later") once(c, mode, names[0], false);
          for (const name of names) {
            mode.before?.();
            once(c, mode, name);
          }
        }
      }
    }
    const summary = (name, key) => {
      const by = [...times.get(key).values()];
      // One sample is one round: the mean over its searches.
      const s = by[0].map((_, i) => by.reduce((sum, t) => sum + t[i], 0) / by.length).sort((x, y) => x - y);
      return { name, ns: quantile(s, 0.5), p25: quantile(s, 0.25), p75: quantile(s, 0.75), samples: s.length };
    };
    const each = (key) => Object.fromEntries([...times.get(key)].map(([n, t]) => [n, Math.round(quantile([...t].sort((x, y) => x - y), 0.5) / 1e4) / 100]));
    const [port, ...others] = g.contenders;
    for (const mode of port.modes) {
      if (mode.aside) continue;
      const results = [summary(contenders[0].name, `${port.name}/${mode.workload}`), ...others.map((c, i) => summary(contenders[i + 1].name, `${c.name}/both`))];
      workloads.push({ name: `${g.name}, ${mode.workload}`, unit: "ns/search", results, speedup: results[1].ns / results[0].ns });
    }
    const last = workloads.at(-1);
    last.sizes = g.sizes();
    last.searches = Object.fromEntries(names.map((n) => [n, g.searches[n].join(" ")]));
    last.ms = Object.fromEntries([...times.keys()].map((k) => [k.replace("/both", ""), each(k)]));
    for (const w of workloads.slice(-2)) {
      for (const r of w.results) console.log(`  ${w.name.padEnd(20)} ${r.name.padEnd(10)} ${(r.ns / 1e6).toFixed(1).padStart(10)} ms   p25 ${(r.p25 / 1e6).toFixed(1)}  p75 ${(r.p75 / 1e6).toFixed(1)}   ${(r.ns / w.results[0].ns).toFixed(1)}x`);
    }
    console.table(last.ms);
    console.log(`  index ${(last.sizes.index / 1e6).toFixed(1)} MB, repository ${(last.sizes.repository / 1e6).toFixed(1)} MB`);
  }

  const report = {
    title,
    date: new Date().toISOString().slice(0, 10),
    machine: { cpu: os.cpus()[0].model.trim(), cores: os.cpus().length, os: `${os.type()} ${os.release()}`, arch: os.arch() },
    contenders,
    source: sourceHash(path.dirname(dir)),
    parity: { sha256: answers.digest("hex"), bytes },
    method: { rounds: groups.map((g) => `${g.name}: ${g.contenders.map((c) => `${c.name} ${c.rounds}`).join(", ")}`), notes },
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
