// The circuit diagram: lays gates out in columns and draws them as SVG. ES module.
// drawDiagram(circuit, { svgEl, noteEl, picked, onWire, onOp }) fills svgEl; onWire(q) runs when a wire is
// clicked. With onOp, each gate is its own <g class="op" data-line> and onOp(op) runs when it is clicked.
import { svg } from "./dom.js";

export const LABEL = { sdg: "S†", tdg: "T†", sx: "√X", u3: "U", i: "I", p: "P", iswap: "iSW" };
const GEOM = { left: 48, col: 46, row: 40, top: 22, box: 28 };
const MAX_DRAW_QUBITS = 64, MAX_DRAW_COLS = 600;

export function layout(ops, n) {
  const level = new Array(n).fill(0);
  const cols = [];
  let width = 0;
  for (const op of ops) {
    const lo = Math.min(...op.qubits), hi = Math.max(...op.qubits);
    let c = 0;
    for (let q = lo; q <= hi; q++) c = Math.max(c, level[q]);
    for (let q = lo; q <= hi; q++) level[q] = c + 1;
    cols.push(c);
    width = Math.max(width, c + 1);
  }
  return { cols, width };
}

export function drawDiagram(c, { svgEl: s, noteEl, picked = [], onWire = () => {}, onOp = null }) {
  s.replaceChildren();
  const note = [];
  const n = Math.min(c.num_qubits, MAX_DRAW_QUBITS);
  if (c.num_qubits > MAX_DRAW_QUBITS) note.push(`Showing the first ${MAX_DRAW_QUBITS} of ${c.num_qubits} qubits.`);
  let ops = c.ops || [];
  if (!c.ops) note.push(`${c.num_ops} gates is too many to draw; the circuit still runs.`);
  ops = ops.filter((o) => o.qubits.every((q) => q < n));
  const { cols, width } = layout(ops, n);
  const shown = Math.min(width, MAX_DRAW_COLS);
  if (width > MAX_DRAW_COLS) note.push(`Showing the first ${MAX_DRAW_COLS} of ${width} layers.`);
  const W = GEOM.left + (shown + 3) * GEOM.col, H = GEOM.top * 2 + (n - 1) * GEOM.row;
  s.setAttribute("width", W); s.setAttribute("height", Math.max(H, 60));
  s.setAttribute("viewBox", `0 0 ${W} ${Math.max(H, 60)}`);
  const y = (q) => GEOM.top + q * GEOM.row;
  const x = (col) => GEOM.left + (col + 0.5) * GEOM.col + 8;

  for (let q = 0; q < n; q++) {
    const hit = svg("rect", { x: 0, y: y(q) - GEOM.row / 2, width: W, height: GEOM.row, class: "hit" + (picked.includes(q) ? " picked" : ""), "data-q": q });
    hit.addEventListener("click", () => onWire(q));
    s.append(hit);
    s.append(svg("line", { x1: GEOM.left - 6, x2: W - 8, y1: y(q), y2: y(q), class: "wire" }));
    s.append(svg("text", { x: 6, y: y(q) + 4, class: "qlabel" }, `q${q}`));
  }
  const g = svg("g", { "pointer-events": onOp ? "auto" : "none" });
  ops.forEach((op, i) => {
    if (cols[i] >= MAX_DRAW_COLS) return;
    if (!onOp) { drawOp(g, op, x(cols[i]), y); return; }
    const og = svg("g", { class: "op", "data-line": op.line ?? "" });
    og.append(svg("title", {}, `${op.name}${op.params.length ? `(${op.params.join(", ")})` : ""} on line ${op.line}`));
    drawOp(og, op, x(cols[i]), y);
    og.addEventListener("click", (e) => { e.stopPropagation(); onOp(op); });
    g.append(og);
  });
  s.append(g);
  noteEl.textContent = note.join(" ");
}

export function drawOp(g, op, cx, y) {
  const qs = op.qubits, name = op.name;
  const cls = op.params.length ? "gp" : qs.length > 1 ? "g2" : "g1";
  const color = `var(--gate-${op.params.length ? "p" : qs.length > 1 ? "2q" : "1q"})`;
  const lo = Math.min(...qs), hi = Math.max(...qs);
  if (qs.length > 1) g.append(svg("line", { x1: cx, x2: cx, y1: y(lo), y2: y(hi), class: "link", stroke: color }));
  const dot = (q) => g.append(svg("circle", { cx, cy: y(q), r: 4.5, class: "dot", fill: color }));
  const box = (q, label, sub) => {
    const b = GEOM.box;
    g.append(svg("rect", { x: cx - b / 2, y: y(q) - b / 2, width: b, height: b, rx: 5, class: `box ${cls}` }));
    g.append(svg("text", { x: cx, y: y(q), class: "glabel" }, label));
    if (sub) {
      const t = svg("text", { x: cx, y: y(q) + b / 2 + 9, class: "plabel" }, sub.length > 9 ? sub.slice(0, 8) + "…" : sub);
      t.append(svg("title", {}, sub));
      g.append(t);
    }
  };
  const plus = (q) => {
    g.append(svg("circle", { cx, cy: y(q), r: 10, class: "box g2", stroke: color }));
    g.append(svg("line", { x1: cx - 10, x2: cx + 10, y1: y(q), y2: y(q), stroke: color, "stroke-width": 1.5 }));
    g.append(svg("line", { x1: cx, x2: cx, y1: y(q) - 10, y2: y(q) + 10, stroke: color, "stroke-width": 1.5 }));
  };
  const cross = (q) => {
    for (const [a, b] of [[-6, -6], [-6, 6]]) g.append(svg("line", { x1: cx + a, y1: y(q) + b, x2: cx - a, y2: y(q) - b, stroke: color, "stroke-width": 2 }));
  };
  const sub = op.params.join(", ");
  switch (name) {
    case "cx": dot(qs[0]); plus(qs[1]); break;
    case "ccx": dot(qs[0]); dot(qs[1]); plus(qs[2]); break;
    case "cz": dot(qs[0]); dot(qs[1]); break;
    case "cy": dot(qs[0]); box(qs[1], "Y"); break;
    case "crz": dot(qs[0]); box(qs[1], "RZ", sub); break;
    case "cp": dot(qs[0]); box(qs[1], "P", sub); break;
    case "swap": cross(qs[0]); cross(qs[1]); break;
    default: {
      const label = LABEL[name] || name.toUpperCase();
      qs.forEach((q, i) => box(q, label, i === qs.length - 1 ? sub : ""));
    }
  }
}
