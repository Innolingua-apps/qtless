// The circuit cell's gate palette adds a CX and an RZ(pi/4) by clicking wires (the
// QASM gains both lines after the cursor's line, the diagram both gates); clicking a gate selects
// its source line; moving the cursor marks the gates on its line; Esc cancels a pick.
//   BASE=http://127.0.0.1:8017 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_circuit_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of 400/.test(m.text())) errors.push(m.text()); });  // a half-typed line lints as a 400
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  const C = ".nb:not([hidden]) .circuit-cell";
  await page.waitForSelector(`${C} .qd .op`, { state: "attached" });
  const source = () => page.evaluate(() => window.qtlessIDE.notebook.cells[0].view.source());
  const ops = () => page.$$eval(`${C} .qd .op`, els => els.map(e => e.dataset.line));
  const wire = q => page.click(`${C} .qd .hit[data-q="${q}"]`, { position: { x: 24, y: 20 } });
  check("the template's two gates are drawn with their lines", (await ops()).join() === "4,5", (await ops()).join());

  // CX with control q1, target q0: two wire clicks; the hint walks through them
  await page.click(`${C} .cc-palette [data-gate="cx"]`);
  await page.waitForFunction(s => (document.querySelector(s)?.textContent || "").trim() !== "", `${C} .cc-hint`);  // it renders a tick later under load
  const hint1 = await page.$eval(`${C} .cc-hint`, e => e.textContent);
  await wire(1);
  const hint2 = await page.$eval(`${C} .cc-hint`, e => e.textContent);
  const pickedWire = await page.$$eval(`${C} .qd .hit.picked`, els => els.map(e => e.dataset.q).join());
  await wire(0);
  await page.waitForFunction(s => document.querySelectorAll(s).length === 3, `${C} .qd .op`);
  check("CX: the hint asks for the control, then the target", /control/.test(hint1) && /target/.test(hint2) && pickedWire === "1", `${hint1} | ${hint2} | picked ${pickedWire}`);

  // RZ(pi/4) on q0 with the angle field
  await page.click(`${C} .cc-palette [data-gate="cx"]`);  // toggles CX off
  await page.fill(`${C} .cc-angle input`, "pi/4");
  await page.click(`${C} .cc-palette [data-gate="rz"]`);
  await wire(0);
  await page.waitForFunction(s => document.querySelectorAll(s).length === 4, `${C} .qd .op`);
  let src = await source();
  check("the QASM gains both lines, in order, at the end", src.trimEnd().endsWith("cx q[1], q[0];\nrz(pi/4) q[0];"), JSON.stringify(src));
  check("the diagram gains both gates", (await ops()).join() === "4,5,6,7", (await ops()).join());
  await page.keyboard.press("Escape");
  const off = await page.$$eval(`${C} .cc-palette .on`, els => els.length);
  check("Esc cancels the pick", off === 0 && (await page.$eval(`${C} .cc-hint`, e => e.textContent)) === "");

  // clicking a gate selects its line
  await page.click(`${C} .qd .op[data-line="7"]`);
  // CodeMirror paints the DOM selection and the status bar a frame after the dispatch; wait for them
  await page.waitForFunction(() => getSelection().toString() !== "" && /^Ln 7,/.test(document.querySelector('.statusbar [data-slot="middle"]')?.textContent || "")).catch(() => {});
  const sel = await page.evaluate(() => getSelection().toString());
  const status = await page.$eval('.statusbar [data-slot="middle"]', e => e.textContent);
  check("clicking the RZ selects its line", sel === "rz(pi/4) q[0];" && /^Ln 7,/.test(status), `${JSON.stringify(sel)} ${status}`);
  const marked = await page.$$eval(`${C} .qd .op.marked`, els => els.map(e => e.dataset.line).join());
  check("the cursor's line marks its gate", marked === "7", marked);

  // moving the cursor to line 4 (h q[0]) marks the H only
  await page.keyboard.press("Control+Home");
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowDown");
  const marked2 = await page.$$eval(`${C} .qd .op.marked`, els => els.map(e => e.dataset.line).join());
  check("moving the cursor moves the mark", marked2 === "4", marked2);

  // a gate added with the cursor on line 4 goes in after line 4
  await page.click(`${C} .cc-palette [data-gate="x"]`);
  await wire(1);
  await page.waitForFunction(s => document.querySelectorAll(s).length === 5, `${C} .qd .op`);
  src = await source();
  check("a palette gate goes in after the cursor's line", src.split("\n")[4] === "x q[1];", JSON.stringify(src.split("\n").slice(3, 6)));
  await page.keyboard.press("Escape");
  await page.screenshot({ path: `${OUT}/ide-circuit-palette.png` });

  // Ctrl+Space completes gate names (with their arity), the circuit's parameters and the declared
  // registers; typing opens the list too; Enter takes the entry
  const tip = () => page.$$eval(".cm-tooltip-autocomplete li", els => els.map(e => ({ label: e.querySelector(".cm-completionLabel")?.textContent, detail: e.querySelector(".cm-completionDetail")?.textContent || "" }))).catch(() => []);
  const tipUp = () => page.waitForSelector(".cm-tooltip-autocomplete", { timeout: 2000 }).catch(() => {});
  await page.click(`${C} .cm-content`);
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText("\nrz(theta) q[0];\nr");
  await page.keyboard.press("Control+Space");
  await tipUp();
  const gates = await tip(), by = (opts, l) => opts.find(o => o.label === l);
  check("Ctrl+Space after 'r' lists the r-gates with their arity", !!by(gates, "rx") && !!by(gates, "rzz") && /1 qubit.*1 angle/.test(by(gates, "rx")?.detail) && /2 qubits.*1 angle/.test(by(gates, "rzz")?.detail), JSON.stringify(gates.slice(0, 6)));
  await page.keyboard.press("Escape");
  await page.keyboard.insertText("x(");
  await page.keyboard.type("th");
  await tipUp();
  const params = await tip();
  check("typing opens the list; the circuit's parameter theta is offered", !!by(params, "theta") && /param/i.test(by(params, "theta")?.detail), JSON.stringify(params.slice(0, 4)));
  await page.waitForTimeout(150);  // CodeMirror ignores Enter within 75 ms of the list opening (interactionDelay)
  await page.keyboard.press("Enter");
  await page.keyboard.insertText(") ");
  await page.keyboard.type("q");
  await tipUp();
  const regs = await tip();
  const reg = /qreg\s+(\w+)\s*\[(\d+)\]/.exec(await source());
  await page.keyboard.press("Escape");
  const lastLine = (await source()).trimEnd().split("\n").pop();
  check("Enter takes the entry; the declared register is offered with its size", lastLine === "rx(theta) q" && !!reg && !!by(regs, reg[1]) && by(regs, reg[1]).detail.includes(`qreg[${reg[2]}]`), `${lastLine} | ${JSON.stringify(regs.slice(0, 4))}`);
  await page.keyboard.press("Escape");

  check("no console errors", errors.length === 0, errors.join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
