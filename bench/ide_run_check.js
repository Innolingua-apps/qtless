// A QAOA notebook (markdown, circuit, two run cells, a sweep) imported into the IDE and
// run top to bottom; every run is recorded in the notebook's project. Editing the circuit marks
// all three outputs stale; re-run clears one; Run all stops at the first failing cell; clicking
// the sweep curve sets gamma; the status bar shows the selected run cell's plan; Stop cancels a
// long run (28 qubits, ~25 s) within seconds. Start the server with its own QTLESS_HOME:
//   QTLESS_HOME=/tmp/h python -m qtless.server --port 8016 &
//   BASE=http://127.0.0.1:8016 QTLESS_HOME=/tmp/h PY=qtless/.venv/bin/python PLAYWRIGHT_CORE=<path> \
//   CHROME=<chromium> OUT=/tmp/shots node bench/ide_run_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";
const PY = process.env.PY || "python3";
const ROOT = path.resolve(__dirname, "..");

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
const PROJECT = "ide-run-check";

function bigCircuit(n = 28, layers = 30) {
  let s = `OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[${n}];\nh q;\n`;
  for (let l = 0; l < layers; l++) {
    for (let i = 0; i < n - 1; i++) s += `rzz(0.${(l % 9) + 1}) q[${i}], q[${i + 1}];\n`;
    s += "rx(0.3) q;\nry(0.2) q;\n";
  }
  return s;
}

const raw = (id, meta, source = "") => ({ cell_type: "raw", id, metadata: { qtless: meta }, source });
const NB = {
  cells: [
    { cell_type: "markdown", id: "md", metadata: {}, source: "# QAOA on a path\nOne layer, MaxCut cost." },
    raw("circ", { kind: "circuit", lang: "qasm", params: { gamma: 0.4, beta: -0.3 } }, QAOA),
    raw("energy", { kind: "run", circuit: null, observable: COST, shots: null, noise: null, method: "auto", accuracy: null }),
    raw("samples", { kind: "run", circuit: null, observable: "", shots: 2000, noise: null, method: "auto", accuracy: null }),
    raw("land", { kind: "sweep", circuit: null, observable: COST, param: "gamma", start: 0, stop: 1.5, points: 31 }),
  ],
  metadata: { qtless: { version: 1, project: PROJECT } }, nbformat: 4, nbformat_minor: 5,
};

const { check, results } = checker();

(async () => {
  const file = path.join(OUT, "ide-run-check.ipynb");
  fs.writeFileSync(file, JSON.stringify(NB));
  const browser = await launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of (400|409)/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  const run = id => page.evaluate(i => window.qtlessIDE.commands.run(i), id);
  const idle = () => page.waitForFunction(() => !window.qtlessIDE.notebook.running, null, { timeout: 120000 });
  const cell = id => `.nb:not([hidden]) .nb-cell[data-id="${id}"]`;
  const state = () => page.$$eval(".nb:not([hidden]) .nb-cell", els => els.map(e => ({
    id: e.dataset.id, stale: !!e.querySelector(".rc-output.stale"), error: e.querySelector(".rc-error")?.textContent || null,
    value: e.querySelector(".rc-value, .rc-best")?.textContent || null, pill: e.querySelector(".ex-pill")?.textContent || null })));
  const byId = async () => Object.fromEntries((await state()).map(s => [s.id, s]));

  const chooser = page.waitForEvent("filechooser");
  await run("file.import");
  await (await chooser).setFiles(file);
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.length === 5);
  await page.waitForSelector(`${cell("circ")} .cc-sliders input`, { state: "attached" });
  check("the notebook imports into a new tab with its five cells", (await state()).map(s => s.id).join() === "md,circ,energy,samples,land");
  check("a run cell says which circuit it uses", (await page.$eval(`${cell("energy")} .rc-uses`, e => e.textContent)) === "uses [2]");

  // the selected run cell's plan: in the cell and in the status bar
  await page.click(`${cell("energy")} .cc-head`);
  await page.waitForFunction(s => document.querySelector(s)?.textContent, `${cell("energy")} .rc-plan`);
  const planLine = await page.$eval(`${cell("energy")} .rc-plan`, e => e.textContent);
  await page.waitForFunction(() => /exact|approximate/.test(document.querySelector('.statusbar [data-slot="left"]').textContent));
  const status = await page.$eval('.statusbar [data-slot="left"]', e => e.textContent);
  check("the plan line and status bar show the plan", /^plan: \w+ · exact/.test(planLine) && /cell \[3\] · run · \w+ · exact/.test(status), `${planLine} | ${status}`);

  // run all, top to bottom
  let t = Date.now();
  await run("run.all");
  await idle();
  let s = await byId();
  const expect = await page.evaluate(async ([qasm, obs]) => (await (await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ qasm, observable: obs, params: { gamma: 0.4, beta: -0.3 } }) })).json()).expectation, [QAOA, COST]);
  check("Run all fills every output", s.energy.value && s.samples.pill === "sampled" && s.land.value?.startsWith("min") && !Object.values(s).some(x => x.error),
    `${(Date.now() - t) / 1000}s ${JSON.stringify(s.energy)} ${JSON.stringify(s.land)}`);
  check("the run cell's value is /api/run's, exact", Math.abs(Number(s.energy.value) - expect) < 1e-5 && s.energy.pill === "exact", `${s.energy.value} vs ${expect}`);
  await page.click(`${cell("samples")} .rc-fold > summary`);
  await page.waitForSelector(`${cell("samples")} .rc-fold svg.chart`);
  check("the histogram unfolds", true);

  // O folds the selected cell's output behind a one-line summary; Shift+O folds every output, Expand all unfolds them
  await page.evaluate(id => window.qtlessIDE.notebook.selectId(id), "energy");
  await page.keyboard.press("o");
  const foldedOut = await page.$eval(`${cell("energy")} .rc-output`, e => e.offsetParent === null);
  const foldLine = await page.$eval(`${cell("energy")} .rc-folded`, e => (e.offsetParent !== null ? e.textContent : null)).catch(() => null);
  const foldIcon = await page.$eval(`${cell("energy")} .rc-folded`, e => {
    const svg = e.querySelector("svg.lc"), r = svg?.getBoundingClientRect();
    return { lead: !!svg?.innerHTML.includes("m9 18 6-6-6-6"), w: r?.width, h: r?.height };
  }).catch(() => null);
  await page.keyboard.press("o");
  const unfolded = await page.$eval(`${cell("energy")} .rc-output`, e => e.offsetParent !== null);
  check("the fold line leads with a chevron-right icon, square, not a ▸ glyph",
    foldIcon?.lead && foldIcon.w > 0 && Math.abs(foldIcon.w - foldIcon.h) < 0.5 && !foldLine?.includes("▸"), `${JSON.stringify(foldIcon)} | ${foldLine}`);
  check("O folds the run cell's output behind a one-line summary with its value; O again unfolds it",
    foldedOut && !!foldLine && foldLine.includes(s.energy.value) && unfolded, `${foldedOut} | ${foldLine} | ${unfolded}`);
  const nFolded = () => page.$$eval(".nb:not([hidden]) .rc-folded", els => els.filter(e => e.offsetParent !== null).length);
  await page.keyboard.press("Shift+o");
  const allFolded = await nFolded();
  await run("view.unfoldAllOutputs");
  check("Shift+O folds every output; Expand all outputs unfolds them", allFolded === 3 && (await nFolded()) === 0, `${allFolded} then ${await nFolded()}`);
  const out = await page.evaluate(() => {
    const nb = window.qtlessIDE.notebook;
    return Object.fromEntries(nb.cells.map(c => [c.data.id, c.data.metadata.qtless?.output]));
  });
  const ids = ["energy", "samples", "land"].map(k => out[k]?.run_id);
  const stored = JSON.parse(execFileSync(PY, ["-c", `import json,sys; from qtless.store import Store; s=Store(); print(json.dumps(s.project(sys.argv[1])["runs"]))`, PROJECT],
    { cwd: ROOT, env: process.env }).toString());
  check("every run is recorded in the notebook's project", ids.every(Boolean) && ids.every(i => stored.includes(i)), `${ids} in ${stored.length} runs`);
  check("outputs keep run id, value, exactness, method, time and input hash",
    ["run_id", "value", "exactness", "method", "wall_s", "at", "hash"].every(k => k in out.energy) && out.land.x.length === 31 && out.land.y.length === 31);
  await page.screenshot({ path: `${OUT}/ide-run-all.png`, fullPage: false });

  // editing the circuit marks every output stale; re-run clears one
  await page.click(`${cell("circ")} .cm-content`);
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText("rz(0.3) q[1];\n");
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .rc-output.stale").length === 3);
  check("an edited circuit marks all three outputs stale", true);
  await page.screenshot({ path: `${OUT}/ide-run-stale.png` });
  await page.click(`${cell("energy")} .rc-stale button`);
  await idle();
  s = await byId();
  check("re-run refreshes that output only", !s.energy.stale && s.samples.stale && s.land.stale, JSON.stringify(Object.values(s).map(x => x.stale)));
  await page.evaluate(() => window.qtlessIDE.notebook.selectId("samples"));
  await run("run.below");
  await idle();
  s = await byId();
  check("Run cell and all below runs from the selected cell to the end", !s.samples.stale && !s.land.stale && !s.energy.stale, JSON.stringify(Object.values(s).map(x => x.stale)));
  // back to "energy fresh, the others stale" for the Run all case below
  await page.click(`${cell("circ")} .cm-content`);
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText("rz(0.1) q[2];\n");
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .rc-output.stale").length === 3);
  await page.click(`${cell("energy")} .rc-stale button`);
  await idle();

  // Run all stops at the first failing cell
  await page.fill(`${cell("samples")} .rc-field.wide input`, "Z7");
  await run("run.all");
  await idle();
  s = await byId();
  const sel = await page.evaluate(() => window.qtlessIDE.notebook.cell.id);
  check("Run all stops at the first error", /qubit 7/.test(s.samples.error || "") && s.land.stale && sel === "samples", `${s.samples.error} | sweep stale ${s.land.stale} | selected ${sel}`);
  await page.fill(`${cell("samples")} .rc-field.wide input`, "");
  await run("run.all");
  await idle();
  s = await byId();
  check("fixed, Run all leaves nothing stale or failed", !Object.values(s).some(x => x.stale || x.error));

  // the sweep: gamma from the form; clicking the curve sets gamma's slider (and run outputs go stale)
  const before = await page.$eval(`${cell("circ")} input[data-param="gamma"]`, e => e.value);
  const chart = await page.$(`${cell("land")} svg.chart`);
  await chart.scrollIntoViewIfNeeded();
  const box = await chart.boundingBox();
  await page.mouse.click(box.x + box.width * 0.7, box.y + box.height / 2);
  const after = await page.$eval(`${cell("circ")} input[data-param="gamma"]`, e => e.value);
  s = await byId();
  check("clicking the sweep curve sets gamma", before !== after && Math.abs(after - 1.05) < 0.1 && s.energy.stale && !s.land.stale, `${before} -> ${after}`);

  // output actions: copy the value or the counts, save the chart as SVG or PNG, download the sweep data;
  // a right-click on an output offers the same plus Clear output and Explain
  const clip = () => page.evaluate(() => navigator.clipboard.readText()).catch(() => "");
  await page.hover(`${cell("energy")} .rc-output`);
  await page.click(`${cell("energy")} [data-act="copy"]`, { timeout: 2000 }).catch(() => {});
  const copied = await clip();
  check("the run output's copy button copies its value", copied.length > 0 && Math.abs(Number(copied) - Number(s.energy.value)) < 1e-3, `clipboard "${copied}" vs ${s.energy.value}`);
  await page.hover(`${cell("samples")} .rc-output`);
  await page.click(`${cell("samples")} [data-act="copy-counts"]`, { timeout: 2000 }).catch(() => {});
  await page.waitForTimeout(300);
  let counts = null;
  try { counts = JSON.parse(await clip()); } catch {}
  const total = (Array.isArray(counts?.counts) ? counts.counts.map(([, n]) => n) : Object.values(counts?.counts || {})).reduce((a, b) => a + b, 0);
  check("the sampled output's copy-counts button copies the counts as JSON", !!counts && counts.shots > 0 && total === counts.shots, JSON.stringify(counts).slice(0, 80));
  const dl = async act => {
    const [d] = await Promise.all([page.waitForEvent("download", { timeout: 3000 }).catch(() => null), page.click(`${cell("land")} [data-act="${act}"]`, { timeout: 2000 }).catch(() => {})]);
    return d ? { name: d.suggestedFilename(), bytes: fs.readFileSync(await d.path()) } : null;
  };
  await page.hover(`${cell("land")} .rc-output`);
  const csv = await dl("csv"), svgFile = await dl("svg"), png = await dl("png");
  check("Download CSV gives the sweep points, Save SVG the chart, Save PNG an image",
    !!csv && csv.name.endsWith(".csv") && csv.bytes.toString().trim().split("\n").length === 32 && !!svgFile && svgFile.name.endsWith(".svg") &&
    svgFile.bytes.toString().startsWith("<svg") && !!png && png.name.endsWith(".png") && png.bytes.slice(1, 4).toString() === "PNG",
    `${csv?.name} ${csv?.bytes.length}B; ${svgFile?.name} ${svgFile?.bytes.length}B; ${png?.name} ${png?.bytes.length}B`);
  const menuIds = () => page.evaluate(() => { const m = document.querySelector(".menu-pop[role=menu]");
    return m && m.checkVisibility() ? [...m.querySelectorAll(".menu-item")].map(e => e.dataset.command) : null; });
  await page.click(`${cell("energy")} .rc-output`, { button: "right" });
  const runMenu = await menuIds();
  await page.keyboard.press("Escape");
  await page.click(`${cell("land")} .rc-output`, { button: "right", position: { x: 10, y: 10 } });
  const sweepMenu = await menuIds();
  await page.keyboard.press("Escape");
  check("right-click on an output offers copy / save, Clear output and Explain",
    !!runMenu && ["output.copyValue", "cell.clearOutput", "ai.explain"].every(i => runMenu.includes(i)) &&
    !!sweepMenu && ["output.saveSvg", "output.savePng", "output.downloadCsv", "cell.clearOutput", "ai.explain"].every(i => sweepMenu.includes(i)), `${runMenu} | ${sweepMenu}`);

  // Stop cancels a long run
  await page.click(`${cell("land")} .cc-head`);
  await page.evaluate(([qasm]) => {
    const nb = window.qtlessIDE.notebook;
    nb.insert("circuit", "below", { cell_type: "raw", id: "big", metadata: { qtless: { kind: "circuit", lang: "qasm", params: {} } }, source: qasm });
    nb.insert("run", "below", { cell_type: "raw", id: "long", metadata: { qtless: { kind: "run", circuit: null, observable: "Z0 Z1", shots: null, noise: null, method: "statevector", accuracy: null } }, source: "" });
  }, [bigCircuit()]);
  await run("run.cell");
  await page.waitForSelector(`${cell("long")} .rc-running`);
  const gutter = await page.$eval(`${cell("long")} .nb-gutter`, e => e.textContent);
  await page.waitForTimeout(2500);
  t = Date.now();
  const cancelReq = page.waitForRequest(r => r.url().endsWith("/api/cancel"), { timeout: 5000 }).catch(() => null);
  await run("run.stop");
  const cancelJob = (await cancelReq)?.postDataJSON()?.job;
  await idle();
  const stopped = Date.now() - t;
  s = await byId();
  check("Stop cancels a long run within seconds", s.long.pill === "stopped" && /stopped/.test(s.long.error) && stopped < 8000, `${stopped} ms; ${s.long.error}; gutter while running ${gutter}`);
  check("the running cell's gutter shows [*]", gutter === "[*]");
  check("Stop names the job by an id too long to guess", /^[0-9a-f]{32}$/.test(cancelJob || ""), String(cancelJob));
  await page.screenshot({ path: `${OUT}/ide-run-stopped.png` });

  // the saved file keeps outputs; reopened, nothing is stale
  const text = await page.evaluate(() => window.qtlessIDE.notebook.export());
  fs.writeFileSync(file, text);
  const chooser2 = page.waitForEvent("filechooser");
  await run("file.import");
  await (await chooser2).setFiles(file);
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.length === 7);
  await page.waitForTimeout(500);
  s = await byId();
  check("an exported notebook reopens with its outputs, stale only where it was", s.land.value && !s.land.stale && s.energy.stale, JSON.stringify([s.land.stale, s.energy.stale]));
  execFileSync(PY, ["-c", "import sys; from qtless import notebook; nb = notebook.loads(open(sys.argv[1]).read()); assert notebook.dumps(nb) == open(sys.argv[1]).read()", file], { cwd: ROOT });
  check("the file round-trips through qtless.notebook", true);

  // Clear all outputs empties every output as one undo step
  await run("cell.clearAllOutputs");
  s = await byId();
  const cleared = !s.energy.value && !s.land.value && !s.samples.pill;
  await page.evaluate(() => window.qtlessIDE.notebook.undo());
  s = await byId();
  check("Clear all outputs empties every output as one undo step", cleared && !!s.land.value && !!s.energy.value, `${cleared} | ${s.land.value} ${s.energy.value}`);

  check("no console errors", errors.length === 0, errors.join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
