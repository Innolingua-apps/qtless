// Build a QAOA notebook in the IDE (markdown, circuit with parameters, run and sweep
// cells), export it, import the file into a new tab and export again: the bytes match, and the
// file passes nbformat's schema and qtless.notebook's own round trip. Also: parse errors as
// diagnostics, sliders, structural edits and their undo, markdown edit and render.
//   BASE=http://127.0.0.1:8015 PY=qtless/.venv/bin/python PLAYWRIGHT_CORE=<path> CHROME=<chromium> \
//   OUT=/tmp/shots node bench/ide_notebook_check.js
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
// QAOA, one layer, MaxCut on a path of 4 nodes
qreg q[4];
h q;
rzz(2*gamma) q[0], q[1];
rzz(2*gamma) q[1], q[2];
rzz(2*gamma) q[2], q[3];
rx(2*beta) q;
`;
const MD = "# QAOA on a path\nOne layer; the cost is $C = \\sum_{(i,j)} Z_i Z_j$.";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of 400/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  const run = id => page.evaluate(i => window.qtlessIDE.commands.run(i), id);
  const cells = () => page.$$eval(".nb:not([hidden]) .nb-cell", els => els.map(e => e.dataset.kind));
  await page.waitForSelector(".nb-cell .qd .wire", { state: "attached" });
  check("a new notebook opens with a circuit cell and its diagram", (await cells()).join() === "circuit");

  // markdown title above: insert, edit, render with Shift+Enter (which moves on)
  await run("cell.insertAbove.markdown");
  await run("cell.edit");
  await page.keyboard.insertText(MD);
  await page.keyboard.press("Escape");
  const rendered = await page.$eval(".nb-cell[data-kind=markdown] .md-render", el => ({ h1: el.querySelector("h1")?.textContent, math: !!el.querySelector(".katex"), hidden: el.hidden }));
  check("markdown renders after Esc, with KaTeX", rendered.h1 === "QAOA on a path" && rendered.math && !rendered.hidden, JSON.stringify(rendered));

  // the circuit: replace the template, wait for the diagram and the parameter sliders
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(QAOA);
  await page.waitForFunction(() => document.querySelectorAll(".nb-cell[data-kind=circuit] .cc-sliders input").length === 2);
  const head = await page.$eval(".nb-cell[data-kind=circuit] .cc-info", el => el.textContent);
  const status = await page.$eval('.statusbar [data-slot="left"]', el => el.textContent);
  const cursor = await page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  check("circuit header and status bar describe it", /4 qubits · 11 gates/.test(head) && /cell \[2\] · circuit · 4 qubits/.test(status) && /^Ln \d+, Col \d+$/.test(cursor), `${head} | ${status} | ${cursor}`);
  await page.evaluate(() => {
    for (const [p, v] of [["gamma", 0.39], ["beta", -0.22]]) {
      const r = document.querySelector(`.cc-sliders input[data-param="${p}"]`);
      r.value = v; r.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });

  // a parse error shows as a diagnostic on its line and in the header, and clears when fixed
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText("cx q[0];\n");
  await page.waitForSelector(".circuit-cell.has-error .cm-lintRange-error");
  const err = await page.$eval(".circuit-cell.has-error .cc-info", el => el.textContent);
  await page.screenshot({ path: `${OUT}/ide-notebook-error.png` });
  for (let i = 0; i < 9; i++) await page.keyboard.press("Backspace");
  await page.waitForFunction(() => !document.querySelector(".circuit-cell.has-error"));
  check("a bad line becomes a diagnostic and clears when fixed", /acts on 2/.test(err), err);

  // run and sweep cells below; leave the editor first (command mode)
  await page.keyboard.press("Escape");
  await run("cell.insertBelow.run");
  await run("cell.insertBelow.sweep");
  check("cells: markdown, circuit, run, sweep", (await cells()).join() === "markdown,circuit,run,sweep", (await cells()).join());

  // structural edits and undo: D D deletes, Z restores; move; change kind and back
  await page.keyboard.press("d"); await page.keyboard.press("d");
  const afterDel = (await cells()).join();
  await page.keyboard.press("z");
  const afterUndo = (await cells()).join();
  check("D D deletes the sweep, Z brings it back", afterDel === "markdown,circuit,run" && afterUndo === "markdown,circuit,run,sweep", `${afterDel} / ${afterUndo}`);
  await page.keyboard.press("Shift+z");
  const redone = (await cells()).join();
  await page.keyboard.press("z");
  await page.keyboard.press("b");  // a new operation clears the redo stack
  await page.keyboard.press("Shift+z");
  const afterNew = (await cells()).join();
  await page.keyboard.press("z");
  check("Shift+Z redoes the undone delete; a new operation clears the redo stack",
    redone === "markdown,circuit,run" && afterNew === "markdown,circuit,run,sweep,circuit" && (await cells()).join() === "markdown,circuit,run,sweep", `${redone} / ${afterNew}`);

  // line numbers: L on the cell, Shift+L for the notebook (a setting the file keeps)
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  const lines = () => page.$eval('.nb:not([hidden]) .nb-cell[data-kind="circuit"] .cm-lineNumbers', el => el.offsetParent !== null);
  const l0 = await lines();
  await page.keyboard.press("l");
  const l1 = await lines();
  await page.keyboard.press("l");
  const l2 = await lines();
  await page.keyboard.press("Shift+l");
  const l3 = await lines();
  const metaOff = await page.evaluate(() => window.qtlessIDE.notebook.meta.qtless.line_numbers === false);
  await page.keyboard.press("Shift+l");
  check("L toggles the cell's line numbers; Shift+L toggles them for the notebook and the file remembers it",
    l0 && !l1 && l2 && !l3 && metaOff && (await lines()), `${l0} ${l1} ${l2} ${l3} meta=${metaOff}`);
  await page.evaluate(() => { const n = window.qtlessIDE.notebook; n.selectAt(2); n.move(-1); });
  const moved = (await cells()).join();
  await page.keyboard.press("z");
  check("move up and undo", moved === "markdown,run,circuit,sweep" && (await cells()).join() === "markdown,circuit,run,sweep", moved);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("m");
  const asMd = await page.$eval(".nb-cell:nth-child(2) .md-render", el => el.textContent.includes("QAOA, one layer")).catch(() => false);
  await page.keyboard.press("z");
  await page.waitForFunction(() => document.querySelectorAll(".nb-cell[data-kind=circuit] .cc-sliders input").length === 2);
  const sliders = await page.$$eval(".cc-sliders input", els => els.map(e => [e.dataset.param, Number(e.value)]));
  check("M turns the circuit into markdown keeping its text; Z restores it with its slider values",
    asMd && JSON.stringify(sliders.sort()) === JSON.stringify([["beta", -0.22], ["gamma", 0.39]]), JSON.stringify(sliders));
  // the sub-bar's Cell type select shows the selected cell's kind, follows the selection and changes the kind
  const KIND = "#toolbar select[aria-label='Cell type']";
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  const kindRun = await page.inputValue(KIND, { timeout: 2000 }).catch(() => null);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  const kindCircuit = await page.inputValue(KIND, { timeout: 2000 }).catch(() => null);
  if (kindCircuit !== null) await page.selectOption(KIND, "markdown");
  await page.waitForFunction(() => document.querySelector(".nb-cell:nth-child(2)").dataset.kind === "markdown", null, { timeout: 2000 }).catch(() => {});
  const afterKind = (await cells()).join();
  if (afterKind === "markdown,markdown,run,sweep") await page.evaluate(() => window.qtlessIDE.notebook.undo());  // only what this case changed
  await page.waitForFunction(() => document.querySelectorAll(".nb-cell[data-kind=circuit] .cc-sliders input").length === 2);
  const kindBack = await page.inputValue(KIND, { timeout: 2000 }).catch(() => null);
  check("the sub-bar's Cell type select shows the selected cell's kind, follows the selection and changes it (undo follows too)",
    kindRun === "run" && kindCircuit === "circuit" && afterKind === "markdown,markdown,run,sweep" && (await cells()).join() === "markdown,circuit,run,sweep" &&
    kindBack === "circuit", `${kindRun}, ${kindCircuit}; ${afterKind}; ${(await cells()).join()}; ${kindBack}`);
  // right-click: the cell context menu opens at the pointer, keyboard focused, keys shown, disabled entries greyed
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  const gutter = page.locator(".nb:not([hidden]) .nb-cell.selected .nb-gutter");
  const gbox = await gutter.boundingBox();
  await gutter.click({ button: "right", position: { x: 22, y: 12 } });
  const ctx = await page.evaluate(() => {
    const m = document.querySelector(".menu-pop[role=menu]");
    if (!m || !m.checkVisibility()) return null;
    const r = m.getBoundingClientRect();
    return { ids: [...m.querySelectorAll(".menu-item")].map(e => e.dataset.command), focus: document.activeElement.dataset.command,
      disabled: [...m.querySelectorAll('.menu-item[aria-disabled="true"]')].map(e => e.dataset.command),
      keys: m.querySelector('[data-command="cell.cut"] .mi-keys')?.textContent, kindLabel: m.querySelector('[data-command="cell.kind.markdown"] .mi-label')?.textContent, left: r.left, top: r.top };
  });
  const WANT = ["cell.cut", "cell.copy", "cell.paste", "cell.duplicate", "cell.delete", "cell.kind.markdown", "cell.clearOutput", "run.cell"];
  check("right-click on a cell opens a context menu at the pointer listing the cell commands",
    !!ctx && WANT.every(id => ctx.ids.includes(id)) && Math.abs(ctx.left - (gbox.x + 22)) < 4 && Math.abs(ctx.top - (gbox.y + 12)) < 6
      && ctx.focus === "cell.cut" && ctx.keys === "X" && ctx.kindLabel === "Change to markdown", JSON.stringify(ctx));
  await page.keyboard.press("Escape");
  const ctxClosed = await page.evaluate(() => !document.querySelector(".menu-pop") && document.activeElement.classList.contains("nb-cell"));
  check("Escape closes the context menu and focus returns to the cell", ctxClosed);
  await gutter.click({ button: "right", position: { x: 22, y: 12 } });
  await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");  // cut, copy, paste, duplicate
  const dup = (await cells()).join();
  await page.keyboard.press("z");
  check("ArrowDown ×3 + Enter duplicates the cell below itself; Z undoes", dup === "markdown,circuit,circuit,run,sweep"
    && (await cells()).join() === "markdown,circuit,run,sweep", dup);
  await page.mouse.click(gbox.x + 22, gbox.y + 12, { button: "right" });
  await page.mouse.click(gbox.x + 400, gbox.y + 300);  // outside the menu
  check("a click outside closes the context menu", !(await page.$(".menu-pop")));
  const dirty = await page.$eval(".tab[aria-selected=true]", el => el.classList.contains("dirty"));
  check("edits mark the tab dirty", dirty);
  // the selected cell carries a small toolbar: move up/down, duplicate, insert below, delete — registry commands with titles;
  // Move down moves the cell and the toolbar follows the selection
  await page.hover(".nb:not([hidden]) .nb-cell.selected");
  const tools = await page.$$eval(".nb:not([hidden]) .nb-cell.selected .nb-tools button",
    bs => bs.map(b => [b.dataset.command || `menu:${b.getAttribute("aria-haspopup")}`, b.title, b.offsetParent !== null, b.disabled]));
  await page.click('.nb:not([hidden]) .nb-cell.selected .nb-tools [data-command="cell.moveDown"]', { timeout: 2000 }).catch(() => {});
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .nb-cell")[2]?.classList.contains("selected"), null, { timeout: 2000 }).catch(() => {});
  const tbMoved = (await cells()).join();
  const tbFollows = await page.$eval(".nb:not([hidden]) .nb-cell.selected", el => el.dataset.kind === "circuit" && !!el.querySelector(".nb-tools")).catch(() => false);
  if (tbMoved === "markdown,run,circuit,sweep") await page.evaluate(() => window.qtlessIDE.notebook.undo());
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .nb-cell")[1].dataset.kind === "circuit");
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  const TOOLS = ["cell.moveUp", "cell.moveDown", "cell.duplicate", "menu:menu", "cell.delete"];
  check("the selected cell shows a toolbar (move, duplicate, insert below, delete) of titled commands; Move down moves it and the toolbar follows",
    tools.map(t => t[0]).join() === TOOLS.join() && tools.every(t => t[1] && t[2] && !t[3]) && tbMoved === "markdown,run,circuit,sweep" && tbFollows
      && (await cells()).join() === "markdown,circuit,run,sweep", JSON.stringify({ tools, tbMoved, tbFollows }));

  // its + opens a menu of the cell types; a pick inserts that type below the selected cell
  await page.click('.nb:not([hidden]) .nb-cell.selected .nb-tools [aria-haspopup="menu"]');
  const kinds = await page.$$eval(".menu-pop .menu-item", its => its.map(i => i.dataset.command)).catch(() => []);
  // the menu opens leftward from the button, over the notebook rather than the AI pane
  const inside = await page.evaluate(() => {
    const m = document.querySelector(".menu-pop").getBoundingClientRect(), b = document.querySelector(".nb-cell.selected .nb-tools [aria-haspopup]").getBoundingClientRect();
    return Math.abs(m.right - b.right) < 1;
  }).catch(() => false);
  await page.click('.menu-pop .menu-item[data-command="cell.insertBelow.sweep"]', { timeout: 2000 }).catch(() => {});
  const picked = (await cells()).join();
  if (picked === "markdown,circuit,sweep,run,sweep") await page.evaluate(() => window.qtlessIDE.notebook.undo());
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .nb-cell").length === 4);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  check("the cell toolbar's + lists the cell types and inserts the picked one below",
    kinds.join() === ["markdown", "circuit", "run", "sweep"].map(k => `cell.insertBelow.${k}`).join() && inside && picked === "markdown,circuit,sweep,run,sweep",
    JSON.stringify({ kinds, inside, picked }));

  // the Outline (explorer): the markdown headings nested by level; a click jumps to the cell; the
  // current heading follows the selection; edits update it while typing
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  await run("cell.insertBelow.markdown");
  await run("cell.edit");
  await page.keyboard.insertText("## Results\n### Energy");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .nb-cell").length === 5);
  const toc = () => page.$$eval(".ex-sec[data-sec=outline] .toc-row",
    els => els.map(e => `${e.dataset.level}:${e.textContent.trim()}${e.classList.contains("current") ? "*" : ""}`).join("|"));
  const tocNew = await toc();
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  await page.waitForTimeout(50);
  const tocAbove = await toc();
  check("the explorer's Outline lists the markdown headings nested by level and marks the selected cell's section current",
    tocNew === "1:QAOA on a path|2:Results*|3:Energy" && tocAbove === "1:QAOA on a path*|2:Results|3:Energy", `${tocNew} / ${tocAbove}`);
  await page.click(".ex-sec[data-sec=outline] .toc-row[data-level='3']", { timeout: 2000 }).catch(() => {});
  await page.waitForTimeout(50);
  const tocSel = await page.evaluate(() => window.qtlessIDE.notebook.sel);
  const tocCur = await toc();
  check("clicking an outline entry selects its cell and marks that heading current", tocSel === 3 && tocCur === "1:QAOA on a path|2:Results|3:Energy*", `sel=${tocSel} ${tocCur}`);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(3));
  await run("cell.edit");
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText("## Results v2");
  await page.waitForTimeout(50);
  const tocEdited = await toc();
  await page.keyboard.press("Escape");
  check("editing a heading updates the outline while typing", tocEdited === "1:QAOA on a path|2:Results v2*", tocEdited);
  await page.evaluate(() => { const d = document.querySelector(".ex-sec[data-sec=outline]"); if (d) d.open = false; });
  const hasToc = (await page.evaluate(() => window.qtlessIDE.commands.list().map(c => c.id))).includes("view.toc");
  await run("view.toc").catch(() => {});
  await page.waitForTimeout(50);
  const tocShown = await page.evaluate(() => ({ open: document.querySelector(".ex-sec[data-sec=outline]")?.open, pane: window.qtlessIDE.shell.panes.isOpen("explorer") }));
  check("View > Show the outline opens the explorer's Outline section", hasToc && tocShown.open === true && tocShown.pane === true, JSON.stringify({ hasToc, ...tocShown }));
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(3));
  await run("cell.delete");
  await page.waitForFunction(() => document.querySelectorAll(".nb:not([hidden]) .nb-cell").length === 4);
  await page.waitForTimeout(50);
  check("deleting the heading cell removes its entries", (await cells()).join() === "markdown,circuit,run,sweep" && (await toc()) === "1:QAOA on a path*", await toc());

  // a heading's section (JupyterLab): the caret on a rendered heading hides the cells below it up to
  // the next heading of the same or a higher level; the state lives in the cell's metadata
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  const caret = ".nb:not([hidden]) .nb-cell[data-kind=markdown] .md-render .collapser";
  const section = () => page.evaluate(() => { const n = window.qtlessIDE.notebook; return {
    hidden: n.cells.map(c => c.el.hidden).join(), sel: n.sel, collapsed: n.cells[0].data.metadata.qtless?.collapsed === true,
    note: /3 cells hidden/.test(n.cells[0].el.querySelector(".md-render")?.textContent || ""),
    expanded: n.cells[0].el.querySelector(".collapser")?.getAttribute("aria-expanded"),
    toc: [...document.querySelectorAll(".ex-sec[data-sec=outline] .toc-row")].map(e => e.classList.contains("collapsed")).join() }; });
  await page.click(caret, { timeout: 2000 }).catch(() => {});
  await page.waitForTimeout(50);
  const secClosed = await section();
  await page.keyboard.press("j");
  const secDown = await section();
  await page.click(caret, { timeout: 2000 }).catch(() => {});
  await page.waitForTimeout(50);
  const secOpen = await section();
  check("the caret on a heading collapses its section (cells hidden, count on the heading, outline marked) and expands it again; Down stays on the heading",
    secClosed.hidden === "false,true,true,true" && secClosed.collapsed && secClosed.note && secClosed.expanded === "false" && secClosed.toc === "true"
      && secDown.sel === 0 && secOpen.hidden === "false,false,false,false" && !secOpen.collapsed && secOpen.expanded === "true" && !secOpen.note,
    JSON.stringify({ secClosed, secDown, secOpen }));
  await run("cell.toggleSection").catch(() => {});
  await page.waitForTimeout(50);
  const secCmd = await section();
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  await page.waitForTimeout(50);
  const secReveal = await section();
  check("Cell > Collapse section works on the selected heading; selecting a hidden cell (outline, undo) reveals its section",
    secCmd.hidden === "false,true,true,true" && secReveal.hidden === "false,false,false,false" && secReveal.sel === 2 && !secReveal.collapsed,
    JSON.stringify({ secCmd, secReveal }));

  // find and replace (Ctrl+F): the matches over every cell's text are counted and highlighted, Enter and
  // Shift+Enter step through them selecting the cell and the match, Replace all is one undo step
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  await page.keyboard.press("Control+f");
  await page.waitForTimeout(100);
  const findOpen = await page.evaluate(() => { const b = document.getElementById("findbar"); return !!b && !b.hidden && document.activeElement === b.querySelector(".find-q"); });
  await page.keyboard.insertText("gamma");
  await page.waitForTimeout(100);
  const fcount = () => page.$eval("#findbar .find-count", e => e.textContent).catch(() => "none");
  const f0 = await fcount();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(100);
  const f1 = await page.evaluate(() => { const n = window.qtlessIDE.notebook; return { sel: n.sel, text: n.cells[1].view.selected?.(),
    marks: document.querySelectorAll(".nb:not([hidden]) .nb-cell[data-kind=circuit] .cm-findMatch").length,
    current: document.querySelectorAll(".nb:not([hidden]) .cm-findMatch-current").length, inBox: document.activeElement === document.querySelector("#findbar .find-q") }; });
  f1.count = await fcount();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(50);
  const f2 = await fcount();
  await page.keyboard.press("Shift+Enter");
  await page.waitForTimeout(50);
  const f3 = await fcount();
  check("Ctrl+F opens the find bar; matches over every cell are counted and highlighted; Enter / Shift+Enter step through them selecting the cell and the match (focus stays in the box)",
    findOpen && f0 === "3 matches" && f1.count === "1 of 3" && f1.sel === 1 && f1.text === "gamma" && f1.marks === 3 && f1.current === 1 && f1.inBox && f2 === "2 of 3" && f3 === "1 of 3",
    JSON.stringify({ findOpen, f0, f1, f2, f3 }));
  await page.fill("#findbar .find-r", "g").catch(() => {});
  await page.click('#findbar [data-act="replaceAll"]', { timeout: 2000 }).catch(() => {});
  await page.waitForTimeout(100);
  const replaced = await page.evaluate(() => window.qtlessIDE.notebook.cells[1].view.source());
  const fAfter = await fcount();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(50);
  const findClosed = await page.evaluate(() => document.getElementById("findbar")?.hidden && !!document.activeElement?.closest(".nb-cell"));
  if (!/gamma/.test(replaced)) await page.evaluate(() => window.qtlessIDE.notebook.undo());
  await page.waitForTimeout(100);
  const restored = await page.evaluate(() => window.qtlessIDE.notebook.cells[1].view.source());
  check("Replace all edits every match as one undo step; Escape closes the bar and focus returns to the notebook",
    (replaced.match(/\bg\b/g) || []).length === 3 && !/gamma/.test(replaced) && fAfter === "no matches" && findClosed
      && (restored.match(/gamma/g) || []).length === 3 && !/\bg\b/.test(restored), JSON.stringify({ fAfter, findClosed, replaced: replaced.slice(0, 60), restored: restored.slice(0, 60) }));

  // export for a colleague: a standalone HTML page (rendered markdown with KaTeX, circuits as code and
  // SVG diagrams, outputs, the theme colours inlined, a print stylesheet for PDF) and a Markdown file
  const grab = async id => {
    const [d] = await Promise.all([page.waitForEvent("download", { timeout: 3000 }).catch(() => null), run(id).catch(() => {})]);
    return d ? { name: d.suggestedFilename(), text: fs.readFileSync(await d.path(), "utf8") } : null;
  };
  const html = await grab("file.exportHtml");
  const md = await grab("file.exportMarkdown");
  check("Export HTML writes a standalone page: rendered markdown with KaTeX, the circuit as code and SVG diagram, run and sweep summaries, theme colours, a print stylesheet",
    !!html && html.name.endsWith(".html") && /^<!doctype html>/i.test(html.text) && /<h1[^>]*>QAOA on a path<\/h1>/.test(html.text) && /class="katex/.test(html.text)
      && /class="diagram"[^>]*>\s*<svg/.test(html.text) && /rzz\(2\*gamma\)/.test(html.text) && /--bg:\s*#[0-9a-f]{6}/i.test(html.text) && /@media print/.test(html.text)
      && /run .* on circuit above/.test(html.text) && /sweep /.test(html.text), html ? `${html.name} ${html.text.length}B` : "no download");
  check("Export Markdown writes the markdown cells, circuits as fenced qasm blocks and the run/sweep summaries",
    !!md && md.name.endsWith(".md") && md.text.startsWith("# QAOA on a path") && /```qasm\n[\s\S]*rzz\(2\*gamma\)[\s\S]*\n```/.test(md.text)
      && /run .* on circuit above/.test(md.text) && /sweep /.test(md.text), md ? `${md.name} ${md.text.length}B` : "no download");

  // Alt+Enter: run the cell and insert a new one below, in edit mode (Jupyter); works from the editor too
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Enter");
  await page.keyboard.press("Alt+Enter");
  const afterAlt = (await cells()).join();
  const altSel = await page.evaluate(() => window.qtlessIDE.notebook.sel);
  // edit mode is the focus inside the cell's editor; CodeMirror adds .cm-focused 10 ms after the focus event
  const inEditor = sel => page.$eval(sel, el => !!document.activeElement?.closest(".cm-editor") && el.contains(document.activeElement));
  const altEditing = await inEditor(".nb:not([hidden]) .nb-cell.selected");
  check("Alt+Enter runs the cell and inserts a circuit cell below it, selected and in edit mode",
    afterAlt === "markdown,circuit,circuit,run,sweep" && altSel === 2 && altEditing, `${afterAlt} sel=${altSel} editing=${altEditing}`);
  await page.keyboard.press("Escape");
  await page.keyboard.press("d"); await page.keyboard.press("d");
  check("the inserted cell deletes like any other", (await cells()).join() === "markdown,circuit,run,sweep");

  // several cells at once: Shift+Down extends, D D deletes them all and Z brings both back, Ctrl+A selects
  // all, a plain move collapses, M changes every selected cell's kind, C then V pastes them all
  const nSelected = () => page.$$eval(".nb:not([hidden]) .nb-cell.selected", els => els.length);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Shift+ArrowDown");
  const twoSel = await nSelected();
  const selStatus = await page.$eval('.statusbar [data-slot="left"]', el => el.textContent);
  check("Shift+Down extends the selection to two cells and the status bar says so", twoSel === 2 && /2 cells/.test(selStatus), `${twoSel} | ${selStatus}`);
  await page.keyboard.press("d"); await page.keyboard.press("d");
  const afterDel2 = (await cells()).join();
  await page.keyboard.press("z");
  check("D D deletes both selected cells and one Z restores them", afterDel2 === "markdown,sweep" && (await cells()).join() === "markdown,circuit,run,sweep", afterDel2);
  await page.keyboard.press("Control+a");
  const allSel = await nSelected();
  await page.keyboard.press("ArrowDown");
  const oneSel = await nSelected();
  check("Ctrl+A selects every cell; a plain move collapses the selection", allSel === 4 && oneSel === 1, `${allSel} then ${oneSel}`);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Shift+j");
  await page.keyboard.press("m");
  const kindsAfterM = (await cells()).join();
  await page.keyboard.press("z");
  check("M changes the kind of every selected cell; one Z restores both", kindsAfterM === "markdown,markdown,markdown,sweep" && (await cells()).join() === "markdown,circuit,run,sweep", kindsAfterM);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("c");
  await page.keyboard.press("v");
  const pasted = (await cells()).join();
  const pastedSel = await nSelected();
  await page.keyboard.press("z");
  check("C copies both cells and V pastes them below, selected", pasted === "markdown,circuit,run,circuit,run,sweep" && pastedSel === 2 && (await cells()).join() === "markdown,circuit,run,sweep", `${pasted} | ${pastedSel} selected`);

  // merge (Shift+M) and split (Ctrl+Shift+-): B adds a template circuit below the circuit cell, the two circuits
  // merge into one program with one header, Z splits them again; a run cell refuses to merge; the circuit cell
  // splits at the cursor into two circuits that both declare the registers, Z joins them back
  const source = i => page.evaluate(i => window.qtlessIDE.notebook.cells[i].view.source(), i);
  const middle = () => page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("b");
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("Shift+m");
  const merged = await source(1), mergedKinds = (await cells()).join();
  await page.keyboard.press("z");
  const unmerged = (await cells()).join();
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  await page.keyboard.press("d"); await page.keyboard.press("d");
  check("Shift+M merges two circuit cells into one program with a single header; Z undoes it",
    mergedKinds === "markdown,circuit,run,sweep" && (merged.match(/OPENQASM/g) || []).length === 1 && /cx q\[0\], q\[1\];/.test(merged)
      && unmerged === "markdown,circuit,circuit,run,sweep" && (await cells()).join() === "markdown,circuit,run,sweep",
    `${mergedKinds} | ${unmerged} | ${merged.replace(/\n/g, "⏎").slice(0, 120)}`);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(2));
  await page.keyboard.press("Shift+m");
  check("a run cell refuses to merge and says why", (await cells()).join() === "markdown,circuit,run,sweep" && /merge/i.test(await middle()), await middle());
  const whole = await source(1);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Enter");
  await page.keyboard.press("Control+Home");
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Control+Shift+Minus");
  const splitKinds = (await cells()).join(), bottom = await source(2);
  const splitSel = await page.evaluate(() => window.qtlessIDE.notebook.sel);
  const editing = await inEditor(".nb:not([hidden]) .nb-cell:nth-child(3)");
  await page.keyboard.press("Escape");
  await page.keyboard.press("z");
  check("Ctrl+Shift+- splits the circuit cell at the cursor into two circuits that both declare the registers; Z joins them",
    splitKinds === "markdown,circuit,circuit,run,sweep" && /^OPENQASM 2\.0;\n/.test(bottom) && /qreg/.test(bottom) && splitSel === 2 && editing
      && (await cells()).join() === "markdown,circuit,run,sweep" && (await source(1)) === whole,
    `${splitKinds} sel=${splitSel} editing=${editing} | ${bottom.replace(/\n/g, "⏎").slice(0, 100)}`);

  // moving: Ctrl+Shift+Down/Up move the selected cell (or range); a cell dragged by its gutter lands before the
  // cell it is dropped on, as one undo step, with no drop indicator left behind
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(1));
  await page.keyboard.press("Control+Shift+ArrowDown");
  const movedDown = (await cells()).join();
  await page.keyboard.press("Control+Shift+ArrowUp");
  check("Ctrl+Shift+Down moves the selected cell down and Ctrl+Shift+Up brings it back", movedDown === "markdown,run,circuit,sweep" && (await cells()).join() === "markdown,circuit,run,sweep", movedDown);
  await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("Control+Shift+ArrowDown");
  const movedBlock = (await cells()).join(), blockSel = await nSelected();
  await page.keyboard.press("z");
  check("a selected range moves as a block and stays selected", movedBlock === "markdown,sweep,circuit,run" && blockSel === 2 && (await cells()).join() === "markdown,circuit,run,sweep", `${movedBlock} | ${blockSel} selected`);
  await page.waitForTimeout(300);  // the undo re-rendered the cells; let the editors settle
  // as a user would: press the [n] label (lower down the gutter sits the ✦ button), move a little so the drag
  // starts, scroll to the target, drop on it (page.dragAndDrop scrolls the target into view with the button
  // down, and Chromium then starts the drag on whatever slid under the pointer)
  const dragSrc = page.locator('.nb:not([hidden]) .nb-cell[data-kind="sweep"] .nb-gutter'), dragDst = page.locator('.nb:not([hidden]) .nb-cell[data-kind="markdown"]');
  await dragSrc.scrollIntoViewIfNeeded();
  const sb = await dragSrc.boundingBox();
  await page.mouse.move(sb.x + 22, sb.y + 12); await page.mouse.down();
  await page.mouse.move(sb.x + 30, sb.y + 20, { steps: 4 });
  await dragDst.scrollIntoViewIfNeeded();
  const db = await dragDst.boundingBox();
  await page.mouse.move(db.x + db.width / 2, db.y + db.height / 2, { steps: 10 }); await page.mouse.up();
  await page.waitForTimeout(200);
  const dragged = (await cells()).join();
  const marks = await page.$$eval(".nb:not([hidden]) .nb-cell.drop-before, .nb:not([hidden]) .nb-cell.drop-after", els => els.length);
  await page.keyboard.press("z");
  check("dragging a cell by its gutter drops it before the target cell, one undo step, no indicator left", dragged === "sweep,markdown,circuit,run" && marks === 0 && (await cells()).join() === "markdown,circuit,run,sweep", `${dragged} | ${marks} marks`);
  await page.screenshot({ path: `${OUT}/ide-notebook.png` });

  // export, import into a new tab, export again
  let dl = page.waitForEvent("download");
  await run("file.export");
  const first = await (await dl).path().then(p => fs.readFileSync(p, "utf8"));
  // a download is not a save to the workspace: the tab stays unsaved
  const stillDirty = await page.$eval(".tab[aria-selected=true]", el => el.classList.contains("dirty"));
  const file = path.join(OUT, "qaoa.ipynb");
  fs.writeFileSync(file, first);
  const chooser = page.waitForEvent("filechooser");
  await run("file.import");
  await (await chooser).setFiles(file);
  await page.waitForFunction(() => window.qtlessIDE.shell.tabs.list().length === 2 && document.querySelector(".nb:not([hidden]) .cc-sliders input"));
  const title = await page.$eval(".tab[aria-selected=true] .tab-title", el => el.textContent);
  dl = page.waitForEvent("download");
  await run("file.export");
  const second = await (await dl).path().then(p => fs.readFileSync(p, "utf8"));
  check("export leaves the tab unsaved; import opens a tab named after the file", stillDirty && title === "qaoa.ipynb", title);
  check("export, import, export gives the same bytes", first === second && first.length > 500, `${first.length} vs ${second.length}`);
  const parsed = JSON.parse(first);
  const circ = parsed.cells[1];
  check("the file holds the QAOA circuit, its parameters and the run/sweep summaries",
    circ.source.join("") === QAOA && circ.metadata.qtless.params.gamma === 0.39 && circ.metadata.qtless.params.beta === -0.22 &&
    parsed.cells[2].source[0].startsWith("run ") && parsed.cells[3].source[0].startsWith("sweep "), JSON.stringify(circ.metadata));

  // Python: nbformat's schema and qtless.notebook give back the same bytes
  const py = `
import json, sys
from pathlib import Path
import jsonschema
from qtless import notebook
text = Path(sys.argv[1]).read_text()
jsonschema.validate(json.loads(text), json.loads(Path(sys.argv[2]).read_text()))
assert notebook.dumps(notebook.loads(text)) == text, "python wrote different bytes"
print([notebook.kind(c) for c in notebook.loads(text)["cells"]])`;
  let pyOut = "";
  try {
    pyOut = execFileSync(PY, ["-c", py, file, path.join(ROOT, "tests/fixtures/nbformat.v4.5.schema.json")], { cwd: ROOT, encoding: "utf8" }).trim();
  } catch (e) { pyOut = `ERROR ${e.stderr || e.message}`; }
  check("the file passes nbformat validation and qtless.notebook round-trips it", pyOut === "['markdown', 'circuit', 'run', 'sweep']", pyOut);

  // the page never scrolls; long notebooks scroll inside their column
  for (let i = 0; i < 8; i++) await run("cell.insertBelow.circuit");
  const scroll = await page.evaluate(() => {
    const d = document.scrollingElement, nb = document.getElementById("notebook");
    return { page: d.scrollHeight <= innerHeight, inner: nb.scrollHeight > nb.clientHeight };
  });
  check("long notebooks scroll inside the notebook column only", scroll.page && scroll.inner, JSON.stringify(scroll));
  check("no console errors", !errors.length, errors.join(" | "));

  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
