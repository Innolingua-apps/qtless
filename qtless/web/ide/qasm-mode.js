// CodeMirror language support for OpenQASM 2/3 and Markdown cells, themed from the page's
// tokens. Both modes are small StreamLanguage parsers; the bundle is web/vendor/codemirror.
import {
  StreamLanguage, LanguageSupport, HighlightStyle, syntaxHighlighting, EditorView, tags as t,
} from "../vendor/codemirror/cm.js";

const KEYWORDS = new Set([
  "OPENQASM", "include", "qreg", "creg", "qubit", "bit", "gate", "opaque", "measure", "reset",
  "barrier", "if", "else", "for", "while", "in", "input", "output", "def", "return", "let",
  "const", "int", "uint", "float", "angle", "bool", "duration", "stretch", "ctrl", "inv", "pow",
  "negctrl", "box", "delay", "break", "continue", "end",
]);
// qtless.gates.GATES, plus names other tools write (u, u1, u2, cnot, cswap, ...).
const GATES = new Set([
  "ccx", "cp", "crz", "cx", "cy", "cz", "h", "i", "id", "iswap", "p", "rx", "rxx", "ry", "ryy",
  "rz", "rzz", "s", "sdg", "swap", "sx", "t", "tdg", "u3", "x", "y", "z",
  "u", "u1", "u2", "U", "CX", "cnot", "cswap", "ch", "crx", "cry", "cu1", "cu3", "sxdg",
]);
const CONSTANTS = new Set(["pi", "π", "tau", "τ", "euler", "ℇ", "true", "false"]);

// ---- completion (Ctrl+Space, or while typing): gate names with their arity, the declared
// registers, the circuit's parameters (the names inside a gate's angle brackets, plus what the
// cell knows) and the statement keywords
const ARITY = {  // name -> [qubits, angles]
  i: [1, 0], id: [1, 0], x: [1, 0], y: [1, 0], z: [1, 0], h: [1, 0], s: [1, 0], sdg: [1, 0], t: [1, 0], tdg: [1, 0],
  sx: [1, 0], sxdg: [1, 0], cx: [2, 0], CX: [2, 0], cnot: [2, 0], cy: [2, 0], cz: [2, 0], ch: [2, 0], swap: [2, 0],
  iswap: [2, 0], ccx: [3, 0], cswap: [3, 0], rx: [1, 1], ry: [1, 1], rz: [1, 1], p: [1, 1], u1: [1, 1], u2: [1, 2],
  u3: [1, 3], u: [1, 3], U: [1, 3], rxx: [2, 1], ryy: [2, 1], rzz: [2, 1], crx: [2, 1], cry: [2, 1], crz: [2, 1],
  cp: [2, 1], cu1: [2, 1], cu3: [2, 3],
};
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const arity = ([q, a]) => plural(q, "qubit") + (a ? `, ${plural(a, "angle")}` : "");
const GATE_OPTIONS = [...GATES].map(label => ({ label, type: "function", detail: ARITY[label] ? arity(ARITY[label]) : "gate" }));
const STATEMENTS = ["qreg", "creg", "measure", "barrier", "reset", "include", "gate"].map(label => ({ label, type: "keyword" }));
const FUNCS = new Set(["sin", "cos", "tan", "exp", "ln", "sqrt", ...CONSTANTS]);
const REG = /\b(qreg|creg)\s+([A-Za-z_]\w*)\s*\[\s*(\d+)\s*\]/g;
const WORD = /[A-Za-z_]\w*/g;
function qasmCompletions(params) {
  return context => {
    const word = context.matchBefore(/[A-Za-z_]\w*/);
    if (!word && !context.explicit) return null;
    const text = context.state.doc.toString();
    const regs = [...text.matchAll(REG)].map(m => ({ label: m[2], type: "variable", detail: `${m[1]}[${m[3]}]`, boost: 2 }));
    const names = new Set(params?.() || []);
    for (const m of text.matchAll(/\(([^()]*)\)/g)) for (const w of m[1].match(WORD) || []) if (!FUNCS.has(w) && !GATES.has(w)) names.add(w);
    const ps = [...names].map(label => ({ label, type: "variable", detail: "parameter", boost: 3 }));
    return { from: word ? word.from : context.pos, options: [...regs, ...ps, ...GATE_OPTIONS, ...STATEMENTS], validFor: /^\w*$/ };
  };
}

export const qasmParser = {
  name: "qasm",
  startState: () => ({ comment: false }),
  token(stream, state) {
    if (state.comment) {
      if (stream.skipTo("*/")) { stream.match("*/"); state.comment = false; } else stream.skipToEnd();
      return "comment";
    }
    if (stream.eatSpace()) return null;
    if (stream.match("//")) { stream.skipToEnd(); return "comment"; }
    if (stream.match("/*")) { state.comment = true; return "comment"; }
    if (stream.match(/^"[^"]*"?/)) return "string";
    if (stream.match(/^(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?(ns|us|µs|ms|s|dt|im)?/)) return "number";
    if (stream.match(/^[A-Za-z_π-ℇτ][\w]*/)) {
      const w = stream.current();
      if (KEYWORDS.has(w)) return "keyword";
      if (CONSTANTS.has(w)) return "atom";
      if (GATES.has(w)) return "def";
      return "variableName";
    }
    if (stream.match(/^->|^[-+*/^=<>!&|%]+/)) return "operator";
    if (stream.match(/^[\[\](){};,]/)) return "punctuation";
    stream.next();
    return null;
  },
  languageData: { commentTokens: { line: "//", block: { open: "/*", close: "*/" } } },
};

// Enough Markdown for editing cells: headings, emphasis, inline and fenced code, lists, quotes,
// links and $math$. The rendered view uses the existing markdown and KaTeX code.
export const markdownParser = {
  name: "markdown",
  startState: () => ({ fence: null, math: false }),
  token(stream, state) {
    if (state.fence) {
      if (stream.sol() && stream.match(state.fence)) { state.fence = null; stream.skipToEnd(); return "meta"; }
      stream.skipToEnd();
      return "monospace";
    }
    if (state.math) {
      if (stream.skipTo("$$")) { stream.match("$$"); state.math = false; } else stream.skipToEnd();
      return "atom";
    }
    if (stream.sol()) {
      const f = stream.match(/^(```|~~~)/);
      if (f) { state.fence = f[0]; stream.skipToEnd(); return "meta"; }
      if (stream.match(/^#{1,6}\s.*/)) return "heading";
      if (stream.match(/^\s*([-*+]|\d+\.)\s/)) return "list";
      if (stream.match(/^>\s?/)) return "quote";
    }
    if (stream.match("$$")) { state.math = true; return "atom"; }
    if (stream.match(/^\$[^$\n]+\$/)) return "atom";
    if (stream.match(/^`[^`\n]+`/)) return "monospace";
    if (stream.match(/^(\*\*|__)[^*_\n]+\1/)) return "strong";
    if (stream.match(/^(\*|_)[^*_\n]+\1/)) return "emphasis";
    if (stream.match(/^\[[^\]\n]*\]\([^)\n]*\)/)) return "link";
    stream.next();
    return null;
  },
};

const highlight = HighlightStyle.define([
  { tag: t.keyword, color: "var(--hl-keyword, #90a600)" },
  { tag: [t.definition(t.variableName), t.function(t.variableName)], color: "var(--hl-title, #4ea3df)", fontWeight: "600" },
  { tag: t.string, color: "var(--hl-string, #2dada3)" },
  { tag: [t.number, t.atom, t.bool], color: "var(--hl-number, #e27bad)" },
  { tag: t.comment, color: "var(--muted, #8f9fa1)", fontStyle: "italic" },
  { tag: [t.operator, t.punctuation], color: "var(--muted, #8f9fa1)" },
  { tag: t.variableName, color: "var(--ink, #b9c2c2)" },
  { tag: t.heading, color: "var(--hl-title, #4ea3df)", fontWeight: "700" },
  { tag: t.strong, fontWeight: "700" },
  { tag: t.emphasis, fontStyle: "italic" },
  { tag: t.monospace, color: "var(--hl-string, #2dada3)", fontFamily: "var(--mono, monospace)" },
  { tag: [t.link, t.url], color: "var(--accent, #4ea3df)", textDecoration: "underline" },
  { tag: [t.list, t.quote, t.meta], color: "var(--hl-attr, #ec7d4e)" },
]);

// Editor chrome from the page tokens, so light and dark follow the page.
export const qtlessTheme = EditorView.theme({
  "&": { color: "var(--ink)", backgroundColor: "var(--panel)", fontSize: "13px" },
  ".cm-content": { fontFamily: "var(--mono)", caretColor: "var(--ink)" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--ink)" },
  "&.cm-focused": { outline: "1px solid var(--accent)" },
  ".cm-gutters": { backgroundColor: "var(--bg)", color: "var(--muted)", borderRight: "1px solid var(--line)" },
  ".cm-activeLine": { backgroundColor: "color-mix(in srgb, var(--accent-soft) 45%, transparent)" },
  ".cm-activeLineGutter": { backgroundColor: "var(--accent-soft)", color: "var(--ink)" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, ::selection":
    { backgroundColor: "color-mix(in srgb, var(--accent) 28%, transparent)" },
  ".cm-searchMatch": { backgroundColor: "var(--approx-soft)", outline: "1px solid var(--approx)" },
  ".cm-tooltip, .cm-panels": { backgroundColor: "var(--panel)", color: "var(--ink)", border: "1px solid var(--line)" },
  ".cm-tooltip.cm-tooltip-autocomplete > ul": { fontFamily: "var(--mono)", fontSize: "12.5px" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--accent-soft)", color: "var(--ink)" },
  ".cm-completionIcon": { display: "none" },
  ".cm-completionDetail": { color: "var(--muted)", fontStyle: "normal", marginLeft: "0.8em" },
  ".cm-diagnostic-error": { borderLeftColor: "var(--error)" },
  ".cm-lintRange-error": { backgroundImage: "none", textDecoration: "underline wavy var(--error)" },
});

export const qasmHighlighting = syntaxHighlighting(highlight);

// `params()` names the circuit's parameters for completion (the cell's sliders)
export function qasm({ params = null } = {}) {
  const parser = { ...qasmParser, languageData: { ...qasmParser.languageData, autocomplete: qasmCompletions(params) } };
  return new LanguageSupport(StreamLanguage.define(parser), [qasmHighlighting]);
}

export function markdownLite() {
  return new LanguageSupport(StreamLanguage.define(markdownParser), [qasmHighlighting]);
}
