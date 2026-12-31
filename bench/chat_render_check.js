// Browser check of reply rendering, offline: a server whose scripted model echoes the message
// (QTLESS_AI_FAKE=echo) replies with a table, a QASM block and
// math; the check fails on any request that leaves this machine.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_HOME=/tmp/h \
//     .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_render_check.js
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8765";
const REPLY = [
  "## Result",
  "For a Bell pair, $\\langle Z_0 Z_1 \\rangle = \\frac{1}{\\sqrt 2}$ after the rotation; it costs $5 and $10 is wrong.",
  "",
  "| observable | value | exactness |",
  "|---|---|---|",
  "| $Z_0 Z_1$ | 0.7071 | exact |",
  "| $X_0 X_1$ | 0.7071 | exact |",
  "",
  "$$",
  "S = \\langle A B \\rangle + \\langle A B' \\rangle + \\langle A' B \\rangle - \\langle A' B' \\rangle \\le 2\\sqrt 2",
  "$$",
  "",
  "```qasm",
  "OPENQASM 2.0;",
  'include "qelib1.inc";',
  "qreg q[2];",
  "h q[0];  // superpose",
  "cx q[0],q[1];",
  "ry(pi/4) q[1];",
  "```",
  "",
  "1. Prepare the pair",
  "   - one Hadamard",
  "   - one CNOT",
  "2. Measure, see [the CHSH inequality](https://en.wikipedia.org/wiki/CHSH_inequality)",
  "",
  "> Exact values come from the state vector.",
].join("\n");
(async () => {
  const browser = await launch();
  const errors = [], external = [], fonts = [];
  for (const pg of ["ide"]) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
    page.setDefaultTimeout(IDE_TIMEOUT);
    watchErrors(page, errors);
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    page.on("request", (r) => { if (!r.url().startsWith(base) && !r.url().startsWith("data:")) external.push(r.url()); });
    page.on("response", (r) => { if (/\.woff2$/.test(r.url())) fonts.push(r.status()); });
    await page.goto(`${base}/${pg}`);
    await page.fill("#message", REPLY);
    await page.press("#message", "Enter");
    await page.waitForSelector(".msg.ai .code");
    await page.waitForTimeout(500);
    const r = await page.evaluate(() => {
      const m = document.querySelector(".msg.ai");
      return {
        katexInline: m.querySelectorAll(":scope p .katex").length, katexDisplay: m.querySelectorAll(".math .katex-display").length,
        katexInTable: m.querySelectorAll("table .katex").length, katexErrors: m.querySelectorAll(".katex-error").length,
        dollarsText: /costs \$5 and \$10 is wrong/.test(m.textContent),
        table: !!m.querySelector(".table-wrap table"), rows: m.querySelectorAll("tr").length,
        codeLabel: m.querySelector(".code-head span")?.textContent, hl: [...new Set([...m.querySelectorAll("pre [class^=hljs-]")].map((x) => x.className))],
        load: !!m.querySelector(".code-head .load"), nested: !!m.querySelector("ol > li > ul"), link: m.querySelector("a")?.target,
        quote: !!m.querySelector("blockquote"),
        fontLoaded: document.fonts.check("16px KaTeX_Main"),
      };
    });
    await page.click(".msg.ai .copy");
    r.copy = await page.textContent(".msg.ai .copy");
    console.log("PAGE", pg, JSON.stringify(r));
    await page.locator(".msg.ai").screenshot({ path: `${out}/render-${pg.replace(".html", "")}.png` });
    await page.close();
  }
  console.log("FONTS", JSON.stringify(fonts), "EXTERNAL", JSON.stringify(external), "ERRORS", JSON.stringify(errors));
  await browser.close();
})();
