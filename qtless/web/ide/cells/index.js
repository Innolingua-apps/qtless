// Cell views. Each view gets the cell's data (it may change `metadata`), the element
// to render into and a context {ide, changed(), cursor(line, col), info(text), leave(), and for run
// and sweep cells target(), circuits(), jump(id), params(), setParam(p, x), rerun(); circuit cells
// call parsed()}, and returns {source(), focus(), blur(), run(), refresh(), update(state), destroy()}.
import { kindOf } from "../notebook.js";
import { markdownView } from "./markdown.js";
import { circuitView } from "./circuit.js";
import { runView } from "./run.js";
import { sweepView } from "./sweep.js";
import { summaryView } from "./summary.js";

export function createCellView(data, el, ctx) {
  const kind = kindOf(data);
  if (kind === "markdown") return markdownView(data, el, ctx);
  if (kind === "circuit") return circuitView(data, el, ctx);
  if (kind === "run") return runView(data, el, ctx);
  if (kind === "sweep") return sweepView(data, el, ctx);
  return summaryView(data, el, ctx);
}
