// Documents: each tab is a Notebook or a TextDoc (.md, .txt, .json) and, once saved, a
// workspace file (/api/fs). Open, Save (Ctrl/Cmd+S), Save as, Revert; a save that finds the file
// changed on disk (409) asks to overwrite or reload. A .qasm file opens as a one-circuit-cell view
// and saves back as QASM. Unsaved documents are kept as recovery drafts in localStorage every 2 s,
// and offered back after a reload or a crash. Each page beats a heartbeat while open, and only
// drafts whose page has stopped are offered, so another open page's work is not restored twice.
// Autosave writes every dirty document that has a file every 2 min (File > Autosave…: off, 30 s,
// 2 min, 5 min; kept in localStorage); a failing autosave is said once and left to Save.
import { api } from "../shared/api.js";
import { esc } from "../shared/dom.js";
import { Notebook, kindOf, loads, dumps, fromQasm, newId } from "./notebook.js";
import { TextDoc } from "./textdoc.js";
import { ask, askText, openNote } from "./palette.js";

const DRAFT = "qtless.draft.";  // + draft id -> {path, title, type, mtime, text, at, page}
const DRAFT_MS = 2000;
const PAGE = "qtless.page.";    // + page id -> last heartbeat (ms)
const TABS = "qtless.tabs.v1";  // {workspace, open: [{path} | {title, type, text}], active} -> reopened on load
const BEAT_MS = 5000, GONE_MS = 15000;
const AUTOSAVE = "qtless.autosave.v1";  // seconds between autosaves; 0 = off
const RECENT = "qtless.recent.v1";      // {workspace, paths}: File > Open recent, newest first, at most ten
const RECENT_N = 10;
const AUTOSAVE_S = 120;
const base = path => path.split("/").pop();
// what a workspace path holds: a notebook, one circuit, or text (every other workspace type)
export const typeOf = path => (/\.qasm$/i.test(path) ? "qasm" : /\.ipynb$/i.test(path) ? "ipynb" : "text");
const TEXT_EXT = /\.(md|txt|json)$/i;

function store(fn) { try { return fn(localStorage); } catch { return null; } }

export function createFiles({ ide, shell, host }) {
  const views = new Map();      // tab id -> Notebook or TextDoc
  const docs = new Map();       // tab id -> {path, mtime, type, draft, drafted}
  const listeners = [];         // workspace changed (saved a new file, renamed, ...)
  let untitled = 0;
  const changed = () => listeners.forEach(f => f());
  const say = text => shell.status.set("middle", text);
  const fail = (what, e) => openNote(document, what, `<p>${esc(e.message || e)}</p>`);

  // ---- tabs
  function mount(title, make, doc) {
    const id = `nb-${newId()}`;
    host.querySelector(":scope > .pane-empty")?.remove();
    const el = document.createElement("div");
    el.hidden = true;
    host.append(el);
    docs.set(id, { path: null, mtime: null, type: "ipynb", draft: newId(), drafted: null, ...doc });
    views.set(id, make(el, d => shell.tabs.setDirty(id, d)));
    shell.tabs.add({ id, title, tip: docs.get(id).path || title });
    return id;
  }
  const openModel = (title, model, doc = {}) => mount(title, (el, onDirty) => new Notebook({ host: el, ide, model, onDirty }), doc);
  const openText = (title, text, doc = {}) => mount(title, (el, onDirty) => new TextDoc({ host: el, ide, text, onDirty }), { ...doc, type: "text" });
  const untitledName = () => `Untitled-${++untitled}.ipynb`;
  const newUntitled = model => openModel(untitledName(), model);

  shell.tabs.onActivate(id => {
    for (const [tid, v] of views) v.show(tid === id, shell.tabs.title(tid));
    const v = views.get(id) || null;
    ide.notebook = v && !v.isText ? v : null;
    v?.focus();
    if (!v) shell.status.set("left", "no notebook open");
  });
  shell.tabs.onClose(id => {
    dropDraft(docs.get(id));  // closing a dirty tab was confirmed: its changes are let go
    views.get(id)?.destroy();
    views.delete(id);
    docs.delete(id);
  });

  const tabOf = path => [...docs].find(([, d]) => d.path === path)?.[0] || null;
  const active = () => shell.tabs.active();

  // ---- reading and writing
  const modelOf = (text, type) => (type === "text" ? text : type === "qasm" ? fromQasm(text) : loads(text));

  // the file's text, or {error} when this document cannot be that kind of file
  function textOf(view, type) {
    if (view.isText) return type === "text" ? { text: view.export() } : { error: "A text file is saved as .md, .txt or .json." };
    if (type === "text") return { error: "A notebook is saved as .ipynb, or as .qasm when it holds one circuit cell." };
    if (type !== "qasm") return { text: view.export() };
    const nb = view;
    const model = nb.toModel();
    const circuits = model.cells.filter(c => kindOf(c) === "circuit");
    if (model.cells.length !== 1 || circuits.length !== 1) {
      return { error: "A .qasm file holds one circuit cell and nothing else. Save as a notebook (.ipynb) to keep the other cells." };
    }
    return { text: circuits[0].source.endsWith("\n") ? circuits[0].source : circuits[0].source + "\n" };
  }

  async function open(path, { quiet = false } = {}) {
    const have = tabOf(path);
    if (have) { shell.tabs.activate(have); if (!quiet) remember(path); return have; }  // opened again: newest
    try {
      const r = await api("/api/fs/read", { path });
      const type = typeOf(path);
      if (!quiet) remember(r.path);  // a reopen after a reload is not a new visit
      if (type === "text") return openText(base(path), r.text, { path: r.path, mtime: r.mtime });
      return openModel(base(path), modelOf(r.text, type), { path: r.path, mtime: r.mtime, type });
    } catch (e) {
      if (!quiet) fail(`Could not open ${path}`, e);
      return null;
    }
  }

  // ---- the open tabs come back after a reload: workspace files by path, clean untitled documents by
  // content (a dirty one is a draft, which wins); remembered per workspace once /api/info names it
  let wsKey = null;
  function keepTabs() {
    if (wsKey === null) return;
    const open = [];
    let activeAt = -1;
    for (const id of shell.tabs.list()) {
      const d = docs.get(id), v = views.get(id);
      if (!d || (!d.path && v.dirty)) continue;
      if (id === active()) activeAt = open.length;
      open.push(d.path ? { path: d.path } : { title: shell.tabs.title(id), type: d.type, text: v.export() });
    }
    store(s => s.setItem(TABS, JSON.stringify({ workspace: wsKey, open, active: activeAt })));
  }
  async function restoreTabs(workspace) {
    wsKey = workspace ?? "";
    recentCache = null;
    const rec = store(s => { try { return JSON.parse(s.getItem(TABS)); } catch { return null; } });
    if (!rec || rec.workspace !== wsKey || !Array.isArray(rec.open)) return 0;
    const missing = [];
    let activeId = null;
    for (const [i, t] of rec.open.entries()) {
      let id = null;
      if (t.path) {
        id = await open(t.path, { quiet: true });
        if (!id) missing.push(t.path);
      } else if (typeof t.text === "string") {
        try {
          id = t.type === "text" ? openText(t.title, t.text) : openModel(t.title, loads(t.text));
          untitled = Math.max(untitled, Number(/^Untitled-(\d+)/.exec(t.title)?.[1]) || 0);
        } catch { /* a broken entry is skipped */ }
      }
      if (id && i === rec.active) activeId = id;
    }
    if (activeId) shell.tabs.activate(activeId);
    if (missing.length) say(`not reopened (missing): ${missing.join(", ")}`);
    return shell.tabs.list().length;
  }
  shell.tabs.onActivate(keepTabs);
  shell.tabs.onClose(keepTabs);
  listeners.push(keepTabs);
  addEventListener("pagehide", keepTabs);

  // ---- File > Open recent: the workspace files opened or saved here, newest first, at most ten;
  // remembered per workspace like the tabs, so a missing one can still be listed (greyed)
  let recentCache = null;
  function recent() {
    if (wsKey === null) return [];
    if (!recentCache) {
      const r = store(s => { try { return JSON.parse(s.getItem(RECENT)); } catch { return null; } });
      recentCache = r && r.workspace === wsKey && Array.isArray(r.paths) ? r.paths.filter(p => typeof p === "string") : [];
    }
    return recentCache;
  }
  const keepRecent = paths => { recentCache = paths; store(s => s.setItem(RECENT, JSON.stringify({ workspace: wsKey, paths }))); };
  function remember(path) {
    if (wsKey === null || !path) return;
    keepRecent([path, ...recent().filter(p => p !== path)].slice(0, RECENT_N));
  }
  // which of `paths` are still on disk: one listing per folder
  async function existing(paths) {
    const have = new Set();
    const dirs = [...new Set(paths.map(p => (p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "")))];
    await Promise.all(dirs.map(async d => {
      try { for (const e of (await api("/api/fs/list", { path: d })).entries) have.add(e.path); } catch { /* the folder is gone */ }
    }));
    return paths.filter(p => have.has(p));
  }

  // an autosave (auto) never asks: a failure is said once in the status bar and the document is
  // left to Save until a write or a revert succeeds
  const autoFail = (doc, path, why) => { doc.autoFailed = true; say(`autosave: ${path} ${why}`); return false; };
  async function write(id, path, { mtime = null, overwrite = false, auto = false } = {}) {
    const doc = docs.get(id), view = views.get(id), type = typeOf(path);
    const out = textOf(view, type);
    if (out.error) { if (auto) return autoFail(doc, path, `not saved: ${out.error}`); fail("Not saved", out.error); return false; }
    doc.saving = true;  // autosave leaves the document alone while a save (or its question) is under way
    try {
      const r = await api("/api/fs/write", { path, text: out.text, mtime, overwrite });
      Object.assign(doc, { path: r.path, mtime: r.mtime, type, autoFailed: false });
      if (!auto) remember(r.path);
      shell.tabs.setTitle(id, base(r.path), r.path);
      view.markSaved();
      dropDraft(doc);
      say(`${auto ? "autosaved" : "saved"} ${r.path}`);
      changed();
      ide.commands.changed();
      return true;
    } catch (e) {
      if (auto) return autoFail(doc, path, e.status === 409 && e.data?.stale ? "changed on disk — Save to resolve" : `not saved: ${e.message || e}`);
      if (e.status === 409 && e.data?.stale) {
        const how = await ask(document, "The file changed on disk",
          `<p><b>${esc(path)}</b> was changed by someone else since it was opened here.</p>` +
          "<p>Overwrite it with this notebook, or reload the file and lose the changes made here?</p>",
          [{ label: "Cancel", value: null }, { label: "Reload from disk", value: "reload" }, { label: "Overwrite", value: "overwrite", primary: true }]);
        if (how === "overwrite") return write(id, path, { overwrite: true });
        if (how === "reload") return revert(id, { confirm: false });
        return false;
      }
      if (e.status === 409 && e.data?.exists) {
        const how = await ask(document, "Replace the file?", `<p><b>${esc(path)}</b> already exists. Replace it?</p>`,
          [{ label: "Cancel", value: null }, { label: "Replace", value: "replace", primary: true }]);
        return how ? write(id, path, { overwrite: true }) : false;
      }
      fail("Not saved", e);
      return false;
    } finally {
      doc.saving = false;
    }
  }

  function save(id = active()) {
    const doc = docs.get(id);
    if (!doc) return false;
    return doc.path ? write(id, doc.path, { mtime: doc.mtime }) : saveAs(id);
  }
  // every dirty tab that has a file; untitled ones are left to Save as
  async function saveAll() {
    const ids = [...docs].filter(([id, d]) => d.path && shell.tabs.dirty(id)).map(([id]) => id);
    await Promise.all(ids.map(id => save(id)));
    say(ids.length ? `saved ${ids.length} file${ids.length === 1 ? "" : "s"}` : "nothing to save");
  }

  async function saveAs(id = active()) {
    const doc = docs.get(id), view = views.get(id);
    if (!doc) return false;
    const was = doc.path || shell.tabs.title(id) || "Untitled.ipynb";
    // a text file keeps its kind (and its extension when none is typed); a notebook is .ipynb or .qasm
    const [allowed, ext, hint] = view.isText
      ? [TEXT_EXT, was.match(/\.[^./]+$/)?.[0] || ".txt", "Save as .md, .txt or .json"]
      : [/\.(ipynb|qasm)$/i, ".ipynb", "Save as .ipynb (a notebook) or .qasm (one circuit)"];
    let path = await askText(document, "Save as", "Path in the workspace", was, {
      ok: "Save",
      check: p => (allowed.test(p) || !/\.[^/]*$/.test(p) ? null : hint),
    });
    if (!path) return false;
    if (!/\.[^/]*$/.test(path)) path += ext;
    // the same file again is a plain save; another file must not be replaced without asking
    return path === doc.path ? write(id, path, { mtime: doc.mtime }) : write(id, path);
  }

  async function revert(id = active(), { confirm = true } = {}) {
    const doc = docs.get(id), nb = views.get(id);
    if (!doc?.path) return false;
    if (confirm && nb.dirty) {
      const ok = await ask(document, "Revert to saved", `<p>Discard the changes to <b>${esc(doc.path)}</b> since it was saved?</p>`,
        [{ label: "Cancel", value: null }, { label: "Revert", value: true, primary: true }]);
      if (!ok) return false;
    }
    try {
      const r = await api("/api/fs/read", { path: doc.path });
      nb.replaceModel(modelOf(r.text, doc.type));
      doc.mtime = r.mtime;
      doc.autoFailed = false;
      dropDraft(doc);
      say(`reverted to ${doc.path}`);
      return true;
    } catch (e) {
      fail(`Could not read ${doc.path}`, e);
      return false;
    }
  }

  // ---- the explorer moved or removed files that may be open
  function renamed(from, to) {
    if (wsKey !== null) keepRecent(recent().map(p => (p === from || p.startsWith(from + "/") ? to + p.slice(from.length) : p)));
    for (const [id, doc] of docs) {
      if (doc.path === from || doc.path?.startsWith(from + "/")) {
        doc.path = to + doc.path.slice(from.length);
        shell.tabs.setTitle(id, base(doc.path), doc.path);
      }
    }
  }
  function deleted(path) {
    for (const [id, doc] of docs) {
      if (doc.path === path || doc.path?.startsWith(path + "/")) {
        Object.assign(doc, { path: null, mtime: null });  // still open, now unsaved
        views.get(id).touch();
      }
    }
  }

  // ---- recovery drafts
  const page = newId();
  const beat = () => store(s => s.setItem(PAGE + page, String(Date.now())));
  const alive = p => {
    if (p === page) return true;
    const at = Number(store(s => s.getItem(PAGE + p)));
    return at > 0 && Date.now() - at < GONE_MS;
  };
  beat();
  setInterval(beat, BEAT_MS);
  addEventListener("pageshow", e => { if (e.persisted) beat(); });  // back from the bfcache
  function dropDraft(doc) {
    if (!doc) return;
    store(s => s.removeItem(DRAFT + doc.draft));
    doc.drafted = null;
  }
  function keepDrafts() {
    for (const [id, doc] of docs) {
      const nb = views.get(id);
      if (!nb.dirty) { if (doc.drafted) dropDraft(doc); continue; }
      const text = nb.export();
      if (text === doc.drafted) continue;
      const rec = { path: doc.path, title: shell.tabs.title(id), type: doc.type, mtime: doc.mtime, text, at: new Date().toISOString(), page };
      if (store(s => { s.setItem(DRAFT + doc.draft, JSON.stringify(rec)); return true; })) doc.drafted = text;
    }
  }
  setInterval(keepDrafts, DRAFT_MS);
  addEventListener("pagehide", () => {  // drafts first, then stop beating: they are offered at once
    keepDrafts();
    store(s => s.removeItem(PAGE + page));
  });

  // ---- autosave: every dirty document that has a file, every `autoEvery` seconds (0 = off)
  let autoEvery = 0, autoTimer = null;
  async function autoTick() {
    for (const [id, doc] of docs) {
      if (!doc.path || doc.saving || doc.autoFailed || !views.get(id).dirty) continue;
      await write(id, doc.path, { mtime: doc.mtime, auto: true });
    }
  }
  // autosave() reads the interval; autosave(seconds) sets and keeps it
  function autosave(seconds) {
    if (seconds === undefined) return autoEvery;
    autoEvery = Math.max(0, Number(seconds) || 0);
    store(s => s.setItem(AUTOSAVE, String(autoEvery)));
    clearInterval(autoTimer);
    autoTimer = autoEvery ? setInterval(autoTick, autoEvery * 1000) : null;
    return autoEvery;
  }
  const kept = store(s => s.getItem(AUTOSAVE));
  autosave(kept === null ? AUTOSAVE_S : kept);
  addEventListener("beforeunload", e => {
    if ([...views.values()].some(n => n.dirty)) { keepDrafts(); e.preventDefault(); e.returnValue = ""; }
  });

  // drafts left by a page that has gone: offer them back, newest first
  const readDraft = k => store(s => { try { return { key: k, ...JSON.parse(s.getItem(k)) }; } catch { return { key: k }; } });
  async function recover() {
    store(s => Object.keys(s).filter(k => k.startsWith(PAGE) && !alive(k.slice(PAGE.length)))
      .forEach(k => s.removeItem(k)));
    const found = (store(s => Object.keys(s).filter(k => k.startsWith(DRAFT))) || []).map(readDraft).filter(Boolean);
    found.filter(d => typeof d.text !== "string").forEach(d => store(s => s.removeItem(d.key)));
    const drafts = found.filter(d => typeof d.text === "string" && !(d.page && alive(d.page)))
      .sort((a, b) => String(b.at).localeCompare(String(a.at)));
    if (!drafts.length) return 0;
    const list = drafts.map(d => `<li><b>${esc(d.title || d.path || "Untitled")}</b>${d.path ? ` <span class="muted">${esc(d.path)}</span>` : ""} <span class="muted">· ${esc(new Date(d.at).toLocaleString())}</span></li>`).join("");
    const how = await ask(document, "Unsaved changes found",
      `<p>These notebooks had unsaved changes when the page closed:</p><ul class="draft-list">${list}</ul>`,
      [{ label: "Discard", value: "discard" }, { label: "Restore", value: "restore", primary: true }]);
    if (how !== "restore") {
      if (how === "discard") drafts.forEach(d => store(s => s.removeItem(d.key)));
      return 0;  // Esc keeps them for the next load
    }
    let n = 0;
    for (const d of drafts) {
      const now = readDraft(d.key);  // claimed by another page meanwhile?
      if (!now || typeof now.text !== "string" || (now.page && alive(now.page))) continue;
      store(s => s.setItem(d.key, JSON.stringify({ ...now, key: undefined, page })));
      const type = d.type || "ipynb";
      let model = null;
      if (type !== "text") { try { model = loads(d.text); } catch { store(s => s.removeItem(d.key)); continue; } }
      const draft = d.key.slice(DRAFT.length);
      const have = d.path && tabOf(d.path);
      const at = have ? shell.tabs.list().indexOf(have) : -1;  // the draft takes the reopened file's place
      if (have) shell.tabs.close(have, { force: true });
      const title = d.title || (d.path ? base(d.path) : untitledName());
      const extra = { path: d.path || null, mtime: d.mtime ?? null, type, draft, drafted: d.text };
      const id = type === "text" ? openText(title, d.text, extra) : openModel(title, model, extra);
      views.get(id).touch();  // restored, not saved: dirty until saved
      const l = shell.tabs.list();
      if (at >= 0 && at < l.length - 1) shell.tabs.move(id, l[at]);
      n++;
    }
    say(`restored ${n} unsaved document${n === 1 ? "" : "s"}`);
    return n;
  }

  return {
    openModel, openText, newUntitled, open, save, saveAll, saveAs, revert, renamed, deleted, recover, restoreTabs, autosave, recent, existing,
    doc: (id = active()) => docs.get(id) || null,
    isOpen: path => !!tabOf(path),
    onChange: f => listeners.push(f),
    serialize: dumps,
  };
}
