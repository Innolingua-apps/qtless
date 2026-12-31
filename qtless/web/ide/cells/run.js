// Run cell: observable, shots and method, with noise and accuracy folded; the live plan
// line; then the output: value, exactness pill, method and time, and folded histogram and
// amplitudes. The settings live in metadata.qtless; the notebook runs the cell and says when the
// output is stale.
import { el, elc } from "../../shared/dom.js";
import { api } from "../../shared/api.js";
import { countsHistogram } from "../../shared/plot.js";
import { summary } from "../notebook.js";
import { field, select, num, header, planText, pill, foldedLabel, runId, renderOutput, fmtTime, fmt, actButton } from "./output.js";
import { copyText } from "../../shared/dom.js";

export const METHODS = ["auto", "statevector", "stabilizer", "lightcone", "mps", "tensornet", "pauliprop", "trajectories"];

export function runView(data, root, ctx) {
  const meta = data.metadata.qtless;
  let state = {};
  const changed = () => ctx.changed();
  const obsInput = () => form.querySelector('input[data-field="observable"]');

  root.classList.add("run-cell");
  const { head, refresh: refreshHead } = header("run", meta, ctx, changed);
  const form = elc("div", "rc-form");
  form.append(
    field(meta, "observable", { label: "observable", placeholder: "Z0 Z1 + 0.5 X2", cls: "wide mono", onChange: changed, attrs: { "data-field": "observable" } }),
    field(meta, "shots", { label: "shots", type: "number", placeholder: "none", parse: num, onChange: changed, attrs: { min: 1, max: 1000000 } }),
  );
  const method = select(meta, "method", { label: "method", options: METHODS.map(m => [m, m]), onChange: changed });
  form.append(method.lab);
  const more = elc("details", "rc-more");
  more.append(el("summary", {}, "noise and accuracy"));
  const acc = () => (meta.accuracy ||= { max_bond: null, min_coeff: null });
  const tidy = () => { if (meta.accuracy && meta.accuracy.max_bond == null && meta.accuracy.min_coeff == null) meta.accuracy = null; changed(); };
  const accFields = elc("div", "rc-form");
  accFields.append(
    field(meta, "noise", { label: "depolarizing p", type: "number", placeholder: "0", parse: num, onChange: changed, attrs: { min: 0, max: 1, step: 0.001 } }),
    field({ get max_bond() { return meta.accuracy?.max_bond; }, set max_bond(v) { acc().max_bond = v; } }, "max_bond",
      { label: "max bond (mps)", type: "number", placeholder: "1024", parse: num, onChange: tidy, attrs: { min: 1 } }),
    field({ get min_coeff() { return meta.accuracy?.min_coeff; }, set min_coeff(v) { acc().min_coeff = v; } }, "min_coeff",
      { label: "min coeff (pauliprop)", placeholder: "1e-5", parse: num, onChange: tidy }),
  );
  more.append(accFields);
  form.append(more);
  const plan = elc("div", "rc-plan");
  const out = elc("div", "rc-output");
  const fold = elc("div", "rc-folded");  // the output folded away (O): its value and pill on one line
  fold.hidden = true;
  fold.title = "click to unfold";
  fold.addEventListener("click", () => { delete meta.collapsed; render(); changed(); });
  root.append(head, form, plan, out, fold);

  // the counts of a sampled run: live from the last execution, else from the store
  async function countsOf() {
    const o = meta.output, live = state.live;
    if (live?.counts) return { counts: live.counts, shots: live.shots, distinct: live.distinct };
    if (!o.run_id) throw new Error("the counts were not recorded; re-run the cell");
    const v = (await api("/api/chat/data", { run_id: o.run_id })).views.find(x => x.kind === "counts");
    if (!v) throw new Error("no counts stored for this run");
    return { counts: v.counts, shots: v.shots, distinct: v.distinct };
  }
  const copyValue = () => copyText(String(meta.output.value));
  const copyCounts = async () => copyText(JSON.stringify(await countsOf(), null, 2));

  function fill(box) {
    const o = meta.output;
    const row = elc("div", "rc-result");
    if (o.value != null) row.append(elc("span", "rc-value", fmt(o.value)));
    row.append(pill(o.exactness));
    row.append(elc("span", "rc-meta", [o.method, fmtTime(o.wall_s)].filter(Boolean).join(" · ")));
    const id = runId(o.run_id);
    if (id) row.append(id);
    if (o.value != null) row.append(actButton("copy", "Copy the value", "copy", copyValue));
    if (o.shots) row.append(actButton("copy-counts", "Copy the counts as JSON", "copy counts", copyCounts));
    box.append(row);
    const ex = o.exactness || {};
    const err = ex.kind === "bounded" ? `|error| ≤ ${fmt(ex.bound, 2)}` : ex.kind === "estimated" ? `error ≈ ${fmt(ex.estimate, 2)}`
      : ex.kind === "sampled" && ex.estimate != null ? `± ${fmt(ex.estimate, 2)} ${o.value == null ? "per outcome" : "(one standard error)"}` : "";
    if (err) box.append(elc("div", "rc-meta", err));
    const live = state.live;
    if (o.shots) {
      const d = elc("details", "rc-fold");
      d.append(el("summary", {}, `Histogram (${o.shots.toLocaleString()} shots, ${o.distinct?.toLocaleString() ?? "?"} distinct)`));
      const body = elc("div");
      d.append(body);
      d.addEventListener("toggle", async () => {
        if (!d.open || body.childNodes.length) return;
        if (live?.counts) { body.append(countsHistogram(live.counts, live.shots, live.distinct)); return; }
        try {
          const r = await api("/api/chat/data", { run_id: o.run_id });
          const v = r.views.find(x => x.kind === "counts");
          body.append(v ? countsHistogram(v.counts, v.shots, v.distinct) : elc("div", "rc-meta", "no counts stored"));
        } catch (e) { body.append(elc("div", "rc-meta", `counts not available: ${e.message}`)); }
      });
      box.append(d);
    }
    if (live?.amplitudes?.length) {
      const amps = live.amplitudes.slice().sort((a, b) => (b[1] ** 2 + b[2] ** 2) - (a[1] ** 2 + a[2] ** 2));
      const d = elc("details", "rc-fold");
      d.append(el("summary", {}, `Amplitudes (${amps.length} nonzero, largest first)`));
      const t = elc("table", "amps");
      const headRow = el("tr");
      for (const h of ["basis", "re", "im", "prob"]) headRow.append(el("th", {}, h));
      t.append(headRow);
      for (const [b, re, im] of amps.slice(0, 64)) {
        const tr = el("tr");
        for (const v of [`|${b}⟩`, re.toFixed(4), im.toFixed(4), (re * re + im * im).toFixed(4)]) tr.append(el("td", {}, v));
        t.append(tr);
      }
      d.append(t);
      box.append(d);
    }
  }

  function render() {
    refreshHead();
    plan.textContent = planText(state.plan);
    plan.classList.toggle("bad", !!state.plan?.error);
    renderOutput(out, { out: meta.output, running: state.running, stale: state.stale, rerun: ctx.rerun, fill, ask: ctx.ask });
    const folded = !!meta.collapsed && !!meta.output && !state.running;
    out.hidden = folded;
    fold.hidden = !folded;
    if (folded) {
      const o = meta.output;
      fold.replaceChildren(foldedLabel(), ...(o.value != null ? [elc("span", "rc-value", fmt(o.value))] : []), pill(o.exactness));
    }
  }
  render();

  return {
    source: () => summary(meta),
    focus: () => form.querySelector("input")?.focus(),
    blur: () => document.activeElement && root.contains(document.activeElement) && document.activeElement.blur(),
    update: s => { state = { ...state, ...s }; render(); },
    refresh: render,
    setMethod: m => { meta.method = m; method.s.value = m; changed(); },
    copyValue, copyCounts,
    observable: () => meta.observable || "",
    setObservable: t => { meta.observable = t; obsInput().value = t; changed(); },
    select: (key, from, to) => obsInput().setSelectionRange(from, to),
    highlight: (regex, current) => {
      const i = obsInput();
      let hit = false;
      if (regex) { regex.lastIndex = 0; hit = regex.test(i.value); regex.lastIndex = 0; }
      i.classList.toggle("find-hit", hit);
      i.classList.toggle("find-current", !!current);
    },
    destroy: () => {},
  };
}
