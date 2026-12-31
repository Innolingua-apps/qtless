// Notebook proposals in the AI pane. The model's notebook_propose call comes back (checked
// by the server, qtless/proposals.py) as {proposal, ops, run, note}; here it becomes a box in the
// chat with the changes listed and Apply / Reject (Apply all when several wait), and diffs on the
// notebook: an edited cell shows its old and new text side by side, a deleted one is struck through,
// a new one shows as a ghost cell. Apply edits the notebook (one undo step) and runs the cells in
// `run`; what became of each proposal goes with the next message (`reports`). With Auto-apply on
// (per chat, off by default) a proposal applies itself unless it deletes a cell.
import { summary } from "./notebook.js";

const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const SETTINGS = ["circuit", "observable", "shots", "noise", "method", "param", "start", "stop", "points"];
const settingsOf = op => Object.fromEntries(Object.entries(op).filter(([k]) => SETTINGS.includes(k)));
const AUTO_KEY = "qtless.autoApply.";
const values = params => Object.entries(params || {}).map(([k, v]) => `${k}=${v}`).join(", ");
const withValues = (src, params) => (values(params) ? `${src.trimEnd()}\n// values: ${values(params)}` : src);

function opLine(op) {
  if (op.op === "delete") return ["del", `Delete #${op.id}`];
  if (op.op === "edit") {
    const s = settingsOf(op);
    const what = [..."source" in op ? ["new source"] : [], ...op.params ? [`values ${values(op.params)}`] : [],
      ...Object.entries(s).map(([k, v]) => `${k} ${v}`)];
    return ["edit", `Edit #${op.id}: ${what.join(", ")}`];
  }
  const where = op.after == null ? "at the end" : op.after === "start" ? "at the start" : `after #${op.after}`;
  return ["ins", `Insert ${op.kind} #${op.id} ${where}${op.params ? ` with ${values(op.params)}` : ""}`];
}

export function createProposals({ nb, chatId }) {
  const items = new Map();  // proposal id -> {p, box, status, overlays}
  let reports = [];         // waiting for the next message
  let autoNew = false;      // Auto-apply for a chat that has no id yet

  const autoKey = () => (chatId() ? AUTO_KEY + chatId() : null);
  const auto = {
    get() {  // the chat's own choice, else the one made before it had an id (or this session's)
      const k = autoKey();
      let v = null;
      try { v = k && localStorage.getItem(k); } catch { /* storage blocked: this session's choice */ }
      return v === "1" ? true : v === "0" ? false : autoNew;
    },
    set(on) {
      const k = autoKey();
      autoNew = on;
      try { if (k) localStorage.setItem(k, on ? "1" : "0"); } catch { /* the toggle still works for now */ }
    },
  };

  // ---- diffs on the notebook
  function cellEl(id) { return nb()?.host.querySelector(`.nb-cell[data-id="${CSS.escape(id)}"]`) || null; }
  function overlay(item) {
    const n = nb();
    if (!n) return;
    const cellText = id => { const c = n.cells.find(x => x.data.id === id); return c ? c.view.source() : ""; };
    let lastGhost = new Map();  // new id -> its ghost element, for inserts after a new cell
    for (const op of item.p.ops) {
      if (op.op === "delete") {
        const e = cellEl(op.id);
        if (e) { e.classList.add("nb-proposed-delete"); e.dataset.proposal = item.p.proposal; item.overlays.push(() => e.classList.remove("nb-proposed-delete")); }
      } else if (op.op === "edit") {
        const e = cellEl(op.id);
        if (!e) continue;
        const c = n.cells.find(x => x.data.id === op.id);
        const old = c.data.metadata?.qtless || {};
        const after = "source" in op || op.params
          ? withValues("source" in op ? op.source : cellText(op.id), op.params && { ...old.params, ...op.params })
          : summary({ ...old, ...settingsOf(op) });
        const d = el("div", "nb-diff");
        d.dataset.proposal = item.p.proposal;
        const side = (cls, title, text) => { const b = el("div", cls); b.append(el("div", "nb-diff-title small", title), el("pre", "", text)); return b; };
        d.append(side("nb-diff-old", "Now", withValues(cellText(op.id), op.params && old.params)), side("nb-diff-new", "Proposed", after));
        (e.querySelector(".nb-body") || e).append(d);
        item.overlays.push(() => d.remove());
      } else {
        const g = el("div", "nb-ghost");
        g.dataset.proposal = item.p.proposal;
        g.append(el("div", "nb-diff-title small", `+ new ${op.kind} cell #${op.id}`),
          el("pre", "", "source" in op ? withValues(op.source, op.params) : summary({ kind: op.kind, ...settingsOf(op) })));
        const anchor = op.after == null ? null : op.after === "start" ? "start" : lastGhost.get(op.after) || cellEl(op.after);
        if (anchor === "start") n.host.prepend(g);
        else if (anchor) anchor.after(g);
        else n.host.append(g);
        lastGhost.set(op.id, g);
        item.overlays.push(() => g.remove());
      }
    }
  }
  function clearOverlay(item) { for (const undo of item.overlays.splice(0)) undo(); }

  // ---- apply and reject
  async function apply(item, how = "applied") {
    if (item.status !== "waiting") return;
    const n = nb();
    if (!n) return setStatus(item, "error", "no notebook is open");
    if (n.running) return setStatus(item, "error", "cells are running; try again when they finish");
    clearOverlay(item);
    try {
      n.applyOps(item.p.ops);
    } catch (e) {
      overlay(item);
      return setStatus(item, "error", `cannot apply: ${e.message || e}`);
    }
    setStatus(item, "running", item.p.run.length ? "applied; running…" : "applied");
    const ran = [];
    for (const id of item.p.run) {
      const i = n.cells.findIndex(c => c.data.id === id);
      if (i < 0) { ran.push({ id, ok: false, error: "not in the notebook" }); continue; }
      n.selectAt(i);
      const ok = await n.execute(i);
      const out = n.cells[i]?.data.metadata.qtless?.output;
      ran.push(ok ? { id, ok } : { id, ok, error: out?.error || "failed" });
    }
    reports.push({ proposal: item.p.proposal, status: how, ran });
    const failed = ran.filter(r => !r.ok).length;
    setStatus(item, how, (how === "auto-applied" ? "Applied automatically" : "Applied") +
      (ran.length ? `; ran ${ran.length} cell${ran.length > 1 ? "s" : ""}${failed ? `, ${failed} failed` : ""}` : ""));
  }
  function reject(item) {
    if (item.status !== "waiting") return;
    clearOverlay(item);
    reports.push({ proposal: item.p.proposal, status: "rejected", ran: [] });
    setStatus(item, "rejected", "Rejected");
  }
  function setStatus(item, status, text) {
    if (status !== "error") item.status = status;
    item.box.dataset.status = item.status;
    item.box.querySelector(".proposal-status").textContent = text;
    for (const b of item.box.querySelectorAll(".proposal-actions button")) b.hidden = item.status !== "waiting";
    drawApplyAll();
  }
  const waiting = () => [...items.values()].filter(i => i.status === "waiting");
  function drawApplyAll() {
    const n = waiting().length;
    for (const i of items.values()) {
      const b = i.box.querySelector(".apply-all");
      b.hidden = i.status !== "waiting" || n < 2;
      b.textContent = `Apply all (${n})`;
    }
  }

  // ---- the box in the chat
  function proposal(p, { replay = false } = {}) {
    const box = el("div", "proposal");
    box.dataset.proposal = p.proposal;
    const head = el("div", "proposal-head");
    head.append(el("b", "", "Proposed notebook changes"), el("span", "muted small", p.note || ""));
    const list = el("ul", "proposal-ops small");
    for (const op of p.ops) { const [cls, text] = opLine(op); list.append(el("li", cls, text)); }
    if (p.run.length) list.append(el("li", "run", `Then run ${p.run.map(id => `#${id}`).join(", ")}`));
    const actions = el("div", "proposal-actions");
    const btn = (cls, text, fn) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", fn); return b; };
    const item = { p, box, status: "waiting", overlays: [] };
    actions.append(btn("apply primary", "Apply", () => apply(item)), btn("reject", "Reject", () => reject(item)),
      btn("apply-all linkish small", "Apply all", async () => { for (const i of waiting()) await apply(i); }));
    box.append(head, list, actions, el("div", "proposal-status muted small"));
    items.set(p.proposal, item);
    overlay(item);
    setStatus(item, "waiting", p.ops.some(o => o.op === "delete") && auto.get() ? "Deletes a cell, so it waits for you" : "");
    if (!replay && auto.get() && !p.ops.some(o => o.op === "delete")) setTimeout(() => apply(item, "auto-applied"));
    return box;
  }

  return {
    proposal,
    auto,
    // the reports for the next message; they go once
    reports() { const r = reports; reports = []; return r; },
    // a saved chat says what became of its proposals
    reported(list) {
      for (const r of list || []) {
        const item = items.get(r.proposal);
        if (!item || item.status !== "waiting") continue;
        clearOverlay(item);
        setStatus(item, r.status, r.status === "rejected" ? "Rejected" : "Applied");
      }
    },
    // the chat has its id now: a choice made before keeps to it
    started() { auto.set(auto.get()); },
    reset() { for (const i of items.values()) clearOverlay(i); items.clear(); reports = []; autoNew = false; },
  };
}
