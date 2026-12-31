// Workflow 1: writing a study notebook with JupyterLab cell habits. A user who lives in
// Jupyter's command mode writes a title, edits the circuit, runs with Shift+Enter and
// Alt+Enter, selects several cells, merges and splits, toggles line numbers, drags cells,
// expects a cell context menu and a hover toolbar. Each habit is a probe (see workflow_lib.js).
const { probe, setSettle, settleDialogs, launch, finish, run, cmd, cmdLike, kinds, cellIds, selectedCount, selIndex, idle, opensPopup } = require("./workflow_lib");

const QAOA = `OPENQASM 2.0;
include "qelib1.inc";
qreg q[3];
h q;
rzz(2*gamma) q[0], q[1];
rzz(2*gamma) q[1], q[2];
rx(2*beta) q;
`;

(async () => {
  const { browser, page, errors } = await launch();
  setSettle(settleDialogs(page));
  await page.waitForSelector(".nb-cell .qd .wire", { state: "attached" });
  const key = k => page.keyboard.press(k);
  const esc = () => key("Escape");

  // --- the title: A inserts above, M makes it markdown, Enter edits, Shift+Enter renders and moves on
  await probe("A inserts a cell above and M turns it into markdown", async () => {
    await key("a"); await key("m");
    return { ok: (await kinds(page)).join() === "markdown,circuit", detail: (await kinds(page)).join() };
  });
  await probe("Enter edits the markdown cell; Shift+Enter renders it and selects the next cell", async () => {
    await key("Enter");
    await page.keyboard.insertText("# Study\nA three-qubit QAOA layer.");
    await key("Shift+Enter");
    const h1 = await page.$eval(".nb-cell[data-kind=markdown] .md-render h1", el => el.textContent).catch(() => null);
    return { ok: h1 === "Study" && (await selIndex(page)) === 1, detail: `h1=${h1} sel=${await selIndex(page)}` };
  });

  // --- the circuit: Enter, replace the template, Esc back to command mode
  await probe("Enter on the circuit cell edits it; Esc leaves the editor", async () => {
    await key("Enter");
    await key("Control+a");
    await page.keyboard.insertText(QAOA);
    await page.waitForFunction(() => document.querySelectorAll(".nb-cell[data-kind=circuit] .cc-sliders input").length === 2);
    await esc();
    const editing = await page.evaluate(() => !!document.activeElement?.closest(".cm-editor"));
    return { ok: !editing, detail: editing ? "still in the editor" : "" };
  });

  // --- running: Shift+Enter on the last cell adds a new cell below (Jupyter), Alt+Enter runs and inserts
  await probe("Shift+Enter on the last cell runs it and inserts a new cell below (Jupyter adds one)", async () => {
    const n = (await kinds(page)).length;
    await key("Shift+Enter");
    await idle(page);
    const m = (await kinds(page)).length;
    return { ok: m === n + 1, detail: `${n} → ${m} cells` };
  });
  await probe("Alt+Enter runs the cell and inserts a new cell below it", async () => {
    await key("k");  // back on the circuit if a cell was added; harmless otherwise
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(1));
    const n = (await kinds(page)).length, s = await selIndex(page);
    await key("Alt+Enter");
    await idle(page);
    const m = (await kinds(page)).length;
    return { ok: m === n + 1 && (await selIndex(page)) === s + 1, detail: `${n} → ${m} cells, sel ${s} → ${await selIndex(page)}` };
  });
  await probe("Ctrl+Enter runs the selected cell and keeps the selection", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(1));
    const s = await selIndex(page);
    await key("Control+Enter");
    await idle(page);
    return { ok: (await selIndex(page)) === s, detail: `sel ${s} → ${await selIndex(page)}` };
  });

  // --- several cells at once: Shift+Down extends, Ctrl+A selects all, D D deletes them all
  await run(page, "cell.insertBelow.run");
  await run(page, "cell.insertBelow.run");
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(0));
  await probe("Shift+Down extends the selection to the next cell", async () => {
    await key("Shift+ArrowDown");
    const n = await selectedCount(page);
    return { ok: n === 2, detail: `${n} selected` };
  });
  await probe("Ctrl+A in command mode selects all cells", async () => {
    await esc();
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(0));
    await key("Control+a");
    const n = await selectedCount(page), total = (await kinds(page)).length;
    return { ok: n === total, detail: `${n} of ${total} selected` };
  });
  await probe("Shift+M merges the selected cell with the one below", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(4));  // the two template circuits (run cells are not text)
    const before = (await kinds(page)).length;
    await key("Shift+m");
    const after = (await kinds(page)).length;
    return { ok: after === before - 1, detail: `${before} → ${after} cells; commands: ${(await cmdLike(page, /merge/i)).join(", ") || "none"}` };
  });
  await probe("Ctrl+Shift+- splits the circuit cell at the cursor", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(1));
    await key("Enter");
    await key("Control+Home"); await key("ArrowDown"); await key("ArrowDown"); await key("ArrowDown");
    const before = (await kinds(page)).length;
    await key("Control+Shift+Minus");
    const after = (await kinds(page)).length;
    await esc();
    return { ok: after === before + 1, detail: `${before} → ${after} cells; commands: ${(await cmdLike(page, /split/i)).join(", ") || "none"}` };
  });

  // --- moving cells: Ctrl+Shift+Up/Down (JupyterLab) and dragging by the gutter
  await probe("Ctrl+Shift+Down moves the selected cell down", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(0));
    const before = await cellIds(page);
    await key("Control+Shift+ArrowDown");
    const after = await cellIds(page);
    const moved = after[1] === before[0] && after[0] === before[1];
    if (moved) await key("Control+Shift+ArrowUp");
    const c = await cmd(page, "cell.moveDown");
    return { ok: moved, detail: `cell.moveDown keys: ${JSON.stringify(c?.keys)}` };
  });
  await probe("dragging a cell by its gutter reorders it", async () => {
    const before = await cellIds(page);
    const src = `.nb:not([hidden]) .nb-cell[data-id="${before[before.length - 1]}"] .nb-gutter`;
    const dst = `.nb:not([hidden]) .nb-cell[data-id="${before[0]}"]`;
    // as a user would: press the [n] label, move a little (the drag starts), scroll to the target, drop on it
    // (page.dragAndDrop scrolls the target into view while the button is down, so Chromium would start the
    // drag on whatever slid under the pointer)
    await page.locator(src).scrollIntoViewIfNeeded();
    const sb = await page.locator(src).boundingBox();
    await page.mouse.move(sb.x + 22, sb.y + 12); await page.mouse.down();
    await page.mouse.move(sb.x + 30, sb.y + 20, { steps: 4 });
    await page.locator(dst).scrollIntoViewIfNeeded();
    const db = await page.locator(dst).boundingBox();
    await page.mouse.move(db.x + db.width / 2, db.y + db.height / 2, { steps: 10 }); await page.mouse.up();
    await page.waitForTimeout(200);
    const after = await cellIds(page);
    const draggable = await page.$eval(".nb:not([hidden]) .nb-cell", el => el.draggable || !!el.querySelector("[draggable=true]"));
    if (after[0] === before[before.length - 1]) await key("z");  // put the order back for the probes below
    return { ok: after[0] === before[before.length - 1], detail: `draggable=${draggable}; order ${before.join(",")} → ${after.join(",")}` };
  });

  // --- undo and redo of cell operations
  await probe("D D deletes the cell and Z brings it back", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(0));
    const before = (await kinds(page)).length;
    await key("d"); await key("d");
    const mid = (await kinds(page)).length;
    await key("z");
    const after = (await kinds(page)).length;
    return { ok: mid === before - 1 && after === before, detail: `${before} → ${mid} → ${after}` };
  });
  await probe("Shift+Z redoes the undone cell operation", async () => {
    await key("d"); await key("d");
    const mid = (await kinds(page)).length;
    await key("z");
    await key("Shift+z");
    const after = (await kinds(page)).length;
    if (after === mid) await key("z");
    return { ok: after === mid, detail: `commands: ${(await cmdLike(page, /redo/i)).join(", ") || "none"}` };
  });

  // --- the cell's view: line numbers (L), output collapse (O), the hover toolbar, the context menu
  await probe("L toggles line numbers on the selected cell", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(1));
    const shown = () => page.$eval(".nb:not([hidden]) .nb-cell.selected .cm-editor", el => { const g = el.querySelector(".cm-lineNumbers"); return !!g && g.offsetParent !== null; });
    const before = await shown();
    await key("l");
    const after = await shown();
    if (after !== before) await key("l");
    return { ok: after !== before, detail: `line numbers ${before} → ${after}; commands: ${(await cmdLike(page, /line ?numbers?/i)).join(", ") || "none"}` };
  });
  await probe("O collapses the selected cell's output", async () => {
    const cells = await kinds(page);
    const i = cells.indexOf("run");
    await page.evaluate(i => window.qtlessIDE.notebook.selectAt?.(i), i);
    await page.$eval(".nb:not([hidden]) .nb-cell.selected input[name=observable], .nb:not([hidden]) .nb-cell.selected .rc-form input", el => { el.value = "Z0"; el.dispatchEvent(new Event("input", { bubbles: true })); });
    await key("Control+Enter");
    await idle(page);
    const visible = () => page.$eval(".nb:not([hidden]) .nb-cell.selected .rc-output", el => el.offsetParent !== null && el.offsetHeight > 24).catch(() => null);
    const before = await visible();
    await key("o");
    const after = await visible();
    return { ok: before === true && after === false, detail: `output visible ${before} → ${after}; commands: ${(await cmdLike(page, /collapse|hide output|toggle output/i)).join(", ") || "none"}` };
  });
  await probe("the selected cell shows a toolbar (move, duplicate, insert, delete) on hover", async () => {
    await page.hover(".nb:not([hidden]) .nb-cell.selected");
    // the ✦ ask, "uses [n]" and re-run buttons are the cell's own, not a toolbar
    const found = await page.$$eval(".nb:not([hidden]) .nb-cell.selected button, .nb:not([hidden]) .nb-cell.selected [role=toolbar]",
      els => els.filter(e => e.offsetParent !== null && !e.closest(".rc-form, .cc-sliders, details") && !e.matches(".ai-ask, .rc-uses, .linkish")).map(e => e.className || e.textContent));
    return { ok: found.length > 0, detail: found.join(", ") || "only the cell's ✦ ask button" };
  });
  await probe("right-click on a cell opens a context menu", () => opensPopup(page, () => page.click(".nb:not([hidden]) .nb-cell.selected .nb-gutter", { button: "right" })));
  await probe("the notebook sub-bar has a cell-type selector for the selected cell", async () => {
    const n = await page.$$eval("#toolbar [data-run^='cell.kind.'], #toolbar select[aria-label*='kind' i], #toolbar select[name='kind']", els => els.length);
    const selects = await page.$$eval("#toolbar select", els => els.map(e => e.getAttribute("aria-label") || e.name));
    return { ok: n > 0, detail: n ? `${n} kind controls` : `selects in #toolbar: ${selects.join(", ") || "none"}; kinds change via the Cell menu or M/Y` };
  });

  // --- editor comforts: completion, find and replace, autosave
  await probe("Ctrl+Space completes a gate name in the circuit editor", async () => {
    await page.evaluate(() => window.qtlessIDE.notebook.selectAt?.(1));
    await key("Enter"); await key("Control+End");
    await page.keyboard.insertText("\nr");
    await key("Control+Space");
    await page.waitForTimeout(300);
    const tip = await page.$(".cm-tooltip-autocomplete");
    await esc(); await key("Backspace"); await key("Backspace"); await esc();
    return { ok: !!tip, detail: tip ? "" : "no completion tooltip" };
  });
  await probe("find and replace across the notebook (not the browser's find)", async () => {
    const f = await cmd(page, "edit.find");
    const others = await cmdLike(page, /replace|find/i);
    return { ok: f?.mode !== "native" || others.some(s => /replace/i.test(s)), detail: `edit.find mode=${f?.mode}; ${others.join(", ")}` };
  });
  await probe("run selected cell and all below", async () => {
    const hits = await cmdLike(page, /^run\.\w*below/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "only run.above and run.all" };
  });
  await probe("autosave (a setting or command)", async () => {
    const hits = await cmdLike(page, /autosave|auto-save/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "none" };
  });

  await page.screenshot({ path: `${process.env.OUT || "/tmp"}/workflow-notebook.png` });
  await finish(browser, errors, "workflow_notebook");
})();
