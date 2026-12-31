// The IDE shell: panes, splitters, the saved layout, notebook tabs and the status bar.
// createShell() wires the page in ide.html and returns the API later issues plug into.
import { icon } from "./icons.js";

const KEY = "qtless.layout.v1";
const DEFAULTS = { explorerW: 240, aiW: 360, explorer: true, ai: true, view: "files" };
const VIEWS = { files: { body: "explorer-body", title: "Explorer" }, tutorials: { body: "tutorials-body", title: "Tutorials" } };  // the left pane's views
const LIMITS = { explorer: [160, 480], ai: [260, 640] };
const NOTEBOOK_MIN = 360;
const NARROW = { explorer: "(max-width: 1099px)", ai: "(max-width: 859px)" };

function load() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || "{}");
    return { ...DEFAULTS, ...(s && typeof s === "object" ? s : {}) };
  } catch { return { ...DEFAULTS }; }
}

function save(layout) {
  try { localStorage.setItem(KEY, JSON.stringify(layout)); } catch { /* private mode: layout not kept */ }
}

export function createShell(doc = document) {
  const $ = id => doc.getElementById(id);
  const main = $("main");
  const layout = load();
  const listeners = { activate: [], close: [], view: [] };

  const clamp = (pane, w) => {
    const [lo, hi] = LIMITS[pane];
    const other = pane === "explorer" ? (layout.ai ? layout.aiW : 0) : (layout.explorer ? layout.explorerW : 0);
    const room = main.clientWidth - 40 - 8 - other - NOTEBOOK_MIN;
    return Math.round(Math.max(lo, Math.min(hi, w, Math.max(lo, room))));
  };

  function apply() {
    main.style.setProperty("--explorer-w", `${layout.explorerW}px`);
    main.style.setProperty("--ai-w", `${layout.aiW}px`);
    main.classList.toggle("no-explorer", !layout.explorer);
    main.classList.toggle("no-ai", !layout.ai);
    for (const pane of ["explorer", "ai"]) {
      const s = $(`split-${pane}`);
      s.setAttribute("aria-valuenow", String(pane === "explorer" ? layout.explorerW : layout.aiW));
      s.setAttribute("aria-valuemin", String(LIMITS[pane][0]));
      s.setAttribute("aria-valuemax", String(LIMITS[pane][1]));
    }
    // the left pane shows one view at a time; the rail marks it while the pane is open
    if (!VIEWS[layout.view]) layout.view = DEFAULTS.view;
    for (const [v, { body }] of Object.entries(VIEWS)) {
      $(body).hidden = v !== layout.view;
      doc.querySelector(`.rail-btn[data-view="${v}"]`)?.classList.toggle("on", v === layout.view && isOpen("explorer"));
    }
    $("explorer-title").textContent = VIEWS[layout.view].title;
    $("explorer").setAttribute("aria-label", VIEWS[layout.view].title);
  }

  const narrow = pane => doc.defaultView.matchMedia(NARROW[pane]).matches;
  const isOpen = pane => narrow(pane) ? main.classList.contains(`narrow-${pane}-open`) : layout[pane];

  // Under the narrow widths a pane opens as an overlay and the saved layout is left alone.
  function setOpen(pane, open) {
    if (narrow(pane)) main.classList.toggle(`narrow-${pane}-open`, open);
    else { layout[pane] = open; save(layout); }
    apply();
  }
  const toggle = pane => setOpen(pane, !isOpen(pane));
  // show a view of the left pane, opening the pane
  function showView(view) {
    if (!VIEWS[view]) throw new Error(`no view ${view}`);
    const changed = layout.view !== view;
    layout.view = view;
    save(layout);
    setOpen("explorer", true);
    if (changed) for (const f of listeners.view) f(view);
  }

  function reset() {
    Object.assign(layout, DEFAULTS);
    main.classList.remove("narrow-explorer-open", "narrow-ai-open");
    save(layout);
    apply();
  }

  function resize(pane, w) {
    layout[pane === "explorer" ? "explorerW" : "aiW"] = clamp(pane, w);
    apply();
  }

  // splitters: drag with a pointer, or arrows (Shift for bigger steps) on the focused splitter
  for (const pane of ["explorer", "ai"]) {
    const s = $(`split-${pane}`);
    const width = () => (pane === "explorer" ? layout.explorerW : layout.aiW);
    s.addEventListener("pointerdown", e => {
      e.preventDefault();
      s.setPointerCapture(e.pointerId);
      s.classList.add("dragging");
      const x0 = e.clientX, w0 = width();
      const move = ev => resize(pane, pane === "explorer" ? w0 + (ev.clientX - x0) : w0 - (ev.clientX - x0));
      const up = () => {
        s.classList.remove("dragging");
        s.removeEventListener("pointermove", move);
        s.removeEventListener("pointerup", up);
        save(layout);
      };
      s.addEventListener("pointermove", move);
      s.addEventListener("pointerup", up);
    });
    s.addEventListener("keydown", e => {
      const step = e.shiftKey ? 48 : 16;
      const grow = pane === "explorer" ? { ArrowRight: 1, ArrowLeft: -1 } : { ArrowLeft: 1, ArrowRight: -1 };
      if (!(e.key in grow)) return;
      e.preventDefault();
      resize(pane, width() + grow[e.key] * step);
      save(layout);
    });
    s.addEventListener("dblclick", () => { resize(pane, DEFAULTS[pane === "explorer" ? "explorerW" : "aiW"]); save(layout); });
  }

  // Pane toggles from menus, toolbar and keys go through the command registry (main.js);
  // the rail is the left pane's own switch: a view's button shows that view, or hides the pane when
  // it is the view already showing.
  doc.addEventListener("click", e => {
    const view = e.target.closest(".rail-btn")?.dataset.view;
    if (!VIEWS[view]) return;
    if (view === layout.view && isOpen("explorer")) setOpen("explorer", false);
    else showView(view);
  });
  doc.defaultView.addEventListener("resize", () => {
    // keep saved widths inside what the window allows now, without saving the squeezed values
    main.style.setProperty("--explorer-w", `${clamp("explorer", layout.explorerW)}px`);
    main.style.setProperty("--ai-w", `${clamp("ai", layout.aiW)}px`);
  });

  // notebook tabs
  const tabsEl = $("tabs");
  const tabs = new Map();  // id -> {el, title, dirty}; the order is the row's (tabs can be dragged)
  let active = null;
  let dragging = null;     // the tab id being dragged
  const list = () => [...tabsEl.querySelectorAll(".tab")].map(el => el.dataset.id);
  // moves tab `id` into the place of tab `onto`
  function moveTab(id, onto) {
    const l = list(), i = l.indexOf(id), j = l.indexOf(onto);
    if (i < 0 || j < 0 || i === j) return;
    tabs.get(onto).el[i < j ? "after" : "before"](tabs.get(id).el);
  }
  const clearDrop = () => { for (const el of tabsEl.querySelectorAll(".drop-before, .drop-after")) el.classList.remove("drop-before", "drop-after"); };
  tabsEl.addEventListener("dragover", e => {
    const t = e.target.closest(".tab");
    if (!dragging || !t || t.dataset.id === dragging) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    clearDrop();
    const l = list();
    t.classList.add(l.indexOf(dragging) < l.indexOf(t.dataset.id) ? "drop-after" : "drop-before");
  });
  tabsEl.addEventListener("dragleave", e => { if (!tabsEl.contains(e.relatedTarget)) clearDrop(); });
  tabsEl.addEventListener("drop", e => {
    const t = e.target.closest(".tab");
    clearDrop();
    if (!dragging || !t) return;
    e.preventDefault();
    moveTab(dragging, t.dataset.id);
  });

  function activate(id) {
    if (!tabs.has(id)) return;
    active = id;
    for (const [tid, t] of tabs) t.el.setAttribute("aria-selected", String(tid === id));
    tabs.get(id).el.scrollIntoView({ block: "nearest", inline: "nearest" });
    listeners.activate.forEach(f => f(id));
  }

  // `tip` is the tooltip: a file's workspace path
  function addTab({ id, title, dirty = false, tip = title }) {
    if (tabs.has(id)) { activate(id); return; }
    const el = doc.createElement("div");
    el.className = "tab";
    el.setAttribute("role", "tab");
    el.tabIndex = 0;
    el.dataset.id = id;
    el.title = tip;
    el.innerHTML = `<span class="tab-title"></span><button type="button" class="tab-x" aria-label="Close" title="Close tab"><span>${icon("x")}</span></button>`;
    el.querySelector(".tab-title").textContent = title;
    el.addEventListener("click", e => { if (e.target.closest(".tab-x")) closeTab(id); else activate(id); });
    el.addEventListener("auxclick", e => { if (e.button === 1) closeTab(id); });
    el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); activate(id); } });
    el.draggable = true;
    el.addEventListener("dragstart", e => { e.dataTransfer.setData("text/plain", id); e.dataTransfer.effectAllowed = "move"; dragging = id; el.classList.add("dragging"); });
    el.addEventListener("dragend", () => { dragging = null; el.classList.remove("dragging"); clearDrop(); });
    tabsEl.append(el);
    tabs.set(id, { el, title, dirty: false });
    setDirty(id, dirty);
    activate(id);
  }

  function setDirty(id, dirty) {
    const t = tabs.get(id);
    if (!t) return;
    t.dirty = !!dirty;
    t.el.classList.toggle("dirty", t.dirty);
    t.el.querySelector(".tab-x").setAttribute("aria-label", t.dirty ? "Close (unsaved changes)" : "Close");
  }

  function setTitle(id, title, tip = title) {
    const t = tabs.get(id);
    if (!t) return;
    t.title = title;
    t.el.title = tip;
    t.el.querySelector(".tab-title").textContent = title;
  }

  // Closing a tab with unsaved changes asks first; `force` skips the question.
  function closeTab(id, { force = false } = {}) {
    const t = tabs.get(id);
    if (!t) return true;
    if (t.dirty && !force && !doc.defaultView.confirm(`${t.title} has unsaved changes. Close it anyway?`)) return false;
    const order = list();
    const i = order.indexOf(id);
    t.el.remove();
    tabs.delete(id);
    listeners.close.forEach(f => f(id));
    if (active === id) {
      active = null;
      const next = order[i + 1] ?? order[i - 1];
      if (next !== undefined && tabs.has(next)) activate(next);
      else listeners.activate.forEach(f => f(null));
    }
    return true;
  }

  // status bar: three slots, each takes text or a node
  function setStatus(slot, content) {
    const el = doc.querySelector(`.statusbar [data-slot="${slot}"]`);
    if (!el) throw new Error(`no status slot ${slot}`);
    if (content instanceof doc.defaultView.Node) el.replaceChildren(content);
    else el.textContent = content ?? "";
  }

  apply();

  return {
    regions: { menubar: $("menubar"), toolbar: $("toolbar"), explorer: $("explorer-body"), tutorials: $("tutorials-body"),
               notebook: $("notebook"), ai: $("ai-body"), tabs: tabsEl, statusbar: $("statusbar") },
    panes: { toggle, setOpen, isOpen, resize, reset, layout: () => ({ ...layout }),
             showView, view: () => layout.view, onView: f => listeners.view.push(f) },
    tabs: {
      add: addTab, setDirty, setTitle, close: closeTab, activate, move: moveTab,
      active: () => active, list, title: id => tabs.get(id)?.title, dirty: id => !!tabs.get(id)?.dirty,
      onActivate: f => listeners.activate.push(f), onClose: f => listeners.close.push(f),
    },
    status: { set: setStatus },
  };
}
