// Export the notebook for a colleague. HTML: one standalone page with the markdown rendered
// (KaTeX from a CDN stylesheet), each circuit as code with its diagram as inline SVG, run and
// sweep outputs as they look (charts as inline SVG), the current theme's colours inlined and a
// print stylesheet (the browser's Print makes the PDF). Markdown: the markdown cells, circuits
// as fenced qasm blocks, run and sweep cells as their summary line and their output as text.
import { markdown } from "../shared/markdown.js";
import { esc } from "../shared/dom.js";
import { kindOf, summary } from "./notebook.js";
import { svgText, fmt, fmtTime } from "./cells/output.js";

const KATEX_CSS = "https://cdn.jsdelivr.net/npm/katex@0.18.9/dist/katex.min.css";
const VARS = ["bg", "panel", "ink", "muted", "line", "wire", "accent", "accent-ink", "accent-soft", "gate", "gate-1q", "gate-2q", "gate-p",
  "exact", "exact-soft", "approx", "approx-soft", "error", "error-soft", "mono", "sans"];

const theme = () => { const cs = getComputedStyle(document.documentElement); return VARS.map(v => `--${v}: ${cs.getPropertyValue(`--${v}`).trim()};`).join(" "); };
const params = meta => Object.entries(meta?.params || {}).map(([k, v]) => `${k} = ${fmt(v, 4)}`).join(", ");
const stamp = () => new Date().toISOString().slice(0, 16).replace("T", " ");

// the output of a run cell as one line of text
function runText(o) {
  if (!o) return "";
  if (o.error) return `error: ${o.stopped ? "stopped: " : ""}${o.error}`;
  const ex = o.exactness || {}, kind = ex.kind || "done";
  const err = kind === "bounded" ? ` (|error| ≤ ${fmt(ex.bound, 2)})` : kind === "estimated" ? ` (error ≈ ${fmt(ex.estimate, 2)})` : kind === "sampled" && ex.estimate != null ? ` (± ${fmt(ex.estimate, 2)})` : "";
  return [o.value != null ? `value ${fmt(o.value)}` : o.shots ? `${o.shots} shots` : "done", kind + err, o.method, o.wall_s != null ? fmtTime(o.wall_s) : null,
    o.run_id ? `run ${o.run_id.slice(0, 8)}` : null].filter(Boolean).join(" · ");
}
function sweepText(o) {
  if (!o) return [];
  if (o.error) return [`error: ${o.error}`];
  const i = o.y.indexOf(Math.min(...o.y));
  return [`min ${fmt(o.y[i])} at ${o.param} = ${fmt(o.x[i], 4)} · ${o.exactness?.kind || "done"}${o.how ? ` · ${o.how}` : ""}`,
    "", `| ${o.param} | value |`, "| --- | --- |", ...o.x.map((x, k) => `| ${fmt(x, 4)} | ${fmt(o.y[k])} |`)];
}

export function toMarkdown(nb) {
  const parts = [];
  for (const { data, view } of nb.cells) {
    const kind = kindOf(data), meta = data.metadata?.qtless || {};
    if (kind === "markdown") parts.push(view.source().trim());
    else if (kind === "circuit") parts.push("```qasm\n" + view.source().replace(/\n?$/, "\n") + "```" + (params(meta) ? `\n_parameters: ${params(meta)}_` : ""));
    else if (kind === "run") parts.push(`> ${summary(meta)}` + (meta.output ? `\n>\n> → ${runText(meta.output)}` : ""));
    else if (kind === "sweep") parts.push(`> ${summary(meta)}` + (meta.output ? "\n>\n" + sweepText(meta.output).map(l => `> ${l}`.trimEnd()).join("\n") : ""));
    else parts.push("```\n" + view.source().replace(/\n?$/, "\n") + "```");
  }
  return parts.join("\n\n") + "\n";
}

// a cell's output as it is on screen, without the buttons; charts as standalone SVG
function outputHtml(el) {
  const out = el.querySelector(".rc-output");
  if (!out || !out.childElementCount) return '<div class="meta">not run</div>';
  const copy = out.cloneNode(true);
  copy.querySelectorAll(".rc-act, .rc-tools, .ai-ask, button, details:not([open])").forEach(e => e.remove());   // no buttons or hints on paper
  for (const s of out.querySelectorAll("svg")) { const c = copy.querySelector(`svg[aria-label="${CSS.escape(s.getAttribute("aria-label") || "")}"]`) || copy.querySelector("svg"); if (c) c.outerHTML = svgText(s); }
  return `<div class="output">${copy.innerHTML}</div>`;
}

export function toHtml(nb, { title = "notebook" } = {}) {
  const cells = nb.cells.map(({ data, el, view }) => {
    const kind = kindOf(data), meta = data.metadata?.qtless || {};
    if (kind === "markdown") return `<section class="cell md">${markdown(view.source(), { headings: true }).replace(/(<img class="md-img" src=")(?!https?:)/g, `$1${location.origin}/`)}</section>`;  // pictures from this server
    if (kind === "circuit") {
      const svg = el.querySelector("svg.qd"), info = el.querySelector(".cc-info")?.textContent || "";
      return `<section class="cell circuit"><div class="kind">circuit <span class="info">${esc(info)}</span></div><pre class="code"><code>${esc(view.source())}</code></pre>`
        + (params(meta) ? `<div class="meta">parameters: ${esc(params(meta))}</div>` : "")
        + (svg && svg.childElementCount ? `<figure class="diagram">${svgText(svg)}</figure>` : "") + "</section>";
    }
    if (kind === "run" || kind === "sweep") return `<section class="cell ${kind}"><div class="kind">${kind}</div><div class="summary">${esc(summary(meta))}</div>${outputHtml(el)}</section>`;
    return `<section class="cell"><pre class="code"><code>${esc(view.source())}</code></pre></section>`;
  });
  const css = `:root { ${theme()} }
html { background: var(--bg); color: var(--ink); font: 14px/1.55 var(--sans); }
body { max-width: 860px; margin: 0 auto; padding: 24px 20px; }
.cell { margin: 0 0 16px; }
.md h1, .md h2, .md h3, .md h4 { margin: 18px 0 8px; line-height: 1.25; }
.md a { color: var(--accent); }
.md code, .summary { font-family: var(--mono); font-size: 12.5px; }
.md code { background: var(--panel); padding: 1px 4px; border-radius: 3px; }
.md pre { padding: 8px 10px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; overflow: auto; }
.kind { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: 4px; }
.info { text-transform: none; letter-spacing: 0; margin-left: 6px; }
.meta, .rc-meta, .rc-runid, .rc-stale { font-size: 12px; color: var(--muted); }
pre.code { margin: 0; padding: 8px 10px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; font: 12.5px/1.5 var(--mono); overflow: auto; }
img.md-img { display: block; max-width: 100%; height: auto; margin: 8px 0; padding: 8px; background: #fdf6e3; border-radius: 6px; }
figure.diagram { margin: 8px 0 0; } figure.diagram svg, .output svg { max-width: 100%; height: auto; }
.output { margin-top: 6px; }
.rc-result { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; }
.rc-value, .rc-best { font: 600 18px var(--mono); }
.ex-pill { font-size: 11.5px; padding: 2px 8px; border-radius: 999px; background: var(--accent-soft); }
.ex-pill.exact { background: var(--exact-soft); color: var(--exact); }
.ex-pill.bounded, .ex-pill.estimated, .ex-pill.sampled, .ex-pill.stopped { background: var(--approx-soft); color: var(--approx); }
.rc-error { color: var(--error); }
.rc-fold > summary { color: var(--muted); font-size: 12px; }
.exported { margin-top: 28px; padding-top: 8px; border-top: 1px solid var(--line); font-size: 12px; color: var(--muted); }
@media print {
  html { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  body { max-width: none; padding: 0; }
  .cell { break-inside: avoid; }
  pre.code, .md pre { white-space: pre-wrap; }
}`;
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<link rel="stylesheet" href="${KATEX_CSS}">
<style>${css}</style></head>
<body><main class="notebook">
${cells.join("\n")}
<p class="exported">${esc(title)} · exported from qtless ${stamp()}</p>
</main></body></html>
`;
}
