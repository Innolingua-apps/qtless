// The explorer pane: the workspace's files, the store's projects and runs, and the
// examples. Files: open, new notebook or folder, rename, delete (to the workspace's trash).
// Projects: a summary, and "use" sets the notebook's project (its runs are recorded there).
// Runs: newest first, filtered by project; Insert puts a stored run into the notebook as a
// circuit cell and a run cell with its result; Open opens its circuit in a new notebook.
// Examples: a new notebook with the example's circuit and a run cell for its observable.
// Outline: the active notebook's markdown headings (outline.js).
import { api } from "../shared/api.js";
import { esc, copyText } from "../shared/dom.js";
import { createOutline } from "./outline.js";
import { newModel, blankCell, summary } from "./notebook.js";
import { ask, askKnobs, askText, openNote } from "./palette.js";
import { openContextMenu } from "./contextmenu.js";
import { icon } from "./icons.js";

const ICON = {
  dir: "folder", dirOpen: "folder-open", notebook: "notebook", file: "file", caret: "chevron-right", caretOpen: "chevron-down",
  rename: "pencil", del: "trash-2", refresh: "refresh-cw", newnb: "notebook-pen", newdir: "folder-plus", newfile: "file-text", upload: "upload",
};
const TEXT_EXT = /\.(md|txt|json)$/i;
const btn = (act, name, title) => `<button type="button" class="ex-act" data-act="${act}" title="${title}" aria-label="${title}">${icon(ICON[name])}</button>`;
const rowIcon = (e, expanded) => icon(ICON[e.type === "dir" ? (expanded ? "dirOpen" : "dir") : /\.ipynb$/i.test(e.name) ? "notebook" : "file"]);
const parent = path => path.split("/").slice(0, -1).join("/");
const NAME = /^[^/\\\0]+$/;

function fmtValue(r) {
  if (r.kind === "stopped") return "stopped";
  if (r.expectation == null) return r.shots ? `${r.shots} shots` : "—";
  const v = Number(r.expectation);
  return Math.abs(v) >= 1e4 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(3) : v.toFixed(4);
}

export function createExplorer({ ide, shell, files, el }) {
  const nb = () => ide.notebook;
  const open = new Set([""]);  // expanded folders
  let cwd = "";                // where New notebook and New folder go
  let filter = "";             // the Filter files box, lower-cased; every folder is searched while it is set
  let selected = null;         // the selected file or folder path, and its type
  let selType = null;
  let runsFilter = "";         // "" all, or a project name

  el.innerHTML = `
    <details class="ex-sec" data-sec="files" open><summary><span>Files</span><span class="ex-tools">${btn("newnb", "newnb", "New notebook")}${btn("newfile", "newfile", "New file")}${btn("newdir", "newdir", "New folder")}${btn("upload", "upload", "Upload files")}${btn("refresh-files", "refresh", "Refresh")}</span></summary>
      <input type="search" class="ex-find" placeholder="Filter files" aria-label="Filter files" autocomplete="off">
      <div class="ex-tree" role="tree" aria-label="Workspace files"></div></details>
    <details class="ex-sec" data-sec="outline" open><summary><span>Outline</span></summary>
      <div class="ex-list toc" role="tree" aria-label="Outline"></div></details>
    <details class="ex-sec" data-sec="projects"><summary><span>Projects</span><span class="ex-tools">${btn("refresh-projects", "refresh", "Refresh")}</span></summary>
      <div class="ex-list ex-projects"></div></details>
    <details class="ex-sec" data-sec="runs"><summary><span>Runs</span><span class="ex-tools">${btn("refresh-runs", "refresh", "Refresh")}</span></summary>
      <label class="ex-filter">project <select aria-label="Filter runs by project"><option value="">all</option></select></label>
      <div class="ex-list ex-runs"></div></details>
    <details class="ex-sec" data-sec="examples"><summary><span>Examples</span></summary>
      <div class="ex-list ex-examples"></div></details>`;
  const $ = s => el.querySelector(s);
  const tree = $(".ex-tree");
  const outline = createOutline({ ide, el: $(".toc") });
  const showOutline = () => { const sec = $('.ex-sec[data-sec="outline"]'); sec.open = true; sec.scrollIntoView({ block: "nearest" }); outline.focus(); };
  const fail = (what, e) => openNote(document, what, `<p>${esc(e.message || e)}</p>`);

  // ---- files
  async function listing(path) {
    try { return (await api("/api/fs/list", { path })).entries; } catch (e) { return { error: e.message }; }
  }
  async function renderDir(path, depth) {
    const entries = await listing(path);
    if (entries.error) return [Object.assign(document.createElement("p"), { className: "pane-empty", textContent: entries.error })];
    if (!entries.length && depth === 0) {
      return [Object.assign(document.createElement("p"), { className: "pane-empty", textContent: "The workspace is empty: New notebook makes one." })];
    }
    const out = [];
    for (const e of entries) {
      // with a filter, a folder is searched and shown expanded when something in it matches; a name that matches stays
      const inside = filter && e.type === "dir" ? await renderDir(e.path, depth + 1) : null;
      if (filter && !e.name.toLowerCase().includes(filter) && !inside?.length) continue;
      const expanded = e.type === "dir" && (filter ? inside.length > 0 : open.has(e.path));
      const row = document.createElement("div");
      row.className = `ex-row ${e.type}`;
      row.setAttribute("role", "treeitem");
      row.tabIndex = 0;
      row.dataset.path = e.path;
      row.dataset.type = e.type;
      row.style.setProperty("--depth", depth);
      row.draggable = true;  // onto a folder row or the panel's empty space: move
      row.addEventListener("dragstart", ev => { ev.dataTransfer.setData(ROW_DRAG, e.path); ev.dataTransfer.effectAllowed = "move"; row.classList.add("dragging"); });
      row.addEventListener("dragend", () => { row.classList.remove("dragging"); clearDrop(); });
      if (e.type === "dir") row.setAttribute("aria-expanded", String(expanded));
      row.classList.toggle("selected", e.path === selected);
      row.classList.toggle("opened", files.isOpen(e.path));
      row.innerHTML = `<span class="ex-caret">${e.type === "dir" ? icon(ICON[expanded ? "caretOpen" : "caret"]) : ""}</span>${rowIcon(e, expanded)}<span class="ex-name"></span><span class="ex-row-tools">${btn("rename", "rename", "Rename")}${btn("delete", "del", "Delete")}</span>`;
      row.querySelector(".ex-name").textContent = e.name;
      out.push(row);
      if (expanded) out.push(...(inside || await renderDir(e.path, depth + 1)));
    }
    if (filter && depth === 0 && !out.length) return [Object.assign(document.createElement("p"), { className: "pane-empty", textContent: "No file matches the filter." })];
    return out;
  }
  let drawing = Promise.resolve();
  function refreshFiles() {
    drawing = drawing.then(async () => tree.replaceChildren(...await renderDir("", 0)));
    return drawing;
  }

  const rowOf = path => (path ? tree.querySelector(`.ex-row[data-path="${CSS.escape(path)}"]`) : null);
  // select a file's row, expanding its folders, and scroll it into view (the active tab's file follows this way)
  async function reveal(path) {
    let closed = false;
    for (let d = parent(path); d; d = parent(d)) if (!open.has(d)) { open.add(d); closed = true; }
    if (closed || !rowOf(path)) await refreshFiles();
    const row = rowOf(path);
    if (!row) return false;
    choose(row);
    row.scrollIntoView({ block: "nearest" });
    return true;
  }
  const find = $(".ex-find");
  find.addEventListener("input", () => { filter = find.value.trim().toLowerCase(); refreshFiles(); });
  find.addEventListener("keydown", e => { if (e.key === "Escape" && find.value) { e.stopPropagation(); find.value = ""; filter = ""; refreshFiles(); } });

  function choose(row) {
    selected = row.dataset.path;
    selType = row.dataset.type;
    cwd = row.dataset.type === "dir" ? selected : parent(selected);
    for (const r of tree.querySelectorAll(".ex-row")) r.classList.toggle("selected", r === row);
  }

  async function newNotebook() {
    const where = cwd ? `${cwd}/` : "";
    const name = await askText(document, "New notebook", "Name", `${where}Untitled.ipynb`, {
      ok: "Create", check: p => (/\.ipynb$/i.test(p) || !/\.[^/]*$/.test(p.split("/").pop()) ? null : "A notebook is a .ipynb file"),
    });
    if (!name) return;
    const path = /\.ipynb$/i.test(name) ? name : `${name}.ipynb`;
    const model = newModel([blankCell("circuit")], nb()?.project || null);
    try {
      await api("/api/fs/write", { path, text: files.serialize(model) });
    } catch (e) { return fail("Not created", e); }
    if (parent(path)) open.add(parent(path));
    await files.open(path);
    refreshFiles();
  }

  async function newFolder() {
    const name = await askText(document, "New folder", "Name", cwd ? `${cwd}/` : "", { ok: "Create" });
    if (!name) return;
    try { await api("/api/fs/mkdir", { path: name.replace(/\/+$/, "") }); } catch (e) { return fail("Not created", e); }
    open.add(parent(name));
    refreshFiles();
  }

  // an empty text file (.md, .txt or .json) in the selected folder, opened in an editor tab
  async function newFile() {
    const where = cwd ? `${cwd}/` : "";
    const name = await askText(document, "New file", "Name", `${where}notes.md`, {
      ok: "Create", check: p => (TEXT_EXT.test(p) ? null : "A text file is .md, .txt or .json"),
    });
    if (!name) return;
    try { await api("/api/fs/write", { path: name, text: "" }); } catch (e) { return fail("Not created", e); }
    if (parent(name)) open.add(parent(name));
    await files.open(name);
    refreshFiles();
  }

  // ---- upload: the Upload picker or a drop from the desktop, into the selected folder; workspace text types only
  const UPLOAD_EXT = /\.(ipynb|qasm|json|md|txt)$/i;
  const UPLOAD_TYPES = "only .ipynb, .qasm, .json, .md and .txt files go into the workspace";
  const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true, className: "ex-upload" });
  picker.addEventListener("change", () => { upload([...picker.files]); picker.value = ""; });
  el.append(picker);
  // a new file; an existing one is replaced after asking. Resolves to whether it was written.
  async function put(path, text) {
    try { await api("/api/fs/write", { path, text }); return true; } catch (e) {
      if (!(e.status === 409 && e.data?.exists)) throw e;
      const ok = await ask(document, "Replace the file?", `<p><b>${esc(path)}</b> already exists. Replace it with the uploaded file?</p>`,
        [{ label: "Skip", value: null }, { label: "Replace", value: true, primary: true }]);
      if (!ok) return false;
      await api("/api/fs/write", { path, text, overwrite: true });
      return true;
    }
  }
  async function upload(list) {
    const done = [], refused = [];
    for (const f of list) {
      if (!UPLOAD_EXT.test(f.name)) { refused.push(f.name); continue; }
      const path = cwd ? `${cwd}/${f.name}` : f.name;
      try { if (await put(path, await f.text())) done.push(path); } catch (e) { refused.push(`${f.name} (${e.message || e})`); }
    }
    if (done.length) {
      if (cwd) open.add(cwd);
      await refreshFiles();
      const last = tree.querySelector(`.ex-row[data-path="${CSS.escape(done[done.length - 1])}"]`);
      if (last) choose(last);
    }
    shell.status.set("middle", [done.length ? `uploaded ${done.join(", ")}` : "", refused.length ? `refused ${refused.join(", ")} (${UPLOAD_TYPES})` : ""]
      .filter(Boolean).join("; ") || "nothing to upload");
    if (!done.length && refused.length) fail("Not uploaded", `${refused.join(", ")}: ${UPLOAD_TYPES}`);
  }
  // files dragged from the desktop (cell and tab drags carry their own types) land in the folder they are dropped on, else the selected one
  const pane = el.closest(".pane") || el;  // the whole explorer pane takes the drop
  const fromDesktop = e => e.dataTransfer && (e.dataTransfer.types.includes("Files") || !e.dataTransfer.types.length);
  for (const type of ["dragenter", "dragover"]) {
    pane.addEventListener(type, e => {
      if (!fromDesktop(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      pane.classList.add("drop");
    });
  }
  pane.addEventListener("dragleave", e => { if (!pane.contains(e.relatedTarget)) pane.classList.remove("drop"); });
  pane.addEventListener("drop", e => {
    if (!fromDesktop(e)) return;
    e.preventDefault();
    pane.classList.remove("drop");
    const row = e.target.closest?.(".ex-row");
    if (row) choose(row);
    const list = [...e.dataTransfer.files];
    if (list.length) upload(list);
  });

  // ---- move by drag and drop: a row onto a folder row (a file row: its folder) or onto the panel's empty space (the root)
  const ROW_DRAG = "application/x-qtless-path";
  const clearDrop = () => { tree.querySelectorAll(".drop-into").forEach(r => r.classList.remove("drop-into")); tree.classList.remove("drop-root"); };
  const dropDir = e => { const row = e.target.closest?.(".ex-row"); return !row ? "" : row.dataset.type === "dir" ? row.dataset.path : parent(row.dataset.path); };
  async function move(from, dir) {
    const to = dir ? `${dir}/${from.split("/").pop()}` : from.split("/").pop();
    if (to === from) return shell.status.set("middle", `${from} is already there`);
    if (dir === from || dir.startsWith(from + "/")) return shell.status.set("middle", `${from} cannot move into itself`);
    try { await api("/api/fs/rename", { path: from, to }); } catch (e) { return fail("Not moved", e); }
    files.renamed(from, to);
    for (const d of [...open]) if (d === from || d.startsWith(from + "/")) { open.delete(d); open.add(to + d.slice(from.length)); }
    if (dir) open.add(dir);
    if (selected === from) selected = to;
    await refreshFiles();
    const row = tree.querySelector(`.ex-row[data-path="${CSS.escape(to)}"]`);
    if (row) choose(row);
    shell.status.set("middle", `moved ${from} → ${to}`);
  }
  tree.addEventListener("dragover", e => {
    if (!e.dataTransfer?.types.includes(ROW_DRAG)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    clearDrop();
    const dir = dropDir(e);
    const row = dir ? tree.querySelector(`.ex-row[data-path="${CSS.escape(dir)}"]`) : null;
    if (row) row.classList.add("drop-into"); else tree.classList.add("drop-root");
  });
  tree.addEventListener("dragleave", e => { if (!tree.contains(e.relatedTarget)) clearDrop(); });
  tree.addEventListener("drop", e => {
    if (!e.dataTransfer?.types.includes(ROW_DRAG)) return;
    e.preventDefault();
    clearDrop();
    const from = e.dataTransfer.getData(ROW_DRAG);
    if (from) move(from, dropDir(e));
  });

  async function rename(path = selected) {
    if (!path) return;
    const to = await askText(document, "Rename", "New path", path, { ok: "Rename" });
    if (!to || to === path) return;
    try { await api("/api/fs/rename", { path, to }); } catch (e) { return fail("Not renamed", e); }
    files.renamed(path, to);
    if (selected === path) selected = to;
    if (parent(to)) open.add(parent(to));
    refreshFiles();
  }

  async function remove(path = selected, type = selType) {
    if (!path) return;
    const ok = await ask(document, "Delete", `<p>Move <b>${esc(path)}</b>${type === "dir" ? " and everything in it" : ""} to the workspace's <code>.trash</code> folder?</p>`,
      [{ label: "Cancel", value: null }, { label: "Delete", value: true, primary: true }]);
    if (!ok) return;
    try { await api("/api/fs/delete", { path }); } catch (e) { return fail("Not deleted", e); }
    files.deleted(path);
    open.delete(path);
    if (selected === path) { selected = selType = null; cwd = parent(path); }
    refreshFiles();
  }

  // a file's copy beside it (`<name> copy.<ext>`), selected
  async function duplicate(path = selected) {
    if (!path) return;
    let entry;
    try { entry = await api("/api/fs/copy", { path }); } catch (e) { return fail("Not duplicated", e); }
    selected = entry.path;
    selType = "file";
    refreshFiles();
  }
  // the file as saved on disk, through the browser's download
  async function download(path = selected) {
    if (!path) return;
    let text;
    try { ({ text } = await api("/api/fs/read", { path })); } catch (e) { return fail("Not downloaded", e); }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/octet-stream" }));
    a.download = path.split("/").pop();
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  async function copyPath(path = selected) {
    if (!path) return;
    try { await copyText(path); } catch (e) { return fail("Not copied", e); }
    shell.status.set("middle", `copied ${path}`);
  }
  // open a file in a tab, fold or unfold a folder
  function activate(path = selected, type = selType) {
    if (!path) return;
    if (type === "dir") { open.has(path) ? open.delete(path) : open.add(path); refreshFiles(); }
    else files.open(path).then(refreshFiles);
  }

  tree.addEventListener("click", e => {
    const row = e.target.closest(".ex-row");
    if (!row) return;
    const act = e.target.closest(".ex-act")?.dataset.act;
    choose(row);
    const { path, type } = row.dataset;
    if (act === "rename") return rename(path);
    if (act === "delete") return remove(path, type);
    activate(path, type);
  });
  // right-click: a row's menu, or the Files panel's; Shift+right-click keeps the browser's menu
  const FILE_MENU = ["explorer.open", "explorer.rename", "explorer.duplicate", "explorer.download", "explorer.copyPath", null,
    "explorer.delete", null, "file.newInWorkspace", "file.newFolder"];
  const DIR_MENU = ["explorer.open", "explorer.rename", "explorer.copyPath", null, "explorer.delete", null, "file.newInWorkspace", "file.newFolder"];
  const PANEL_MENU = ["file.newInWorkspace", "file.newText", "file.newFolder", null, "explorer.refresh"];
  el.addEventListener("contextmenu", e => {
    if (e.shiftKey) return;
    const row = e.target.closest(".ex-row"), sec = e.target.closest(".ex-sec");
    if (!row && sec?.dataset.sec !== "files") return;  // projects, runs and examples have no menu yet
    if (row) choose(row);
    else { selected = selType = null; cwd = ""; for (const r of tree.querySelectorAll(".ex-row")) r.classList.remove("selected"); }
    openContextMenu(document, ide.commands, row ? (row.dataset.type === "dir" ? DIR_MENU : FILE_MENU) : PANEL_MENU, e,
      { onClose: refocus => { if (refocus) (tree.querySelector(".ex-row.selected") || tree.querySelector(".ex-row") || tree).focus(); } });
  });
  tree.addEventListener("keydown", e => {
    const row = e.target.closest(".ex-row");
    if (!row) return;
    const rows = [...tree.querySelectorAll(".ex-row")], i = rows.indexOf(row);
    if (e.key === "Enter") { e.preventDefault(); row.click(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); rows[i + (e.key === "ArrowDown" ? 1 : -1)]?.focus(); }
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {  // expand or go in; collapse or go to the folder
      e.preventDefault();
      const { path, type } = row.dataset, expanded = type === "dir" && row.getAttribute("aria-expanded") === "true";
      if (e.key === "ArrowRight") {
        if (type === "dir" && expanded) rows[i + 1]?.focus();
        else if (type === "dir") { open.add(path); refreshFiles().then(() => rowOf(path)?.focus()); }
      } else if (expanded) { open.delete(path); refreshFiles().then(() => rowOf(path)?.focus()); }
      else rowOf(parent(path))?.focus();
    }
    else if (e.key === "F2") { e.preventDefault(); choose(row); rename(row.dataset.path); }
    else if (e.key === "Delete") { e.preventDefault(); choose(row); remove(row.dataset.path, row.dataset.type); }
    else return;
    e.stopPropagation();  // the notebook's command-mode keys are not for the tree
  });

  // ---- projects
  async function refreshProjects() {
    const box = $(".ex-projects"), sel = $(".ex-filter select");
    let projects;
    try { projects = (await api("/api/chat/projects")).projects; } catch (e) { box.innerHTML = `<p class="pane-empty">${esc(e.message)}</p>`; return; }
    const mine = nb()?.project;
    box.innerHTML = projects.length ? "" : '<p class="pane-empty">No projects yet: a run in a notebook with a project starts one.</p>';
    for (const p of projects) {
      const row = document.createElement("div");
      row.className = "ex-item project";
      row.dataset.name = p.name;
      row.classList.toggle("current", p.name === mine);
      row.innerHTML = `<button type="button" class="ex-link" data-act="summary"></button><span class="muted">${p.runs} run${p.runs === 1 ? "" : "s"}</span>` +
        `<button type="button" class="ex-small" data-act="use" title="Record this notebook's runs in ${esc(p.name)}">${p.name === mine ? "in use" : "use"}</button>`;
      row.querySelector(".ex-link").textContent = p.name;
      row.querySelector(".ex-link").title = p.goal || p.name;
      box.append(row);
    }
    const other = document.createElement("div");
    other.className = "ex-item";
    other.innerHTML = `<button type="button" class="ex-small" data-act="set">Set project…</button>${mine ? `<span class="muted">this notebook: ${esc(mine)}</span>` : '<span class="muted">this notebook has no project</span>'}`;
    box.append(other);
    const keep = sel.value;
    sel.replaceChildren(new Option("all", ""), ...projects.map(p => new Option(p.name, p.name)));
    sel.value = projects.some(p => p.name === keep) ? keep : "";
    runsFilter = sel.value;
  }
  $(".ex-projects").addEventListener("click", async e => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    const name = e.target.closest(".ex-item")?.dataset.name;
    if (act === "use" && nb()) { nb().project = name; refreshProjects(); shell.status.set("middle", `project: ${name}`); }
    if (act === "set" && nb()) {
      const v = await askText(document, "Notebook project", "Runs from this notebook are recorded in", nb().project || "", { ok: "Set" });
      if (v !== null) { nb().project = v; refreshProjects(); }
    }
    if (act === "summary") {
      try {
        const s = await api("/api/chat/project", { name });
        const items = xs => (xs || []).map(n => `<li>${esc(n.text ?? n)}</li>`).join("");
        const best = (s.best || []).map(r => `<tr><td>⟨${esc(r.observable)}⟩</td><td>${esc(fmtValue({ expectation: r.value, kind: r.exactness }))}</td>` +
          `<td><span class="ex-pill ${esc(r.exactness)}">${esc(r.exactness)}</span></td><td class="muted">${esc(r.method)}</td></tr>`).join("");
        openNote(document, `Project ${name}`, `<p>${esc(s.goal || "No goal written.")}</p>` +
          `<p class="muted">${s.runs} runs · created ${esc(s.created_at || "")}</p>` +
          (best ? `<h3>Best per observable</h3><table>${best}</table>` : "") +
          (s.open_questions?.length ? `<h3>Open questions</h3><ul>${items(s.open_questions)}</ul>` : "") +
          (s.conclusions?.length ? `<h3>Conclusions</h3><ul>${items(s.conclusions)}</ul>` : ""));
      } catch (err) { fail(`Project ${name}`, err); }
    }
  });

  // ---- runs
  async function refreshRuns() {
    const box = $(".ex-runs");
    let out;
    try { out = await api("/api/runs", { project: runsFilter || null, limit: 100 }); } catch (e) { box.innerHTML = `<p class="pane-empty">${esc(e.message)}</p>`; return; }
    box.innerHTML = out.runs.length ? "" : '<p class="pane-empty">No stored runs.</p>';
    for (const r of out.runs) {
      const row = document.createElement("div");
      row.className = "ex-item run";
      row.dataset.id = r.id;
      row.title = `${r.id}\n${r.created_at}`;
      row.innerHTML = `<span class="ex-run-what"></span><span class="ex-run-val"><b>${esc(fmtValue(r))}</b> <span class="ex-pill ${esc(r.kind)}">${esc(r.kind)}</span></span>` +
        `<span class="muted ex-run-how">${esc(r.method || "")} · ${esc(new Date(r.created_at).toLocaleString())}</span>` +
        '<span class="ex-run-tools"><button type="button" class="ex-small" data-act="insert" title="Insert this run into the notebook as cells">Insert</button>' +
        '<button type="button" class="ex-small" data-act="open" title="Open its circuit in a new notebook">Open circuit</button></span>';
      row.querySelector(".ex-run-what").textContent = r.observable ? `⟨${r.observable}⟩` : `${r.shots || 0} shots`;
      box.append(row);
    }
    if (out.total > out.runs.length) box.insertAdjacentHTML("beforeend", `<p class="pane-empty">${out.total - out.runs.length} older runs not shown</p>`);
  }
  $(".ex-filter select").addEventListener("change", e => { runsFilter = e.target.value; refreshRuns(); });
  $(".ex-runs").addEventListener("click", async e => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    const id = e.target.closest(".ex-item")?.dataset.id;
    if (!act || !id) return;
    let rec;
    try { rec = await api("/api/runs/get", { id }); } catch (err) { return fail("Could not load the run", err); }
    if (act === "insert") {
      if (!nb()) files.newUntitled(newModel([], runsFilter || null));
      nb().insertStoredRun(rec);
      shell.status.set("middle", `inserted run ${id.slice(0, 8)}`);
    } else {
      const circ = blankCell("circuit", rec.qasm);
      circ.metadata.qtless.params = { ...rec.params };
      files.newUntitled(newModel([circ]));
    }
  });

  // ---- examples
  let knobsOf = new Map();  // example id -> its knobs
  async function refreshExamples() {
    const box = $(".ex-examples");
    let list;
    try { list = (await api("/api/examples")).examples; } catch (e) { box.innerHTML = `<p class="pane-empty">${esc(e.message)}</p>`; return; }
    knobsOf = new Map(list.map(x => [x.id, x.knobs || {}]));
    box.replaceChildren(...list.map(x => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ex-item example";
      b.dataset.id = x.id;
      b.title = x.description;
      b.innerHTML = `<span class="ex-link"></span><span class="muted"></span>`;
      b.querySelector(".ex-link").textContent = x.title;
      b.querySelector(".muted").textContent = x.description;
      return b;
    }));
  }
  $(".ex-examples").addEventListener("click", async e => {
    const b = e.target.closest(".example");
    if (!b) return;
    const title = b.querySelector(".ex-link").textContent;
    const spec = knobsOf.get(b.dataset.id) || {};
    let knobs = {};
    if (Object.keys(spec).length) {  // the example knobs
      knobs = await askKnobs(document, title, spec);
      if (!knobs) return;
    }
    let ex;
    try { ex = await api("/api/example", { id: b.dataset.id, knobs }); } catch (err) { return fail("Could not build the example", err); }
    const set = Object.entries(knobs).map(([k, v]) => `${k} = ${v}`).join(", ");
    const md = blankCell("markdown", `# ${title}\n\n${b.title}${set ? `\n\n${set}` : ""}\n`);
    const circ = blankCell("circuit", ex.qasm);
    const run = blankCell("run");
    Object.assign(run.metadata.qtless, { observable: ex.observable || "", shots: ex.observable ? null : ex.shots || null });
    run.source = summary(run.metadata.qtless);
    files.newUntitled(newModel([md, circ, run], nb()?.project || null));
  });

  // ---- section headers and refresh
  el.addEventListener("click", e => {
    const act = e.target.closest("summary .ex-act")?.dataset.act;
    if (!act) return;
    e.preventDefault();  // a header button does not fold its section
    ({ "newnb": newNotebook, "newfile": newFile, "newdir": newFolder, "upload": () => picker.click(), "refresh-files": refreshFiles,
       "refresh-projects": refreshProjects, "refresh-runs": refreshRuns })[act]?.();
  });
  for (const sec of el.querySelectorAll(".ex-sec")) {
    sec.addEventListener("toggle", () => {
      if (!sec.open) return;
      ({ files: refreshFiles, outline: outline.refresh, projects: refreshProjects, runs: () => refreshProjects().then(refreshRuns), examples: refreshExamples })[sec.dataset.sec]();
    });
  }
  files.onChange(refreshFiles);
  shell.tabs.onActivate(() => {
    for (const r of tree.querySelectorAll(".ex-row")) r.classList.toggle("opened", files.isOpen(r.dataset.path));
    if (el.querySelector('[data-sec="projects"]').open) refreshProjects();
  });
  refreshFiles();

  return { refresh: () => Promise.all([refreshFiles(), refreshProjects().then(refreshRuns)]), newNotebook, newFolder, newFile,
           refreshFiles, refreshRuns, focus: () => (tree.querySelector(".ex-row") || tree).focus(),
           // the selected entry and the actions on it (the context menus and the File menu)
           selected: () => (selected == null ? null : { path: selected, type: selType }),
           open: () => activate(), rename: path => rename(path), remove: () => remove(), duplicate: () => duplicate(), reveal, showOutline,
           download: () => download(), copyPath: path => copyPath(path) };
}
