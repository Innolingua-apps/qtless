// Menu bar and toolbar, both rendered from the command registry.
import { displayKey } from "./commands.js";
import { icon } from "./icons.js";

export const MENUS = ["File", "Edit", "View", "Cell", "Run", "AI", "Help"];

// Group order per menu, where registration order is not the menu's (others: registration order).
export const GROUP_ORDER = {
  File: ["new", "save", "explorer", "close"],
  View: ["palette", "panes", "tabs", "theme", "cell", "outputs"],
  Cell: ["insert", "select", "move", "output"],
};
// The icon of each submenu's own row, by "Menu/Sub".
export const SUBMENU_ICONS = {
  "File/New": "plus", "File/Open": "folder-open", "File/Export": "share", "File/This file": "file",
  "File/Selected in explorer": "folder-tree", "File/Close": "circle-x",
  "Edit/Find": "text-search", "Edit/Cell": "rows-3",
  "View/Panes": "layout-panel-left", "View/Theme": "sun-moon", "View/Tabs": "panels-top-left", "View/Line numbers": "list-ordered", "View/Outputs": "panel-bottom",
  "Cell/Insert below": "between-horizontal-end", "Cell/Insert above": "between-horizontal-start", "Cell/Change type": "repeat",
  "Cell/Select": "mouse-pointer-2", "Cell/Output": "panel-bottom-open",
};

// Rows in group order (stable), a null between groups.
function grouped(rows, rank) {
  const out = [];
  let group;
  for (const n of rows.map((n, i) => [n, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([n]) => n)) {
    if (out.length && n.group !== group) out.push(null);
    group = n.group;
    out.push(n);
  }
  return out;
}

// One menu as rows: commands, null separators, and submenu nodes {sub, label, group, icon, cmds, items}
// placed where their first command is.
export function menuItems(registry, menu) {
  const rows = [], subs = new Map();
  for (const c of registry.list().filter(c => c.menu === menu)) {
    if (!c.sub) { rows.push(c); continue; }
    if (!subs.has(c.sub)) {
      const n = { sub: c.sub, label: c.sub, group: c.group, icon: SUBMENU_ICONS[`${menu}/${c.sub}`], cmds: [] };
      subs.set(c.sub, n);
      rows.push(n);
    }
    subs.get(c.sub).cmds.push(c);
  }
  for (const n of subs.values()) n.items = grouped(n.cmds, () => 0);
  const order = GROUP_ORDER[menu] || [];
  const rank = n => (order.includes(n.group) ? order.indexOf(n.group) : order.length);
  return grouped(rows, rank);
}

const HOVER_MS = 150;
const NOTHING = "Nothing here applies now";
const span = (doc, cls, text) => Object.assign(doc.createElement("span"), { className: cls, textContent: text ?? "" });

let ids = 0;  // ids for submenu rows and their child menus (aria-labelledby, aria-controls)

// One popup menu listing `items` (rows from menuItems, or commands, null a separator) at `anchor`: an element
// (below it; beside it with `side`, for a submenu) or a point {x, y} (a context menu at the pointer).
// A submenu row opens its child after HOVER_MS of hover, or at once on a click, Enter or ArrowRight.
// `root` is the top popup of a chain: it alone listens on the document, and a command run anywhere closes it.
export function popup(doc, registry, items, anchor, { onClose, onSwitch, alignRight, context, side, root } = {}) {
  const pop = doc.createElement("div");
  pop.className = "menu-pop";
  pop.setAttribute("role", "menu");
  const nodes = new Map();
  for (const c of items) {
    if (!c) { pop.append(Object.assign(doc.createElement("div"), { className: "menu-sep", role: "separator" })); continue; }
    const it = doc.createElement("button");
    it.type = "button";
    it.className = "menu-item";
    it.setAttribute("role", "menuitem");
    it.tabIndex = -1;
    let reason = null, tail;
    if (c.items) {
      it.classList.add("mi-sub");
      it.dataset.sub = c.sub;
      it.setAttribute("aria-haspopup", "menu");
      it.setAttribute("aria-expanded", "false");
      if (!c.cmds.some(x => registry.state(x.id).enabled)) reason = NOTHING;
      tail = span(doc, "mi-arrow");
      tail.innerHTML = icon("chevron-right");
    } else {
      it.dataset.command = c.id;
      if (c.checked) { it.setAttribute("role", "menuitemradio"); it.setAttribute("aria-checked", String(!!c.checked())); }
      const s = registry.state(c.id);
      if (!s.enabled) reason = s.reason;
      tail = span(doc, "mi-keys", c.keys.length ? displayKey(c.keys[0]) : "");
    }
    // the reason shows as the tooltip only: a line inside the item would resize the open menu
    if (reason) { it.setAttribute("aria-disabled", "true"); it.title = reason; it.setAttribute("aria-description", reason); }
    const ic = span(doc, "mi-icon");
    // a radio row (a theme) shows a check when it is the current one, and an empty slot otherwise
    ic.innerHTML = icon(c.checked && !c.items ? (c.checked() ? "check" : "") : c.icon);
    it.append(ic, span(doc, "mi-label", (context && c.ctxLabel) || c.label), tail);
    nodes.set(it, c);
    pop.append(it);
  }
  const win = doc.defaultView;
  const r = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: anchor.x, top: anchor.y, bottom: anchor.y };
  doc.body.append(pop);
  if (side) {
    // beside the parent row; flip left at the window's right edge, and when neither side fits pin to that
    // edge (covering the parent's end, not its start); shift up at the bottom edge
    const w = pop.offsetWidth, h = pop.offsetHeight;
    let left = r.right - 2;
    if (left + w > win.innerWidth - 4) left = r.left - w + 2 >= 4 ? r.left - w + 2 : Math.max(4, win.innerWidth - 4 - w);
    pop.style.left = `${left}px`;
    pop.style.top = `${Math.max(4, Math.min(r.top - 5, win.innerHeight - 4 - h))}px`;
    pop.style.maxHeight = `${win.innerHeight - 8}px`;
  } else {
    pop.style.left = `${Math.max(4, Math.min(r.left, win.innerWidth - 300))}px`;
    pop.style.top = `${r.bottom + 2}px`;
    // alignRight: the menu's right edge on the anchor's, for a button at the right of its area
    if (alignRight && r.right) pop.style.left = `${Math.max(4, r.right - pop.offsetWidth)}px`;
    // below the anchor when it fits, else above it (a context menu near the bottom edge)
    const below = win.innerHeight - r.bottom - 12;
    if (pop.offsetHeight > below && r.top - 12 > below) {
      pop.style.top = `${Math.max(4, r.top - 2 - pop.offsetHeight)}px`;
      pop.style.maxHeight = `${r.top - 12}px`;
    } else pop.style.maxHeight = `${below}px`;
  }

  const entries = () => [...pop.querySelectorAll(".menu-item")];
  const focusAt = i => { const e = entries(); if (e.length) e[(i + e.length) % e.length].focus(); };
  let child = null, childRow = null, timer = 0, hover = null;
  const api = {
    el: pop, close, focusFirst: () => focusAt(0),
    contains: t => pop.contains(t) || !!child?.contains(t),
    deepest: () => (child ? child.deepest() : api),
  };
  const top = root || api;

  function openChild(it, focus) {
    clearTimeout(timer);
    if (childRow === it) { if (focus) child.focusFirst(); return; }
    child?.close(false);
    if (it.getAttribute("aria-disabled") === "true") return;
    childRow = it;
    it.setAttribute("aria-expanded", "true");
    // onSwitch: → on a plain row in the child moves to the next menu, as it does in the parent
    child = popup(doc, registry, nodes.get(it).items, it, { side: true, root: top, context, onSwitch,
      onClose: refocus => {
        it.setAttribute("aria-expanded", "false");
        it.removeAttribute("aria-controls");
        child = childRow = null;
        if (refocus) it.focus();
      } });
    child.el.dataset.sub = it.dataset.sub;
    it.id ||= `mi-${++ids}`;
    child.el.id = `menu-${++ids}`;
    child.el.setAttribute("aria-labelledby", it.id);
    it.setAttribute("aria-controls", child.el.id);
    // in the child: a pending switch is cancelled, and the row crossed on the way in counts as left
    child.el.addEventListener("pointerenter", () => { clearTimeout(timer); hover = null; });
    if (focus) child.focusFirst();
  }
  function close(refocus) {
    clearTimeout(timer);
    child?.close(false);
    pop.remove();
    if (!root) {
      doc.removeEventListener("pointerdown", outside, true);
      doc.removeEventListener("keydown", esc, true);
    }
    onClose?.(refocus);
  }
  function activate(it, focus) {
    if (it.classList.contains("mi-sub")) { openChild(it, focus); return; }
    if (it.getAttribute("aria-disabled") === "true") return;
    top.close(true);
    registry.run(it.dataset.command);
  }
  const outside = e => { if (!api.contains(e.target) && !anchor.contains?.(e.target)) close(false); };
  // Esc closes the deepest open popup wherever focus is (a mouse-opened menu leaves it on the title)
  const esc = e => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); api.deepest().close(true); } };
  if (!root) {
    doc.addEventListener("pointerdown", outside, true);
    doc.addEventListener("keydown", esc, true);
  }
  pop.addEventListener("click", e => { const it = e.target.closest(".menu-item"); if (it) activate(it, e.detail === 0); });
  pop.addEventListener("pointerleave", () => { hover = null; });
  pop.addEventListener("pointermove", e => {
    const it = e.target.closest(".menu-item");
    if (!it || it === hover) return;
    hover = it;
    if (doc.activeElement !== it) it.focus();
    clearTimeout(timer);
    if (it === childRow) return;
    if (it.classList.contains("mi-sub")) timer = setTimeout(() => openChild(it, false), HOVER_MS);
    else if (child) timer = setTimeout(() => child?.close(false), HOVER_MS);
  });
  pop.addEventListener("keydown", e => {
    const e2 = entries(), i = e2.indexOf(doc.activeElement), cur = e2[i];
    if (e.key === "ArrowDown") focusAt(i + 1);
    else if (e.key === "ArrowUp") focusAt(i < 0 ? -1 : i - 1);
    else if (e.key === "Home") focusAt(0);
    else if (e.key === "End") focusAt(-1);
    else if (e.key === "Enter" || e.key === " ") { if (cur) activate(cur, true); }
    else if (e.key === "Tab") top.close(false);
    else if (e.key === "ArrowRight" && cur?.classList.contains("mi-sub")) openChild(cur, true);
    else if (e.key === "ArrowLeft" && side) close(true);
    else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && onSwitch) onSwitch(e.key === "ArrowLeft" ? -1 : 1);
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  return api;
}

// The menu bar: click opens a menu, hovering another title while one is open switches to it,
// arrows move across titles and items, Esc closes and returns focus.
export function createMenuBar(doc, registry, host) {
  host.replaceChildren();
  const titles = MENUS.map(name => {
    const b = doc.createElement("button");
    b.type = "button";
    b.className = "menu-title";
    b.setAttribute("role", "menuitem");
    b.setAttribute("aria-haspopup", "menu");
    b.setAttribute("aria-expanded", "false");
    b.dataset.menu = name;
    b.textContent = name;
    host.append(b);
    return b;
  });
  let open = null;  // {i, pop}

  function show(i, focusItem) {
    const prev = open;
    if (prev) { open = null; prev.pop.close(false); }
    const t = titles[i];
    const pop = popup(doc, registry, menuItems(registry, MENUS[i]), t, {
      onClose: refocus => {
        t.setAttribute("aria-expanded", "false");
        t.classList.remove("open");
        if (open?.pop === pop) open = null;
        if (refocus) t.focus();
      },
      onSwitch: d => show((i + d + titles.length) % titles.length, true),
    });
    pop.el.dataset.menu = MENUS[i];
    t.setAttribute("aria-expanded", "true");
    t.classList.add("open");
    open = { i, pop };
    if (focusItem) pop.focusFirst();
  }

  titles.forEach((t, i) => {
    t.addEventListener("click", e => {
      if (open?.i === i) open.pop.close(false);
      else show(i, e.detail === 0);  // keyboard click: focus the first item
    });
    t.addEventListener("pointerenter", () => { if (open && open.i !== i) show(i, false); });
    t.addEventListener("keydown", e => {
      if (e.key === "ArrowDown") { e.preventDefault(); show(i, true); }
      else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        titles[(i + (e.key === "ArrowRight" ? 1 : -1) + titles.length) % titles.length].focus();
      }
    });
  });
  return { open: name => show(MENUS.indexOf(name), true), close: () => open?.pop.close(false), titles };
}

// The toolbar: a list of command ids ("|" a separator, {menu, label, ids} a dropdown),
// rendered as buttons whose enabled state follows the registry.
export function renderToolbar(doc, registry, host, items) {
  const buttons = [];
  host.replaceChildren();
  for (const item of items) {
    if (item === "|") { host.append(Object.assign(doc.createElement("span"), { className: "tb-sep" })); continue; }
    if (typeof item === "object") {
      const b = doc.createElement("button");
      b.type = "button";
      b.className = "tb";
      b.setAttribute("aria-haspopup", "menu");
      b.dataset.dropdown = item.label;
      // compact: the icon and caret only, the label read out (the cell toolbar's +)
      b.innerHTML = `${icon(item.icon)}${item.compact ? "" : "<span></span>"}<span class="tb-caret" aria-hidden="true">${icon("chevron-down")}</span>`;
      if (item.compact) b.setAttribute("aria-label", item.title || item.label);
      else b.querySelector("span").textContent = item.label;
      b.title = item.title || item.label;
      let pop = null;
      b.addEventListener("click", e => {
        if (pop) { pop.close(false); return; }
        pop = popup(doc, registry, item.ids.map(id => registry.get(id)), b, { alignRight: item.alignRight, onClose: refocus => { pop = null; if (refocus) b.focus(); } });
        if (e.detail === 0) pop.focusFirst();
      });
      host.append(b);
      continue;
    }
    const c = registry.get(item);
    if (!c) throw new Error(`toolbar: no command ${item}`);
    const b = doc.createElement("button");
    b.type = "button";
    b.className = `tb${c.accent ? " accent" : ""}`;
    b.dataset.command = c.id;
    // toolbarIcon: false keeps a text button text-only (the icon is for its menu row)
    b.innerHTML = (c.icon && c.toolbarIcon !== false ? icon(c.icon) : "") + (c.text ? "<span></span>" : "");
    if (c.text) b.querySelector("span").textContent = c.text;
    else b.setAttribute("aria-label", c.label);
    b.addEventListener("click", () => registry.run(c.id));
    host.append(b);
    buttons.push([b, c]);
  }
  const refresh = () => {
    for (const [b, c] of buttons) {
      const { enabled, reason } = registry.state(c.id);
      b.disabled = !enabled;
      const keys = c.keys.length ? ` (${displayKey(c.keys[0])})` : "";
      b.title = enabled ? c.label + keys : `${c.label}: ${reason}`;
    }
  };
  registry.onChange(refresh);
  refresh();
  return { refresh };
}
