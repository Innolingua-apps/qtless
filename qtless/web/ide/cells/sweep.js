// Sweep cell: one parameter of the circuit over [start, stop] in `points` points, the
// other parameters at the circuit cell's slider values. The output is the expectation curve with
// the best (lowest) point marked; clicking the curve sets that parameter's slider.
import { elc } from "../../shared/dom.js";
import { sweepChart } from "../../shared/plot.js";
import { summary } from "../notebook.js";
import { field, num, header, pill, foldedLabel, runId, renderOutput, fmtTime, fmt, actButton, download, svgText, svgToPng } from "./output.js";

export function sweepView(data, root, ctx) {
  const meta = data.metadata.qtless;
  let state = {};
  const changed = () => ctx.changed();
  const obsInput = () => form.querySelector('input[data-field="observable"]');

  root.classList.add("run-cell", "sweep-cell");
  const { head, refresh: refreshHead } = header("sweep", meta, ctx, changed);
  const form = elc("div", "rc-form");
  const paramLab = elc("label", "rc-field");
  paramLab.append(elc("span", "rc-label", "parameter"));
  const param = document.createElement("select");
  param.setAttribute("aria-label", "Parameter");
  param.addEventListener("change", () => { meta.param = param.value || null; changed(); });
  paramLab.append(param);
  form.append(
    field(meta, "observable", { label: "observable", placeholder: "Z0 Z1 + Z1 Z2", cls: "wide mono", onChange: changed, attrs: { "data-field": "observable" } }),
    paramLab,
    field(meta, "start", { cls: "short", label: "from", type: "number", parse: num, onChange: changed, attrs: { step: "any" } }),
    field(meta, "stop", { cls: "short", label: "to", type: "number", parse: num, onChange: changed, attrs: { step: "any" } }),
    field(meta, "points", { cls: "short", label: "points", type: "number", parse: num, onChange: changed, attrs: { min: 2, max: 1001 } }),
  );
  const out = elc("div", "rc-output");
  const fold = elc("div", "rc-folded");  // the output folded away (O): the minimum and pill on one line
  fold.hidden = true;
  fold.title = "click to unfold";
  fold.addEventListener("click", () => { delete meta.collapsed; render(); changed(); });
  root.append(head, form, out, fold);

  function refreshParams() {
    const names = ctx.params();
    const opts = names.map(p => [p, p]);
    if (meta.param && !names.includes(meta.param)) opts.push([meta.param, `${meta.param} (not in the circuit)`]);
    if (!opts.length) opts.push(["", "no parameters in the circuit"]);
    param.replaceChildren(...opts.map(([v, t]) => new Option(t, v)));
    if (!meta.param && names.length) { meta.param = names[0]; changed(); }
    param.value = meta.param || "";
  }

  const fileName = ext => `sweep-${String(meta.output.param || "param").replace(/[^\w.-]+/g, "_")}.${ext}`;
  async function saveChart(ext) {
    const svg = out.querySelector("svg.chart");
    if (!svg) throw new Error("no chart to save");
    if (ext === "png") download(fileName("png"), await svgToPng(svg));
    else download(fileName("svg"), svgText(svg), "image/svg+xml");
  }
  const downloadCsv = () => { const o = meta.output; download(fileName("csv"), [`${o.param},value`, ...o.x.map((x, i) => `${x},${o.y[i]}`), ""].join("\n"), "text/csv"); };

  function fill(box) {
    const o = meta.output;
    box.append(sweepChart({ x: o.x, y: o.y, param: o.param }, (p, x) => ctx.setParam(p, x)));
    const i = o.y.indexOf(Math.min(...o.y));
    const row = elc("div", "rc-result");
    row.append(elc("span", "rc-best", `min ${fmt(o.y[i])} at ${o.param} = ${fmt(o.x[i], 4)}`), pill(o.exactness));
    row.append(elc("span", "rc-meta", `${o.how || ""}${o.wall_s != null ? ` · ${fmtTime(o.wall_s)}` : ""}`));
    const id = runId(o.run_id);
    if (id) row.append(id);
    const tools = elc("div", "rc-tools");
    tools.append(elc("span", "rc-meta", `click the curve to set ${o.param} in the circuit cell`),
      actButton("svg", "Save the chart as SVG", "save SVG", () => saveChart("svg")),
      actButton("png", "Save the chart as PNG", "save PNG", () => saveChart("png")),
      actButton("csv", "Download the sweep points as CSV", "download CSV", downloadCsv));
    box.append(row, tools);
  }

  function render() {
    refreshHead();
    refreshParams();
    renderOutput(out, { out: meta.output, running: state.running, stale: state.stale, rerun: ctx.rerun, fill, ask: ctx.ask });
    const folded = !!meta.collapsed && !!meta.output && !state.running;
    out.hidden = folded;
    fold.hidden = !folded;
    if (folded) {
      const o = meta.output, i = o.y?.length ? o.y.indexOf(Math.min(...o.y)) : -1;
      fold.replaceChildren(foldedLabel(),
        ...(i >= 0 ? [elc("span", "rc-best", `min ${fmt(o.y[i])} at ${o.param} = ${fmt(o.x[i], 4)}`)] : []), pill(o.exactness));
    }
  }
  render();

  return {
    source: () => summary(meta),
    focus: () => form.querySelector("input")?.focus(),
    blur: () => document.activeElement && root.contains(document.activeElement) && document.activeElement.blur(),
    update: s => { state = { ...state, ...s }; render(); },
    refresh: render,
    saveChart, downloadCsv,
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
