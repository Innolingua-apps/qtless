// The command registry: every IDE action is registered once; the menu bar, toolbar,
// palette, shortcuts list and key handler all render from it.
//
//   register({id, label, menu, group, keys, mode, when, run, icon, text, sub, ctxLabel, toolbarIcon})
//   sub: the menu's submenu it sits in; ctxLabel: its label in right-click menus; toolbarIcon: false keeps a
//   toolbar text button text-only
//   text: the toolbar button's text; a toolbar command without it draws its icon only, named by aria-label
//
// keys:  ["Mod+Shift+P"], chords as "D D". Mod is Cmd on macOS and Ctrl elsewhere.
// mode:  "global" (default) fires anywhere; "command" only when no editable has focus (the
//        notebook's Jupyter-style command mode); "editor" only inside one (Esc); "native" is
//        shown but left to the browser or the editor (Undo, Find, ...).
// when:  () => true | false | "reason"; a string or false disables the command, and the string
//        is shown as the reason.

export const IS_MAC = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform || "");
const CHORD_MS = 900;

// "Mod+Shift+P" -> canonical "Ctrl+Shift+P" (or "Meta+Shift+P" on macOS)
export function normalizeKey(spec) {
  const parts = spec.split("+");
  let key = parts.pop();
  if (key === "") key = "+";  // "Mod++"
  const mods = new Set(parts.map(m => (m === "Mod" ? (IS_MAC ? "Meta" : "Ctrl") : m)));
  if (key.length === 1) key = key.toUpperCase();
  return [...["Ctrl", "Alt", "Shift", "Meta"].filter(m => mods.has(m)), key].join("+");
}

// a KeyboardEvent -> the same canonical form; letters and digits come from e.code so that
// Alt (Option on macOS) does not change them
export function eventKey(e) {
  let key = e.key;
  if (/^Key[A-Z]$/.test(e.code)) key = e.code.slice(3);
  else if (/^Digit\d$/.test(e.code)) key = e.code.slice(5);
  else if (key === " ") key = "Space";
  else if (key.length === 1) key = key.toUpperCase();
  if (["Control", "Alt", "Shift", "Meta"].includes(key)) return null;
  const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Meta"].filter(Boolean);
  return [...mods, key].join("+");
}

const MAC_SYM = { Ctrl: "⌃", Alt: "⌥", Shift: "⇧", Meta: "⌘", Enter: "↩", ArrowUp: "↑", ArrowDown: "↓",
                  ArrowLeft: "←", ArrowRight: "→", Escape: "Esc" };
const PC_NAME = { Meta: "Win", ArrowUp: "Up", ArrowDown: "Down", ArrowLeft: "Left", ArrowRight: "Right", Escape: "Esc" };

// how a key spec is shown: "⌘⇧P" on macOS, "Ctrl+Shift+P" elsewhere; chords keep their space
export function displayKey(spec) {
  return spec.split(" ").map(k => {
    const parts = normalizeKey(k).split("+");
    return IS_MAC ? parts.map(p => MAC_SYM[p] || p).join("") : parts.map(p => PC_NAME[p] || p).join("+");
  }).join(" ");
}

export function isEditable(el) {
  if (!el || el === el.ownerDocument?.body) return false;
  if (el.closest?.(".cm-editor")) return true;
  if (el.isContentEditable) return true;
  if (el.tagName === "TEXTAREA" || el.tagName === "SELECT") return true;
  return el.tagName === "INPUT" && !["button", "checkbox", "radio", "range", "submit", "reset"].includes(el.type);
}

export function createRegistry() {
  const cmds = new Map();
  const listeners = { change: [], dispatch: [] };

  function register(cmd) {
    if (!cmd.id || !cmd.label) throw new Error("a command needs an id and a label");
    if (cmds.has(cmd.id)) throw new Error(`command ${cmd.id} registered twice`);
    cmds.set(cmd.id, { mode: "global", keys: [], ...cmd });
    changed();
  }

  // {enabled, reason} for a command, evaluated now
  function state(id) {
    const c = cmds.get(id);
    if (!c) return { enabled: false, reason: "unknown command" };
    let w;
    try { w = c.when ? c.when() : true; } catch (err) { w = String(err.message || err); }
    if (w === true || w === undefined) return { enabled: true, reason: "" };
    return { enabled: false, reason: typeof w === "string" ? w : "Not available now" };
  }

  function run(id, ...args) {
    const c = cmds.get(id);
    if (!c) throw new Error(`no command ${id}`);
    if (!state(id).enabled || c.mode === "native" && !c.run) return false;
    Promise.resolve().then(() => c.run(...args)).catch(err => {
      console.error(`command ${id} failed`, err);
    }).finally(changed);
    return true;
  }

  // Something the `when` checks depend on moved: re-render enabled states (batched).
  let pending = false;
  function changed() {
    if (pending) return;
    pending = true;
    queueMicrotask(() => { pending = false; listeners.change.forEach(f => f()); });
  }

  // key handler: global keys anywhere, command-mode keys only outside editables, chords
  let chord = null;  // {first, timer}
  const active = (c, inEditor) =>
    c.mode === "global" || (c.mode === "command" && !inEditor) || (c.mode === "editor" && inEditor);
  function bindingsFor(seq, inEditor) {
    const out = [];
    for (const c of cmds.values()) {
      if (!active(c, inEditor)) continue;
      if (c.keys.some(k => k.split(" ").map(normalizeKey).join(" ") === seq)) out.push(c);
    }
    return out;
  }
  function startsChord(key, inEditor) {
    for (const c of cmds.values()) {
      if (!active(c, inEditor)) continue;
      if (c.keys.some(k => k.includes(" ") && normalizeKey(k.split(" ")[0]) === key)) return true;
    }
    return false;
  }

  function handleKey(e) {
    if (e.defaultPrevented || e.isComposing) return;
    const key = eventKey(e);
    if (!key) return;
    const inEditor = isEditable(e.target);
    let seq = key;
    if (chord) {
      clearTimeout(chord.timer);
      seq = `${chord.first} ${key}`;
      chord = null;
    }
    const hits = bindingsFor(seq, inEditor);
    if (!hits.length) {
      if (seq === key && startsChord(key, inEditor)) {
        e.preventDefault();
        chord = { first: key, timer: setTimeout(() => { chord = null; }, CHORD_MS) };
      }
      return;
    }
    // several commands may share a key in different contexts: the first enabled one wins
    const c = hits.find(h => state(h.id).enabled) || hits[0];
    e.preventDefault();
    e.stopPropagation();
    const ok = run(c.id);
    listeners.dispatch.forEach(f => f({ id: c.id, key: seq, ran: ok }));
  }

  return {
    register,
    registerAll: list => list.forEach(register),
    get: id => cmds.get(id),
    list: () => [...cmds.values()],
    state, run, changed, handleKey,
    onChange: f => listeners.change.push(f),
    onDispatch: f => listeners.dispatch.push(f),
  };
}

// Fuzzy match for the palette: every query character in order; contiguous runs and word
// starts score higher. Returns null when it does not match.
export function fuzzyScore(query, text) {
  const q = query.toLowerCase().replace(/\s+/g, "");
  if (!q) return { score: 0, hits: [] };
  const t = text.toLowerCase();
  let score = 0, ti = 0, prev = -2;
  const hits = [];
  for (const ch of q) {
    const i = t.indexOf(ch, ti);
    if (i < 0) return null;
    score += 1 + (i === prev + 1 ? 3 : 0) + (i === 0 || /[\s.\-/(]/.test(t[i - 1]) ? 2 : 0);
    hits.push(i);
    prev = i;
    ti = i + 1;
  }
  return { score: score - t.length * 0.01, hits };
}

// A command's place in the menus, for the palette: "File › Export › HTML".
export const commandPath = c => [c.menu, c.sub, c.label].filter(Boolean).join(" › ");
