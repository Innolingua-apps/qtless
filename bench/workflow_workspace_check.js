// Workflow 2: organising work in the workspace the way a JupyterLab user does: folders,
// notebooks in them, rename, a notes file beside the notebooks, moving files, a tab per
// document, switching and reordering tabs, coming back after a reload. Probes, see workflow_lib.js.
const { probe, setSettle, settleDialogs, launch, finish, run, cmdLike, tabs, api, opensPopup, fillDialog, confirmDialog, dialogOpen } = require("./workflow_lib");

const row = p => `#explorer .ex-row[data-path="${p}"]`;
const refreshFiles = async page => { await page.click('#explorer [data-act="refresh-files"]'); await page.waitForTimeout(200); };

(async () => {
  const { browser, context, page, errors } = await launch();
  setSettle(settleDialogs(page));
  const key = k => page.keyboard.press(k);

  // --- a folder and a notebook in it
  await probe("New folder button creates a folder", async () => {
    await page.click('#explorer [data-act="newdir"]');
    await fillDialog(page, "study");
    await page.waitForSelector(row("study"));
    return true;
  });
  await probe("New notebook button inside the selected folder creates study/Untitled.ipynb and opens it", async () => {
    await page.click(row("study"));
    await page.click('#explorer [data-act="newnb"]');
    const v = await page.$eval(".modal-body input[type=text]", el => el.value);
    await fillDialog(page, v);
    await page.waitForSelector(row("study/Untitled.ipynb"));
    const t = await tabs(page);
    return { ok: t.some(x => x.title === "Untitled.ipynb" && x.active), detail: `default=${v}; tabs=${t.map(x => x.title).join(",")}` };
  });
  await probe("Ctrl+S on a workspace notebook saves and the tab is clean", async () => {
    await run(page, "cell.insertBelow.markdown");
    await key("Control+s");
    await page.waitForTimeout(300);
    const dirty = await page.$eval(".tab[aria-selected=true]", el => el.classList.contains("dirty"));
    return { ok: !dirty, detail: dirty ? "tab still dirty" : "" };
  });

  // --- renaming: F2 (works), double-click the name, a context menu
  await probe("F2 on the focused row renames the file and the tab follows", async () => {
    await page.focus(row("study/Untitled.ipynb"));
    await key("F2");
    await fillDialog(page, "study/bell.ipynb");
    await page.waitForSelector(row("study/bell.ipynb"));
    const t = await tabs(page);
    return { ok: t.some(x => x.title === "bell.ipynb"), detail: t.map(x => x.title).join(",") };
  });
  await probe("double-click on a file opens it (as in JupyterLab; rename is F2, the row tool or the context menu)", async () => {
    await page.dblclick(`${row("study/bell.ipynb")} .ex-name`);
    await page.waitForTimeout(150);
    if (await dialogOpen(page)) await key("Escape");
    const active = await page.evaluate(() => { const s = window.qtlessIDE.shell; return s.tabs.title(s.tabs.active()); });
    return { ok: active === "bell.ipynb", detail: `active tab ${active}` };
  });
  await probe("right-click on a file opens a context menu (rename, delete, duplicate, copy path, download)", () =>
    opensPopup(page, () => page.click(row("study/bell.ipynb"), { button: "right" })));
  await probe("right-click on the empty area of the Files panel opens a context menu (new notebook, new folder, paste)", () =>
    opensPopup(page, () => page.click("#explorer .ex-tree, #explorer .ex-files", { button: "right", position: { x: 20, y: 5 } }).catch(() => page.click("#explorer", { button: "right" }))));

  // --- moving, duplicating, downloading, uploading
  await api(page, "/api/fs/write", { path: "notes.ipynb", text: JSON.stringify({ cells: [], metadata: { qtless: { version: 1, project: null } }, nbformat: 4, nbformat_minor: 5 }) });
  await refreshFiles(page);
  await probe("dragging notes.ipynb onto the study folder moves it there", async () => {
    await page.waitForSelector(row("notes.ipynb"));
    await page.dragAndDrop(row("notes.ipynb"), row("study"));
    await page.waitForTimeout(300);
    await refreshFiles(page);
    const moved = !!(await page.$(row("study/notes.ipynb")));
    const draggable = await page.$eval(row("notes.ipynb"), el => el.draggable).catch(() => "gone");
    return { ok: moved, detail: `draggable=${draggable}` };
  });
  await probe("duplicate a file from the explorer", async () => {
    const tool = await page.$('#explorer [data-act="duplicate"], #explorer [data-act="copy"]');
    const hits = await cmdLike(page, /duplicate|copy file|copy path/i);
    return { ok: !!tool || hits.length > 0, detail: hits.join(", ") || "no row tool, no command" };
  });
  await probe("download a file from the explorer (not only the active tab's export)", async () => {
    const tool = await page.$('#explorer [data-act="download"]');
    const hits = await cmdLike(page, /download/i);
    return { ok: !!tool || hits.length > 0, detail: hits.join(", ") || "file.export covers the active notebook only" };
  });
  await probe("upload a file into the workspace from the explorer", async () => {
    const tool = await page.$('#explorer [data-act="upload"], #explorer input[type=file]');
    return { ok: !!tool, detail: tool ? "" : "file.import opens a tab; saving it is the only way into the workspace" };
  });
  await probe("drop a file from the desktop onto the Files panel uploads it", async () => {
    const handled = await page.evaluate(() => { const ex = document.querySelector("#explorer"); let hit = false;
      const e = new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() }); ex.dispatchEvent(e); hit = e.defaultPrevented; return hit; });
    return { ok: handled, detail: handled ? "" : "dragover not handled" };
  });

  // --- plain files beside the notebooks: .md, .txt, .json are listed; do they open?
  for (const [name, text] of [["README.md", "# Notes\nsee bell.ipynb"], ["params.json", '{"gamma": 0.4}'], ["log.txt", "2026-10-13 ran bell\n"]]) {
    await api(page, "/api/fs/write", { path: name, text });
  }
  await refreshFiles(page);
  for (const name of ["README.md", "params.json", "log.txt"]) {
    await probe(`${name} opens in an editor tab from the explorer`, async () => {
      const listed = !!(await page.$(row(name)));
      if (!listed) return `not listed in the explorer`;
      await page.click(row(name));
      await page.waitForTimeout(400);
      const t = await tabs(page);
      const tab = t.find(x => x.title === name);
      const editor = tab && await page.$eval(".center", el => !!el.querySelector(".nb:not([hidden]) .cm-editor, .doc:not([hidden]) .cm-editor, textarea"));
      const note = await page.$eval('.statusbar [data-slot="middle"]', el => el.textContent).catch(() => "");
      if (tab) await page.evaluate(id => window.qtlessIDE.shell.tabs.close(id, { force: true }), tab.id);
      return { ok: !!tab && !!editor, detail: tab && !editor ? "a tab but no editor" : tab ? "" : `no tab; status: ${note.slice(0, 80)}` };
    });
  }
  await probe("New file (text or markdown) from the explorer or File menu", async () => {
    const tool = await page.$('#explorer [data-act="newfile"], #explorer [data-act="newmd"]');
    const hits = await cmdLike(page, /new (text|markdown|file)/i);
    return { ok: !!tool || hits.length > 0, detail: hits.join(", ") || "only notebooks and folders" };
  });
  await probe("a filter box narrows the file tree", async () => {
    const box = await page.$('#explorer .ex-files input[type=search], #explorer .ex-files input[type=text], #explorer input[placeholder*="ilter"]');
    return { ok: !!box, detail: box ? "" : "no filter input" };
  });
  await probe("Left/Right arrows collapse and expand a folder row", async () => {
    await page.focus(row("study"));
    const before = await page.$eval(row("study"), el => el.getAttribute("aria-expanded"));
    await key(before === "true" ? "ArrowLeft" : "ArrowRight");
    await page.waitForTimeout(200);
    const after = await page.$eval(row("study"), el => el.getAttribute("aria-expanded"));
    if (after === "false") { await key("ArrowRight"); await page.waitForTimeout(200); }  // leave study expanded for the tab probes
    return { ok: before !== after, detail: `aria-expanded ${before} → ${after}` };
  });

  // --- tabs: open a second notebook, switch with the keyboard, reorder, close many, path tooltip
  await page.click(row("study/notes.ipynb")).catch(() => page.click(row("notes.ipynb")));
  // opening reads the file first: wait for its tab, not for two tabs (Untitled-1 and bell are open already)
  await page.waitForFunction(() => { const t = window.qtlessIDE.shell.tabs; return t.title(t.active()) === "notes.ipynb"; });
  await probe("Ctrl+Shift+[ and Ctrl+Shift+] switch to the previous and next tab", async () => {
    const active = async () => (await tabs(page)).find(x => x.active)?.title;
    const t0 = await active();
    await key("Control+Shift+BracketLeft");
    const t1 = await active();
    await key("Control+Shift+BracketRight");
    const t2 = await active();
    const hits = await cmdLike(page, /next tab|previous tab|tab\.(next|prev)/i);
    return { ok: t0 === "notes.ipynb" && t1 === "bell.ipynb" && t2 === "notes.ipynb", detail: `active ${t0} → ${t1} → ${t2}; commands: ${hits.join(", ") || "none"}` };
  });
  await probe("dragging a tab reorders the tabs", async () => {
    const before = await tabs(page);
    await page.dragAndDrop(`.tab[data-id="${before[1].id}"], .tab:nth-child(2)`, `.tab[data-id="${before[0].id}"], .tab:nth-child(1)`);
    await page.waitForTimeout(200);
    const after = await tabs(page);
    const draggable = await page.$eval(".tab", el => el.draggable);
    return { ok: after[0].id === before[1].id, detail: `draggable=${draggable}; ${before.map(x => x.title).join(",")} → ${after.map(x => x.title).join(",")}` };
  });
  await probe("right-click on a tab opens a context menu (close, close others, close all, close to the right)", () =>
    opensPopup(page, () => page.click(".tab[aria-selected=true]", { button: "right" })));
  await probe("close all / close other tabs commands", async () => {
    const hits = await cmdLike(page, /close (all|other|saved)|closeAll|closeOthers/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "only file.close" };
  });
  await probe("save all", async () => {
    const hits = await cmdLike(page, /save all|saveAll/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "none" };
  });
  await probe("the tab's tooltip shows the file's path in the workspace", async () => {
    const bell = (await tabs(page)).find(x => x.title === "bell.ipynb");
    await page.evaluate(id => window.qtlessIDE.shell.tabs.activate(id), bell.id);
    const title = await page.$eval(".tab[aria-selected=true]", el => el.title || el.getAttribute("aria-label") || "");
    return { ok: /study\/bell\.ipynb/.test(title), detail: `title="${title}"` };
  });
  await probe("activating a tab selects its file in the explorer (follow the active file)", async () => {
    const t = await tabs(page);
    const other = t.find(x => !x.active && !/^Untitled/.test(x.title)) || t.find(x => !x.active);  // a tab with a file, if any
    await page.evaluate(id => window.qtlessIDE.shell.tabs.activate(id), other.id);
    await page.waitForTimeout(200);
    const sel = await page.$eval("#explorer .ex-row.selected", el => el.dataset.path).catch(() => null);
    const hits = await cmdLike(page, /reveal|show in explorer/i);
    return { ok: sel && sel.endsWith(other.title), detail: `selected=${sel}; commands: ${hits.join(", ") || "none"}` };
  });
  await probe("open recent files", async () => {
    const hits = await cmdLike(page, /recent/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "none" };
  });
  await probe("rename the active notebook from its tab or the File menu", async () => {
    const hits = await cmdLike(page, /rename/i);
    return { ok: hits.length > 0, detail: hits.join(", ") || "only F2 or the row tool in the explorer" };
  });

  // --- coming back: a reload restores the open tabs; closing with unsaved work asks
  await probe("reloading the page restores the open tabs", async () => {
    const before = (await tabs(page)).map(x => x.title).sort();
    await page.reload();
    await page.waitForFunction(() => window.qtlessIDE?.notebook);
    // the tabs come back one file read at a time; a restore that stops short still shows as a gap
    await page.waitForFunction(n => window.qtlessIDE.shell.tabs.list().length >= n, before.length, { timeout: 10000 }).catch(() => {});
    if (await dialogOpen(page)) await key("Escape");
    const after = (await tabs(page)).map(x => x.title).sort();
    return { ok: before.length > 1 && before.join() === after.join(), detail: `${before.join(",")} → ${after.join(",") || "nothing"}` };
  });
  await probe("Delete on a focused row asks and moves the file to .trash", async () => {
    await page.focus(row("log.txt"));
    await key("Delete");
    await confirmDialog(page, "Delete");
    await page.waitForSelector(row("log.txt"), { state: "detached" });
    return true;
  });
  await probe("closing the page with unsaved changes asks first", async () => {
    const p2 = await context.newPage();
    await p2.goto(`${process.env.BASE}/ide`);
    await p2.waitForFunction(() => window.qtlessIDE?.notebook);
    await p2.evaluate(() => window.qtlessIDE.commands.run("cell.insertBelow.markdown"));
    let asked = false;
    p2.on("dialog", async d => { asked = d.type() === "beforeunload"; await d.dismiss(); });
    await p2.close({ runBeforeUnload: true });
    await page.waitForTimeout(300);
    return { ok: asked, detail: asked ? "" : "no beforeunload prompt" };
  });

  await page.screenshot({ path: `${process.env.OUT || "/tmp"}/workflow-workspace.png` });
  await finish(browser, errors, "workflow_workspace");
})();
