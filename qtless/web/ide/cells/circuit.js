// Circuit cell: QASM in CodeMirror beside its diagram (stacked in a narrow column), checked with
// /api/parse as you type; errors become editor diagnostics and the header says what is wrong.
// Symbolic parameters get sliders whose values live in metadata.qtless.params; run and sweep cells
// below use them (ctx.parsed() tells the notebook when the parameter list changes).
// The cell's toolbar adds gates: pick one, click its wire(s), and its line goes in after the
// cursor's line. Clicking a gate in the diagram selects its line; the cursor's line marks its gates.
import { setDiagnostics } from "../../vendor/codemirror/cm.js";
import { api } from "../../shared/api.js";
import { LABEL, drawDiagram } from "../../shared/diagram.js";
import { qasm } from "../qasm-mode.js";
import { cellEditor, setFind } from "./editor.js";

const PARSE_MS = 250;
// the gate palette; "|" separates groups
const PALETTE = ["h", "x", "y", "z", "s", "t", "sx", "|", "rx", "ry", "rz", "p", "|", "cx", "cz", "swap", "rzz", "cp", "ccx"];
let gateInfo = null;  // name -> {qubits, params}, from /api/info once per page
const gates = () => (gateInfo ||= api("/api/info").then(i => Object.fromEntries(i.gates.map(g => [g.name, g]))));
const DECL = /^\s*(openqasm|include|qreg|creg|qubit|bit)\b/i;

export function circuitView(data, el, ctx) {
  const meta = data.metadata.qtless;
  meta.params ||= {};
  let text = data.source, timer = null, seq = 0, parsed = null;

  el.classList.add("circuit-cell");
  el.innerHTML = `
    <div class="cc-head"><span class="cc-kind">circuit</span><span class="cc-info"></span></div>
    <div class="cc-tools">
      <div class="palette cc-palette" role="toolbar" aria-label="Add gates"></div>
      <label class="cc-angle">angle <input class="mono" value="pi/2" spellcheck="false" aria-label="Angle for rotation gates"></label>
      <span class="cc-hint"></span>
    </div>
    <div class="cc-body">
      <div class="cc-editor"></div>
      <div class="cc-side">
        <div class="cc-diagram"><svg class="qd" role="img" aria-label="Circuit diagram"></svg></div>
        <div class="cc-note"></div>
        <div class="cc-sliders"></div>
      </div>
    </div>`;
  const info = el.querySelector(".cc-info"), svgEl = el.querySelector("svg"), noteEl = el.querySelector(".cc-note");
  const sliders = el.querySelector(".cc-sliders");
  const pal = el.querySelector(".cc-palette"), angle = el.querySelector(".cc-angle input"), hint = el.querySelector(".cc-hint");
  let pick = null, picked = [], cursorLine = null;  // cursorLine: where palette gates go (null: at the end)

  const editor = cellEditor({
    parent: el.querySelector(".cc-editor"), doc: text, lang: qasm({ params: () => parsed?.parameters || Object.keys(meta.params) }), ide: ctx.ide,
    onChange: t => { text = t; ctx.changed(); schedule(); },
    onCursor: (line, col) => {
      ctx.cursor(line, col);
      if (line) { cursorLine = line; mark(line); }
    },
  });

  // ---- the gate palette
  for (const name of PALETTE) {
    if (name === "|") { pal.append(Object.assign(document.createElement("span"), { className: "sep" })); continue; }
    const b = Object.assign(document.createElement("button"), { type: "button", textContent: LABEL[name] || name.toUpperCase() });
    b.dataset.gate = name;
    b.title = `Add ${name}: click it, then click the qubit wire(s)`;
    b.addEventListener("click", () => setPick(pick === name ? null : name));
    pal.append(b);
  }
  // on the whole cell: clicking a wire leaves the focus on the cell, outside this view
  (el.closest(".nb-cell") || el).addEventListener("keydown", e => { if (e.key === "Escape" && pick) { e.stopPropagation(); setPick(null); } });

  async function setPick(name) {
    pick = name;
    picked = [];
    for (const b of pal.querySelectorAll("[data-gate]")) b.classList.toggle("on", b.dataset.gate === name);
    await sayHint();
    redraw();
  }
  async function sayHint() {
    const g = pick && (await gates())[pick];
    if (!g) { hint.textContent = ""; return; }
    const role = g.qubits === 1 ? "a qubit" : picked.length === 0 ? (g.qubits === 3 ? "the first control" : "the control (first) qubit")
      : g.qubits - picked.length === 1 ? "the target qubit" : "the second control";
    hint.textContent = `${pick.toUpperCase()}: click ${role} · Esc cancels`;
  }
  async function onWire(q) {
    const g = pick && (await gates())[pick];
    if (!g || picked.includes(q)) return;
    const regs = [...text.matchAll(/qreg\s+([A-Za-z_]\w*)\s*\[\s*(\d+)\s*\]/g)];
    if (regs.length !== 1) { hint.textContent = "adding gates by clicking needs exactly one qreg"; return; }
    picked.push(q);
    if (picked.length < g.qubits) { await sayHint(); redraw(); return; }
    const a = angle.value.trim() || "pi/2";
    const params = g.params ? `(${new Array(g.params).fill(a).join(", ")})` : "";
    insertLine(`${pick}${params} ${picked.map(i => `${regs[0][1]}[${i}]`).join(", ")};`);
    picked = [];
    await sayHint();
  }
  // the new line goes after the cursor's line, never above the declarations; at the end without a cursor
  function insertLine(line) {
    const doc = editor.state.doc;
    let after = cursorLine ? Math.min(cursorLine, doc.lines) : doc.lines;
    for (let n = 1; n <= doc.lines; n++) if (DECL.test(doc.line(n).text)) after = Math.max(after, n);
    if (after === doc.lines && after > 1 && !doc.line(after).text.trim()) after--;  // before the final empty line
    const at = doc.line(after).to;
    editor.dispatch({ changes: { from: at, insert: "\n" + line } });
    cursorLine = after + 1;
    editor.dispatch({ selection: { anchor: editor.state.doc.line(cursorLine).to } });
  }

  // ---- diagram <-> source
  function redraw() {
    if (parsed) drawDiagram(parsed, { svgEl, noteEl, picked, onWire, onOp });
    if (cursorLine) mark(cursorLine);
  }
  function onOp(op) {
    if (pick || !op.line) return;
    const line = editor.state.doc.line(Math.min(op.line, editor.state.doc.lines));
    editor.dispatch({ selection: { anchor: line.from, head: line.to }, scrollIntoView: true });
    editor.focus();
  }
  function mark(line) {
    for (const g of svgEl.querySelectorAll(".op")) g.classList.toggle("marked", Number(g.dataset.line) === line);
  }

  function schedule() { clearTimeout(timer); timer = setTimeout(parse, PARSE_MS); }

  async function parse() {
    const mine = ++seq;
    try {
      const c = await api("/api/parse", { qasm: text });
      if (mine !== seq) return !el.classList.contains("has-error");
      parsed = c;
      el.classList.remove("has-error");
      editor.dispatch(setDiagnostics(editor.state, []));
      const said = `${c.num_qubits} qubit${c.num_qubits === 1 ? "" : "s"} · ${c.num_ops} gates · depth ${c.depth}`;
      info.textContent = said;
      ctx.info(said);
      redraw();
      paramSliders(c.parameters || []);
      ctx.parsed?.();
      return true;
    } catch (e) {
      if (mine !== seq) return false;
      el.classList.add("has-error");
      info.textContent = e.message;
      ctx.info("error");
      const doc = editor.state.doc;
      const line = doc.line(Math.min(Math.max(1, e.line || 1), doc.lines));
      editor.dispatch(setDiagnostics(editor.state, [{ from: line.from, to: Math.max(line.to, line.from), severity: "error", message: e.message }]));
      parsed = null;
      ctx.parsed?.();
      return false;
    }
  }

  function paramSliders(names) {
    let changed = false;
    for (const p of names) if (!(p in meta.params)) { meta.params[p] = 0.5; changed = true; }
    for (const p of Object.keys(meta.params)) if (!names.includes(p)) { delete meta.params[p]; changed = true; }
    if (changed) ctx.changed();
    sliders.replaceChildren(...names.map(p => {
      const row = document.createElement("label");
      row.className = "slider";
      const name = document.createElement("span");
      name.className = "mono";
      name.textContent = p;
      const r = Object.assign(document.createElement("input"), { type: "range", min: -3.142, max: 3.142, step: 0.001, value: meta.params[p] });
      r.setAttribute("aria-label", p);
      r.dataset.param = p;
      const val = document.createElement("span");
      val.className = "mono";
      val.textContent = Number(meta.params[p]).toFixed(3);
      r.addEventListener("input", () => {
        meta.params[p] = Number(r.value);
        val.textContent = Number(r.value).toFixed(3);
        ctx.changed();
      });
      row.append(name, r, val);
      return row;
    }));
  }

  parse();

  return {
    source: () => text,
    setSource: t => editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: t } }),
    selected: () => editor.state.sliceDoc(editor.state.selection.main.from, editor.state.selection.main.to),
    select: (key, from, to) => editor.dispatch({ selection: { anchor: from, head: to }, scrollIntoView: true }),
    highlight: (regex, current) => setFind(editor, regex, current),
    cursor: () => editor.state.selection.main.head,
    focus: () => editor.focus(),
    blur: () => editor.contentDOM.blur(),
    run: () => { clearTimeout(timer); return parse(); },  // resolves to whether the circuit parses
    parsed: () => parsed,
    error: () => (el.classList.contains("has-error") ? info.textContent : null),
    params: () => parsed?.parameters || Object.keys(meta.params),
    setParam: (p, v) => {
      const r = sliders.querySelector(`input[data-param="${CSS.escape(p)}"]`);
      if (!r) return;
      r.value = v;
      r.dispatchEvent(new Event("input"));
    },
    setPick,
    destroy: () => { clearTimeout(timer); seq++; editor.destroy(); },
  };
}
