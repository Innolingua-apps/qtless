// The IDE page: the shell and the command registry. Notebooks, the
// explorer and the AI pane plug into window.qtlessIDE.
//
// Cell and file commands call `ide.notebook`, which the notebook module provides: insert(kind, where),
// move(delta), remove(), cut(), copy(), paste(), setKind(kind), clearOutput(), select(delta),
// edit(), leaveEditor(), run({advance}), runAll(), runAbove(), stop(), plan(), setMethod(m),
// and the getters `cell` (the selected cell or null) and `running`. Files and tabs are files.js
//: `ide.files`. `ide.device()` is the notebook sub-bar's budget, which plans and runs use.
import { createShell } from "./shell.js";
import { createRegistry } from "./commands.js";
import { MENUS, createMenuBar, renderToolbar, popup } from "./menus.js";
import { openContextMenu } from "./contextmenu.js";
import { openPalette, openShortcuts, openNote, askText, ask, pickOne } from "./palette.js";
import { newModel, blankCell, loads, fromQasm } from "./notebook.js";
import { createFiles } from "./files.js";
import { createExplorer } from "./explorer.js";
import { createTutorials } from "./tutorials.js";
import { installZoom } from "./zoom.js";
import { createFind } from "./find.js";
import { toHtml, toMarkdown } from "./export.js";
import { createSpend } from "./spend.js";
import { askMessage } from "./ask.js";
import { mountAI } from "./ai-pane.js";
import { createSettings } from "./settings.js";
import { createSearch } from "./search.js";
import { METHODS } from "./cells/run.js";
import { icon, fillIcons } from "./icons.js";

fillIcons(document);  // ide.html's data-icon placeholders
const shell = createShell();
const registry = createRegistry();
const ide = { shell, commands: registry, notebook: null };
let info = null;  // /api/info once it arrives
window.qtlessIDE = ide;

const KINDS = [["markdown", "markdown"], ["circuit", "circuit"], ["run", "run"], ["sweep", "sweep"]];
const KIND_ICONS = { markdown: "pilcrow", circuit: "circuit-board", run: "play", sweep: "chart-spline" };
const cap = s => s[0].toUpperCase() + s.slice(1);

// --- theme: Midnight, Solarized dark or Solarized light (shared/theme.js keeps it); the top-bar button opens
// the same three entries as View › Theme
const theme = window.qtlessTheme;
const THEME_LABEL = { midnight: "Midnight", dark: "Solarized dark", light: "Solarized light" };
const themeBtn = document.createElement("button");
themeBtn.type = "button";
themeBtn.className = "theme-toggle";
themeBtn.innerHTML = icon("sun-moon");
themeBtn.title = "Theme";
themeBtn.setAttribute("aria-label", "Theme");
themeBtn.setAttribute("aria-haspopup", "menu");
themeBtn.setAttribute("aria-expanded", "false");
let themePop = null;
themeBtn.addEventListener("click", e => {
  if (themePop) { themePop.close(); return; }
  const rows = theme.list.map(id => registry.get(`view.theme.${id}`));
  themePop = popup(document, registry, rows, themeBtn, { alignRight: true, onClose: refocus => { themePop = null; themeBtn.setAttribute("aria-expanded", "false"); if (refocus) themeBtn.focus(); } });
  themeBtn.setAttribute("aria-expanded", "true");
  if (e.detail === 0) themePop.focusFirst();  // opened from the keyboard
});
// Enter and Space belong to the button (the document's keys would take Enter for the cell), ArrowDown opens it
themeBtn.addEventListener("keydown", e => {
  if (e.key === "Enter" || e.key === " ") e.stopPropagation();
  else if (e.key === "ArrowDown") { e.preventDefault(); if (themePop) themePop.focusFirst(); else themeBtn.click(); }  // a scripted click has detail 0: first row focused
});
document.querySelector(".menubar-right").prepend(themeBtn);

// --- availability checks shared by many commands
const nb = () => ide.notebook;
const needNb = () => (nb() ? true : "No notebook loaded");
const needCell = () => (!nb() ? "No notebook loaded" : nb().cell ? true : "No cell selected");
const needTab = () => (shell.tabs.active() ? true : "No tab open");
const closeTabs = ids => { for (const id of ids) if (!shell.tabs.close(id)) return; };  // a kept dirty tab stops the sweep
const cycleTab = d => { const l = shell.tabs.list(), i = l.indexOf(shell.tabs.active()); if (l.length > 1) shell.tabs.activate(l[(i + d + l.length) % l.length]); };
const needEntry = () => (explorer.selected() ? true : "Select a file or folder in the explorer first");
const needEntryFile = () => {
  const s = explorer.selected();
  return !s ? "Select a file in the explorer first" : s.type === "dir" ? "A folder is not duplicated or downloaded" : true;
};
const needRunnable = () => {
  const ok = needCell();
  if (ok !== true) return ok;
  return nb().cell.runnable === false ? "This cell does not run" : true;
};
const needRunning = () => (!nb() ? "No notebook loaded" : nb().running ? true : "Nothing is running");
let ai = null;  // the AI pane once mounted
const needAI = () => (ai ? true : "The AI pane is loading");
const showAI = () => { if (!shell.panes.isOpen("ai")) shell.panes.setOpen("ai", true); };
// Ask-AI actions: the pane opens with a message about cell i to finish and send
ide.askAI = (i, what) => {
  const text = askMessage(nb(), i, what);
  if (!text || !ai) return false;
  nb().selectAt(i, { keepFocus: true });
  showAI();
  ai.prefill(text);
  return true;
};
const canAsk = (what, none) => () => (needAI() !== true ? needAI() : needCell() !== true ? needCell()
  : askMessage(nb(), nb().sel, what) ? true : none);
// the selected cell's output of a kind, when it has what an action needs (has(output))
const selCell = () => nb()?.cells?.[nb().sel];
const needOutput = (kind, has, none) => () => {
  if (needCell() !== true) return needCell();
  if (nb().cell.kind !== kind) return `Select a ${kind} cell`;
  const o = selCell()?.data.metadata?.qtless?.output;
  return o && !o.error && has(o) ? true : none;
};

// ---- notebooks: one per tab, each a workspace file once saved (files.js)
const files = createFiles({ ide, shell, host: document.getElementById("notebook") });
const explorer = createExplorer({ ide, shell, files, el: shell.regions.explorer });
const find = createFind({ ide, el: document.getElementById("findbar") });
shell.tabs.onActivate(id => { const path = files.doc(id)?.path; if (path) explorer.reveal(path); });  // the tree follows the active file
ide.files = files;
ide.explorer = explorer;
const tutorials = createTutorials({ files, el: shell.regions.tutorials });
shell.panes.onView(v => { if (v === "tutorials") tutorials.refresh(); });
ide.tutorials = tutorials;
installZoom(document);
const showTutorials = () => { shell.panes.showView("tutorials"); tutorials.focus(); };
const needDoc = () => (files.doc() ? true : "No document open");  // a notebook or a text file
const needFile = () => (!files.doc() ? "No document open" : files.doc().path ? true : "Not saved to a file yet");
const exportName = () => shell.tabs.title(shell.tabs.active()).replace(/\.ipynb$/i, "");
// File > Open recent: the last ten workspace files opened or saved here; one gone from disk is greyed
async function openRecent() {
  const paths = files.recent(), there = new Set(await files.existing(paths));
  const pick = await pickOne(document, "Open recent", paths.map(p => ({ text: p, note: there.has(p) ? "" : "missing", disabled: !there.has(p), data: { path: p } })), { cls: "recent-list" });
  if (pick) files.open(pick.data.path);
}

function download(name, text, type = "application/x-ipynb+json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function importFile() {
  const input = Object.assign(document.createElement("input"), { type: "file", accept: ".ipynb,.qasm,application/json,text/plain" });
  input.addEventListener("change", async () => {
    const f = input.files[0];
    if (!f) return;
    try {
      const text = await f.text();
      const model = f.name.endsWith(".qasm") ? fromQasm(text) : loads(text);
      files.openModel(f.name.replace(/\.qasm$/i, ".ipynb"), model);  // not a workspace file until saved
    } catch (e) {
      openNote(document, "Could not open the file", `<p>${f.name}: ${String(e.message).replace(/[<&]/g, c => (c === "<" ? "&lt;" : "&amp;"))}</p>`);
    }
  });
  input.click();
}

const AUTOSAVE_EVERY = [[0, "Off"], [30, "Every 30 s"], [120, "Every 2 min"], [300, "Every 5 min"]];
async function chooseAutosave() {
  const now = files.autosave();
  const every = await ask(document, "Autosave", "<p>Save notebooks that have a file on their own, without asking:</p>",
    AUTOSAVE_EVERY.map(([s, label]) => ({ label, value: s, primary: s === now })));
  if (every !== null) files.autosave(every);
}

registry.registerAll([
  // File
  { id: "file.new", menu: "File", group: "new", label: "New notebook", icon: "file-plus", keys: ["Alt+N"],
    run: () => files.newUntitled(newModel([blankCell("circuit")])) },
  { id: "file.newInWorkspace", menu: "File", group: "new", sub: "New", label: "Notebook in workspace…", ctxLabel: "New notebook…", icon: "notebook-pen", run: () => explorer.newNotebook() },
  { id: "file.newFolder", menu: "File", group: "new", sub: "New", label: "Folder…", ctxLabel: "New folder…", icon: "folder-plus", run: () => explorer.newFolder() },
  { id: "file.newText", menu: "File", group: "new", sub: "New", label: "Text file…", ctxLabel: "New text file…", icon: "file-text", run: () => explorer.newFile() },
  { id: "file.open", menu: "File", group: "new", sub: "Open", label: "File…", icon: "folder-open", keys: ["Mod+O"],
    run: async () => { const p = await askText(document, "Open", "Path in the workspace", ""); if (p) files.open(p); } },
  { id: "file.openRecent", menu: "File", group: "new", sub: "Open", label: "Recent…", icon: "history",
    when: () => (files.recent().length ? true : "Nothing opened in this workspace yet"), run: openRecent },
  { id: "file.import", menu: "File", group: "new", sub: "Open", label: "Import .ipynb or .qasm…", icon: "import", run: importFile },
  // the explorer's selected file or folder (F2 and Delete are the tree's own keys)
  { id: "explorer.open", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Open", icon: "mouse-pointer-click", when: needEntry, run: () => explorer.open() },
  { id: "explorer.rename", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Rename…", icon: "pencil", keys: ["F2"], mode: "native", when: needEntry,
    run: () => explorer.rename() },
  { id: "explorer.duplicate", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Duplicate", icon: "copy-plus", when: needEntryFile,
    run: () => explorer.duplicate() },
  { id: "explorer.download", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Download", icon: "download", when: needEntryFile,
    run: () => explorer.download() },
  { id: "explorer.copyPath", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Copy path", icon: "clipboard-copy", when: needEntry, run: () => explorer.copyPath() },
  { id: "explorer.delete", menu: "File", group: "explorer", sub: "Selected in explorer", label: "Delete…", icon: "trash-2", keys: ["Delete"], mode: "native", when: needEntry,
    run: () => explorer.remove() },
  { id: "file.save", menu: "File", group: "save", label: "Save", icon: "save", keys: ["Mod+S"], when: needDoc, run: () => files.save() },
  { id: "file.saveAs", menu: "File", group: "save", label: "Save as…", icon: "file-pen-line", keys: ["Mod+Shift+S"], when: needDoc, run: () => files.saveAs() },
  { id: "file.saveAll", menu: "File", group: "save", label: "Save all", icon: "save-all", when: needDoc, run: () => files.saveAll() },
  { id: "file.autosave", menu: "File", group: "save", sub: "This file", label: "Autosave…", icon: "timer", run: chooseAutosave },
  { id: "file.rename", menu: "File", group: "save", sub: "This file", label: "Rename…", icon: "pencil", when: needFile, run: () => explorer.rename(files.doc().path) },
  { id: "file.copyPath", menu: "File", group: "save", sub: "This file", label: "Copy path", icon: "clipboard-copy", when: needFile, run: () => explorer.copyPath(files.doc().path) },
  { id: "file.revert", menu: "File", group: "save", sub: "This file", label: "Revert to saved", icon: "rotate-ccw", when: needFile, run: () => files.revert() },
  { id: "file.export", menu: "File", group: "save", sub: "Export", label: "Notebook .ipynb", icon: "file-json", when: needNb,
    run: () => download(shell.tabs.title(shell.tabs.active()), nb().export()) },
  { id: "file.exportHtml", menu: "File", group: "save", sub: "Export", label: "HTML", icon: "file-code", when: needNb,
    run: () => download(`${exportName()}.html`, toHtml(nb(), { title: exportName() }), "text/html") },
  { id: "file.exportMarkdown", menu: "File", group: "save", sub: "Export", label: "Markdown", icon: "file-type", when: needNb,
    run: () => download(`${exportName()}.md`, toMarkdown(nb()), "text/markdown") },
  { id: "file.close", menu: "File", group: "close", sub: "Close", label: "Tab", ctxLabel: "Close", icon: "x", keys: ["Alt+W"], when: needTab, run: () => shell.tabs.close(shell.tabs.active()) },
  { id: "file.closeOthers", menu: "File", group: "close", sub: "Close", label: "Other tabs", ctxLabel: "Close others", icon: "copy-x", when: () => (shell.tabs.list().length > 1 ? true : "No other tabs"),
    run: () => closeTabs(shell.tabs.list().filter(id => id !== shell.tabs.active())) },
  { id: "file.closeRight", menu: "File", group: "close", sub: "Close", label: "Tabs to the right", ctxLabel: "Close to the right", icon: "arrow-right-to-line",
    when: () => { const l = shell.tabs.list(), i = l.indexOf(shell.tabs.active()); return i >= 0 && i < l.length - 1 ? true : "No tabs to the right"; },
    run: () => { const l = shell.tabs.list(); closeTabs(l.slice(l.indexOf(shell.tabs.active()) + 1)); } },
  { id: "file.closeSaved", menu: "File", group: "close", sub: "Close", label: "Saved tabs", ctxLabel: "Close saved", icon: "check-check", when: needTab,
    run: () => closeTabs(shell.tabs.list().filter(id => !shell.tabs.dirty(id))) },
  { id: "file.closeAll", menu: "File", group: "close", sub: "Close", label: "All tabs", ctxLabel: "Close all", icon: "square-x", when: needTab, run: () => closeTabs(shell.tabs.list()) },

  // Edit: the editor and the browser own the text keys; the cell clipboard is command mode
  { id: "edit.undo", menu: "Edit", group: "undo", label: "Undo", icon: "undo-2", keys: ["Mod+Z"], mode: "native" },
  { id: "edit.redo", menu: "Edit", group: "undo", label: "Redo", icon: "redo-2", keys: ["Mod+Shift+Z"], mode: "native" },
  { id: "edit.find", menu: "Edit", group: "find", label: "Find…", icon: "search", keys: ["Mod+F"], when: needNb, run: () => find.open() },
  { id: "edit.replace", menu: "Edit", group: "find", label: "Replace…", icon: "replace", keys: ["Mod+H"], when: needNb,
    run: () => { find.open(); document.querySelector("#findbar .find-r").focus(); } },
  { id: "edit.findNext", menu: "Edit", group: "find", sub: "Find", label: "Next", icon: "chevron-down", when: () => (find.isOpen() ? true : "Open Find first"), run: () => find.next() },
  { id: "edit.findPrev", menu: "Edit", group: "find", sub: "Find", label: "Previous", icon: "chevron-up", when: () => (find.isOpen() ? true : "Open Find first"), run: () => find.prev() },
  { id: "cell.undo", menu: "Edit", group: "cell", sub: "Cell", label: "Undo cell op", icon: "undo-dot", keys: ["Z"], mode: "command",
    when: () => (!nb() ? "No notebook loaded" : nb().canUndo ? true : "Nothing to undo"), run: () => nb().undo() },
  { id: "cell.redo", menu: "Edit", group: "cell", sub: "Cell", label: "Redo cell op", icon: "redo-dot", keys: ["Shift+Z"], mode: "command",
    when: () => (!nb() ? "No notebook loaded" : nb().canRedo ? true : "Nothing to redo"), run: () => nb().redo() },
  { id: "cell.cut", menu: "Edit", group: "cell", sub: "Cell", label: "Cut", icon: "scissors", keys: ["X"], mode: "command", when: needCell, run: () => nb().cut() },
  { id: "cell.copy", menu: "Edit", group: "cell", sub: "Cell", label: "Copy", icon: "copy", keys: ["C"], mode: "command", when: needCell, run: () => nb().copy() },
  { id: "cell.paste", menu: "Edit", group: "cell", sub: "Cell", label: "Paste below", icon: "clipboard-paste", keys: ["V"], mode: "command", when: needNb, run: () => nb().paste() },
  { id: "cell.duplicate", menu: "Edit", group: "cell", sub: "Cell", label: "Duplicate", icon: "copy-plus", mode: "command", when: needCell, run: () => nb().duplicate() },
  { id: "cell.clearAllOutputs", menu: "Edit", group: "outputs", label: "Clear all outputs", icon: "eraser", when: needNb, run: () => nb().clearAllOutputs() },

  // View
  { id: "view.palette", menu: "View", group: "palette", label: "Command palette…", icon: "command", keys: ["Mod+Shift+P"],
    run: () => openPalette(document, registry) },
  // Shift+] is "}" on most layouts, so both spellings are bound
  { id: "tab.next", menu: "View", group: "tabs", sub: "Tabs", label: "Next", icon: "arrow-right", keys: ["Mod+Shift+]", "Mod+Shift+}"],
    when: () => (shell.tabs.list().length > 1 ? true : "No other tabs"), run: () => cycleTab(1) },
  { id: "tab.prev", menu: "View", group: "tabs", sub: "Tabs", label: "Previous", icon: "arrow-left", keys: ["Mod+Shift+[", "Mod+Shift+{"],
    when: () => (shell.tabs.list().length > 1 ? true : "No other tabs"), run: () => cycleTab(-1) },
  { id: "view.explorer", menu: "View", group: "panes", sub: "Panes", label: "Explorer", icon: "panel-left", keys: ["Mod+B"],
    run: () => shell.panes.toggle("explorer") },
  { id: "view.tutorials", menu: "View", group: "panes", sub: "Panes", label: "Tutorials", icon: "book-open", run: showTutorials },
  { id: "view.ai", menu: "View", group: "panes", sub: "Panes", label: "AI", icon: "panel-right", keys: ["Mod+Alt+B"],
    run: () => shell.panes.toggle("ai") },
  { id: "view.resetLayout", menu: "View", group: "panes", sub: "Panes", label: "Reset layout", icon: "layout-template", run: () => shell.panes.reset() },
  { id: "view.reveal", menu: "View", group: "panes", sub: "Panes", label: "Reveal active file", icon: "locate", when: needFile, run: () => explorer.reveal(files.doc().path) },
  { id: "explorer.refresh", menu: "View", group: "panes", sub: "Panes", label: "Refresh explorer", ctxLabel: "Refresh", icon: "refresh-cw", run: () => explorer.refreshFiles() },
  { id: "view.toc", menu: "View", group: "panes", sub: "Panes", label: "Outline", icon: "list-tree",
    run: () => { if (!shell.panes.isOpen("explorer")) shell.panes.setOpen("explorer", true); explorer.showOutline(); } },
  ...theme.list.map(id => ({ id: `view.theme.${id}`, menu: "View", group: "theme", sub: "Theme", label: THEME_LABEL[id],
    checked: () => theme.get() === id,
    run: () => shell.status.set("middle", `theme: ${THEME_LABEL[theme.set(id)]}`) })),
  { id: "view.lineNumbers", menu: "View", group: "cell", sub: "Line numbers", label: "This cell", icon: "list-ordered", keys: ["L"], mode: "command",
    when: needCell, run: () => nb().toggleLines() },
  { id: "view.lineNumbersAll", menu: "View", group: "cell", sub: "Line numbers", label: "All cells", icon: "hash", keys: ["Shift+L"], mode: "command",
    when: needNb, run: () => nb().toggleLinesAll() },
  { id: "view.foldAllOutputs", menu: "View", group: "outputs", sub: "Outputs", label: "Collapse all", icon: "fold-vertical", keys: ["Shift+O"], mode: "command",
    when: needNb, run: () => nb().foldAll(true) },
  { id: "view.unfoldAllOutputs", menu: "View", group: "outputs", sub: "Outputs", label: "Expand all", icon: "unfold-vertical", when: needNb, run: () => nb().foldAll(false) },

  // Cell: insert, move, delete, kind, output; Jupyter command-mode keys
  ...KINDS.map(([k, name]) => ({ id: `cell.insertBelow.${k}`, menu: "Cell", group: "insert", sub: "Insert below", label: cap(name),
    keys: k === "circuit" ? ["B"] : [], mode: "command", icon: KIND_ICONS[k], when: needNb, run: () => nb().insert(k, "below") })),
  ...KINDS.map(([k, name]) => ({ id: `cell.insertAbove.${k}`, menu: "Cell", group: "insert", sub: "Insert above", label: cap(name),
    keys: k === "circuit" ? ["A"] : [], mode: "command", icon: KIND_ICONS[k], when: needNb, run: () => nb().insert(k, "above") })),
  { id: "cell.selectPrev", menu: "Cell", group: "select", sub: "Select", label: "Previous", icon: "chevron-up", keys: ["K", "ArrowUp"], mode: "command",
    when: needCell, run: () => nb().select(-1) },
  { id: "cell.selectNext", menu: "Cell", group: "select", sub: "Select", label: "Next", icon: "chevron-down", keys: ["J", "ArrowDown"], mode: "command",
    when: needCell, run: () => nb().select(1) },
  { id: "cell.extendUp", menu: "Cell", group: "select", sub: "Select", label: "Extend up", icon: "chevrons-up", keys: ["Shift+K", "Shift+ArrowUp"], mode: "command",
    when: needCell, run: () => nb().extend(-1) },
  { id: "cell.extendDown", menu: "Cell", group: "select", sub: "Select", label: "Extend down", icon: "chevrons-down", keys: ["Shift+J", "Shift+ArrowDown"], mode: "command",
    when: needCell, run: () => nb().extend(1) },
  { id: "cell.selectAll", menu: "Cell", group: "select", sub: "Select", label: "All", icon: "list-checks", keys: ["Mod+A"], mode: "command", when: needNb,
    run: () => nb().selectAll() },
  { id: "cell.deselect", menu: "Cell", group: "select", sub: "Select", label: "Active only", icon: "square-dot", keys: ["Escape"], mode: "command",
    when: () => (needCell() !== true ? needCell() : nb().multi ? true : "One cell is selected"), run: () => nb().selectAt(nb().sel) },
  { id: "cell.edit", menu: "Cell", group: "select", sub: "Select", label: "Edit", icon: "pencil", keys: ["Enter"], mode: "command", when: needCell, run: () => nb().edit() },
  { id: "cell.leave", menu: "Cell", group: "select", sub: "Select", label: "Leave editor", icon: "log-out", keys: ["Escape"], mode: "editor",
    when: needCell, run: () => nb().leaveEditor() },
  { id: "cell.moveUp", menu: "Cell", group: "move", label: "Move up", icon: "arrow-up", keys: ["Mod+Shift+ArrowUp"], mode: "command",
    when: needCell, run: () => nb().move(-1) },
  { id: "cell.moveDown", menu: "Cell", group: "move", label: "Move down", icon: "arrow-down", keys: ["Mod+Shift+ArrowDown"], mode: "command",
    when: needCell, run: () => nb().move(1) },
  { id: "cell.delete", menu: "Cell", group: "move", label: "Delete", icon: "trash-2", keys: ["D D"], mode: "command", when: needCell, run: () => nb().remove() },
  { id: "cell.merge", menu: "Cell", group: "move", label: "Merge", icon: "merge", keys: ["Shift+M"], mode: "command",
    when: needCell, run: () => nb().merge() },
  // Shift+- is "_" on most layouts, so both spellings are bound
  { id: "cell.split", menu: "Cell", group: "move", label: "Split", icon: "split", keys: ["Mod+Shift+-", "Mod+Shift+_"], mode: "editor",
    when: needCell, run: () => nb().split() },
  ...KINDS.map(([k, name]) => ({ id: `cell.kind.${k}`, menu: "Cell", group: "insert", sub: "Change type", label: cap(name),
    ctxLabel: `Change to ${name}`, keys: k === "markdown" ? ["M"] : k === "circuit" ? ["Y"] : [], mode: "command",
    icon: KIND_ICONS[k], when: needCell, run: () => nb().setKind(k) })),
  { id: "cell.clearOutput", menu: "Cell", group: "output", sub: "Output", label: "Clear", ctxLabel: "Clear output", icon: "eraser", when: needCell, run: () => nb().clearOutput() },
  { id: "cell.foldOutput", menu: "Cell", group: "output", sub: "Output", label: "Fold", icon: "fold-vertical", keys: ["O"], mode: "command", when: needCell,
    run: () => nb().foldOutput() },
  { id: "cell.toggleSection", menu: "Cell", group: "output", sub: "Output", label: "Collapse section", icon: "chevrons-down-up",
    when: () => (needCell() !== true ? needCell() : nb().isHeading?.(nb().sel) ? true : "Select a markdown cell that starts with a heading"),
    run: () => nb().toggleSection() },
  { id: "output.copyValue", menu: "Cell", group: "output", sub: "Output", label: "Copy value", icon: "clipboard-copy",
    when: needOutput("run", o => o.value != null, "The selected cell has no value to copy"), run: () => selCell().view.copyValue() },
  { id: "output.copyCounts", menu: "Cell", group: "output", sub: "Output", label: "Copy counts", icon: "braces",
    when: needOutput("run", o => o.shots, "The selected cell has no sampled counts"), run: () => selCell().view.copyCounts() },
  { id: "output.saveSvg", menu: "Cell", group: "output", sub: "Output", label: "Chart as SVG", icon: "image",
    when: needOutput("sweep", o => o.x?.length, "The selected cell has no chart"), run: () => selCell().view.saveChart("svg") },
  { id: "output.savePng", menu: "Cell", group: "output", sub: "Output", label: "Chart as PNG", icon: "image-down",
    when: needOutput("sweep", o => o.x?.length, "The selected cell has no chart"), run: () => selCell().view.saveChart("png") },
  { id: "output.downloadCsv", menu: "Cell", group: "output", sub: "Output", label: "Sweep CSV", icon: "sheet",
    when: needOutput("sweep", o => o.x?.length, "The selected cell has no sweep data"), run: () => selCell().view.downloadCsv() },

  // Run
  { id: "run.cell", menu: "Run", group: "run", label: "Run cell", icon: "play", keys: ["Mod+Enter"],
    when: needRunnable, run: () => nb().run({ advance: false }) },
  { id: "run.advance", menu: "Run", group: "run", label: "Run cell and advance", icon: "step-forward", keys: ["Shift+Enter"],
    when: needRunnable, run: () => nb().run({ advance: true }) },
  { id: "run.insert", menu: "Run", group: "run", label: "Run cell and insert below", icon: "between-horizontal-start", keys: ["Alt+Enter"],
    when: needRunnable, run: () => nb().run({ insert: true }) },
  { id: "run.all", menu: "Run", group: "run", label: "Run all", icon: "fast-forward", keys: ["Mod+Shift+Enter"],
    when: needNb, run: () => nb().runAll() },
  { id: "run.above", menu: "Run", group: "run", label: "Run all above", icon: "arrow-up-to-line", when: needNb, run: () => nb().runAbove() },
  { id: "run.below", menu: "Run", group: "run", label: "Run cell and all below", icon: "arrow-down-to-line", when: needNb, run: () => nb().runBelow() },
  { id: "run.stop", menu: "Run", group: "stop", label: "Stop", icon: "square", keys: ["I I"], mode: "command",
    when: needRunning, run: () => nb().stop() },
  { id: "run.plan", menu: "Run", group: "plan", label: "Plan only (no simulation)", icon: "clipboard-list",
    when: () => (needCell() !== true ? needCell() : nb().cell.kind === "run" ? true : "Select a run cell"), run: () => nb().plan() },

  // AI
  { id: "ai.ask", menu: "AI", group: "ask", label: "Ask about this cell", icon: "message-circle-question", toolbarIcon: false, keys: ["Mod+K"], text: "✦ Ask", accent: true, when: needAI,
    run: () => { if (!(nb()?.cell && ide.askAI(nb().sel, "ask"))) { showAI(); ai.focus(); } } },
  { id: "ai.explain", menu: "AI", group: "ask", label: "Explain this output", icon: "lightbulb", when: canAsk("explain", "The selected cell has no output to explain"),
    run: () => ide.askAI(nb().sel, "explain") },
  { id: "ai.fix", menu: "AI", group: "ask", label: "Fix this error", icon: "wrench", when: canAsk("fix", "The selected cell has no error"),
    run: () => ide.askAI(nb().sel, "fix") },
  { id: "ai.newChat", menu: "AI", group: "chat", label: "New chat", icon: "message-square-plus", when: needAI, run: () => { showAI(); ai.newChat(); ai.focus(); } },
  { id: "search.open", menu: "AI", group: "search", label: "Search runs…", icon: "telescope", run: () => ide.search.open() },
  { id: "ai.settings", menu: "AI", group: "settings", label: "Settings…", icon: "settings", run: () => ide.settings.open() },
  { id: "ai.spend", menu: "AI", group: "settings", label: "Spend…", icon: "wallet", run: () => ide.spend.open() },

  // Help
  { id: "help.shortcuts", menu: "Help", group: "help", label: "Keyboard shortcuts", icon: "keyboard", keys: ["H"], mode: "command",
    run: () => openShortcuts(document, registry, MENUS) },
  { id: "help.tutorials", menu: "Help", group: "help", label: "Tutorials", icon: "graduation-cap", run: showTutorials },
  { id: "help.about", menu: "Help", group: "help", label: "About qtless", icon: "info",
    run: () => openNote(document, "About qtless", `<p>qtless ${info?.version ?? ""}: a quantum circuit simulator that picks the method per circuit and reports how exact each number is.</p><p class="muted">${document.getElementById("device").textContent}</p>`) },
]);

createMenuBar(document, registry, document.getElementById("menus"));
// right-click on a cell: the cell menu at the pointer (the notebook's pointerdown selected the cell already);
// Shift+right-click keeps the browser's own menu
const CELL_MENU = ["cell.cut", "cell.copy", "cell.paste", "cell.duplicate", null, "cell.delete", null,
  ...KINDS.map(([k]) => `cell.kind.${k}`), null, "cell.clearOutput", "run.cell"];
// right-click on a tab: it becomes the active one and gets its menu
const TAB_MENU = ["file.close", "file.closeOthers", "file.closeRight", "file.closeSaved", "file.closeAll", null, "file.copyPath"];
shell.regions.tabs.addEventListener("contextmenu", e => {
  const t = e.target.closest(".tab");
  if (!t || e.shiftKey) return;
  shell.tabs.activate(t.dataset.id);
  openContextMenu(document, registry, TAB_MENU, e, { onClose: refocus => { if (refocus) t.focus(); } });
});
// right-click on an output: its own actions (pointerdown already selected the cell)
const OUTPUT_MENU = { run: ["output.copyValue", "output.copyCounts"], sweep: ["output.saveSvg", "output.savePng", "output.downloadCsv"] };
document.addEventListener("contextmenu", e => {
  if (e.shiftKey || !nb() || !e.target.closest(".nb-cell")) return;
  const own = e.target.closest(".rc-output") && OUTPUT_MENU[nb().cell?.kind];
  openContextMenu(document, registry, own ? [...own, null, "cell.clearOutput", "ai.explain"] : CELL_MENU, e,
    { onClose: refocus => { if (refocus) nb()?.focus(); } });
});
renderToolbar(document, registry, document.getElementById("tb-main"), [
  { label: "Cell", icon: "plus", title: "Insert a cell below", compact: true, ids: KINDS.map(([k]) => `cell.insertBelow.${k}`) },
  "run.cell", "run.all", "run.stop",
]);
renderToolbar(document, registry, document.getElementById("tb-end"), ["ai.ask"]);
// the sub-bar belongs to notebooks: none on the Search runs tab or with no tab open
const subBar = document.getElementById("toolbar");
const showSubBar = id => { subBar.hidden = !id || id === "search" || files.doc(id)?.type === "text"; };
shell.tabs.onActivate(showSubBar);
shell.tabs.onClose(() => showSubBar(shell.tabs.active()));

document.addEventListener("keydown", registry.handleKey);
document.addEventListener("click", e => {
  const id = e.target.closest("[data-run]")?.dataset.run;
  if (id) registry.run(id);
});
// command-mode keys depend on focus; keep enabled states fresh when focus or tabs change
document.addEventListener("focusin", () => registry.changed());
shell.tabs.onActivate(() => registry.changed());

// the toolbar's cell type is the selected cell's kind (changed through the cell.kind commands); the method is
// the selected run cell's; the budget is the device plans and runs assume
const kind = document.getElementById("kind");
kind.replaceChildren(...KINDS.map(([k, name]) => new Option(name, k)));
kind.addEventListener("change", () => registry.run(`cell.kind.${kind.value}`));
const method = document.getElementById("method");
method.replaceChildren(...METHODS.map(m => new Option(m, m)));
method.addEventListener("change", () => nb()?.setMethod(method.value));
const budget = document.getElementById("budget");
ide.device = () => budget.value || null;
budget.addEventListener("change", () => nb()?.schedulePlan());
registry.onChange(() => {
  const c = nb()?.cell;
  kind.disabled = !c;
  kind.title = c ? "Type of the selected cell" : "Select a cell to change its type";
  if (c) kind.value = KINDS.some(([k]) => k === c.kind) ? c.kind : "";
  const m = c?.method;
  method.disabled = !m;
  method.title = m ? "Method of the selected run cell" : "Select a run cell to choose its method";
  if (m) method.value = m;
});
// the selected cell's toolbar (JupyterLab's cell toolbar): one element that moves into the selected cell
const cellBar = Object.assign(document.createElement("div"), { className: "nb-tools" });
cellBar.setAttribute("role", "toolbar");
cellBar.setAttribute("aria-label", "Cell");
renderToolbar(document, registry, cellBar, ["cell.moveUp", "cell.moveDown", "cell.duplicate",
  { label: "Cell", icon: "plus", title: "Insert a cell below", ids: KINDS.map(([k]) => `cell.insertBelow.${k}`), compact: true, alignRight: true }, "cell.delete"]);
registry.onChange(() => {
  const n = nb(), c = n?.cells?.[n.sel];  // a view without cells (a stand-in, a text document) has no toolbar
  if (!c) cellBar.remove();
  else if (cellBar.parentElement !== c.el) c.el.append(cellBar);
});

// last time's tabs come back once /api/info names the workspace, then the unsaved drafts (which win over a reopened file)
const infoReady = fetch("/api/info").then(r => r.json());
infoReady.catch(() => ({})).then(i => files.restoreTabs(i.workspace)).then(() => files.recover())
  .then(n => { if (!n && !shell.tabs.active()) files.newUntitled(newModel([blankCell("circuit")])); });
shell.status.set("middle", "");
shell.status.set("right", "AI: …");
ide.spend = createSpend({ shell, openNote });
mountAI({ ide, host: shell.regions.ai }).then(p => { ai = ide.ai = p; registry.changed(); });
ide.search = createSearch({ shell, host: document.getElementById("notebook"), askText });
ide.settings = createSettings({ onSaved: () => ide.spend.refresh() });
window.addEventListener("qtless:open-ai-settings", (e) => { e.preventDefault(); ide.settings.open(); });  // the AI pane's "Set up AI…"

infoReady.then(i => {
  info = i;
  const d = i.device || {};
  const parts = [d.name, d.memory, d.sv_limit && `statevector ≤${d.sv_limit}q`];
  document.getElementById("device").textContent = parts.filter(Boolean).join(" · ") || "device";
  for (const p of i.profiles || []) budget.append(new Option(`${p.id} · ${p.memory_gb} GB`, p.id));
}).catch(() => {});

