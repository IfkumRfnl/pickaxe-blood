// Shared benchmark harness. The same file ships in every bloodbath port: edit it in
// bloodbath/templates/port/bench, then copy it over. Needs only Node.
//
// The rules it enforces:
//   parity first     no timing is recorded unless every contender's output is byte-identical
//   interleaved      contenders take turns (A B C, C B A, ...), so drift hits all of them
//   pinned           everyone runs on the same two cores (hybrid CPUs lie otherwise)
//   warmed up        the first passes of every process are thrown away
//   honest summary   median, with the 25th and 75th percentile next to it
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const windows = process.platform === "win32";

/** Runs a command on two fixed cores and returns its stdout. */
export function run(cmd, args, { pin = true, cwd } = {}) {
  let [c, a, options] = [cmd, args, { cwd, maxBuffer: 1 << 30 }];
  if (pin && windows) {
    const quoted = [cmd, ...args].map((s) => `"${s}"`).join(" ");
    [c, a] = ["cmd.exe", ["/d", "/s", "/c", `"start "" /b /wait /affinity F0 ${quoted}"`]];
    options.windowsVerbatimArguments = true;
  } else if (pin && process.platform === "linux") {
    const [x, y] = os.cpus().length > 3 ? [2, 3] : [0, 1];
    [c, a] = ["taskset", ["-c", `${x},${y}`, cmd, ...args]];
  }
  const r = spawnSync(c, a, options);
  if (r.error) throw r.error;
  if (r.status !== 0) throw new Error(`${cmd} ${args.join(" ")}\nexit ${r.status}\n${r.stderr}`);
  return r.stdout;
}

const quantile = (sorted, q) => {
  const i = (sorted.length - 1) * q;
  const lo = Math.floor(i);
  return sorted[lo] + (sorted[Math.ceil(i)] - sorted[lo]) * (i - lo);
};

/**
 * contenders: [{ name, version, cmd, args }], the port first and the original second.
 * Each program implements `verify FILES...` and `time FILES... PASSES` (see run.mjs).
 */
export function bench({ dir, title, contenders, files, passes = 30, rounds = 6, notes = [] }) {
  const digests = contenders.map((c) => {
    const out = run(c.cmd, [...c.args, "verify", ...files], { pin: false });
    return { name: c.name, bytes: out.length, sha256: createHash("sha256").update(out).digest("hex") };
  });
  for (const d of digests) {
    if (d.sha256 !== digests[0].sha256) {
      throw new Error(`parity failed, nothing was timed:\n${JSON.stringify(digests, null, 2)}`);
    }
  }
  console.log(`parity ok: ${contenders.length} contenders, ${digests[0].bytes} identical bytes`);

  const samples = new Map(); // workload -> contender -> ns per op
  const skip = Math.ceil(passes / 3);
  for (let r = 0; r < rounds; r++) {
    for (const c of r % 2 ? [...contenders].reverse() : contenders) {
      const lines = run(c.cmd, [...c.args, "time", ...files, String(passes)]).toString().trim().split(/\r?\n/);
      for (const row of lines.map((l) => JSON.parse(l))) {
        if (!row.ns) continue;
        if (!samples.has(row.name)) samples.set(row.name, new Map());
        const by = samples.get(row.name);
        if (!by.has(c.name)) by.set(c.name, []);
        by.get(c.name).push(...row.ns.slice(skip).map((ns) => ns / row.ops));
      }
    }
  }

  const workloads = [...samples].map(([name, by]) => {
    const results = contenders.map((c) => {
      const s = by.get(c.name).sort((x, y) => x - y);
      return { name: c.name, ns: quantile(s, 0.5), p25: quantile(s, 0.25), p75: quantile(s, 0.75), samples: s.length };
    });
    return { name, unit: "ns/op", results, speedup: results[1].ns / results[0].ns };
  });

  const report = {
    title,
    date: new Date().toISOString().slice(0, 10),
    machine: { cpu: os.cpus()[0].model.trim(), os: `${os.type()} ${os.release()}`, arch: os.arch() },
    contenders: contenders.map(({ name, version }) => ({ name, version })),
    source: sourceHash(path.dirname(dir)),
    parity: { sha256: digests[0].sha256, bytes: digests[0].bytes },
    method: { passes, discarded: skip, rounds, notes },
    workloads,
  };
  writeFileSync(path.join(dir, "results.json"), JSON.stringify(report, null, 2) + "\n");

  for (const w of workloads) {
    console.log(`\n${w.name}`);
    for (const r of w.results) {
      console.log(`  ${r.name.padEnd(28)} ${r.ns.toFixed(1).padStart(8)} ns/op   p25 ${r.p25.toFixed(1)}  p75 ${r.p75.toFixed(1)}   ${(r.ns / w.results[0].ns).toFixed(2)}x`);
    }
  }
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

/** Downloads a pinned file once. */
export async function fetchOnce(url, to) {
  if (existsSync(to)) return to;
  mkdirSync(path.dirname(to), { recursive: true });
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  writeFileSync(to, Buffer.from(await res.arrayBuffer()));
  return to;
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
