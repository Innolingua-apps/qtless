// A 2,500-gate circuit cell stays under ~600 px: its editor scrolls inside, and the
// diagram's scroll box is as tall as the editor; with the editor and diagram stacked (a narrow
// window) each takes half, so the cell is no taller.
//   BASE=http://127.0.0.1:8017 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_long_circuit_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

const gates = ["h q[0];"];
for (let i = 0; gates.length < 2500; i++) gates.push(i % 2 ? `cx q[${i % 7}], q[${(i + 1) % 7}];` : `rz(0.${i % 9 + 1}) q[${i % 8}];`);
const QASM = `OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[8];\n${gates.join("\n")}\n`;

async function measure(page) {
  return page.evaluate(() => {
    const cell = [...document.querySelectorAll(".nb:not([hidden]) .circuit-cell")].pop();
    const box = e => e.getBoundingClientRect();
    const scroller = cell.querySelector(".cm-scroller"), diagram = cell.querySelector(".cc-diagram");
    return {
      cell: Math.round(box(cell.closest(".nb-cell")).height),
      editor: Math.round(box(cell.querySelector(".cm-editor")).height),
      diagram: Math.round(box(diagram).height),
      editorScrolls: scroller.scrollHeight > scroller.clientHeight + 10,
      diagramScrolls: diagram.scrollHeight > diagram.clientHeight + 10 || diagram.scrollWidth > diagram.clientWidth + 10,
      editorMax: getComputedStyle(cell.querySelector(".cm-editor")).maxHeight,
      diagramMax: getComputedStyle(diagram).maxHeight,
      stacked: box(cell.querySelector(".cc-side")).top > box(cell.querySelector(".cc-editor")).bottom - 1,
    };
  });
}

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 2200, height: 900 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  await page.evaluate(src => {
    const nb = window.qtlessIDE.notebook;
    nb.selectAt(nb.cells.length - 1);
    nb.insert(null, "below", { cell_type: "raw", id: "long", source: src,
                               metadata: { qtless: { kind: "circuit", lang: "qasm", params: {} } } });
  }, QASM);
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .circuit-cell").length === 2
    && [...document.querySelectorAll(".nb:not([hidden]) .circuit-cell")].pop().querySelectorAll(".qd .op").length > 100,
    null, { timeout: 30000 });

  let m = await measure(page);
  check("wide: the cell stays under 620 px", m.cell < 620, JSON.stringify(m));
  check("wide: side by side, the diagram's box capped like the editor", !m.stacked && m.editorMax !== "none" && m.editorMax === m.diagramMax, `${m.editorMax} / ${m.diagramMax}`);
  check("wide: both scroll inside", m.editorScrolls && m.diagramScrolls);
  await page.screenshot({ path: `${OUT}/ide-long-circuit.png` });

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.waitForTimeout(300);
  m = await measure(page);
  check("narrow: stacked, and the cell stays under 620 px", m.stacked && m.cell < 620, JSON.stringify(m));
  check("narrow: the two caps are equal", m.editorMax === m.diagramMax, `${m.editorMax} / ${m.diagramMax}`);
  check("narrow: both still scroll inside", m.editorScrolls && m.diagramScrolls);
  await page.screenshot({ path: `${OUT}/ide-long-circuit-narrow.png` });

  check("no console errors", errors.length === 0, errors.join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
