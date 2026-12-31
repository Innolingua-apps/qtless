// SVG/canvas plots: the sweep curve and sample histogram, the chat's line chart,
// heatmap, count bars and result views. ES module; every function returns a DOM node.
import { el, elc, svg, fmt, fmtNum } from "./dom.js";

export function shortBits(b, max = 18) { return b.length <= max ? b : b.slice(0, 8) + "…" + b.slice(-8); }

export function countsHistogram(counts, shots, distinct) {
  const wrap = el("div");
  const top = counts.slice(0, 16);
  const W = 320, rowH = 18, labelW = 130, H = top.length * rowH + 4;
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", width: "100%", role: "img", "aria-label": "Sample counts" });
  const max = Math.max(...top.map((c) => c[1]));
  top.forEach(([bits, k], i) => {
    const yy = i * rowH + 2;
    const w = ((W - labelW - 50) * k) / max;
    s.append(svg("text", { x: 0, y: yy + 12 }, shortBits(bits)));
    const bar = svg("rect", { x: labelW, y: yy + 2, width: Math.max(w, 1), height: rowH - 6, rx: 2, class: "bar" });
    bar.append(svg("title", {}, `${bits}: ${k}`));
    s.append(bar);
    s.append(svg("text", { x: labelW + w + 5, y: yy + 12 }, `${(100 * k / shots).toFixed(1)}%`));
  });
  wrap.append(el("div", { class: "muted small" }, `${shots.toLocaleString()} samples · ${distinct.toLocaleString()} distinct outcomes${distinct > 16 ? " · top 16 shown" : ""}`));
  wrap.append(s);
  return wrap;
}

export function sweepChart(r, onPick) {
  const W = 320, H = 170, L = 40, R = 8, T = 10, B = 24;
  const xs = r.x, ys = r.y;
  const x0 = xs[0], x1 = xs[xs.length - 1];
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (y1 - y0 < 1e-12) { y0 -= 1; y1 += 1; }
  const px = (x) => L + ((x - x0) / (x1 - x0 || 1)) * (W - L - R);
  const py = (y) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", width: "100%", role: "img", "aria-label": `Expectation vs ${r.param}` });
  s.append(svg("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, class: "axis" }));
  s.append(svg("line", { x1: L, x2: L, y1: T, y2: H - B, class: "axis" }));
  s.append(svg("text", { x: L - 4, y: T + 8, "text-anchor": "end" }, fmt(y1, 3)));
  s.append(svg("text", { x: L - 4, y: H - B, "text-anchor": "end" }, fmt(y0, 3)));
  s.append(svg("text", { x: L, y: H - 8 }, fmt(x0, 3)));
  s.append(svg("text", { x: W - R, y: H - 8, "text-anchor": "end" }, fmt(x1, 3)));
  s.append(svg("text", { x: (L + W) / 2, y: H - 8, "text-anchor": "middle" }, r.param));
  s.append(svg("path", { d: xs.map((x, i) => `${i ? "L" : "M"}${px(x).toFixed(1)},${py(ys[i]).toFixed(1)}`).join(""), class: "curve" }));
  const iMin = ys.indexOf(Math.min(...ys));
  const best = svg("circle", { cx: px(xs[iMin]), cy: py(ys[iMin]), r: 4, class: "best" });
  best.append(svg("title", {}, `min ${fmt(ys[iMin])} at ${r.param} = ${fmt(xs[iMin], 4)}`));
  s.append(best);
  s.style.cursor = "pointer";
  s.addEventListener("click", (ev) => {
    const box = s.getBoundingClientRect();
    const vx = ((ev.clientX - box.left) / box.width) * W;
    const xv = x0 + ((vx - L) / (W - L - R)) * (x1 - x0);
    let best = 0;
    xs.forEach((x, i) => { if (Math.abs(x - xv) < Math.abs(xs[best] - xv)) best = i; });
    onPick(r.param, xs[best]);
  });
  return s;
}

export function lineChart(xs, ys, xlabel, ylabel) {
  const W = 560, H = 220, L = 56, R = 12, T = 10, B = 34;
  const ok = ys.filter((y) => y !== null && Number.isFinite(y));
  let [y0, y1] = [Math.min(...ok), Math.max(...ok)];
  if (y0 === y1) { y0 -= 1; y1 += 1; }
  const [x0, x1] = [xs[0], xs[xs.length - 1] === xs[0] ? xs[0] + 1 : xs[xs.length - 1]];
  const sx = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R);
  const sy = (y) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "plot", role: "img", "aria-label": `${ylabel} against ${xlabel}` });
  g.append(svg("line", { x1: L, y1: H - B, x2: W - R, y2: H - B, class: "axis" }),
    svg("line", { x1: L, y1: T, x2: L, y2: H - B, class: "axis" }));
  for (const y of [y0, (y0 + y1) / 2, y1]) {
    g.append(svg("text", { x: L - 6, y: sy(y) + 4, "text-anchor": "end", class: "tick" }, fmtNum(+y.toPrecision(4))));
  }
  for (const x of [x0, (x0 + x1) / 2, x1]) {
    g.append(svg("text", { x: sx(x), y: H - B + 14, "text-anchor": "middle", class: "tick" }, fmtNum(+x.toPrecision(4))));
  }
  g.append(svg("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "label" }, xlabel));
  const pts = xs.map((x, i) => (ys[i] === null ? null : `${sx(x).toFixed(1)},${sy(ys[i]).toFixed(1)}`)).filter(Boolean);
  g.append(svg("polyline", { points: pts.join(" "), class: "series" }));
  if (pts.length <= 60) {  // markers, so short series (one optimiser step) still show
    for (const p of pts) {
      const [cx, cy] = p.split(",");
      g.append(svg("circle", { cx, cy, r: 3, class: "marker" }));
    }
  }
  return g;
}

function colour(t) {  // viridis-like ramp, t in [0, 1]
  const stops = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
  const u = Math.min(0.9999, Math.max(0, t)) * (stops.length - 1);
  const k = Math.floor(u), f = u - k;
  return stops[k].map((c, i) => Math.round(c + f * (stops[k + 1][i] - c)));
}

export function heatmap(axes, values, lo) {
  const nx = values.length, ny = values[0].length;
  const flat = values.flat().filter((v) => v !== null && Number.isFinite(v));
  const [v0, v1] = [Math.min(...flat), Math.max(...flat)];
  const wrap = elc("div", "heat");
  const canvas = elc("canvas");
  canvas.width = nx; canvas.height = ny;
  canvas.setAttribute("aria-label", `${axes[1].param} against ${axes[0].param}`);
  const ctx = canvas.getContext("2d");
  const img = ctx.createImageData(nx, ny);
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const v = values[i][j];
      const [r, g, b] = v === null ? [128, 128, 128] : colour((v - v0) / (v1 - v0 || 1));
      const p = 4 * ((ny - 1 - j) * nx + i);  // second axis upwards
      img.data.set([r, g, b, 255], p);
    }
  }
  ctx.putImageData(img, 0, 0);
  const legend = elc("div", "muted small");
  legend.textContent = `x: ${axes[0].param} ${fmtNum(axes[0].start)} to ${fmtNum(axes[0].stop)} · ` +
    `y: ${axes[1].param} ${fmtNum(axes[1].start)} to ${fmtNum(axes[1].stop)} · ` +
    `colour: ${fmtNum(+v0.toPrecision(5))} (dark) to ${fmtNum(+v1.toPrecision(5))} (light)` +
    (lo ? ` · min ${fmtNum(lo.value)} at ${Object.entries(lo.params).map(([k, v]) => `${k}=${fmtNum(v)}`).join(", ")}` : "");
  wrap.append(canvas, legend);
  return wrap;
}

export function barHistogram(view) {
  const top = view.counts.slice(0, 32);
  const W = 560, rowH = 16, L = 8 + 8 * Math.max(...top.map(([b]) => b.length)), H = top.length * rowH + 8;
  const max = top[0][1];
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "plot", role: "img", "aria-label": "sample counts" });
  top.forEach(([bits, n], k) => {
    const y = 4 + k * rowH;
    g.append(svg("text", { x: L - 6, y: y + 11, "text-anchor": "end", class: "tick mono" }, bits),
      svg("rect", { x: L, y: y + 2, width: Math.max(1, ((W - L - 60) * n) / max), height: rowH - 4, class: "barfill" }),
      svg("text", { x: L + ((W - L - 60) * n) / max + 4, y: y + 11, class: "tick" }, String(n)));
  });
  return g;
}

// Ratio against graph size, one line per evaluation (candidate first, reference after); points of
// one size are joined at their mean, each instance is a marker.
export function evaluationChart(series, labels) {
  const W = 560, H = 220, L = 56, R = 12, T = 10, B = 34;
  const all = series.flatMap((s) => s.points);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "plot", role: "img", "aria-label": "Ratio against graph size" });
  if (!all.length) return g;
  let [x0, x1] = [Math.min(...all.map((q) => q.n)), Math.max(...all.map((q) => q.n))];
  if (x0 === x1) { x0 -= 1; x1 += 1; }
  let [y0, y1] = [Math.min(...all.map((q) => q.ratio)), Math.max(...all.map((q) => q.ratio))];
  if (y1 - y0 < 1e-9) { y0 -= 0.05; y1 += 0.05; }
  const sx = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R);
  const sy = (y) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
  g.append(svg("line", { x1: L, y1: H - B, x2: W - R, y2: H - B, class: "axis" }),
    svg("line", { x1: L, y1: T, x2: L, y2: H - B, class: "axis" }));
  for (const y of [y0, (y0 + y1) / 2, y1]) g.append(svg("text", { x: L - 6, y: sy(y) + 4, "text-anchor": "end", class: "tick" }, String(+y.toPrecision(3))));
  for (const x of [...new Set(all.map((q) => q.n))]) g.append(svg("text", { x: sx(x), y: H - B + 14, "text-anchor": "middle", class: "tick" }, String(x)));
  g.append(svg("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "label" }, "graph size (nodes)"),
    svg("text", { x: 10, y: (T + H - B) / 2, "text-anchor": "middle", class: "label", transform: `rotate(-90 10 ${(T + H - B) / 2})` }, "ratio"));
  series.forEach((s, k) => {
    const cls = k ? "ref" : "cand";
    const by = new Map();
    for (const q of s.points) by.set(q.n, [...(by.get(q.n) || []), q.ratio]);
    const mean = [...by].sort((a, b) => a[0] - b[0]).map(([n, v]) => [n, v.reduce((a, b) => a + b, 0) / v.length]);
    g.append(svg("polyline", { points: mean.map(([n, v]) => `${sx(n).toFixed(1)},${sy(v).toFixed(1)}`).join(" "), class: `series ${cls}` }));
    for (const q of s.points) {
      const c = svg("circle", { cx: sx(q.n).toFixed(1), cy: sy(q.ratio).toFixed(1), r: 3, class: `marker ${cls}` });
      c.append(svg("title", {}, `${labels[k] || s.id}: n=${q.n}, ratio ${+q.ratio.toPrecision(4)}`));
      g.append(c);
    }
  });
  return g;
}

export function renderView(v, labels = []) {
  const box = elc("div", "view");
  if (v.kind === "sweep") {
    box.append(elc("h3", "", "Sweep"));
    if (v.axes.length === 2) box.append(heatmap(v.axes, v.values, v.min));
    else {
      const a = v.axes[0], n = v.values.length;
      const xs = v.values.map((_, i) => a.start + (n > 1 ? (i * (a.stop - a.start)) / (n - 1) : 0));
      box.append(lineChart(xs, v.values, a.param, "value"));
    }
  } else if (v.kind === "history") {
    box.append(elc("h3", "", "Optimiser: best value per iteration"),
      lineChart(v.values.map((_, i) => i + 1), v.values, "iteration", "value"));
  } else if (v.kind === "evaluations") {
    box.append(elc("h3", "", "Ratio against graph size"), evaluationChart(v.series, labels));
    const leg = elc("div", "legend small");
    v.series.forEach((s, k) => leg.append(elc("span", `key ${k ? "ref" : "cand"}`, labels[k] || s.id.slice(0, 8))));
    box.append(leg);
  } else if (v.kind === "counts") {
    box.append(elc("h3", "", `Counts: ${v.shots} shots, ${v.distinct} distinct` + (v.distinct > 32 ? " (top 32)" : "")),
      barHistogram(v));
  }
  return box;
}
