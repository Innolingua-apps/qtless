// Markdown for model text (chat, later the IDE): paragraphs, lists, tables, code, links, math.
// ES module; katex and hljs are optional globals from vendor/.

import { esc } from "./dom.js";

// -- Markdown: paragraphs, headings, nested lists, quotes, tables, code, links, math ------
// Everything is escaped here; only KaTeX's and highlight.js's own output is trusted as HTML.
// Both are vendored (vendor/), and the page still renders plain text without them.

function math(tex, display) {
  if (typeof katex === "undefined") return `<code>${esc(tex)}</code>`;
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, output: "html" });
}

// Inline spans: `code`, $$display$$, $math$ / \(math\), links, bold, italics. "$5 and $10" stays
// text: a $ opens math only before a non-space and closes after one, not followed by a digit.
const INLINE = /`([^`]+)`|\$\$([^$]+?)\$\$|\\\((.+?)\\\)|\$(?=[^\s$])((?:\\\$|[^$\n])*?[^\s\\$])\$(?!\d)/g;

function inline(s) {
  let out = "", last = 0;
  for (const m of s.matchAll(INLINE)) {
    out += text(s.slice(last, m.index));
    out += m[1] !== undefined ? `<code>${esc(m[1])}</code>` : math(m[2] ?? m[3] ?? m[4], m[2] !== undefined);
    last = m.index + m[0].length;
  }
  return out + text(s.slice(last));
}

// an image only from a relative path on this server (the tutorials' diagrams): no scheme, no
// leading slash, no ".." step
const IMG = /!\[([^\]]*)\]\(((?!\/)(?![^)]*\.\.)[\w-]+(?:\/[\w.-]+)*\.(?:svg|png|jpe?g|gif|webp))\)/g;

function text(s) {
  return esc(s)
    .replace(IMG, '<img class="md-img" src="$2" alt="$1" loading="lazy">')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}

function code(body, lang) {
  let html = esc(body);
  if (typeof hljs !== "undefined") {
    const l = /^(qasm|openqasm)/.test(lang) ? "qasm" : lang;
    try {
      if (l && hljs.getLanguage(l)) html = hljs.highlight(body, { language: l, ignoreIllegals: true }).value;
    } catch { /* plain text */ }
  }
  return `<div class="code"><div class="code-head"><span>${esc(lang || "text")}</span>` +
    `<button type="button" class="copy linkish small">Copy</button></div>` +
    `<pre data-lang="${esc(lang)}"><code class="hljs">${html}</code></pre></div>`;
}

const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE = /^\s*\|.*\|\s*$/;

function list(lines, i) {
  // nested by indent: a deeper marker opens a list inside the last item
  const root = { indent: -1, items: [] };
  const stack = [];
  for (; i < lines.length; i++) {
    const m = LIST.exec(lines[i]);
    if (!m) {
      if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && stack.length) {  // a wrapped item continues
        const top = stack[stack.length - 1];
        top.items[top.items.length - 1].text += " " + lines[i].trim();
        continue;
      }
      break;
    }
    const ind = m[1].replace(/\t/g, "    ").length;
    while (stack.length && stack[stack.length - 1].indent > ind) stack.pop();
    let top = stack[stack.length - 1];
    if (!top || ind > top.indent) {
      const parent = top ? top.items[top.items.length - 1] : root;
      top = { indent: ind, ordered: /\d/.test(m[2]), start: parseInt(m[2], 10), items: [] };
      (parent.lists ||= []).push(top);
      stack.push(top);
    }
    top.items.push({ text: m[3] });
  }
  const render = (l) => {
    const tag = l.ordered ? "ol" : "ul";
    const start = l.ordered && l.start > 1 ? ` start="${l.start}"` : "";
    return `<${tag}${start}>` + l.items.map((it) =>
      `<li>${inline(it.text)}${(it.lists || []).map(render).join("")}</li>`).join("") + `</${tag}>`;
  };
  return [root.lists.map(render).join(""), i];
}

// headings: keep # levels as h1..h6 (notebooks); by default every heading is a small h4 (chat)
export function markdown(src, { headings = false } = {}) {
  const out = [];
  const lines = src.replace(/\r/g, "").split("\n");
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    const t = line.trim();
    if (/^\s*```/.test(line)) {
      const lang = t.slice(3).trim().toLowerCase();
      const body = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) body.push(lines[i]);
      i++;
      out.push(code(body.join("\n"), lang));
    } else if (t === "$$" || t === "\\[") {
      const close = t === "$$" ? "$$" : "\\]";
      const body = [];
      for (i++; i < lines.length && lines[i].trim() !== close; i++) body.push(lines[i]);
      i++;
      out.push(`<div class="math">${math(body.join("\n"), true)}</div>`);
    } else if (/^\$\$.+\$\$$/.test(t) || /^\\\[.+\\\]$/.test(t)) {
      out.push(`<div class="math">${math(t.slice(2, -2), true)}</div>`);
      i++;
    } else if (TABLE.test(line)) {
      const rows = [];
      for (; i < lines.length && TABLE.test(lines[i]); i++) {
        if (!/^\s*\|[\s:|-]+\|\s*$/.test(lines[i])) rows.push(lines[i].trim().slice(1, -1).split("|"));
      }
      out.push('<div class="table-wrap"><table>' + rows.map((r, k) => "<tr>" + r.map((c) =>
        k === 0 ? `<th>${inline(c.trim())}</th>` : `<td>${inline(c.trim())}</td>`).join("") + "</tr>").join("") +
        "</table></div>");
    } else if (LIST.test(line)) {
      let html;
      [html, i] = list(lines, i);
      out.push(html);
    } else if (/^\s*>/.test(line)) {
      const body = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) body.push(lines[i].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${markdown(body.join("\n"), { headings })}</blockquote>`);
    } else if (/^#{1,6}\s/.test(t)) {
      const h = headings ? t.match(/^#+/)[0].length : 4;
      out.push(`<h${h} class="md-h">${inline(t.replace(/^#+\s*/, ""))}</h${h}>`);
      i++;
    } else if (/^([-*_])(\s*\1){2,}$/.test(t)) {
      out.push("<hr>");
      i++;
    } else if (!t) {
      i++;
    } else {
      const para = [line]; // the first line always: "| a" (no closing bar yet) is text, not a table
      for (i++; i < lines.length && lines[i].trim() && !/^(\s*```|\s*\||\s*([-*+]|\d+[.)])\s|#{1,6}\s|\s*>|\s*\$\$\s*$)/.test(lines[i]); i++) {
        para.push(lines[i]);
      }
      out.push(`<p>${para.map(inline).join("<br>")}</p>`);
    }
  }
  return out.join("");
}

// OpenQASM 2/3 for highlight.js
if (typeof hljs !== "undefined") {
  hljs.registerLanguage("qasm", () => ({
    name: "OpenQASM", aliases: ["openqasm"],
    keywords: {
      keyword: "OPENQASM include qreg creg qubit bit gate opaque measure reset barrier if else for while in def return input output let const",
      built_in: "U CX u u1 u2 u3 p x y z h s sdg t tdg sx sxdg rx ry rz rxx ryy rzz cx cy cz ch cp crx cry crz cu cu1 cu3 swap ccx cswap id",
      literal: "pi π tau euler true false",
    },
    contains: [hljs.C_LINE_COMMENT_MODE, hljs.C_BLOCK_COMMENT_MODE, hljs.QUOTE_STRING_MODE, hljs.C_NUMBER_MODE,
      { scope: "operator", match: /->/ }],
  }));
}
