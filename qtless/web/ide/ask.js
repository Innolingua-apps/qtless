// Ask-AI actions: the message the AI pane is prefilled with for a cell. "ask" starts a
// question about the cell, "explain" asks about its output (with the exactness spelled out), "fix"
// quotes its error. Each names the cell as the notebook outline does ([n] #id), so the model can
// find it there and in notebook_read. null: the action does not apply to that cell.
import { exactnessWords } from "../shared/cards.js";
import { kindOf } from "./notebook.js";

const num = v => (typeof v === "number" ? String(+v.toPrecision(6)) : String(v));
const exactness = e => exactnessWords(typeof e === "string" ? { kind: e } : e) || "exactness not given.";

// the error a cell shows: a circuit that does not parse, or a run or sweep that failed
export function cellError(c) {
  if (!c) return null;
  if (kindOf(c.data) === "circuit") return c.view.error?.() || null;
  return c.data.metadata?.qtless?.output?.error || null;
}

function outputText(q) {
  const o = q.output;
  if (!o || o.error) return null;
  const obs = q.observable ? `<${q.observable}>` : "the counts";
  if (q.kind === "sweep") {
    const pts = (o.x || []).map((x, i) => [x, o.y?.[i]]).filter(p => typeof p[1] === "number");
    if (!pts.length) return null;
    const lo = pts.reduce((a, b) => (b[1] < a[1] ? b : a)), hi = pts.reduce((a, b) => (b[1] > a[1] ? b : a));
    return `${obs} over ${o.param || q.param} (${pts.length} points): min ${num(lo[1])} at ${num(lo[0])}, ` +
      `max ${num(hi[1])} at ${num(hi[0])}. ${exactness(o.exactness)}`;
  }
  const value = o.value != null ? `${obs} = ${num(o.value)}` : `${o.shots} shots`;
  return `${value}${o.method ? ` by ${o.method}` : ""}. ${exactness(o.exactness)}`;
}

export function askMessage(nb, i, what) {
  const c = nb?.cells?.[i];
  if (!c) return null;
  const kind = kindOf(c.data), label = `cell [${i + 1}] #${c.data.id} (${kind})`;
  if (what === "ask") return `About ${label}: `;
  if (what === "fix") {
    const err = cellError(c);
    return err ? `Fix the error in ${label}: ${err}` : null;
  }
  if (what === "explain") {
    const text = ["run", "sweep"].includes(kind) && outputText(c.data.metadata.qtless);
    return text ? `Explain the output of ${label}: ${text} What does it tell us, and how far can we trust it?` : null;
  }
  return null;
}
