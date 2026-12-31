// Find and replace across the notebook (Ctrl+F): a bar under the toolbar that searches every
// cell's text (markdown source, circuit code, run and sweep observables), highlights and counts
// the matches, and steps through them with Enter / Shift+Enter selecting the cell and the match
// while the focus stays in the box. Replace edits the current match, Replace all every match as
// one undo step. Escape closes it and returns to the notebook.
export function createFind({ ide, el }) {
  const $ = s => el.querySelector(s);
  const q = $(".find-q"), r = $(".find-r"), count = $(".find-count"), caseBox = $(".find-case"), reBox = $(".find-re");
  const nb = () => ide.notebook;
  const escapeRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  let regex = null, matches = [], cur = -1;  // matches: [{index, key, from, to}] in document order
  const opened = new Set();                  // markdown views the find opened to show a match; rendered again on close

  // the pattern: null when the box is empty, undefined when the regex does not parse
  function pattern() {
    const s = q.value;
    if (!s) return null;
    try { return new RegExp(reBox.checked ? s : escapeRe(s), caseBox.checked ? "g" : "gi"); } catch { return undefined; }
  }
  // the searchable texts of a cell: its source, or a run/sweep cell's observable
  const texts = c => (c.view.setSource ? [{ key: "source", text: c.view.source() }]
    : c.view.observable ? [{ key: "observable", text: c.view.observable() }] : []);
  const setText = (c, key, t) => (key === "source" ? c.view.setSource(t) : c.view.setObservable(t));
  const replacement = () => (reBox.checked ? r.value : () => r.value);  // $1 only in regex mode

  function scan() {
    regex = pattern();
    matches = [];
    const n = nb();
    if (n?.cells && regex) n.cells.forEach((c, index) => {
      for (const { key, text } of texts(c)) for (const m of text.matchAll(regex)) if (m[0]) matches.push({ index, key, from: m.index, to: m.index + m[0].length });
    });
    if (cur >= matches.length) cur = matches.length - 1;
    paint();
  }
  function paint() {
    const n = nb(), m = matches[cur], k = matches.length;
    if (n?.cells) n.cells.forEach((c, index) => c.view.highlight?.(regex || null, m && m.index === index ? m : null));
    count.textContent = regex === undefined ? "bad pattern" : !regex ? "" : !k ? "no matches" : cur < 0 ? `${k} match${k === 1 ? "" : "es"}` : `${cur + 1} of ${k}`;
    el.classList.toggle("none", !!regex && !k);
  }
  function show() {  // the current match: its cell selected, the match selected in its editor
    const n = nb(), m = matches[cur];
    if (!m) return paint();
    n.selectAt(m.index, { keepFocus: true });
    const v = n.cells[m.index].view;
    if (v.select?.(m.key, m.from, m.to) === "opened") opened.add(v);
    paint();
  }
  function go(step) {
    if (!matches.length) return paint();
    if (cur < 0) {  // from the selected cell on
      const i = matches.findIndex(m => m.index >= nb().sel);
      cur = step > 0 ? Math.max(i, 0) : i < 0 ? matches.length - 1 : (i - 1 + matches.length) % matches.length;
    } else cur = (cur + step + matches.length) % matches.length;
    show();
  }
  function replace() {
    const m = matches[cur];
    if (!m) return go(1);
    const n = nb(), c = n.cells[m.index], t = texts(c).find(x => x.key === m.key).text;
    const one = new RegExp(regex.source, regex.flags.replace("g", ""));
    n.snapshot();
    setText(c, m.key, t.slice(0, m.from) + t.slice(m.from, m.to).replace(one, replacement()) + t.slice(m.to));
    const keep = cur;
    scan();
    cur = matches.length ? Math.min(keep, matches.length - 1) : -1;
    show();
  }
  function replaceAll() {
    if (!matches.length) return;
    const n = nb(), done = matches.length, by = new Map();
    for (const m of matches) by.set(`${m.index}:${m.key}`, m);
    n.snapshot();
    for (const m of by.values()) { const c = n.cells[m.index]; setText(c, m.key, texts(c).find(x => x.key === m.key).text.replace(regex, replacement())); }
    ide.shell.status.set("middle", `replaced ${done} match${done === 1 ? "" : "es"}`);
    cur = -1;
    scan();
  }
  function open() {
    el.hidden = false;
    const sel = nb()?.cells?.[nb().sel]?.view.selected?.();  // the editor's selection seeds the box
    if (sel && !sel.includes("\n")) q.value = sel;
    q.focus();
    q.select();
    cur = -1;
    scan();
  }
  function close() {
    if (el.hidden) return;
    el.hidden = true;
    regex = null; matches = []; cur = -1;
    paint();
    for (const v of opened) v.blur();
    opened.clear();
    nb()?.focus();
  }

  q.addEventListener("input", () => { cur = -1; scan(); });
  for (const box of [caseBox, reBox]) box.addEventListener("change", () => { cur = -1; scan(); });
  el.addEventListener("keydown", e => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (e.target === r) replace(); else go(e.shiftKey ? -1 : 1); }
  });
  el.addEventListener("click", e => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act) ({ prev: () => go(-1), next: () => go(1), replace, replaceAll, close })[act]?.();
  });
  ide.commands.onChange(() => { if (!el.hidden) scan(); });  // edits, undo, another tab
  return { open, close, next: () => go(1), prev: () => go(-1), isOpen: () => !el.hidden };
}
