// Draws assets/bench-{dark,light}.svg from results.json, in the way of bloodbath's tools/art/chart.mjs.
// That one says "one thread" and has room for one kind of search; this one has the first search and the
// later ones in two groups. The speedups lie between 3x and 3,000x, so the bars are logarithmic, and say so.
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
  ["first", "The first search", "no index yet: building and saving it is part of the time"],
  ["later", "Every search after that", "the same searches with the index in place"],
].map(([mode, name, detail]) => ({ name, detail, rows: report.workloads.filter((w) => w.name.endsWith(`, ${mode}`)) }));
const longest = Math.max(...report.workloads.map((w) => w.speedup));
const length = (x) => (Math.log(x) / Math.log(longest)) * (barEnd - barX);
const panelHeight = headHeight + panels[0].rows.length * rowHeight + 26;
const H = 16 + panels.length * panelHeight + 40;
const time = (ns) => {
  const s = ns / 1e9;
  if (s >= 100) return `${Math.floor(Math.round(s) / 60)} min ${Math.round(s) % 60} s`;
  if (s >= 1) return `${s.toFixed(1)} s`;
  return s >= 0.01 ? `${(s * 1e3).toFixed(0)} ms` : `${(s * 1e3).toFixed(1)} ms`;
};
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
    });
  });
  body += text(left, H - 16, `Mean over six searches, whole programs, all ${report.machine.cores} cores of an ${report.machine.cpu.replace(/\(R\)|\(TM\)/g, "")}. 1x is ${report.contenders[1].version.replace("version ", "")}; the bars are logarithmic.`, { size: 14, fill: c.muted });
  const words = panels.map((panel) => `${panel.name.toLowerCase()} ${panel.rows.map((w) => `${labels[w.name.replace(", later", ", first")].name} ${factor(w.speedup)}`).join(", ")}`).join("; ");
  writeFileSync(path.join(here, "../assets", `bench-${theme}.svg`), svg(W, H, `pickaxe benchmark: ${words}`, body));
}
