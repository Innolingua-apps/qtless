// Notebooks: the nbformat 4.5 file format (the same bytes as qtless/notebook.py) and the
// Notebook controller behind `ide.notebook`: cells, selection, structural edits and their undo,
// and running cells: run and sweep cells call /api/run and /api/sweep with record: true,
// keep the result in metadata.qtless.output with a hash of the inputs, and show it stale once the
// circuit or settings no longer match.
import { createCellView } from "./cells/index.js";
import { parseHeadings } from "./headings.js";
import { api } from "../shared/api.js";
import { stringify } from "../shared/pyjson.js";

export const KINDS = ["markdown", "circuit", "run", "sweep"];
const ID = /^[a-zA-Z0-9_-]{1,64}$/;

const hex = n => [...crypto.getRandomValues(new Uint8Array(n))].map(b => b.toString(16).padStart(2, "0")).join("");
export const newId = () => hex(4);
// /api/cancel answers anyone the server listens to and stops the job it names, so a job id is
// too long to guess
const newJobId = () => hex(16);

export const TEMPLATE = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0], q[1];\n';

// ---- file format -------------------------------------------------------------------------

export function kindOf(cell) {
  if (cell.cell_type === "markdown") return "markdown";
  const k = cell.metadata?.qtless?.kind;
  return cell.cell_type === "raw" && ["circuit", "run", "sweep"].includes(k) ? k : "other";
}

// the readable one-line source of a run or sweep cell (as qtless.notebook.summary)
export function summary(m) {
  const target = m.circuit ? `circuit ${m.circuit}` : "circuit above";
  if (m.kind === "run") {
    const what = [m.observable ? `<${m.observable}>` : null, m.shots ? `${m.shots} shots` : null].filter(Boolean);
    return `run ${what.join(", ") || "(nothing to measure)"} on ${target}; method ${m.method || "auto"}`;
  }
  if (m.kind === "sweep") {
    return `sweep ${m.observable ? `<${m.observable}>` : "(no observable)"} over ${m.param || "?"} from ${m.start} to ` +
      `${m.stop} in ${m.points} points on ${target}`;
  }
  return "";
}

export function blankCell(kind, source = "") {
  const id = newId();
  if (kind === "markdown") return { cell_type: "markdown", id, metadata: {}, source };
  if (kind === "circuit") return { cell_type: "raw", id, metadata: { qtless: { kind, lang: "qasm", params: {} } }, source: source || TEMPLATE };
  const meta = kind === "run"
    ? { kind, circuit: null, observable: "", shots: null, noise: null, method: "auto", accuracy: null }
    : { kind, circuit: null, observable: "", param: null, start: 0, stop: Math.PI, points: 21 };
  return { cell_type: "raw", id, metadata: { qtless: meta }, source: summary(meta) };
}

export function newModel(cells = [], project = null) {
  return { cells, metadata: { qtless: { version: 1, project } }, nbformat: 4, nbformat_minor: 5 };
}

const lines = text => (text.match(/[^\n]*\n|[^\n]+$/g) || []);
const textOf = src => (Array.isArray(src) ? src.join("") : String(src ?? ""));

// a short hash of what a run or sweep cell ran with: its output is stale once this changes
export function inputHash(inputs) {
  const s = stringify(inputs);
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  return (h >>> 0).toString(16).padStart(8, "0");
}

export function dumps(model) {
  const out = JSON.parse(JSON.stringify(model));
  for (const c of out.cells) {
    if (["run", "sweep"].includes(kindOf(c))) c.source = summary(c.metadata.qtless);
    c.source = lines(textOf(c.source));
  }
  return stringify(out) + "\n";
}

export function loads(text) {
  let nb;
  try { nb = JSON.parse(text); } catch (e) { throw new Error(`not JSON: ${e.message}`); }
  if (!nb || typeof nb !== "object" || nb.nbformat !== 4 || !Array.isArray(nb.cells)) throw new Error("not an nbformat 4 notebook");
  nb.nbformat_minor = Math.max(Number(nb.nbformat_minor) || 0, 5);
  nb.metadata ||= {};
  nb.metadata.qtless ||= {};
  nb.metadata.qtless.version ??= 1;
  if (!("project" in nb.metadata.qtless)) nb.metadata.qtless.project = null;
  const seen = new Set();
  for (const c of nb.cells) {
    if (!c || typeof c !== "object" || !c.cell_type) throw new Error("a cell has no cell_type");
    c.source = textOf(c.source);
    c.metadata ||= {};
    if (!ID.test(String(c.id || "")) || seen.has(c.id)) c.id = newId();
    seen.add(c.id);
  }
  return nb;
}

// a .qasm file opens as a one-circuit-cell notebook
export const fromQasm = text => newModel([blankCell("circuit", text)]);

// ---- the controller --------------------------------------------------------------------

let clipboard = [];  // the copied cells (plain data), shared by every open notebook
const TEXT = ["markdown", "circuit"];  // the kinds whose cells merge and split as text
const DECL = /^\s*(OPENQASM|include|qreg|creg)\b/;
const joinText = (a, b) => `${a.replace(/\n+$/, "")}\n\n${b.replace(/^\n+/, "")}`;
// b without the declaration lines a already has
const dropDecls = (b, a) => {
  const have = new Set(a.split("\n").filter(l => DECL.test(l)).map(l => l.trim()));
  return b.split("\n").filter(l => !(DECL.test(l) && have.has(l.trim()))).join("\n");
};
const UNDO_DEPTH = 50;
const PLAN_MS = 300;
const RUNS = ["run", "sweep"];

export class Notebook {
  // host: the element this notebook renders into; ide: window.qtlessIDE; onDirty(bool)
  constructor({ host, ide, model, onDirty = () => {} }) {
    Object.assign(this, { host, ide, onDirty });
    this.meta = model.metadata;
    this.extra = Object.fromEntries(Object.entries(model).filter(([k]) => !["cells", "metadata", "nbformat", "nbformat_minor"].includes(k)));
    this.cells = [];   // {data, view}
    this.sel = -1;     // the active cell; from..to is the selected range around it (one cell: from = to = sel)
    this.from = this.to = -1;
    this.undoStack = [];
    this.redoStack = [];
    this.dirty = false;
    this.job = null;     // the running cell: {cell, id}; id is the job id /api/cancel takes
    this.batch = null;   // Run all / Run above in progress: {stop}
    this.planTimer = null;
    host.classList.add("nb");
    host.classList.toggle("no-lines", this.meta.qtless?.line_numbers === false);
    host.addEventListener("pointerdown", e => {
      const el = e.target.closest(".nb-cell");
      if (el) this.selectId(el.dataset.id, { keepFocus: true, extend: e.shiftKey, scroll: false });  // no scroll: a drag may follow
    });
    // a cell dragged by its gutter (this.drag) lands before the cell it is dropped on, or last
    host.addEventListener("dragover", e => { if (this.drag) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; this.showSlot(this.slotAt(e)); } });
    host.addEventListener("dragleave", e => { if (!host.contains(e.relatedTarget)) this.showSlot(-1); });
    host.addEventListener("drop", e => {
      if (!this.drag) return;
      e.preventDefault();
      const at = this.slotAt(e);
      this.showSlot(-1);
      this.moveTo(this.cells.indexOf(this.drag), at);
      this.drag = null;
    });
    this.setCells(model.cells);
    if (this.cells.length) this.selectAt(0);
    this.refreshStale();
  }

  get running() { return !!(this.job || this.batch); }

  // `cell`: what commands see of the selected cell
  get cell() {
    const c = this.cells[this.sel];
    if (!c) return null;
    const kind = kindOf(c.data);
    return { id: c.data.id, kind, index: this.sel, runnable: kind !== "other", method: kind === "run" ? c.data.metadata.qtless.method || "auto" : null };
  }
  // the cells in the selected range, and whether there is more than one
  get selected() { return this.sel < 0 ? [] : this.cells.slice(this.from, this.to + 1); }
  get multi() { return this.to > this.from; }

  toModel() {
    return {
      ...this.extra,
      cells: this.cells.map(({ data, view }) => ({ ...JSON.parse(JSON.stringify(data)), source: view.source() })),
      metadata: JSON.parse(JSON.stringify(this.meta)), nbformat: 4, nbformat_minor: 5,
    };
  }
  export() { return dumps(this.toModel()); }

  // ---- rendering
  setCells(cells) {
    for (const c of this.cells) c.view.destroy();
    this.cells = cells.map(data => this.makeCell(data));
    this.host.replaceChildren(...this.cells.map(c => c.el));
    this.renumber();
    this.applySections();
  }
  makeCell(data) {
    const el = document.createElement("div");
    el.className = "nb-cell";
    el.tabIndex = -1;
    el.dataset.id = data.id;
    el.dataset.kind = kindOf(data);
    const gutter = document.createElement("div");
    gutter.className = "nb-gutter";
    const body = document.createElement("div");
    body.className = "nb-body";
    // ✦: ask about the cell, or fix its error (then always shown)
    const ask = document.createElement("button");
    ask.type = "button";
    ask.className = "ai-ask nb-ask";
    ask.textContent = "✦";
    ask.title = ask.ariaLabel = "Ask AI about this cell";
    ask.addEventListener("click", e => {
      e.stopPropagation();
      const i = this.cells.indexOf(c);
      this.ide.askAI?.(i, kindOf(c.data) === "circuit" && c.view.error?.() ? "fix" : "ask");
    });
    el.append(gutter, body, ask);
    const c = { data, el, gutter };
    gutter.draggable = true;
    gutter.addEventListener("dragstart", e => {
      e.dataTransfer.setData("application/x-qtless-cell", c.data.id);  // not text: an editor under the drop must not paste it
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setDragImage(el, 24, 16);
      el.classList.add("dragging");
      this.drag = c;
    });
    gutter.addEventListener("dragend", () => { el.classList.remove("dragging"); this.showSlot(-1); this.drag = null; });
    c.view = createCellView(data, body, {
      ide: this.ide,
      changed: () => this.touch(),
      toggleSection: () => this.toggleSection(this.cells.indexOf(c)),
      cursor: (line, col) => this.ide.shell.status.set("middle", line ? `Ln ${line}, Col ${col}` : ""),
      info: text => { c.info = text; if (this.cells[this.sel] === c) this.status(); },
      leave: () => this.leaveEditor(),
      // run and sweep cells
      target: () => this.circuitOf(this.cells.indexOf(c)),
      circuits: () => this.cells.map((x, index) => ({ id: x.data.id, index, kind: kindOf(x.data) })).filter(x => x.kind === "circuit"),
      jump: id => this.selectId(id),
      params: () => { const t = this.circuitOf(this.cells.indexOf(c)); return t.id ? this.cells[t.index].view.params() : []; },
      setParam: (p, x) => { const t = this.circuitOf(this.cells.indexOf(c)); if (t.id) this.cells[t.index].view.setParam(p, x); },
      rerun: () => { const i = this.cells.indexOf(c); if (i >= 0 && !this.running) { this.selectAt(i); this.execute(i); } },
      ask: what => this.ide.askAI?.(this.cells.indexOf(c), what),
      // circuit cells: the parameter list may have changed
      parsed: () => { for (const x of this.cells) if (kindOf(x.data) === "sweep") x.view.refresh(); },
    });
    return c;
  }
  renumber() {
    this.cells.forEach((c, i) => {
      c.gutter.textContent = this.job?.cell === c ? "[*]" : `[${i + 1}]`;
      c.gutter.title = `${kindOf(c.data)} cell · drag to move`;
    });
    for (const c of this.cells) if (RUNS.includes(kindOf(c.data))) c.view.refresh();
  }
  status() {
    if (this.host.hidden) return;  // a hidden notebook (late cell info) must not overwrite the visible tab's status
    const c = this.cells[this.sel], n = this.to - this.from + 1;
    this.ide.shell.status.set("left", !c ? "no cell selected" : n > 1 ? `cells [${this.from + 1}–${this.to + 1}] · ${n} cells selected`
      : `cell [${this.sel + 1}] · ${kindOf(c.data)}${c.info ? " · " + c.info : ""}`);
  }

  // ---- selection and modes
  // makes cell i the active one; `extend` keeps the range (Shift+Down/J, Shift+Up/K, Shift+click), moving the end the
  // active cell is at, else the range collapses to i
  selectAt(i, { keepFocus = false, extend = false, scroll = true } = {}) {
    if (!this.cells.length) { this.sel = this.from = this.to = -1; this.status(); this.ide.commands.changed(); return; }
    i = Math.max(0, Math.min(this.cells.length - 1, i));
    let { from, to } = this;
    if (!extend || this.sel < 0) from = to = i;
    else if (this.sel === to && i >= from) to = i;
    else if (this.sel === from && i <= to) from = i;
    else { from = Math.min(this.sel, i); to = Math.max(this.sel, i); }
    this.selectRange(from, to, i, { keepFocus, scroll });
  }
  selectRange(from, to, sel = to, { keepFocus = false, scroll = true } = {}) {
    Object.assign(this, { from, to, sel });
    this.cells.forEach((c, j) => c.el.classList.toggle("selected", j >= from && j <= to));
    const c = this.cells[sel];
    if (c.el.hidden) this.revealCell(sel);
    if (scroll) c.el.scrollIntoView({ block: "nearest" });
    if (!keepFocus) c.el.focus({ preventScroll: true });
    this.status();
    this.schedulePlan();
    this.ide.commands.changed();
  }
  selectId(id, opts) { const i = this.cells.findIndex(c => c.data.id === id); if (i >= 0 && (i !== this.sel || this.multi)) this.selectAt(i, opts); }
  select(delta) {  // over the cells of collapsed sections
    let i = this.sel + delta;
    while (this.cells[i]?.el.hidden) i += delta;
    this.selectAt(i >= 0 && i < this.cells.length ? i : this.sel);
  }
  extend(delta) { this.selectAt(this.sel + delta, { extend: true }); }
  selectAll() { if (this.cells.length) this.selectRange(0, this.cells.length - 1, Math.max(this.sel, 0)); }
  edit() { this.cells[this.sel]?.view.focus(); }
  leaveEditor() {
    const c = this.cells[this.sel];
    if (!c) return;
    c.view.blur?.();
    c.el.focus({ preventScroll: true });
  }
  focus() { (this.cells[this.sel]?.el || this.host).focus({ preventScroll: true }); }

  // ---- structural edits (each undoable with Z)
  state() { return { cells: this.toModel().cells, sel: this.sel, from: this.from, to: this.to }; }
  // before a structural edit: the current state goes on the undo stack and the redo stack is cleared
  snapshot() {
    this.undoStack.push(this.state());
    if (this.undoStack.length > UNDO_DEPTH) this.undoStack.shift();
    this.redoStack = [];
  }
  restore(s) {
    this.setCells(s.cells);
    if (s.sel >= 0) this.selectRange(s.from, s.to, s.sel); else this.selectAt(-1);
    this.touch();
  }
  undo() {
    const s = this.undoStack.pop();
    if (!s) return;
    this.redoStack.push(this.state());
    this.restore(s);
  }
  redo() {
    const s = this.redoStack.pop();
    if (!s) return;
    this.undoStack.push(this.state());
    this.restore(s);
  }
  get canUndo() { return this.undoStack.length > 0; }
  get canRedo() { return this.redoStack.length > 0; }

  insert(kind, where = "below", data = null) {
    this.snapshot();
    const c = this.makeCell(data || blankCell(kind));
    const at = this.sel < 0 ? this.cells.length : where === "above" ? this.sel : this.sel + 1;
    this.cells.splice(at, 0, c);
    this.host.insertBefore(c.el, this.cells[at + 1]?.el || null);
    this.renumber();
    this.selectAt(at);
    this.touch();
    return c.data.id;
  }
  // moves the selected cells by delta, as a block that stays selected
  move(delta) {
    const { from, to } = this, n = to - from + 1;
    if (this.sel < 0 || from + delta < 0 || to + delta >= this.cells.length) return;
    this.snapshot();
    const block = this.cells.splice(from, n);
    this.cells.splice(from + delta, 0, ...block);
    const before = this.cells[from + delta + n]?.el || null;
    for (const c of block) this.host.insertBefore(c.el, before);
    this.renumber();
    this.selectRange(from + delta, to + delta, this.sel + delta);
    this.touch();
  }
  // moves cell i to slot `at`: a position between cells, 0..length, counted before the move
  moveTo(i, at) {
    const to = at > i ? at - 1 : at;
    if (i < 0 || to === i) return;
    this.snapshot();
    const [c] = this.cells.splice(i, 1);
    this.cells.splice(to, 0, c);
    this.host.insertBefore(c.el, this.cells[to + 1]?.el || null);
    this.renumber();
    this.selectAt(to);
    this.touch();
  }
  // the slot a drag event points at: before the cell under the pointer; past the last cell's middle, the end
  slotAt(e) {
    const el = e.target.closest(".nb-cell");
    if (!el) return this.cells.length;
    const i = this.cells.findIndex(c => c.el === el), r = el.getBoundingClientRect();
    return i === this.cells.length - 1 && e.clientY > r.top + r.height / 2 ? this.cells.length : i;
  }
  // draws the drop line at slot `at` (-1: none)
  showSlot(at) {
    this.cells.forEach((c, j) => {
      c.el.classList.toggle("drop-before", j === at);
      c.el.classList.toggle("drop-after", at === this.cells.length && j === at - 1);
    });
  }
  // the structural edits below act on every selected cell
  remove() {
    if (this.sel < 0) return;
    this.snapshot();
    const { from } = this;
    for (const c of this.cells.splice(from, this.to - from + 1)) { c.view.destroy(); c.el.remove(); }
    this.renumber();
    this.sel = -1;
    this.selectAt(Math.min(from, this.cells.length - 1));
    this.touch();
  }
  copy() {
    if (this.sel >= 0) clipboard = this.selected.map(c => ({ ...JSON.parse(JSON.stringify(c.data)), source: c.view.source() }));
  }
  cut() { this.copy(); this.remove(); }
  // pastes the copied cells below the active one and selects them, the last one active
  paste() { if (clipboard.length) this.insertCopies(clipboard); }
  // copies of the selected cells, right below them
  duplicate() { if (this.sel >= 0) this.insertCopies(this.selected.map(c => c.data), this.to + 1); }
  // inserts fresh copies of `list` (cell data) at `at` and selects them
  insertCopies(list, at = this.sel < 0 ? this.cells.length : this.sel + 1) {
    this.snapshot();
    const fresh = list.map(d => this.makeCell({ ...JSON.parse(JSON.stringify(d)), id: newId() }));
    this.cells.splice(at, 0, ...fresh);
    const before = this.cells[at + fresh.length]?.el || null;
    for (const c of fresh) this.host.insertBefore(c.el, before);
    this.renumber();
    this.selectRange(at, at + fresh.length - 1);
    this.touch();
  }
  // replaces cell c, in place, with a fresh one built from data
  swap(c, data) {
    const fresh = this.makeCell(data);
    c.view.destroy();
    c.el.replaceWith(fresh.el);
    this.cells[this.cells.indexOf(c)] = fresh;
    return fresh;
  }
  setKind(kind) {
    const targets = this.selected.filter(c => kindOf(c.data) !== kind);
    if (!targets.length) return;
    this.snapshot();
    for (const c of targets) {
      const keep = ["markdown", "circuit"].includes(kind) && ["markdown", "circuit", "other"].includes(kindOf(c.data));
      const data = blankCell(kind, keep ? c.view.source() : "");
      data.id = c.data.id;
      this.swap(c, data);
    }
    this.renumber();
    this.selectRange(this.from, this.to, this.sel);
    this.touch();
  }
  clearOutput(cells = this.selected) {
    const outs = cells.filter(c => "output" in (c.data.metadata.qtless || {}));
    if (!outs.length) return;
    this.snapshot();
    for (const c of outs) { delete c.data.metadata.qtless.output; c.view.update?.({ stale: false, live: null }); }
    this.touch();
  }
  clearAllOutputs() { this.clearOutput(this.cells); }

  // ---- view state: line numbers (a notebook setting, metadata.qtless.line_numbers, with per-cell overrides) and
  // sections: a markdown cell starting with a heading is collapsed (metadata.qtless.collapsed)
  // to hide the cells below it up to the next heading of the same or a higher level
  static headingLevel(c) { return kindOf(c.data) === "markdown" ? parseHeadings(c.view.source())[0]?.level || 0 : 0; }
  isHeading(i) { const c = this.cells[i]; return !!c && Notebook.headingLevel(c) > 0; }
  sectionEnd(i) {  // the index after the last cell of heading i's section
    const level = Notebook.headingLevel(this.cells[i]);
    let j = i + 1;
    while (j < this.cells.length) { const l = Notebook.headingLevel(this.cells[j]); if (l > 0 && l <= level) break; j++; }
    return j;
  }
  applySections() {
    const hidden = this.cells.map(() => false);
    this.cells.forEach((c, i) => {
      const level = Notebook.headingLevel(c), on = level > 0 && !!c.data.metadata.qtless?.collapsed;
      let n = 0;
      if (on) for (let j = i + 1, end = this.sectionEnd(i); j < end; j++) { hidden[j] = true; n++; }
      c.view.section?.({ heading: level > 0, collapsed: on, hidden: n });
    });
    this.cells.forEach((c, i) => { c.el.hidden = hidden[i]; });
  }
  toggleSection(i = this.sel) {
    const c = this.cells[i];
    if (!c || !Notebook.headingLevel(c)) return;
    const q = (c.data.metadata.qtless ||= {});
    if (q.collapsed) delete q.collapsed; else q.collapsed = true;
    if (!Object.keys(q).length) delete c.data.metadata.qtless;
    this.touch();
  }
  revealCell(i) {  // expand every collapsed heading whose section hides cell i
    let n = 0;
    for (let j = i - 1; j >= 0; j--) {
      const c = this.cells[j];
      if (Notebook.headingLevel(c) && c.data.metadata.qtless?.collapsed && this.sectionEnd(j) > i) { delete c.data.metadata.qtless.collapsed; n++; }
    }
    if (n) this.touch();
  }
  // folded outputs (a run or sweep cell's metadata.qtless.collapsed: the output sits behind a one-line summary)
  toggleLines() {
    const c = this.cells[this.sel];
    if (!c) return;
    const on = c.el.classList.contains("lines-on") || (!c.el.classList.contains("lines-off") && this.meta.qtless?.line_numbers !== false);
    c.el.classList.toggle("lines-on", !on);
    c.el.classList.toggle("lines-off", on);
  }
  toggleLinesAll() {
    const q = (this.meta.qtless ||= {});
    q.line_numbers = q.line_numbers === false;
    this.host.classList.toggle("no-lines", !q.line_numbers);
    for (const c of this.cells) c.el.classList.remove("lines-on", "lines-off");
    this.touch();
  }
  static fold(c, on) {
    const q = c.data.metadata.qtless;
    if (!RUNS.includes(kindOf(c.data)) || !!q.collapsed === on) return false;
    if (on) q.collapsed = true; else delete q.collapsed;
    c.view.refresh();
    return true;
  }
  foldOutput() {
    const c = this.cells[this.sel];
    if (c && Notebook.fold(c, !c.data.metadata.qtless.collapsed)) this.touch();
  }
  foldAll(on) {
    let n = 0;
    for (const c of this.cells) if (Notebook.fold(c, on)) n++;
    if (n) this.touch();
  }
  // joins the selected cells (one selected: with the cell below) into the first, texts a blank line apart;
  // markdown cells or circuit cells, of one kind. Circuits keep one header: declarations the first cell
  // already makes are dropped from the others.
  merge() {
    const cells = this.multi ? this.selected : this.cells.slice(this.sel, this.sel + 2);
    const kind = cells[0] && kindOf(cells[0].data);
    const say = m => this.ide.shell.status.set("middle", m);
    if (this.sel < 0 || cells.length < 2) return say("Nothing to merge with");
    if (!TEXT.includes(kind) || cells.some(c => kindOf(c.data) !== kind)) return say("Merge needs markdown cells, or circuit cells, of one kind");
    this.snapshot();
    const [first, ...rest] = cells, i = this.cells.indexOf(first);
    const texts = [first.view.source(), ...rest.map(c => (kind === "circuit" ? dropDecls(c.view.source(), first.view.source()) : c.view.source()))];
    this.swap(first, { ...JSON.parse(JSON.stringify(first.data)), source: texts.reduce(joinText) });
    for (const c of rest) { this.cells.splice(this.cells.indexOf(c), 1); c.view.destroy(); c.el.remove(); }
    this.renumber();
    this.selectAt(i);
    this.touch();
  }
  // splits the active markdown or circuit cell at its cursor into two cells of its kind and edits the second;
  // the second circuit repeats the declarations so that both still parse
  split() {
    const c = this.cells[this.sel], kind = c && kindOf(c.data);
    const say = m => this.ide.shell.status.set("middle", m);
    if (!c || !TEXT.includes(kind)) return say("Only markdown and circuit cells split");
    const at = c.view.cursor?.();
    if (at == null) return say("Edit the cell and put the cursor where it should split");
    const text = c.view.source(), i = this.sel;
    let head = text.slice(0, at).replace(/\n+$/, ""), tail = text.slice(at).replace(/^\n+/, "");
    if (kind === "circuit") { tail = [...head.split("\n").filter(l => DECL.test(l)), tail].join("\n"); head += "\n"; }
    this.snapshot();
    this.swap(c, { ...JSON.parse(JSON.stringify(c.data)), source: head });
    const below = this.makeCell({ ...blankCell(kind, tail), metadata: JSON.parse(JSON.stringify(c.data.metadata)), source: tail });
    this.cells.splice(i + 1, 0, below);
    this.host.insertBefore(below.el, this.cells[i + 2]?.el || null);
    this.renumber();
    this.selectAt(i + 1);
    this.edit();
    this.touch();
  }

  // ---- what a run or sweep cell runs on
  // the circuit cell a run or sweep cell at index i uses: the one it names, else the nearest above
  circuitOf(i) {
    if (i < 0) return { error: "not in the notebook" };
    const want = this.cells[i].data.metadata.qtless?.circuit;
    if (want) {
      const j = this.cells.findIndex(x => x.data.id === want && kindOf(x.data) === "circuit");
      return j >= 0 ? { id: want, index: j } : { error: `circuit ${want} is not in this notebook` };
    }
    for (let j = i - 1; j >= 0; j--) if (kindOf(this.cells[j].data) === "circuit") return { id: this.cells[j].data.id, index: j };
    return { error: "no circuit cell above" };
  }
  // the request a run or sweep cell makes (without device, record, project, job), or {error}
  inputs(i) {
    const t = this.circuitOf(i);
    if (t.error) return t;
    const q = this.cells[i].data.metadata.qtless, circ = this.cells[t.index];
    const params = { ...circ.data.metadata.qtless.params };
    const base = { qasm: circ.view.source(), observable: (q.observable || "").trim() };
    if (q.kind === "run") {
      return { ...base, params, shots: q.shots || null, depolarizing: q.noise || 0, method: q.method || "auto",
        max_bond: q.accuracy?.max_bond || null, min_coeff: q.accuracy?.min_coeff || null };
    }
    delete params[q.param];
    return { ...base, params, param: q.param, start: q.start, stop: q.stop, points: q.points };
  }
  refreshStale() {
    this.cells.forEach((c, i) => {
      if (!RUNS.includes(kindOf(c.data))) return;
      const out = c.data.metadata.qtless.output;
      const inp = out ? this.inputs(i) : null;
      const stale = !!out && (inp.error ? true : out.hash !== inputHash(inp));
      if (stale !== !!c.stale) { c.stale = stale; c.view.update({ stale }); }
    });
  }
  device() { return this.ide.device?.() || null; }

  // ---- the selected run cell's plan, kept current while it is selected
  schedulePlan(force = false) {
    clearTimeout(this.planTimer);
    const c = this.cells[this.sel];
    if (!c || kindOf(c.data) !== "run") return;
    this.planTimer = setTimeout(() => this.planCell(c, force), force ? 0 : PLAN_MS);
  }
  async planCell(c, force) {
    const i = this.cells.indexOf(c);
    if (i < 0) return;
    const inp = this.inputs(i);
    const key = inp.error ? null : inputHash({ ...inp, device: this.device() });
    if (!force && key && key === c.planKey) return;
    c.planKey = key;
    let plan;
    if (inp.error) plan = { error: inp.error };
    else if (!inp.observable && !inp.shots) plan = { error: "give an observable, shots, or both" };
    else {
      try { plan = (await api("/api/plan", { ...inp, device: this.device() })).plan; } catch (e) { plan = { error: e.message }; }
    }
    if (c.planKey !== key) return;  // the inputs changed while this plan was asked for
    c.view.update({ plan });
    c.info = plan.error ? "no plan" : `${plan.method} · ${plan.exact ? "exact" : "approximate"}`;
    if (this.cells[this.sel] === c) this.status();
  }
  plan() {
    const c = this.cells[this.sel];
    if (!c) return;
    if (kindOf(c.data) === "run") this.schedulePlan(true);
    else this.ide.shell.status.set("middle", "Plan only works on a run cell");
  }

  // ---- running
  // runs cell i; resolves to whether it succeeded (Run all stops at the first false)
  async execute(i) {
    const c = this.cells[i], kind = kindOf(c.data);
    if (kind === "markdown") { c.view.run(); return true; }
    if (kind === "circuit") return c.view.run();
    if (!RUNS.includes(kind)) return true;
    const q = c.data.metadata.qtless, inp = this.inputs(i), at = new Date().toISOString();
    const finish = (output, live = null) => {
      q.output = output;
      c.stale = false;
      c.view.update({ running: false, stale: false, live });
      this.touch();
      return !output.error;
    };
    const fail = (error, extra = {}) => finish({ error, hash: inp.error ? null : inputHash(inp), at, ...extra });
    if (inp.error) return fail(inp.error);
    // the cell counts as running from here, while its circuit is checked too
    this.job = { cell: c, id: newJobId() };
    c.el.classList.add("running");
    c.view.update({ running: true });
    this.renumber();
    this.ide.commands.changed();
    try {
      const circ = this.cells[this.circuitOf(i).index];
      if (await circ.view.run() === false) return fail(`circuit [${this.cells.indexOf(circ) + 1}] has an error: ${circ.view.error()}`);
      if (kind === "run" && !inp.observable && !inp.shots) return fail("give an observable, shots, or both");
      if (kind === "sweep" && !inp.observable) return fail("a sweep needs an observable");
      if (kind === "sweep" && !inp.param) return fail("choose a parameter to sweep");
      if (this.job.stop) return fail("stopped before it started", { stopped: true });
      const hash = inputHash(inp);
      const body = { ...inp, device: this.device(), record: true, project: this.meta.qtless?.project || null, job: this.job.id };
      if (kind === "run") {
        const r = await api("/api/run", body);
        c.view.update({ plan: r.plan });
        return finish({ run_id: r.run_id, value: r.expectation, exactness: r.exactness, method: r.plan.method,
          wall_s: r.seconds, at, hash, shots: r.shots ?? null, distinct: r.distinct ?? null }, r);
      }
      const r = await api("/api/sweep", body);
      return finish({ run_id: r.run_id, param: r.param, x: r.x, y: r.y, exactness: r.exactness, how: r.how,
        wall_s: r.seconds, at, hash });
    } catch (e) {
      return fail(e.message, e.data?.stopped ? { stopped: true, run_id: e.data.run_id || null } : {});
    } finally {
      this.job = null;
      c.el.classList.remove("running");
      this.renumber();
      this.ide.commands.changed();
    }
  }
  async runRange(from, to) {
    if (this.running) { this.ide.shell.status.set("middle", "cells are already running"); return; }
    this.batch = { stop: false };
    this.ide.commands.changed();
    try {
      for (let i = from; i < Math.min(to, this.cells.length); i++) {
        if (this.batch.stop) { this.ide.shell.status.set("middle", `stopped before cell [${i + 1}]`); break; }
        if (!(await this.execute(i))) {
          this.selectAt(i);
          this.ide.shell.status.set("middle", `stopped at cell [${i + 1}]: it failed`);
          break;
        }
      }
    } finally {
      this.batch = null;
      this.ide.commands.changed();
    }
  }
  runAll() { return this.runRange(0, this.cells.length); }
  runAbove() { return this.runRange(0, this.sel); }
  runBelow() { return this.runRange(Math.max(this.sel, 0), this.cells.length); }
  stop() {
    if (this.batch) this.batch.stop = true;
    if (this.job) {
      this.job.stop = true;  // a cell still checking its circuit does not send its run
      api("/api/cancel", { job: this.job.id }).catch(() => {});
    }
  }
  setMethod(m) {
    const c = this.cells[this.sel];
    if (c && kindOf(c.data) === "run") c.view.setMethod(m);
  }

  // Jupyter's three run keys: Ctrl+Enter stays, Shift+Enter advances (a new cell after the
  // last), Alt+Enter inserts a new cell below and edits it
  run({ advance = false, insert = false } = {}) {
    const c = this.cells[this.sel];
    if (!c) return;
    if (this.multi) { this.runRange(this.from, this.to + 1); return; }
    if (RUNS.includes(kindOf(c.data))) {
      if (this.running) this.ide.shell.status.set("middle", "a cell is already running");
      else this.execute(this.sel);
    } else c.view.run?.();
    const next = kindOf(c.data) === "markdown" ? "markdown" : "circuit";
    if (insert) { this.insert(next, "below"); this.edit(); }
    else if (advance) {
      if (this.sel === this.cells.length - 1) this.insert(next, "below");
      else this.select(1);
    } else this.leaveEditor();
  }

  // ---- the workspace
  // the file's contents again (Revert, or Reload after a stale save): cells, metadata, no undo
  replaceModel(model) {
    this.stop();
    this.meta = model.metadata;
    this.extra = Object.fromEntries(Object.entries(model).filter(([k]) => !["cells", "metadata", "nbformat", "nbformat_minor"].includes(k)));
    this.undoStack = [];
    this.redoStack = [];
    this.sel = -1;
    this.setCells(model.cells);
    if (this.cells.length) this.selectAt(0);
    this.refreshStale();
    this.markSaved();
    this.ide.commands.changed();
  }
  get project() { return this.meta.qtless?.project || null; }
  set project(name) {
    (this.meta.qtless ||= { version: 1 }).project = name || null;
    this.touch();
  }
  // a stored run (/api/runs/get) as a circuit cell and a run cell below the selection, with the
  // run's result as the run cell's output: current, since its inputs are the run's own
  // a circuit cell and a run or sweep cell on it, below the selection, not yet run
  insertPair(qasm, params, meta) {
    const circ = blankCell("circuit", qasm);
    circ.metadata.qtless.params = { ...(params || {}) };
    const q = { ...blankCell(meta.kind).metadata.qtless, ...meta, circuit: circ.id };
    const second = { cell_type: "raw", id: newId(), metadata: { qtless: q }, source: summary(q) };
    this.snapshot();
    const at = this.sel < 0 ? this.cells.length : this.sel + 1;
    const made = [circ, second].map(d => this.makeCell(d));
    this.cells.splice(at, 0, ...made);
    for (const c of made) this.host.insertBefore(c.el, this.cells[at + 2]?.el || null);
    this.renumber();
    this.selectAt(at + 1);
    this.touch();
    return second.id;
  }

  insertStoredRun(rec) {
    const circ = blankCell("circuit", rec.qasm);
    circ.metadata.qtless.params = { ...(rec.params || {}) };
    const o = rec.options || {};
    const q = { kind: "run", circuit: circ.id, observable: rec.observable || "", shots: rec.shots || null,
      noise: o.depolarizing || null, method: rec.method || "auto",
      accuracy: o.max_bond || o.min_coeff ? { max_bond: o.max_bond || null, min_coeff: o.min_coeff || null } : null };
    const run = { cell_type: "raw", id: newId(), metadata: { qtless: q }, source: summary(q) };
    this.snapshot();
    const at = this.sel < 0 ? this.cells.length : this.sel + 1;
    const made = [circ, run].map(d => this.makeCell(d));
    this.cells.splice(at, 0, ...made);
    for (const c of made) this.host.insertBefore(c.el, this.cells[at + 2]?.el || null);
    const inp = this.inputs(at + 1);
    q.output = { run_id: rec.id, value: rec.expectation ?? null, exactness: rec.exactness, method: rec.method,
      wall_s: rec.seconds ?? null, at: rec.created_at, hash: inp.error ? null : inputHash(inp), shots: rec.shots || null,
      distinct: null };
    made[1].view.update({ stale: false, live: null });
    this.renumber();
    this.selectAt(at + 1);
    this.touch();
    return run.id;
  }

  // A notebook proposal's ops (checked by the server, qtless/proposals.py), as one undo step:
  // insert, edit (a source, a circuit's symbol values, or run and sweep settings) and delete; nothing
  // changes if one fails.
  applyOps(ops) {
    this.snapshot();
    const index = id => {
      const i = this.cells.findIndex(c => c.data.id === id);
      if (i < 0) throw new Error(`no cell ${id} in the notebook`);
      return i;
    };
    const settings = op => Object.fromEntries(Object.entries(op).filter(([k]) => !["op", "id", "after", "kind", "source", "params"].includes(k)));
    const withParams = (data, op) => (op.params ? { ...data, metadata: { ...data.metadata, qtless: { ...data.metadata.qtless,
      params: { ...data.metadata.qtless?.params, ...op.params } } } } : data);
    const cellData = (data, q) => ({ ...data, metadata: { ...data.metadata, qtless: q }, source: summary(q) });
    let last = -1;
    try {
      for (const op of ops) {
        if (op.op === "insert") {
          if (this.cells.some(c => c.data.id === op.id)) throw new Error(`cell id ${op.id} is already taken`);
          const data = ["markdown", "circuit"].includes(op.kind) ? withParams({ ...blankCell(op.kind, op.source), id: op.id }, op)
            : cellData({ cell_type: "raw", id: op.id, metadata: {} }, { ...blankCell(op.kind).metadata.qtless, ...settings(op) });
          const at = op.after == null ? this.cells.length : op.after === "start" ? 0 : index(op.after) + 1;
          const c = this.makeCell(data);
          this.cells.splice(at, 0, c);
          this.host.insertBefore(c.el, this.cells[at + 1]?.el || null);
          last = at;
        } else if (op.op === "edit") {
          const i = index(op.id), old = this.cells[i], kind = kindOf(old.data);
          const data = ["markdown", "circuit"].includes(kind) ? withParams({ ...old.data, source: "source" in op ? op.source : old.view.source() }, op)
            : cellData(old.data, { ...old.data.metadata.qtless, ...settings(op) });
          const fresh = this.makeCell(data);
          old.view.destroy();
          old.el.replaceWith(fresh.el);
          this.cells[i] = fresh;
          last = i;
        } else if (op.op === "delete") {
          const i = index(op.id);
          const [c] = this.cells.splice(i, 1);
          c.view.destroy();
          c.el.remove();
          last = Math.min(i, this.cells.length - 1);
        } else {
          throw new Error(`unknown op ${op.op}`);
        }
      }
    } catch (e) {
      this.undo();
      throw e;
    }
    this.renumber();
    this.sel = -1;
    this.selectAt(Math.max(0, last));
    this.touch();
  }

  touch() {
    if (!this.dirty) { this.dirty = true; this.onDirty(true); }
    this.refreshStale();
    this.applySections();
    this.schedulePlan();
    this.ide.commands.changed();
  }
  markSaved() { this.dirty = false; this.onDirty(false); }
  show(on) { this.host.hidden = !on; if (on) this.status(); }
  destroy() { this.stop(); clearTimeout(this.planTimer); for (const c of this.cells) c.view.destroy(); this.host.remove(); }
}
