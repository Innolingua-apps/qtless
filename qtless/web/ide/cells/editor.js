// A CodeMirror editor for a cell. The run keys go to the command registry before CodeMirror's
// own bindings (its default keymap takes Mod-Enter); Esc goes to the registry only when
// CodeMirror has nothing to close.
import { EditorView, keymap, basicSetup, lintGutter, Decoration, StateEffect, StateField, RangeSetBuilder } from "../../vendor/codemirror/cm.js";
import { qtlessTheme } from "../qasm-mode.js";

// the find bar's matches (find.js): a mark on each, another on the current one; redone on edits
const findEffect = StateEffect.define();
const matchMark = Decoration.mark({ class: "cm-findMatch" }), currentMark = Decoration.mark({ class: "cm-findMatch cm-findMatch-current" });
function findMarks(doc, regex, current) {
  const b = new RangeSetBuilder();
  if (regex) for (const m of doc.toString().matchAll(regex)) {
    if (!m[0]) continue;
    const from = m.index, to = from + m[0].length;
    b.add(from, to, current && current.from === from && current.to === to ? currentMark : matchMark);
  }
  return b.finish();
}
const findField = StateField.define({
  create: () => ({ regex: null, current: null, marks: Decoration.none }),
  update(v, tr) {
    const e = tr.effects.find(x => x.is(findEffect));
    if (!e && !tr.docChanged) return v;
    const regex = e ? e.value.regex : v.regex, current = e ? e.value.current : null;
    return { regex, current, marks: findMarks(tr.state.doc, regex, current) };
  },
  provide: f => EditorView.decorations.from(f, v => v.marks),
});
export const setFind = (view, regex, current) => view.dispatch({ effects: findEffect.of({ regex, current }) });

export function cellEditor({ parent, doc, lang, ide, onChange, onCursor, onBlur }) {
  const cmd = id => () => { ide.commands.run(id); return true; };
  const view = new EditorView({
    doc,
    parent,
    extensions: [
      keymap.of([
        { key: "Shift-Enter", run: cmd("run.advance") },
        { key: "Mod-Enter", run: cmd("run.cell") },
        { key: "Mod-Shift-Enter", run: cmd("run.all") },
        { key: "Mod-f", run: cmd("edit.find") },  // the notebook's find, not CodeMirror's panel
      ]),
      basicSetup,
      keymap.of([{ key: "Escape", run: cmd("cell.leave") }]),
      lang,
      lintGutter(),
      findField,
      qtlessTheme,
      EditorView.updateListener.of(u => {
        if (u.docChanged) onChange?.(u.state.doc.toString());
        if (u.selectionSet || u.focusChanged) {
          if (!u.view.hasFocus) { onCursor?.(0, 0); return; }
          const pos = u.state.selection.main.head, line = u.state.doc.lineAt(pos);
          onCursor?.(line.number, pos - line.from + 1);
        }
      }),
      EditorView.domEventHandlers({ blur: () => { onBlur?.(); return false; } }),
    ],
  });
  return view;
}
