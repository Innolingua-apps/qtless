// Tool-call cards: argument summaries, exactness wording (the pills), result facts.
import { elc } from "./dom.js";
export function summariseArgs(input) {
  if (!input || typeof input !== "object") return "";
  return Object.entries(input).map(([k, v]) => {
    let s = typeof v === "string" ? v : JSON.stringify(v);
    if (s.length > 60) s = s.slice(0, 57) + "...";
    return `${k}=${s}`;
  }).join("  ");
}

// The pill's meaning in words, for its title and the card's details.
export function exactnessWords(ex) {
  if (!ex || !ex.kind) return "";
  const n = (x) => String(+(+x).toPrecision(3));
  switch (ex.kind) {
    case "exact": return "Exact: no approximation error.";
    case "bounded": return ex.bound != null ? `Bounded: |error| <= ${n(ex.bound)}, guaranteed.` : "Bounded: the error is guaranteed below a bound.";
    case "estimated": return `Estimated: the error is about ${ex.estimate != null ? n(ex.estimate) : "the estimate"}, not guaranteed.`;
    case "sampled": return `Sampled: shot noise${ex.estimate != null ? `, about ${n(ex.estimate)} (one standard error)` : ""}.`;
    case "stopped": return "Stopped: the job was cancelled before it finished.";
    default: return ex.kind;
  }
}

// The card header's hover text: everything its one line leaves out.
export function cardTitle(card) {
  const args = JSON.stringify(card.input ?? {}, null, 1);
  return [`${card.tool} ${args.length > 1500 ? args.slice(0, 1500) + " ..." : args}`, ...card.extra].join("\n");
}

export function parseResult(text) {
  let v = text;
  for (let k = 0; k < 3 && typeof v === "string"; k++) {
    try { v = JSON.parse(v); } catch { break; }
  }
  return v;
}


export function facts(r) {
  const out = [];
  const add = (label, v) => { if (v !== undefined && v !== null) out.push([label, v]); };
  if (r.exactness && r.exactness.kind) add("exactness", r.exactness.kind);
  add("method", r.method);
  add("value", r.expectation ?? r.value);
  add("max cut", r.max_cut);
  add("ratio", r.approximation_ratio);
  add("energy", r.energy);
  add("residual", r.residual);
  if (r.min && typeof r.min === "object") add("min", r.min.value);
  if (r.exactness && r.exactness.bound != null) add("bound", r.exactness.bound);
  add("seconds", typeof r.seconds === "number" ? r.seconds.toFixed(2) : undefined);
  return out;
}

// The evaluate card's facts: the candidate's score, the reference's, their paired difference.
export function evaluateFacts(r) {
  const out = [];
  const e = r.evaluation || {}, f = r.reference || {}, c = r.comparison || {};
  const add = (label, v) => { if (v !== undefined && v !== null) out.push([label, v]); };
  const num = (x, d = 4) => (typeof x === "number" ? String(+x.toPrecision(d)) : x);
  const sm = e.summary || {};
  add("split", e.split);
  add("p", e.p);
  add("instances", sm.instances);
  add("mean ratio", num(sm.mean_ratio));
  add("worst", num(sm.worst_ratio));
  add("reference", num((f.summary || {}).mean_ratio));
  if (typeof c.mean_d === "number") add("d", `${num(c.mean_d)} ± ${num(c.se, 2)} SE`);
  if (c.wins !== undefined) add("W/T/L", `${c.wins}/${c.ties}/${c.losses}`);
  if (r.equivalent_to_reference) add("note", "equivalent to the reference");
  add("seconds", typeof e.seconds === "number" ? e.seconds.toFixed(2) : undefined);
  return out;
}

// The two evaluation ids "Show data" plots: the candidate's, then the reference's.
export function evaluationIds(r) {
  return [r.evaluation && r.evaluation.id, r.reference && r.reference.id].filter(Boolean);
}

// The leaderboard as a table: rank, name, mean and worst ratio, difference from the reference
// with its standard error, W/T/L, size, status; a row within two SE of the one above is marked.
export function leaderboardTable(r) {
  const wrap = elc("div", "table-wrap");
  const rows = r.rows || [];
  const s = r.setting || {};
  wrap.append(elc("div", "muted small", `${s.suite} · ${s.split} · p ${s.p} · reference ${r.reference}`));
  if (!rows.length) {
    wrap.append(elc("div", "muted small", r.note || "No evaluated candidates in this setting."));
    return wrap;
  }
  const t = elc("table", "leaderboard");
  const head = elc("tr");
  for (const h of ["#", "candidate", "mean", "worst", "d vs ref", "W/T/L", "params", "2q gates", "status"]) head.append(elc("th", "", h));
  t.append(head);
  const n = (x, d = 4) => (typeof x === "number" ? String(+x.toPrecision(d)) : "–");
  rows.forEach((row, i) => {
    const v = row.vs_reference;
    const tr = elc("tr", row.not_distinguishable ? "tied" : "");
    if (row.not_distinguishable) tr.title = "Within two standard errors of the row above.";
    const name = elc("td", "", row.name + (row.name === r.reference ? " (ref)" : ""));
    if (row.not_distinguishable) name.append(elc("span", "tag", "≈ above"));
    if (row.equivalent_to_reference) name.append(elc("span", "tag", "≡ ref"));
    tr.append(elc("td", "", String(i + 1)), name, elc("td", "num", n(row.mean_ratio)), elc("td", "num", n(row.worst_ratio)),
      elc("td", "num", v ? `${n(v.mean_d)} ± ${n(v.se, 2)}` : "–"), elc("td", "num", v ? `${v.wins}/${v.ties}/${v.losses}` : "–"),
      elc("td", "num", n(row.params, 3)), elc("td", "num", n(row.two_qubit_gates, 3)), elc("td", "", row.status || ""));
    t.append(tr);
  });
  wrap.append(t);
  if (r.note) wrap.append(elc("div", "muted small", r.note));
  return wrap;
}
