// Workflow 3: exploring results. A notebook with headings, a circuit, a run and a sweep is
// imported and run; then the user folds outputs, clears them all, saves the chart, exports the
// notebook for a colleague, navigates by a table of contents. Probes, see workflow_lib.js.
const fs = require("fs");
const path = require("path");
const { OUT, probe, launch, finish, run, cmdLike, idle, kinds } = require("./workflow_lib");

const QAOA = `OPENQASM 2.0;
include "qelib1.inc";
qreg q[4];
h q;
rzz(2*gamma) q[0], q[1];
rzz(2*gamma) q[1], q[2];
rzz(2*gamma) q[2], q[3];
rx(2*beta) q;
`;
const COST = "Z0 Z1 + Z1 Z2 + Z2 Z3";
const raw = (id, meta, source = "") => ({ cell_type: "raw", id, metadata: { qtless: meta }, source });
const NB = {
  cells: [
    { cell_type: "markdown", id: "h1", metadata: {}, source: "# QAOA study\nOne layer on a path of four nodes." },
    { cell_type: "markdown", id: "h2a", metadata: {}, source: "## Circuit" },
    raw("circ", { kind: "circuit", lang: "qasm", params: { gamma: 0.4, beta: -0.3 } }, QAOA),
    { cell_type: "markdown", id: "h2b", metadata: {}, source: "## Energy and landscape" },
    raw("energy", { kind: "run", circuit: null, observable: COST, shots: null, noise: null, method: "auto", accuracy: null }),
    raw("samples", { kind: "run", circuit: null, observable: "", shots: 500, noise: null, method: "auto", accuracy: null }),
    raw("land", { kind: "sweep", circuit: null, observable: COST, param: "gamma", start: 0, stop: 1.5, points: 11 }),
  ],
  metadata: { qtless: { version: 1, project: null } }, nbformat: 4, nbformat_minor: 5,
};

(async () => {
  const file = path.join(OUT, "workflow-results.ipynb");
  fs.writeFileSync(file, JSON.stringify(NB));
  const { browser, page, errors } = await launch({ viewport: { width: 1440, height: 1000 } });
  const key = k => page.keyboard.press(k);
  const cell = id => `.nb:not([hidden]) .nb-cell[data-id="${id}"]`;

  const chooser = page.waitForEvent("filechooser");
  await run(page, "file.import");
  await (await chooser).setFiles(file);
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.length === 7);
  await page.waitForSelector(`${cell("circ")} .cc-sliders input`, { state: "attached" });

  await probe("Run all computes every run and sweep cell; values and the chart appear", async () => {
    await key("Control+Shift+Enter");
    await idle(page);
    const value = await page.$eval(`${cell("energy")} .rc-value`, el => el.textContent).catch(() => null);
    const chart = !!(await page.$(`${cell("land")} svg.chart`));
    return { ok: !!value && chart, detail: `energy=${value} chart=${chart}` };
  });
  await probe("the histogram of a sampled run opens on click (a folded output)", async () => {
    const fold = await page.$(`${cell("samples")} details.rc-fold summary`);
    if (!fold) return "no fold";
    await fold.click();
    await page.waitForSelector(`${cell("samples")} details.rc-fold[open] svg, ${cell("samples")} details.rc-fold[open] .chart`, { timeout: 5000 });
    return true;
  });
  await probe("collapse all outputs / expand all outputs", async () => {
    const hits = await cmdLike(page, /collapse|expand|hide all|show all/i);
    return { ok: hits.some(s => /output/i.test(s)), detail: hits.join(", ") || "none" };
  });
  await probe("clear all outputs", async () => {
    const hits = await cmdLike(page, /clear all|clearAll/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "only cell.clearOutput for the selected cell" };
  });
  await probe("moving a slider marks every output stale", async () => {
    await page.evaluate(() => { const r = document.querySelector('.cc-sliders input[data-param="beta"]'); r.value = 0.1; r.dispatchEvent(new Event("input", { bubbles: true })); });
    await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .rc-output.stale").length === 3, null, { timeout: 5000 });
    return true;
  });
  await probe("the sweep chart can be saved as an image or its data downloaded", async () => {
    const btn = await page.$(`${cell("land")} [data-act="download"], ${cell("land")} [data-act="save"], ${cell("land")} [data-act="csv"], ${cell("land")} button[title*="ave"], ${cell("land")} a[download]`);
    const hits = await cmdLike(page, /chart|image|png|svg|csv/i);
    return { ok: !!btn || hits.length > 0, detail: hits.join(", ") || "no save control on the chart" };
  });
  await probe("right-click on an output offers copy / save", async () => {
    const shown = () => page.evaluate(() => [...document.querySelectorAll('[role="menu"], .menu, .ctx-menu')].filter(e => e.checkVisibility()).length);
    const before = await shown();
    await page.click(`${cell("energy")} .rc-output`, { button: "right" });
    await page.waitForTimeout(150);
    const after = await shown();  // the popup is position: fixed, so offsetParent would always be null
    await key("Escape");
    return { ok: after > before, detail: after > before ? "" : "no menu" };
  });
  await probe("copy a result value with one click", async () => {
    const btn = await page.$(`${cell("energy")} [data-act="copy"], ${cell("energy")} button[title*="opy"]`);
    return { ok: !!btn, detail: btn ? "" : "select the text and Ctrl+C only" };
  });
  await probe("export the notebook as HTML, Markdown or PDF for a colleague", async () => {
    const hits = await cmdLike(page, /export/i);
    return { ok: hits.some(s => /html|markdown|pdf/i.test(s)), detail: hits.join(", ") || "none" };
  });
  await probe("a table of contents built from the markdown headings", async () => {
    const hits = await cmdLike(page, /table of contents|toc|outline/i);
    const pane = await page.$("#toc, .toc, [data-pane=toc]");
    return { ok: hits.length > 0 || !!pane, detail: hits.join(", ") || "no TOC command or pane" };
  });
  await probe("a heading cell can collapse the section below it", async () => {
    const btn = await page.$(`${cell("h2a")} .md-render .collapser, ${cell("h2a")} [data-act="collapse"], ${cell("h2a")} button[aria-expanded]`);
    return { ok: !!btn, detail: btn ? "" : "no collapser on headings" };
  });
  await probe("Run > run selected cell and all below", async () => {
    const hits = await cmdLike(page, /^run\.\w*below/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "only run.above and run.all" };
  });

  await page.screenshot({ path: `${OUT}/workflow-results.png` });
  await finish(browser, errors, "workflow_results");
})();
