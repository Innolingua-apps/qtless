// What the qtless pages import from web/vendor/codemirror/cm.js.
export { basicSetup, minimalSetup } from "codemirror";
export { EditorView, keymap, lineNumbers, placeholder, Decoration, ViewPlugin, WidgetType } from "@codemirror/view";
export { EditorState, Compartment, StateEffect, StateField, RangeSetBuilder } from "@codemirror/state";
export { StreamLanguage, HighlightStyle, syntaxHighlighting, LanguageSupport, indentUnit } from "@codemirror/language";
export { defaultKeymap, history, historyKeymap, indentWithTab, undo, redo } from "@codemirror/commands";
export { search, searchKeymap, openSearchPanel, highlightSelectionMatches } from "@codemirror/search";
export { linter, lintGutter, setDiagnostics, forceLinting } from "@codemirror/lint";
export { tags } from "@lezer/highlight";
