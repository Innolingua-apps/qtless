// Markdown cell: rendered with the shared markdown and KaTeX code; double-click or Enter edits it
// in CodeMirror, Esc or Shift+Enter renders it again. A cell starting with a heading gets a caret
// that collapses its section (notebook.js tells the view the state and how many cells hide).
import { markdown } from "../../shared/markdown.js";
import { markdownLite } from "../qasm-mode.js";
import { cellEditor, setFind } from "./editor.js";

export function markdownView(data, el, ctx) {
  let text = data.source, editor = null;
  let sec = { heading: false, collapsed: false, hidden: 0 };
  el.classList.add("md-cell");
  const shown = document.createElement("div");
  shown.className = "md-render";
  const edit = document.createElement("div");
  edit.className = "md-edit";
  el.append(shown, edit);

  const act = (tag, cls, label, title) => {
    const e = document.createElement(tag);
    e.className = cls; e.textContent = label; e.title = title;
    e.addEventListener("click", ev => { ev.stopPropagation(); ctx.toggleSection(); });
    e.addEventListener("dblclick", ev => ev.stopPropagation());
    return e;
  };
  function decorate() {
    shown.querySelectorAll(".collapser, .md-hidden").forEach(e => e.remove());
    const h = sec.heading && shown.querySelector("h1, h2, h3, h4, h5, h6");
    if (!h) return;
    const b = act("button", "collapser", "", sec.collapsed ? "Expand the section" : "Collapse the section");  // the glyph is CSS: the heading's text stays its own
    b.type = "button";
    b.setAttribute("aria-expanded", String(!sec.collapsed));
    b.setAttribute("aria-label", b.title);
    h.prepend(b);
    if (sec.collapsed) h.append(act("span", "md-hidden", `${sec.hidden} cell${sec.hidden === 1 ? "" : "s"} hidden`, "Expand the section"));
  }
  function render() {
    shown.innerHTML = text.trim() ? markdown(text, { headings: true }) : '<p class="md-empty">Empty markdown cell. Double-click or press Enter to write.</p>';
    decorate();
    shown.hidden = false;
    edit.hidden = true;
  }
  function open(focus = true) {
    if (!editor) {
      editor = cellEditor({ parent: edit, doc: text, lang: markdownLite(), ide: ctx.ide,
        onChange: t => { text = t; ctx.changed(); }, onCursor: ctx.cursor });
    }
    shown.hidden = true;
    edit.hidden = false;
    if (focus) editor.focus();
  }
  shown.addEventListener("dblclick", () => open());
  render();

  return {
    source: () => text,
    setSource: t => {
      if (editor) { editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: t } }); if (!shown.hidden) render(); }
      else { text = t; ctx.changed(); render(); }
    },
    selected: () => (editor && !edit.hidden ? editor.state.sliceDoc(editor.state.selection.main.from, editor.state.selection.main.to) : ""),
    select: (key, from, to) => {  // shows the match in the editor; "opened" when it opened it for that
      const was = edit.hidden;
      if (was) open(false);
      editor.dispatch({ selection: { anchor: from, head: to }, scrollIntoView: true });
      return was ? "opened" : "";
    },
    highlight: (regex, current) => { if (editor) setFind(editor, regex, current); },
    cursor: () => (editor && !edit.hidden ? editor.state.selection.main.head : null),  // null: not being edited
    focus: open,
    blur: () => { if (editor && !edit.hidden) render(); },
    run: render,
    section: s => { sec = s; if (!shown.hidden) decorate(); },
    destroy: () => editor?.destroy(),
  };
}
