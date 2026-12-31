// Pieces shared by run and sweep cells: the form fields, the circuit picker, the plan line,
// the output frame (exactness pill, run id, stale banner, error) and the output actions
// (copy a value, save a chart, download data).
import { el, elc, fmt } from "../../shared/dom.js";
import { exactnessWords } from "../../shared/cards.js";
import { icon } from "../icons.js";

export const fmtTime = s => (s == null ? "" : s < 1 ? `${(s * 1000).toFixed(s < 0.01 ? 1 : 0)} ms` : `${s.toFixed(2)} s`);

// a labelled input bound to meta[key]; parse turns the text into the stored value
export function field(meta, key, { label, type = "text", placeholder = "", cls = "", parse = v => v, show = v => v ?? "", onChange, attrs = {} }) {
  const lab = elc("label", `rc-field ${cls}`.trim());
  lab.append(elc("span", "rc-label", label));
  const input = el("input", { type, placeholder, spellcheck: "false", ...attrs });
  input.value = show(meta[key]);
  input.addEventListener("input", () => { meta[key] = parse(input.value); onChange(); });
  lab.append(input);
  return lab;
}

export function select(meta, key, { label, options, onChange }) {
  const lab = elc("label", "rc-field");
  lab.append(elc("span", "rc-label", label));
  const s = el("select");
  s.append(...options.map(([v, text]) => new Option(text, v)));
  s.value = meta[key] ?? options[0][0];
  s.addEventListener("change", () => { meta[key] = s.value; onChange(); });
  lab.append(s);
  return { lab, s };
}

export const num = v => (v.trim() === "" || !Number.isFinite(Number(v)) ? null : Number(v));

// the header: kind, which circuit it uses (a link that selects that cell), the circuit picker
export function header(kind, meta, ctx, onChange) {
  const head = elc("div", "cc-head");
  head.append(elc("span", "cc-kind", kind));
  const uses = el("button", { type: "button", class: "rc-uses linkish" });
  uses.addEventListener("click", () => { const t = ctx.target(); if (t.id) ctx.jump(t.id); });
  const pick = el("select", { class: "rc-circuit", "aria-label": "Circuit" });
  pick.addEventListener("change", () => { meta.circuit = pick.value || null; onChange(); });
  head.append(uses, pick);
  function refresh() {
    const t = ctx.target();
    uses.textContent = t.id ? `uses [${t.index + 1}]` : t.error;
    uses.classList.toggle("bad", !t.id);
    uses.disabled = !t.id;
    const opts = [["", "nearest circuit above"], ...ctx.circuits().map(c => [c.id, `circuit [${c.index + 1}]`])];
    if (meta.circuit && !opts.some(([v]) => v === meta.circuit)) opts.push([meta.circuit, `missing ${meta.circuit}`]);
    pick.replaceChildren(...opts.map(([v, text]) => new Option(text, v)));
    pick.value = meta.circuit || "";
  }
  return { head, refresh };
}

export function planText(p) {
  if (!p) return "";
  if (p.error) return `plan: ${p.error}`;
  const mem = p.method === "pauliprop" ? "memory grows with the Pauli terms kept" : `${p.memory} of ${p.device_memory} on ${p.device}`;
  return `plan: ${p.method} · ${p.exact ? "exact" : "approximate"} · ${mem} · ${p.reason}`;
}

// the start of a folded output's one-line summary
export function foldedLabel() {
  const s = elc("span", "rc-meta", " output folded ·");
  s.insertAdjacentHTML("afterbegin", icon("chevron-right"));
  return s;
}

export function pill(exactness, stopped) {
  const kind = stopped ? "stopped" : exactness?.kind || "done";
  const p = elc("span", `ex-pill ${kind}`, kind);
  const words = exactnessWords(stopped ? { kind: "stopped" } : exactness);
  if (words) p.title = words;
  return p;
}

export function runId(id) {
  if (!id) return null;
  const s = elc("span", "rc-runid", `run ${id.slice(0, 8)}`);
  s.title = `run ${id} (in the store)`;
  return s;
}

// ✦: an Ask-AI action; always shown on errors, else on hover
export function askButton(ask, what, title, always = false) {
  const b = el("button", { type: "button", class: `ai-ask${always ? " always" : ""}`, title, "aria-label": title }, "✦");
  b.addEventListener("click", e => { e.stopPropagation(); ask(what); });
  return b;
}

// the output frame; fill(box) adds the kind's own content when there is a result; ask
// puts ✦ on the result row (Explain this output) and on an error (Fix this error)
export function renderOutput(box, { out, running, stale, rerun, fill, ask }) {
  box.replaceChildren();
  box.classList.toggle("stale", !!(out && stale && !running));
  if (running) { box.append(elc("div", "rc-running", "running… (Stop or I I cancels)")); return; }
  if (!out) return;
  if (stale) {
    const bar = elc("div", "rc-stale");
    bar.append(elc("span", "", "stale: the circuit or settings changed since this ran"));
    const b = el("button", { type: "button", class: "linkish" }, "re-run");
    b.addEventListener("click", rerun);
    bar.append(b);
    box.append(bar);
  }
  if (out.error) {
    const err = elc("div", "rc-error");
    if (out.stopped) err.append(pill(null, true), " ");
    err.append(out.error);
    const id = runId(out.run_id);
    if (id) err.append(" ", id);
    if (ask) err.append(" ", askButton(ask, "fix", "Fix this error", true));
    box.append(err);
    return;
  }
  fill(box);
  if (ask) box.querySelector(".rc-result")?.append(askButton(ask, "explain", "Explain this output"));
}

// an output action (copy, save, download): a small button shown when the output is hovered;
// the click never selects or edits the cell; it flashes ✓ when run finished, or its error
export function actButton(act, title, text, run) {
  const b = el("button", { type: "button", class: "rc-act", "data-act": act, title, "aria-label": title }, text);
  b.addEventListener("click", async e => {
    e.stopPropagation();
    try { await run(); b.classList.add("done"); setTimeout(() => b.classList.remove("done"), 900); }
    catch (err) { b.classList.add("failed"); b.title = `${title}: ${err.message || err}`; setTimeout(() => { b.classList.remove("failed"); b.title = title; }, 3000); }
  });
  return b;
}


export function download(name, data, type = "text/plain") {
  const url = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// a chart as a standalone SVG: the styles its classes give it are inlined so it looks the
// same outside the page (class names mean nothing there)
const SVG_PROPS = ["fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "font-family", "font-size", "font-weight", "opacity", "text-anchor", "dominant-baseline"];
export function svgText(svg) {
  const copy = svg.cloneNode(true);
  const src = [svg, ...svg.querySelectorAll("*")], dst = [copy, ...copy.querySelectorAll("*")];
  src.forEach((s, i) => {
    const cs = getComputedStyle(s);
    for (const p of SVG_PROPS) dst[i].style.setProperty(p, cs.getPropertyValue(p));
    dst[i].removeAttribute("class");
  });
  const box = svg.getBoundingClientRect(), [, , vw, vh] = (svg.getAttribute("viewBox") || "0 0 320 170").split(/[\s,]+/).map(Number);
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("width", Math.round(box.width || vw));   // not laid out (hidden): the viewBox size
  copy.setAttribute("height", Math.round(box.height || vh));
  copy.style.background = getComputedStyle(document.body).backgroundColor;
  return new XMLSerializer().serializeToString(copy);
}

export async function svgToPng(svg, scale = 2) {
  const box = svg.getBoundingClientRect(), img = new Image();
  await new Promise((ok, no) => {
    img.onload = ok; img.onerror = () => no(new Error("the chart could not be drawn"));
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText(svg))}`;
  });
  const canvas = Object.assign(document.createElement("canvas"), { width: Math.round(box.width * scale), height: Math.round(box.height * scale) });
  const g = canvas.getContext("2d");
  g.fillStyle = getComputedStyle(document.body).backgroundColor;
  g.fillRect(0, 0, canvas.width, canvas.height);
  g.drawImage(img, 0, 0, canvas.width, canvas.height);
  return new Promise((ok, no) => canvas.toBlob(b => (b ? ok(b) : no(new Error("PNG encoding failed"))), "image/png"));
}

export { fmt };
