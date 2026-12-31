// Tutorials: the left pane's second view (the rail's book button, View → Tutorials, Help → Tutorials).
// It lists /api/tutorials by chapter, each tutorial with its one-line summary. A click or Enter opens
// an untitled copy of the notebook titled after the tutorial, so the reader can change and run it
// freely and Save as keeps their version; the opened ones are ticked (kept in localStorage).
import { api } from "../shared/api.js";
import { loads } from "./notebook.js";
import { openNote } from "./palette.js";
import { esc } from "../shared/dom.js";

const KEY = "qtless.tutorials.opened";

function openedIds() {
  try { const v = JSON.parse(localStorage.getItem(KEY) || "[]"); return new Set(Array.isArray(v) ? v : []); } catch { return new Set(); }
}
function markOpened(id) {
  const s = openedIds();
  s.add(id);
  try { localStorage.setItem(KEY, JSON.stringify([...s])); } catch { /* private mode: the tick is not kept */ }
}

export function createTutorials({ files, el }) {
  let index = null;

  async function refresh() {
    try { index = await api("/api/tutorials"); } catch (e) { el.innerHTML = `<p class="pane-empty">${esc(e.message)}</p>`; return; }
    const done = openedIds();
    if (!index.chapters?.length) { el.innerHTML = '<p class="pane-empty">No tutorials are installed.</p>'; return; }
    el.innerHTML = index.chapters.map(c => `<section class="tut-chapter"><h3 class="tut-chapter-title">${esc(c.title)}</h3>` +
      c.tutorials.map(t => `<button type="button" class="tut-item${done.has(t.id) ? " opened" : ""}" data-id="${esc(t.id)}" data-file="${esc(t.file)}" title="Open a copy of “${esc(t.title)}”">` +
        `<span class="tut-tick" aria-hidden="true"></span><span class="tut-text"><span class="tut-title">${esc(t.title)}</span>` +
        `<span class="tut-summary">${esc(t.summary)}</span></span></button>`).join("") + "</section>").join("");
  }

  async function open(id) {
    const t = index?.chapters.flatMap(c => c.tutorials).find(x => x.id === id);
    if (!t) return;
    let model;
    try {
      const r = await fetch(`tutorials/${encodeURIComponent(t.file)}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      model = loads(await r.text());
    } catch (e) { return openNote(document, "Could not open the tutorial", `<p>${esc(e.message || e)}</p>`); }
    files.openModel(`${t.title}.ipynb`, model);  // a copy: not a workspace file until saved
    markOpened(id);
    el.querySelector(`.tut-item[data-id="${CSS.escape(id)}"]`)?.classList.add("opened");
  }

  el.addEventListener("click", e => { const b = e.target.closest(".tut-item"); if (b) open(b.dataset.id); });
  // Enter or Space on a focused tutorial opens it here, before the notebook's keys see it
  el.addEventListener("keydown", e => {
    const b = e.target.closest?.(".tut-item");
    if (!b || (e.key !== "Enter" && e.key !== " ") || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    e.preventDefault();
    e.stopPropagation();
    open(b.dataset.id);
  });
  refresh();
  return { refresh, open, focus: () => (el.querySelector(".tut-item") || el).focus() };
}
