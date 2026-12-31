// The vendored CodeMirror bundle loads with the network cut off, and the QASM and
// Markdown modes highlight in light and dark with readable colours.
//   BASE=http://127.0.0.1:8013 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots \
//   node bench/codemirror_check.js
const { launch, watchErrors, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const QASM = `OPENQASM 2.0;
include "qelib1.inc";
// a GHZ state on three qubits
qreg q[3];
creg c[3];
h q[0];
cx q[0], q[1];
rz(pi/4) q[2]; /* a phase */
measure q -> c;`;
const MD = "## QAOA on a ring\nThe *best* `gamma` is $\\gamma \\approx 0.39$, see **below**.\n- one\n> note";


(async () => {
  const browser = await launch();
  let failed = 0;
  for (const scheme of ["light", "dark", "midnight"]) {
    const page = await browser.newPage({ viewport: { width: 900, height: 520 }, colorScheme: scheme === "light" ? "light" : "dark" });
    page.setDefaultTimeout(IDE_TIMEOUT);
    await page.addInitScript(t => { try { localStorage.setItem("qtless.theme", t); } catch {} }, scheme);  // the stored theme, not the OS scheme
    const errors = [];
    page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    watchErrors(page, errors);
    const host = new URL(BASE).host;
    await page.route("**/*", r => new URL(r.request().url()).host === host ? r.continue() : r.abort());
    // A bare page on the server's origin with the page tokens (style.css) and the --hl ones (chat.css).
    await page.route(`${BASE}/cm-check.html`, r => r.fulfill({ contentType: "text/html", body:
      '<!doctype html><link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/chat.css">' +
      '<body><div id="a"></div><div id="b"></div></body>' }));
    await page.goto(`${BASE}/cm-check.html`);
    await page.addScriptTag({ type: "module", content: `
      import { EditorView, basicSetup } from "/vendor/codemirror/cm.js";
      import { qasm, markdownLite, qtlessTheme } from "/ide/qasm-mode.js";
      new EditorView({ doc: ${JSON.stringify(QASM)}, extensions: [basicSetup, qasm(), qtlessTheme], parent: document.getElementById("a") });
      new EditorView({ doc: ${JSON.stringify(MD)}, extensions: [basicSetup, markdownLite(), qtlessTheme], parent: document.getElementById("b") });
      window.ready = true;` });
    await page.waitForFunction(() => window.ready, null, { timeout: 5000 });
    const r = await page.evaluate(() => {
      const bg = getComputedStyle(document.querySelector("#a .cm-editor")).backgroundColor;
      const color = (root, text) => {
        for (const s of document.querySelectorAll(`${root} .cm-line span`))
          if (s.textContent === text) return getComputedStyle(s).color;
        return null;
      };
      const plain = getComputedStyle(document.querySelector("#a .cm-line")).color;
      return { bg, plain, kw: color("#a", "OPENQASM"), gate: color("#a", "cx"), num: color("#a", "0.39") || color("#a", "0"),
               pi: color("#a", "pi"), str: color("#a", '"qelib1.inc"'), cmt: color("#a", "// a GHZ state on three qubits"),
               head: color("#b", "## QAOA on a ring"), code: color("#b", "`gamma`"), math: color("#b", "$\\gamma \\approx 0.39$") };
    });
    const tokens = ["kw", "gate", "num", "str", "cmt", "head", "code", "math"];
    const missing = tokens.filter(k => !r[k]);
    const distinct = new Set(["kw", "gate", "num", "str"].map(k => r[k])).size;
    const low = tokens.filter(k => r[k] && contrast(r[k], r.bg) < 3).map(k => `${k} ${contrast(r[k], r.bg).toFixed(2)}`);
    await page.screenshot({ path: `${OUT}/codemirror-${scheme}.png` });
    const ok = !missing.length && distinct === 4 && !low.length && !errors.length;
    if (!ok) failed++;
    console.log(`${scheme}: ${ok ? "ok" : "FAIL"} missing=[${missing}] distinct=${distinct}/4 low=[${low}] errors=${errors.length}`);
    if (errors.length) console.log(errors.join("\n"));
    await page.close();
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})();
