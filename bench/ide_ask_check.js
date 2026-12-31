// The Ask-AI actions. ✦ on a cell header prefills "About cell [n] #id"; on a circuit
// that does not parse it is always shown and prefills "Fix the error"; ✦ on a run's output row
// prefills "Explain the output" with the value and its exactness; ✦ on a failed run prefills "Fix the
// error"; the AI menu commands do the same and are disabled when they do not apply. No message is sent.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8021 &
//   BASE=http://127.0.0.1:8021 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_ask_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();
const BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n';

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  // a broken circuit and a failed run answer 400 on purpose
  page.on("console", m => { if (m.type() === "error" && !/status of 400/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  let sends = 0;
  page.on("request", r => { if (r.url().endsWith("/api/chat/send")) sends++; });
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.ai && window.qtlessIDE.notebook?.cells.length);
  await page.evaluate(() => window.qtlessIDE.shell.panes.setOpen("ai", false));
  const message = () => page.$eval("#ai-body #message", m => m.value);
  const focused = () => page.evaluate(() => document.activeElement?.id === "message");
  const opacity = sel => page.$eval(sel, e => getComputedStyle(e).opacity);
  const state = id => page.evaluate(id => window.qtlessIDE.commands.state(id).enabled, id);
  const id0 = await page.evaluate(() => window.qtlessIDE.notebook.cells[0].data.id);

  // a cell header: hidden until hover (or selection), then "About cell [1] #id"
  await page.evaluate(() => { const nb = window.qtlessIDE.notebook; nb.selectAt(0); nb.insert("markdown"); });
  await page.mouse.move(5, 880);
  await page.waitForTimeout(250);
  const hidden = await opacity(".nb-cell >> nth=0 >> .nb-ask");
  await page.hover(".nb-cell >> nth=0");
  await page.waitForTimeout(250);  // the fade-in
  const shown = await opacity(".nb-cell >> nth=0 >> .nb-ask");
  await page.click(".nb-cell >> nth=0 >> .nb-ask");
  check("✦ on a cell shows on hover and prefills a question about it", hidden === "0" && shown === "1" &&
    (await message()) === `About cell [1] #${id0} (circuit): ` && await focused() &&
    await page.evaluate(() => window.qtlessIDE.shell.panes.isOpen("ai")), `${hidden}/${shown} ${await message()}`);

  // a circuit that does not parse: ✦ always shown, Fix this error
  await page.evaluate(() => { const v = window.qtlessIDE.notebook.cells[0].view; v.setSource?.("qreg q[1];\nfoo q[0];\n"); });
  if (!(await page.evaluate(() => typeof window.qtlessIDE.notebook.cells[0].view.setSource === "function"))) {
    await page.click(".nb-cell >> nth=0 >> .cm-content");
    await page.keyboard.press("Control+A");
    await page.keyboard.type("qreg q[1];\nfoo q[0];\n");
  }
  await page.waitForSelector(".nb-cell >> nth=0 >> .has-error");
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.mouse.move(5, 880);
  const errShown = await opacity(".nb-cell >> nth=0 >> .nb-ask");
  await page.click(".nb-cell >> nth=0 >> .nb-ask");
  const fix = await message();
  check("✦ on a broken circuit is always shown and prefills Fix this error", errShown === "1" &&
    fix.startsWith(`Fix the error in cell [1] #${id0} (circuit): `) && /foo/.test(fix), `${errShown} ${fix}`);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  check("AI > Fix this error applies to it, Explain this output does not", await state("ai.fix") && !(await state("ai.explain")));

  // a run with its output: Explain this output, with the exactness
  const runId = await page.evaluate(async bell => { const nb = window.qtlessIDE.notebook;
    nb.selectAt(nb.cells.length - 1); const id = nb.insertPair(bell, {}, { kind: "run", observable: "Z0 Z1" });
    await nb.execute(nb.cells.findIndex(c => c.data.id === id)); return id; }, BELL);
  await page.waitForSelector(`.nb-cell[data-id="${runId}"] .rc-result .ai-ask`);
  await page.mouse.move(5, 880);
  await page.waitForTimeout(250);
  const outHidden = await opacity(`.nb-cell[data-id="${runId}"] .rc-result .ai-ask`);
  await page.hover(`.nb-cell[data-id="${runId}"] .rc-result`);
  await page.click(`.nb-cell[data-id="${runId}"] .rc-result .ai-ask`);
  const explain = await message();
  check("✦ on an output row prefills Explain this output with the value and exactness", outHidden === "0" &&
    explain.startsWith(`Explain the output of cell [4] #${runId} (run): <Z0 Z1> = 1`) && /Exact: no approximation error/.test(explain),
    `${outHidden} ${explain}`);
  await page.screenshot({ path: `${OUT}/ide-ask.png` });

  // a failed run: Fix this error, always shown
  const bad = await page.evaluate(async bell => { const nb = window.qtlessIDE.notebook;
    const id = nb.insertPair(bell, {}, { kind: "run", observable: "Z0 Q9" });
    await nb.execute(nb.cells.findIndex(c => c.data.id === id)); return id; }, BELL);
  await page.waitForSelector(`.nb-cell[data-id="${bad}"] .rc-error .ai-ask`);
  await page.mouse.move(5, 880);
  const badShown = await opacity(`.nb-cell[data-id="${bad}"] .rc-error .ai-ask`);
  await page.click(`.nb-cell[data-id="${bad}"] .rc-error .ai-ask`);
  const fixRun = await message();
  check("✦ on a failed run is always shown and prefills Fix this error", badShown === "1" &&
    fixRun.startsWith(`Fix the error in cell [6] #${bad} (run): `), `${badShown} ${fixRun}`);

  // the AI menu commands
  await page.evaluate(id => window.qtlessIDE.notebook.selectId(id), runId);
  await page.evaluate(() => window.qtlessIDE.commands.run("ai.explain"));
  const viaMenu = await message();
  await page.evaluate(() => window.qtlessIDE.commands.run("ai.ask"));
  check("AI > Explain this output and Ask about this cell prefill the same messages", viaMenu === explain &&
    (await message()) === `About cell [4] #${runId} (run): ` && !(await state("ai.fix")));

  check("nothing was sent", sends === 0, String(sends));
  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
