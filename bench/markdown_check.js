// Checks the chat page's markdown in node: every prefix of a sample reply renders
// (streamed text is partial, and a partial line once hung the page), and the output for links,
// nested lists, quotes, tables, code and math. KaTeX is stubbed: math shows as <M>tex</M>.
//   node bench/markdown_check.js
// needs: noserver
const path = require("path");
const assert = require("assert");
const { pathToFileURL } = require("url");
globalThis.katex = { renderToString: (tex, o) => (o.displayMode ? `<M d>${tex}</M>` : `<M>${tex}</M>`) };

(async () => {
const { markdown } = await import(pathToFileURL(process.argv[2] || path.join(__dirname, "../qtless/web/shared/markdown.js")));

const sample = "# Title\nSome **bold**, `code` and [a link](https://example.org).\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n" +
  "1. one\n   - nested\n2. two\n- x\n\n> quoted *text*\n\n```qasm\nh q[0];\n```\n$$\n\\frac{1}{2}\n$$\nInline $x^2$ costs $5 and $10. *end* | tail";
for (let k = 0; k <= sample.length; k++) markdown(sample.slice(0, k));
console.log("prefixes ok", sample.length + 1);

const has = (md, ...parts) => { const h = markdown(md); for (const p of parts) assert(h.includes(p), `${JSON.stringify(md)} -> ${h}\n  missing ${p}`); };
const lacks = (md, ...parts) => { const h = markdown(md); for (const p of parts) assert(!h.includes(p), `${JSON.stringify(md)} -> ${h}\n  has ${p}`); };
has("see [docs](https://qtless.dev/x)", '<a href="https://qtless.dev/x" target="_blank" rel="noopener noreferrer">docs</a>');
lacks("[x](javascript:alert(1))", "<a ");
has("<script>alert(1)</script>", "&lt;script&gt;");
has("1. a\n   - b\n   - c\n2. d", "<ol><li>a<ul><li>b</li><li>c</li></ul></li><li>d</li></ol>");
has("3. c\n4. d", '<ol start="3">');
has("> a\n> b", "<blockquote><p>a<br>b</p></blockquote>");
has("| a | b |\n|---|---|\n| 1 | 2 |", '<div class="table-wrap"><table><tr><th>a</th>');
has("```qasm\nh q[0];\n```", '<span>qasm</span>', 'class="copy', '<pre data-lang="qasm"><code class="hljs">h q[0];</code></pre>');
has("$\\langle Z_0 Z_1 \\rangle = \\frac{1}{\\sqrt 2}$", "<M>\\langle Z_0 Z_1 \\rangle = \\frac{1}{\\sqrt 2}</M>");
has("$$\nE = mc^2\n$$", '<div class="math"><M d>E = mc^2</M></div>');
has("$$a+b$$ alone", "<M d>a+b</M>");
has("\\(x\\) and \\[ y \\]", "<M>x</M>");
has("It costs $5 and $10 today.", "It costs $5 and $10 today.");
lacks("It costs $5 and $10 today.", "<M>");
has("`$x$` stays code", "<code>$x$</code>");
has("---", "<hr>");
// images: relative same-origin paths only (the tutorials' diagrams); anything else stays text
has("![a Bell pair](tutorials/img/bell.svg)", '<img class="md-img" src="tutorials/img/bell.svg" alt="a Bell pair" loading="lazy">');
has('![x "y" <z>](tutorials/img/a-b_c.svg)', 'alt="x &quot;y&quot; &lt;z&gt;"');
lacks("![x](tutorials/img/bell.svg)", "<a ");
for (const bad of ["https://evil.example/x.svg", "javascript:alert(1)", "../secret.svg", "/etc/x.svg", "tutorials/../../x.svg", "data:image/svg+xml,<svg>"])
  lacks(`![x](${bad})`, "<img");
console.log("cases ok");
})();
