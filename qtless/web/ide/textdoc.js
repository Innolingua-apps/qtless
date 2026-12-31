// A text file in a tab (.md, .txt, .json): one CodeMirror editor over the whole file. It gives
// files.js the surface a Notebook does (show, focus, destroy, dirty, touch, markSaved, export,
// replaceModel) so a tab can hold either.
import { EditorView, basicSetup } from "../vendor/codemirror/cm.js";
import { qtlessTheme } from "./qasm-mode.js";

export class TextDoc {
  constructor({ host, ide, text, onDirty }) {
    this.ide = ide;
    this.host = host;
    this.onDirty = onDirty;
    this.isText = true;
    this.saved = text;
    this.dirty = false;
    this.title = "";
    host.className = "doc text-doc";
    this.view = new EditorView({
      doc: text,
      parent: host,
      extensions: [
        basicSetup,
        qtlessTheme,
        EditorView.updateListener.of(u => {
          if (u.docChanged) this.setDirty(u.state.doc.toString() !== this.saved);
          if (u.selectionSet || u.focusChanged) {
            if (!u.view.hasFocus) { this.cursor(0, 0); return; }
            const pos = u.state.selection.main.head, line = u.state.doc.lineAt(pos);
            this.cursor(line.number, pos - line.from + 1);
          }
        }),
      ],
    });
  }
  cursor(line, col) { if (!this.host.hidden) this.ide.shell.status.set("middle", line ? `Ln ${line}, Col ${col}` : ""); }
  setDirty(d) { if (d === this.dirty) return; this.dirty = d; this.onDirty?.(d); }
  touch() { this.saved = null; this.setDirty(true); }  // the file is gone or restored: unsaved until saved
  markSaved() { this.saved = this.export(); this.setDirty(false); }
  export() { return this.view.state.doc.toString(); }
  replaceModel(text) {
    this.saved = text;
    this.view.dispatch({ changes: { from: 0, to: this.view.state.doc.length, insert: text } });
    this.setDirty(false);
  }
  show(on, title) {
    this.host.hidden = !on;
    if (!on) return;
    if (title) this.title = title;
    this.ide.shell.status.set("left", `${this.title} · text`);
  }
  focus() { this.view.focus(); }
  destroy() { this.view.destroy(); this.host.remove(); }
}
