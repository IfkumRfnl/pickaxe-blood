// Draws assets/bench-{dark,light}.svg from results.json, in the way of bloodbath's tools/art/chart.mjs.
// That one says "one thread" and has room for one kind of search; this one has five groups: the first
// search, the later ones, those that end after the newest five hits, those of a part of the history, and those of
// one file or folder. In the first four the speedups are far apart, so their bars are logarithmic, and say so. The
// last is linear.
//
//   node bench/chart.mjs PATH_TO_BLOODBATH
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const { THEMES, drip, melt, print, stroke, svg, text } = await import(pathToFileURL(path.resolve(process.argv[2], "tools/art/ink.mjs")));
const here = import.meta.dirname;
const report = JSON.parse(readFileSync(path.join(here, "results.json"), "utf8"));
const labels = JSON.parse(readFileSync(path.join(here, "labels.json"), "utf8"));

const [W, left, barX, barEnd, right] = [1280, 56, 330, 960, 1224];
const [thick, thin, rowHeight, headHeight] = [30, 9, 84, 62];
const panels = [
  ["first", "The first search", "no index yet. Another process writes it once the answer is there"],
  ["later", "Every search after that", "the same searches with the index in place"],
].map(([mode, name, detail]) => ({ name, detail, rows: report.workloads.filter((w) => w.name.endsWith(`, ${mode}`) && w.name.split(", ").length === 2) }));
const longest = Math.max(...panels.flatMap((panel) => panel.rows).map((w) => w.speedup));
// The newest hits, a part of the history, and one file and one small folder: a bar without an index and one with it.
const pairs = [...new Set(report.workloads.filter((w) => /, (no|with) index$/.test(w.name)).map((w) => w.name.replace(/, (no|with) index$/, "")))].map((name) => {
  const [without, given] = ["no index", "with index"].map((mode) => report.workloads.find((w) => w.name === `${name}, ${mode}`));
  const search = Object.values(given.searches)[0];
  return { name, without, given, path: / newest five$| a part of it$/.test(name) ? undefined : search.split(" -- ")[1], all: search.includes("--all"), repo: name.split(",")[0] };
});
const [newest, parts, scopes] = [pairs.filter((s) => / newest five$/.test(s.name)), pairs.filter((s) => / a part of it$/.test(s.name)), pairs.filter((s) => s.path)];
const [nearest, largest, widest] = [newest, parts, scopes].map((group) => Math.max(...group.flatMap((s) => [s.without.speedup, s.given.speedup])));
const scopeHeight = 76;
const length = (x) => (Math.log(x) / Math.log(longest)) * (barEnd - barX);
const panelHeight = headHeight + panels[0].rows.length * rowHeight + 26;
const newestTop = 16 + panels.length * panelHeight;
const partsTop = newestTop + headHeight + newest.length * scopeHeight + 26;
const scopesTop = partsTop + headHeight + parts.length * scopeHeight + 26;
const H = scopesTop + headHeight + scopes.length * scopeHeight + 26 + 68;
const time = (ns) => {
  const s = ns / 1e9;
  if (s >= 100) return `${Math.floor(Math.round(s) / 60)} min ${Math.round(s) % 60} s`;
  if (s >= 1) return `${s.toFixed(1)} s`;
  return s >= 0.01 ? `${(s * 1e3).toFixed(0)} ms` : `${(s * 1e3).toFixed(1)} ms`;
};
// What the index costs after the first search: a while of another process, and the time of its cores. With a gigabyte of packs the search
// writes it itself, so that it is part of its time.
const VAST = 1e9;
const writing = (w) => w.sizes.packs >= VAST ? "the index is written by the search itself here, with packs of over a gigabyte"
  : `the index takes ${time(w.memory.index.ms * 1e6)} after that, and ${time(w.memory.index.cores * 1e6)} of processor time`;
const factor = (x) => (x < 20 ? x.toFixed(1) : Math.round(x).toLocaleString("en-US")) + "x";

for (const theme of ["dark", "light"]) {
  const c = THEMES[theme];
  let body = "";
  panels.forEach((panel, p) => {
    const top = 16 + p * panelHeight;
    body += text(left, top + 26, panel.name, { size: 24, fill: c.text, weight: 700 });
    body += text(barX + 90, top + 26, panel.detail, { size: 15, fill: c.muted });
    panel.rows.forEach((w, i) => {
      const y = top + headHeight + i * rowHeight;
      const label = labels[w.name.replace(", later", ", first")];
      body += text(left, y + 25, label.name, { size: 21, fill: c.text }) + text(left, y + 50, label.detail, { size: 14, fill: c.muted });
      const width = Math.max(thick + 6, length(w.speedup));
      const [x0, x1, cy] = [barX + thick / 2, barX + width - thick / 2, y + 18];
      const bar = [stroke(x0, cy, Math.max(x0 + 1, x1), cy, thick / 2)];
      if (w.speedup === longest) bar.push(drip(x1 - 4, cy + 6, 27, 5));
      body += print(melt(bar, 12), { x0: barX - 4, y0: cy - 20, x1: barX + width + 8, y1: cy + 50, theme, pitch: 4, round: 15 });
      body += text(barX + width + 18, cy + 11, factor(w.speedup), { size: 32, fill: c.ink[3], weight: 700 });
      body += text(right, cy + 7, time(w.results[0].ns), { size: 17, fill: c.text, anchor: "end" });
      const ry = y + 58;
      const rw = thin;
      body += `<path stroke="${c.rival}" stroke-width="${thin}" stroke-linecap="butt" d="M${barX} ${ry}h${rw.toFixed(1)}"/>`;
      body += text(barX + rw + 14, ry + 5, "git log", { size: 14, fill: c.muted });
      body += text(right, ry + 5, time(w.results[1].ns), { size: 14, fill: c.muted, anchor: "end" });
      if (p === 0) body += text(barEnd + 110, ry + 5, writing(w), { size: 14, fill: c.muted, anchor: "end" });
    });
  });
  const group = (top, name, detail, list, size) => {
    body += text(left, top + 26, name, { size: 24, fill: c.text, weight: 700 });
    body += text(barX + 150, top + 26, detail, { size: 15, fill: c.muted });
    list.forEach((s, i) => {
      const y = top + headHeight + i * scopeHeight;
      const names = { express: "express", git: "git", rust: "rust", snapshots: s.all ? "git, snapshots, --all" : "git, snapshots" };
      const what = s.path ? s.path.replace("compiler/", "") : "a word in most files";
      body += text(left, y + 18, names[s.repo], { size: 19, fill: c.text }) + text(left, y + 40, what, { size: 14, fill: c.muted });
      [[s.without, "no index"], [s.given, "with index"]].forEach(([w, mode], k) => {
        const cy = y + 10 + k * 22;
        const width = Math.max(22, size(w.speedup) * (barEnd - barX - 60));
        body += print(melt([stroke(barX + 8, cy, barX + width - 8, cy, 8)], 6), { x0: barX - 2, y0: cy - 11, x1: barX + width + 4, y1: cy + 11, theme, pitch: 3.4, round: 9 });
        body += text(barX + width + 12, cy + 6, factor(w.speedup), { size: 18, fill: c.ink[3], weight: 700 });
        body += text(barX + width + 70, cy + 5, mode, { size: 13, fill: c.muted });
        body += text(right, cy + 5, time(w.results[0].ns), { size: 15, fill: c.text, anchor: "end" });
      });
      const one = Math.max(thin, size(1) * (barEnd - barX - 60));
      body += `<path stroke="${c.rival}" stroke-width="6" stroke-linecap="butt" d="M${barX} ${y + 51}h${one.toFixed(1)}"/>`;
      body += text(barX + one + 12, y + 55, "git log", { size: 13, fill: c.muted }) + text(right, y + 55, time(s.given.results[1].ns), { size: 13, fill: c.muted, anchor: "end" });
    });
  };
  group(newestTop, "The newest five hits", "-n5, which stops as soon as it has them", newest, (x) => Math.log(x) / Math.log(nearest));
  group(partsTop, "A part of the history", "the last 200 commits, the last month, one author, --grep", parts, (x) => Math.log(x) / Math.log(largest));
  group(scopesTop, "One file, one small folder", "without any index, and with a large one beside it", scopes, (x) => x / widest);
  body += text(left, H - 56, `Whole programs, all ${report.machine.cores} cores of an ${report.machine.cpu.replace(/\(R\)|\(TM\)/g, "")}. 1x is ${report.contenders[1].version.replace("version ", "")}.`, { size: 14, fill: c.muted });
  body += text(left, H - 36, "Geometric means over six searches in the first two groups, two in the third and four in the fourth, on logarithmic scales.", { size: 14, fill: c.muted });
  body += text(left, H - 16, "The last group is one search each, on a linear scale.", { size: 14, fill: c.muted });
  const span = (list) => `${factor(Math.min(...list.flatMap((s) => [s.without.speedup, s.given.speedup])))} to ${factor(Math.max(...list.flatMap((s) => [s.without.speedup, s.given.speedup])))}`;
  const words = panels.map((panel) => `${panel.name.toLowerCase()} ${panel.rows.map((w) => `${labels[w.name.replace(", later", ", first")].name} ${factor(w.speedup)}`).join(", ")}`).join("; ") + `; the newest five hits ${span(newest)}; a part of the history ${span(parts)}; one file or small folder ${span(scopes)}`;
  writeFileSync(path.join(here, "../assets", `bench-${theme}.svg`), svg(W, H, `pickaxe benchmark: ${words}`, body));
}
