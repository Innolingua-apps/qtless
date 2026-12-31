// Command palette and the shortcuts list, both from the command registry.
import { commandPath, displayKey, fuzzyScore } from "./commands.js";
import { icon } from "./icons.js";

export function modal(doc, cls, label) {
  const back = doc.createElement("div");
  back.className = "ide-modal-back";
  const box = doc.createElement("div");
  box.className = `ide-modal ${cls}`;
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", label);
  back.append(box);
  doc.body.append(back);
  return { back, box };
}

// Ctrl/Cmd+Shift+P: type to filter, arrows to move, Enter runs, Esc closes. Disabled commands
// are listed greyed with their reason and cannot be run.
export function openPalette(doc, registry) {
  if (doc.querySelector(".ide-modal.cmd-palette")) return;
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "cmd-palette", "Command palette");
  box.innerHTML = '<input class="pal-input" type="text" placeholder="Type a command" aria-label="Command" ' +
    'role="combobox" aria-expanded="true" aria-controls="pal-list" autocomplete="off" spellcheck="false">' +
    '<div class="pal-list" id="pal-list" role="listbox"></div>';
  const input = box.querySelector("input"), list = box.querySelector(".pal-list");
  let rows = [], sel = 0;

  function render() {
    const q = input.value.trim();
    rows = registry.list()
      .map(c => ({ c, m: fuzzyScore(q, commandPath(c)), s: registry.state(c.id) }))
      .filter(r => r.m)
      .sort((a, b) => (q ? b.m.score - a.m.score : 0) || (a.s.enabled === b.s.enabled ? 0 : a.s.enabled ? -1 : 1));
    sel = Math.max(0, rows.findIndex(r => r.s.enabled));
    list.replaceChildren(...rows.map((r, i) => {
      const it = doc.createElement("div");
      it.className = "pal-item";
      it.id = `pal-${i}`;
      it.setAttribute("role", "option");
      it.dataset.command = r.c.id;
      if (!r.s.enabled) it.setAttribute("aria-disabled", "true");
      const text = commandPath(r.c);
      const label = doc.createElement("span");
      label.className = "pal-label";
      const hit = new Set(r.m.hits);
      for (let k = 0; k < text.length; k++) {
        if (hit.has(k)) { const b = doc.createElement("b"); b.textContent = text[k]; label.append(b); }
        else label.append(text[k]);
      }
      const keys = doc.createElement("span");
      keys.className = "pal-keys";
      keys.textContent = r.c.keys.map(displayKey).join("  ");
      const ic = doc.createElement("span");
      ic.className = "pal-icon";
      ic.innerHTML = icon(r.c.checked ? (r.c.checked() ? "check" : "") : r.c.icon);  // a theme: ticked when current
      it.append(ic, label, keys);
      if (!r.s.enabled) {
        const why = doc.createElement("span");
        why.className = "pal-why";
        why.textContent = r.s.reason;
        it.append(why);
      }
      return it;
    }));
    mark();
  }
  function mark() {
    [...list.children].forEach((el, i) => el.setAttribute("aria-selected", String(i === sel)));
    const el = list.children[sel];
    if (el) { el.scrollIntoView({ block: "nearest" }); input.setAttribute("aria-activedescendant", el.id); }
  }
  function close() {
    back.remove();
    if (back0?.isConnected) back0.focus();
  }
  function runAt(i) {
    const r = rows[i];
    if (!r || !r.s.enabled) return;
    close();
    registry.run(r.c.id);
  }
  input.addEventListener("input", render);
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") sel = Math.min(rows.length - 1, sel + 1);
    else if (e.key === "ArrowUp") sel = Math.max(0, sel - 1);
    else if (e.key === "Enter") runAt(sel);
    else if (e.key === "Escape") close();
    else return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key.startsWith("Arrow")) mark();
  });
  list.addEventListener("click", e => {
    const it = e.target.closest(".pal-item");
    if (it) runAt([...list.children].indexOf(it));
  });
  back.addEventListener("pointerdown", e => { if (e.target === back) close(); });
  render();
  input.focus();
}

// A list to pick from (File > Open recent): arrows move, Enter or a click picks, Esc closes; a
// disabled entry is greyed with its note and cannot be picked. Items are {text, note, disabled,
// data}; resolves to the picked item, or null.
export function pickOne(doc, title, items, { cls = "" } = {}) {
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, `cmd-palette ${cls}`, title);
  box.innerHTML = '<div class="modal-head"><h2></h2></div><div class="pal-list" role="listbox" tabindex="0"></div>';
  box.querySelector("h2").textContent = title;
  const list = box.querySelector(".pal-list");
  let sel = Math.max(0, items.findIndex(it => !it.disabled));
  list.replaceChildren(...items.map((it, i) => {
    const row = doc.createElement("div");
    row.className = "pal-item";
    row.id = `pick-${i}`;
    row.setAttribute("role", "option");
    if (it.disabled) row.setAttribute("aria-disabled", "true");
    Object.assign(row.dataset, it.data || {});
    const label = doc.createElement("span"), note = doc.createElement("span");
    label.className = "pal-label";
    label.textContent = it.text;
    note.className = "pal-keys";
    note.textContent = it.note || "";
    row.append(label, note);
    return row;
  }));
  const mark = () => {
    [...list.children].forEach((el, i) => el.setAttribute("aria-selected", String(i === sel)));
    const el = list.children[sel];
    if (el) { el.scrollIntoView({ block: "nearest" }); list.setAttribute("aria-activedescendant", el.id); }
  };
  return new Promise(resolve => {
    const done = v => { back.remove(); if (back0?.isConnected) back0.focus(); resolve(v); };
    const pickAt = i => { if (items[i] && !items[i].disabled) done(items[i]); };
    list.addEventListener("keydown", e => {
      if (e.key === "ArrowDown") sel = Math.min(items.length - 1, sel + 1);
      else if (e.key === "ArrowUp") sel = Math.max(0, sel - 1);
      else if (e.key === "Enter") pickAt(sel);
      else if (e.key === "Escape") done(null);
      else return;
      e.preventDefault();
      e.stopPropagation();
      if (e.key.startsWith("Arrow")) mark();
    });
    list.addEventListener("click", e => { const it = e.target.closest(".pal-item"); if (it) pickAt([...list.children].indexOf(it)); });
    back.addEventListener("pointerdown", e => { if (e.target === back) done(null); });
    mark();
    list.focus();
  });
}

// Help > Shortcuts: every command with keys, by menu.
export function openShortcuts(doc, registry, menus) {
  if (doc.querySelector(".ide-modal.ide-shortcuts")) return;
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "ide-shortcuts", "Keyboard shortcuts");
  const head = doc.createElement("div");
  head.className = "modal-head";
  head.innerHTML = `<h2>Keyboard shortcuts</h2><button type="button" class="pane-x" aria-label="Close" title="Close (Escape)">${icon("x")}</button>`;
  const body = doc.createElement("div");
  body.className = "modal-body";
  for (const menu of menus) {
    const cmds = registry.list().filter(c => c.menu === menu && c.keys.length);
    if (!cmds.length) continue;
    const h = doc.createElement("h3");
    h.textContent = menu;
    const table = doc.createElement("table");
    for (const c of cmds) {
      const tr = table.insertRow();
      tr.dataset.command = c.id;
      tr.insertCell().textContent = [c.sub, c.label].filter(Boolean).join(" › ");
      const td = tr.insertCell();
      td.className = "sc-keys";
      for (const k of c.keys) {
        const kbd = doc.createElement("kbd");
        kbd.textContent = displayKey(k);
        kbd.dataset.key = k;
        td.append(kbd);
      }
      if (c.mode === "command") { const m = doc.createElement("span"); m.className = "sc-mode"; m.textContent = "command mode"; td.append(m); }
    }
    body.append(h, table);
  }
  box.append(head, body);
  const close = () => { back.remove(); if (back0?.isConnected) back0.focus(); };
  head.querySelector("button").addEventListener("click", close);
  back.addEventListener("pointerdown", e => { if (e.target === back) close(); });
  box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
  box.tabIndex = -1;
  box.focus();
}

// Help > About and other short notes.
export function openNote(doc, title, html) {
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "ide-note", title);
  box.innerHTML = `<div class="modal-head"><h2></h2><button type="button" class="pane-x" aria-label="Close" title="Close (Escape)">${icon("x")}</button></div><div class="modal-body"></div>`;
  box.querySelector("h2").textContent = title;
  box.querySelector(".modal-body").innerHTML = html;
  const close = () => { back.remove(); if (back0?.isConnected) back0.focus(); };
  box.querySelector("button").addEventListener("click", close);
  back.addEventListener("pointerdown", e => { if (e.target === back) close(); });
  box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
  box.tabIndex = -1;
  box.focus();
}

// A question with buttons ([{label, value, primary}]); resolves to the chosen value, or null on
// Esc or a click outside. The primary button has the focus.
export function ask(doc, title, html, buttons) {
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "ide-note ide-ask", title);
  box.innerHTML = '<div class="modal-head"><h2></h2></div><div class="modal-body"></div><div class="modal-foot"></div>';
  box.querySelector("h2").textContent = title;
  box.querySelector(".modal-body").innerHTML = html;
  return new Promise(resolve => {
    const done = v => { back.remove(); if (back0?.isConnected) back0.focus(); resolve(v); };
    const foot = box.querySelector(".modal-foot");
    for (const b of buttons) {
      const el = doc.createElement("button");
      el.type = "button";
      el.textContent = b.label;
      el.dataset.value = String(b.value);
      if (b.primary) el.className = "primary";
      el.addEventListener("click", () => done(b.value));
      foot.append(el);
    }
    back.addEventListener("pointerdown", e => { if (e.target === back) done(null); });
    box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); done(null); } });
    (foot.querySelector(".primary") || foot.lastChild).focus();
  });
}

// An example's knobs ({name: {default, min, max}}) as number fields (the
// knobs); resolves to {name: value}, or null when cancelled. A value outside its range is shown
// as an error instead of closing.
export function askKnobs(doc, title, knobs, { ok = "Open" } = {}) {
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "ide-note ide-ask", title);
  box.innerHTML = '<div class="modal-head"><h2></h2></div><form class="modal-body" novalidate><div class="knob-fields"></div><p class="ask-err" role="alert"></p><div class="modal-foot"><button type="button" class="cancel">Cancel</button><button type="submit" class="primary"></button></div></form>';
  box.querySelector("h2").textContent = title;
  box.querySelector(".primary").textContent = ok;
  const fields = box.querySelector(".knob-fields");
  for (const [name, k] of Object.entries(knobs)) {
    const lab = doc.createElement("label");
    lab.innerHTML = "<span></span><input type=\"number\" step=\"1\">";
    lab.querySelector("span").textContent = `${name} (${k.min} to ${k.max})`;
    Object.assign(lab.querySelector("input"), { name, min: k.min, max: k.max, value: k.default });
    fields.append(lab);
  }
  return new Promise(resolve => {
    const done = v => { back.remove(); if (back0?.isConnected) back0.focus(); resolve(v); };
    box.querySelector("form").addEventListener("submit", e => {
      e.preventDefault();
      const out = {};
      for (const input of fields.querySelectorAll("input")) {
        const v = Number(input.value), k = knobs[input.name];
        if (!Number.isInteger(v) || v < k.min || v > k.max) {
          box.querySelector(".ask-err").textContent = `${input.name} must be a whole number from ${k.min} to ${k.max}`;
          input.focus();
          return;
        }
        out[input.name] = v;
      }
      done(out);
    });
    box.querySelector(".cancel").addEventListener("click", () => done(null));
    back.addEventListener("pointerdown", e => { if (e.target === back) done(null); });
    box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); done(null); } });
    fields.querySelector("input")?.select();
  });
}

// A one-line text question; resolves to the trimmed text, or null when cancelled or empty.
// `check(text)` returns an error to show instead of closing, or nothing.
export function askText(doc, title, label, value = "", { ok = "OK", check = null } = {}) {
  const back0 = doc.activeElement;
  const { back, box } = modal(doc, "ide-note ide-ask", title);
  box.innerHTML = '<div class="modal-head"><h2></h2></div><form class="modal-body"><label><span></span><input type="text" spellcheck="false" autocomplete="off"></label><p class="ask-err" role="alert"></p><div class="modal-foot"><button type="button" class="cancel">Cancel</button><button type="submit" class="primary"></button></div></form>';
  box.querySelector("h2").textContent = title;
  box.querySelector("label span").textContent = label;
  box.querySelector(".primary").textContent = ok;
  const input = box.querySelector("input");
  input.value = value;
  return new Promise(resolve => {
    const done = v => { back.remove(); if (back0?.isConnected) back0.focus(); resolve(v); };
    box.querySelector("form").addEventListener("submit", e => {
      e.preventDefault();
      const text = input.value.trim();
      const err = text ? check?.(text) : null;
      if (err) { box.querySelector(".ask-err").textContent = err; return; }
      done(text || null);
    });
    box.querySelector(".cancel").addEventListener("click", () => done(null));
    back.addEventListener("pointerdown", e => { if (e.target === back) done(null); });
    box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); done(null); } });
    input.focus();
    const dot = value.lastIndexOf(".");
    input.setSelectionRange(value.lastIndexOf("/") + 1, dot > value.lastIndexOf("/") ? dot : value.length);
  });
}
