// The explorer and the workspace in a browser. Creates a folder and a notebook,
// saves with Ctrl+S, meets a file changed on disk (409) and reloads it, saves as, renames,
// closes and reopens, deletes into .trash; inserts a stored run as cells (current, not stale)
// and opens its circuit; makes a notebook from an example; sets the notebook's project; opens a
// .qasm file as one cell and saves it back as QASM; recovers an unsaved draft after a reload.
// Start the server with its own store and workspace:
//   QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8018 &
//   BASE=http://127.0.0.1:8018 WS=/tmp/ws PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots \
//   node bench/ide_files_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const fs = require("fs");
const path = require("path");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";
const WS = process.env.WS;
if (!WS) throw new Error("set WS to the server's workspace folder");

const { check, results } = checker();
const onDisk = rel => path.join(WS, rel);
const cellsOnDisk = rel => JSON.parse(fs.readFileSync(onDisk(rel), "utf8")).cells.length;

(async () => {
  const browser = await launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 950 }, acceptDownloads: true });
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of (404|409)/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  page.on("dialog", d => d.accept());  // the close-dirty confirm and beforeunload
  const ide = (fn, arg) => page.evaluate(fn, arg);
  const title = () => ide(() => { const s = window.qtlessIDE.shell; return s.tabs.title(s.tabs.active()); });
  const dirty = () => page.$eval(".tab[aria-selected=true]", el => el.classList.contains("dirty"));
  const nCells = () => ide(() => window.qtlessIDE.notebook.cells.length);
  const answer = async (text, button) => {  // fill a text question, or press a button in a question
    await page.waitForSelector(".ide-ask");
    if (text !== null) { await page.fill(".ide-ask input", text); await page.click(".ide-ask .primary"); }
    else await page.click(`.ide-ask .modal-foot button:text-is("${button}")`);
    await page.waitForSelector(".ide-ask", { state: "detached" });
  };
  const row = rel => `.ex-row[data-path="${rel}"]`;
  const settle = () => page.waitForTimeout(300);

  await page.goto(`${BASE}/ide`);
  await page.waitForSelector(".tab");
  await page.waitForSelector(".ex-tree .pane-empty, .ex-tree .ex-row");
  check("starts with an untitled notebook and no recovery question", (await title()).startsWith("Untitled") && !(await page.$(".ide-ask")));

  // folder and notebook
  await page.click('.ex-sec[data-sec=files] [data-act="newdir"]');
  await answer("nbs", null);
  await page.waitForSelector(row("nbs"));
  await page.click(row("nbs"));
  await page.click('.ex-sec[data-sec=files] [data-act="newnb"]');
  const suggested = await page.inputValue(".ide-ask input");
  await answer("nbs/first", null);
  await page.waitForSelector(row("nbs/first.ipynb"));
  check("New notebook goes in the selected folder and opens", suggested === "nbs/Untitled.ipynb" && (await title()) === "first.ipynb" &&
    fs.existsSync(onDisk("nbs/first.ipynb")), suggested);

  await ide(() => window.qtlessIDE.notebook.insert("markdown", "below"));
  check("an edit marks the tab dirty", await dirty());
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+s");
  await page.waitForFunction(() => !document.querySelector(".tab[aria-selected=true]").classList.contains("dirty"));
  check("Ctrl+S saves to the file", cellsOnDisk("nbs/first.ipynb") === 2);

  // someone else changes the file: the next save asks, Reload takes theirs
  const theirs = JSON.parse(fs.readFileSync(onDisk("nbs/first.ipynb"), "utf8"));
  theirs.cells = theirs.cells.slice(0, 1);
  await new Promise(r => setTimeout(r, 20));
  fs.writeFileSync(onDisk("nbs/first.ipynb"), JSON.stringify(theirs));
  await ide(() => window.qtlessIDE.notebook.insert("markdown", "below"));
  await page.keyboard.press("Control+s");
  await page.waitForSelector(".ide-ask");
  const asked = await page.textContent(".ide-ask h2");
  await answer(null, "Reload from disk");
  await settle();
  check("a save over a changed file asks; Reload takes the disk's version", asked === "The file changed on disk" &&
    (await nCells()) === 1 && !(await dirty()), `${asked}; cells ${await nCells()}`);

  // Save as, rename, close, reopen
  await ide(() => window.qtlessIDE.notebook.insert("run", "below"));
  await page.keyboard.press("Control+Shift+S");
  await answer("nbs/second.ipynb", null);
  await page.waitForSelector(row("nbs/second.ipynb"));
  check("Save as writes a new file and retitles the tab", (await title()) === "second.ipynb" && cellsOnDisk("nbs/second.ipynb") === 2 &&
    cellsOnDisk("nbs/first.ipynb") === 1);
  await page.hover(row("nbs/second.ipynb"));
  await page.click(`${row("nbs/second.ipynb")} [data-act="rename"]`);
  await answer("nbs/renamed.ipynb", null);
  await page.waitForSelector(row("nbs/renamed.ipynb"));
  check("rename moves the file and the open tab follows", (await title()) === "renamed.ipynb" && fs.existsSync(onDisk("nbs/renamed.ipynb")) &&
    !fs.existsSync(onDisk("nbs/second.ipynb")));
  await page.keyboard.press("Alt+w");
  await settle();
  const closed = !(await ide(() => window.qtlessIDE.shell.tabs.list().map(id => window.qtlessIDE.shell.tabs.title(id)))).includes("renamed.ipynb");
  await page.click(row("nbs/renamed.ipynb"));
  await page.waitForFunction(() => { const s = window.qtlessIDE.shell; return s.tabs.title(s.tabs.active()) === "renamed.ipynb"; });
  check("a closed notebook reopens from the explorer", closed && (await nCells()) === 2 && !(await dirty()));

  // delete into the trash
  await page.hover(row("nbs/first.ipynb"));
  await page.click(`${row("nbs/first.ipynb")} [data-act="delete"]`);
  await answer(null, "Delete");
  await page.waitForSelector(row("nbs/first.ipynb"), { state: "detached" });
  const trash = fs.readdirSync(onDisk(".trash"));
  check("delete moves the file into .trash", !fs.existsSync(onDisk("nbs/first.ipynb")) && trash.some(n => n.endsWith("first.ipynb")), trash.join(" "));

  // right-click: a file row's menu, Duplicate, Download, Copy path; the panel's menu
  const menuIds = () => page.evaluate(() => {
    const m = document.querySelector(".menu-pop[role=menu]");
    return m && m.checkVisibility() ? [...m.querySelectorAll(".menu-item")].map(e => e.dataset.command) : null;
  });
  await page.click(row("nbs/renamed.ipynb"), { button: "right" });
  const rowMenu = await menuIds();
  const newLabels = await page.$$eval('.menu-pop [data-command^="file.new"] .mi-label', els => els.map(e => e.textContent));
  check("the explorer's right-click menu says what New makes", newLabels.join() === "New notebook…,New folder…", newLabels.join());
  const ROW = ["explorer.open", "explorer.rename", "explorer.duplicate", "explorer.download", "explorer.copyPath", "explorer.delete", "file.newInWorkspace", "file.newFolder"];
  check("right-click on a file opens its menu: open, rename, duplicate, download, copy path, delete, new here",
    !!rowMenu && ROW.every(id => rowMenu.includes(id)), JSON.stringify(rowMenu));
  await page.click('.menu-pop [data-command="explorer.duplicate"]');
  await page.waitForSelector(row("nbs/renamed copy.ipynb"));
  check("Duplicate writes `<name> copy.ipynb` beside the file, with the same cells",
    fs.existsSync(onDisk("nbs/renamed copy.ipynb")) && cellsOnDisk("nbs/renamed copy.ipynb") === cellsOnDisk("nbs/renamed.ipynb"));
  await page.click(row("nbs/renamed copy.ipynb"), { button: "right" });
  const [dl] = await Promise.all([page.waitForEvent("download"), page.click('.menu-pop [data-command="explorer.download"]')]);
  const dlText = fs.readFileSync(await dl.path(), "utf8");
  check("Download saves the file's bytes under its name", dl.suggestedFilename() === "renamed copy.ipynb"
    && dlText === fs.readFileSync(onDisk("nbs/renamed copy.ipynb"), "utf8"), dl.suggestedFilename());
  await page.click(row("nbs/renamed copy.ipynb"), { button: "right" });
  await page.click('.menu-pop [data-command="explorer.copyPath"]');
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  check("Copy path puts the workspace path on the clipboard", clip === "nbs/renamed copy.ipynb", clip);
  await page.click(row("nbs"), { button: "right" });
  const dirMenu = await menuIds();
  check("a folder's menu has no Duplicate or Download", !!dirMenu && dirMenu.includes("explorer.rename") && !dirMenu.includes("explorer.duplicate") && !dirMenu.includes("explorer.download"), JSON.stringify(dirMenu));
  await page.keyboard.press("Escape");
  await page.click(".ex-sec[data-sec=files] > summary", { button: "right" });
  const panelMenu = await menuIds();
  check("right-click on the Files panel offers new notebook, new file, new folder, refresh",
    !!panelMenu && ["file.newInWorkspace", "file.newText", "file.newFolder", "explorer.refresh"].every(id => panelMenu.includes(id)), JSON.stringify(panelMenu));
  await page.keyboard.press("Escape");
  check("Escape closes the panel menu", !(await page.$(".menu-pop")));

  // the active file's tab: its tooltip is the workspace path; File > Rename…; Save all
  await page.click(row("nbs/renamed copy.ipynb"));
  await page.waitForFunction(() => { const s = window.qtlessIDE.shell; return s.tabs.title(s.tabs.active()) === "renamed copy.ipynb"; });
  const tabTip = () => page.$eval(".tab[aria-selected=true]", el => el.title);
  check("a tab's tooltip is the file's workspace path", (await tabTip()) === "nbs/renamed copy.ipynb", await tabTip());
  await ide(() => window.qtlessIDE.commands.run("file.rename"));
  await answer("nbs/dup.ipynb", null);
  await page.waitForSelector(row("nbs/dup.ipynb"));
  check("File > Rename renames the active file, its tab and tooltip", (await title()) === "dup.ipynb" && (await tabTip()) === "nbs/dup.ipynb"
    && fs.existsSync(onDisk("nbs/dup.ipynb")) && !fs.existsSync(onDisk("nbs/renamed copy.ipynb")), `${await title()} ${await tabTip()}`);
  await ide(() => window.qtlessIDE.notebook.touch());
  await ide(() => { const s = window.qtlessIDE.shell; s.tabs.activate(s.tabs.list().find(id => s.tabs.title(id) === "renamed.ipynb")); });
  await ide(() => window.qtlessIDE.notebook.touch());
  const named = () => page.$$eval(".tab", els => els.filter(t => /^nbs\//.test(t.title)).map(t => t.classList.contains("dirty")));
  const dirtyBefore = (await named()).filter(Boolean).length;
  await ide(() => window.qtlessIDE.commands.run("file.saveAll"));
  await page.waitForFunction(() => /^saved \d/.test(document.querySelector('.statusbar [data-slot="middle"]').textContent));
  const said = await page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  check("Save all saves every dirty workspace file and says so", dirtyBefore === 2 && !(await named()).some(Boolean) && said === "saved 2 files", `${dirtyBefore} dirty before; "${said}"`);
  await page.click(".tab[aria-selected=true]", { button: "right" });
  await page.click('.menu-pop [data-command="file.copyPath"]');
  const tabClip = await page.evaluate(() => navigator.clipboard.readText());
  check("the tab menu's Copy path copies the file's workspace path", tabClip === "nbs/renamed.ipynb", tabClip);

  // a reload brings back the open workspace files and the clean untitled notebook, the active one still active;
  // a file gone from disk is skipped and named
  fs.unlinkSync(onDisk("nbs/dup.ipynb"));
  await page.reload();
  await page.waitForFunction(() => /missing/.test(document.querySelector('.statusbar [data-slot="middle"]').textContent));
  const afterReload = await ide(() => { const s = window.qtlessIDE.shell; return { tabs: s.tabs.list().map(id => s.tabs.title(id)),
    active: s.tabs.title(s.tabs.active()), status: document.querySelector('.statusbar [data-slot="middle"]').textContent }; });
  check("a reload reopens the open files and the untitled notebook, keeps the active one and names a missing file",
    afterReload.tabs.join() === "Untitled-1.ipynb,renamed.ipynb" && afterReload.active === "renamed.ipynb" && /missing.*nbs\/dup\.ipynb/.test(afterReload.status),
    JSON.stringify(afterReload));

  // autosave: every 2 min by default; a dirty notebook that has a file is saved on its own and the status bar says so
  const status = () => page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  const defaultEvery = await ide(() => window.qtlessIDE.files.autosave());
  await ide(() => window.qtlessIDE.files.autosave(1));
  await ide(() => window.qtlessIDE.notebook.insert("markdown", "below"));
  await page.waitForFunction(() => /^autosaved nbs\/renamed\.ipynb$/.test(document.querySelector('.statusbar [data-slot="middle"]').textContent), null, { timeout: 5000 })
    .catch(() => {});
  check("autosave (2 min by default) saves a dirty notebook that has a file and says so", defaultEvery === 120 && !(await dirty()) &&
    cellsOnDisk("nbs/renamed.ipynb") === 3, `default ${defaultEvery}; status "${await status()}"; ${cellsOnDisk("nbs/renamed.ipynb")} cells on disk`);
  // the file changes on disk: the failing autosave is reported once, without a dialog, and not again every tick
  const disk = JSON.parse(fs.readFileSync(onDisk("nbs/renamed.ipynb"), "utf8"));
  disk.cells = disk.cells.slice(0, 1);
  fs.writeFileSync(onDisk("nbs/renamed.ipynb"), JSON.stringify(disk));
  await ide(() => window.qtlessIDE.notebook.insert("markdown", "below"));
  await page.waitForFunction(() => /autosave.*changed on disk/.test(document.querySelector('.statusbar [data-slot="middle"]').textContent), null, { timeout: 5000 })
    .catch(() => {});
  const conflict = await status();
  await ide(() => window.qtlessIDE.shell.status.set("middle", ""));
  await page.waitForTimeout(2500);
  check("a conflicting autosave is reported once, without a dialog, and stays quiet after", /changed on disk/.test(conflict) && (await status()) === "" &&
    !(await page.$(".ide-ask")) && (await dirty()) && cellsOnDisk("nbs/renamed.ipynb") === 1, `"${conflict}" then "${await status()}"`);
  await page.keyboard.press("Control+s");
  await answer(null, "Overwrite");
  // the dialog closes before the overwrite request returns: wait for the save to land
  await page.waitForFunction(() => !document.querySelector(".tab[aria-selected=true]").classList.contains("dirty"), null, { timeout: 5000 }).catch(() => {});
  check("Save still asks and resolves the conflict", !(await dirty()) && cellsOnDisk("nbs/renamed.ipynb") === 4);
  // File > Autosave… offers off / 30 s / 2 min / 5 min, marks the current choice and keeps the new one
  await ide(() => window.qtlessIDE.files.autosave(0));
  await ide(() => window.qtlessIDE.commands.run("file.autosave"));
  await page.waitForSelector(".ide-ask");
  const choices = await page.$$eval(".ide-ask .modal-foot button", bs => bs.map(b => `${b.textContent}${b.classList.contains("primary") ? "*" : ""}`));
  await page.click('.ide-ask .modal-foot button:text-is("Every 5 min")');
  await page.waitForSelector(".ide-ask", { state: "detached" });
  const chosen = await ide(() => [window.qtlessIDE.files.autosave(), localStorage.getItem("qtless.autosave.v1")]);
  check("Autosave… offers off / 30 s / 2 min / 5 min, marks the current one and keeps the choice",
    choices.join("|") === "Off*|Every 30 s|Every 2 min|Every 5 min" && chosen[0] === 300 && chosen[1] === "300", `${choices.join("|")} -> ${chosen}`);
  await ide(() => window.qtlessIDE.files.autosave(120));

  // a stored run as cells, and its circuit
  const stored = await ide(() => fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ qasm: 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nry(theta) q[0];\ncx q[0], q[1];\n',
      observable: "Z0", params: { theta: 0.5 }, record: true, project: "files-check" }) }).then(r => r.json()));
  await page.click('.ex-sec[data-sec=runs] > summary');
  await page.waitForSelector(".ex-filter option[value=files-check]", { state: "attached" });
  await page.selectOption(".ex-filter select", "files-check");
  await page.waitForSelector(`.ex-item.run[data-id="${stored.run_id}"]`);
  const before = await nCells();
  await page.hover(`.ex-item.run[data-id="${stored.run_id}"]`);
  await page.click(`.ex-item.run[data-id="${stored.run_id}"] [data-act="insert"]`);
  await page.waitForFunction(n => window.qtlessIDE.notebook.cells.length === n + 2, before);
  await settle();
  const inserted = await ide(() => {
    const nb = window.qtlessIDE.notebook, c = nb.cells[nb.sel];
    return { kind: c.el.dataset.kind, value: c.el.querySelector(".rc-value")?.textContent, stale: !!c.el.querySelector(".rc-stale"),
      run: c.data.metadata.qtless.output?.run_id };
  });
  check("Insert puts the stored run in as a circuit cell and a current run cell", inserted.kind === "run" && inserted.run === stored.run_id &&
    !inserted.stale && Math.abs(Number(inserted.value) - Math.cos(0.5)) < 1e-3, JSON.stringify(inserted));  // <Z0> = cos 0.5
  await page.click(`.ex-item.run[data-id="${stored.run_id}"] [data-act="open"]`);
  await settle();
  const opened = await ide(() => { const nb = window.qtlessIDE.notebook; return { n: nb.cells.length, kind: nb.cells[0].el.dataset.kind, src: nb.cells[0].view.source() }; });
  check("Open circuit opens it in a new notebook", opened.n === 1 && opened.kind === "circuit" && opened.src.includes("ry(theta)"));

  // projects: use one for this notebook
  await page.click('.ex-sec[data-sec=projects] > summary');
  await page.waitForSelector('.ex-item.project[data-name="files-check"]');
  await page.click('.ex-item.project[data-name="files-check"] [data-act="use"]');
  await settle();
  check("a project can be set as the notebook's", (await ide(() => window.qtlessIDE.notebook.project)) === "files-check" &&
    (await page.textContent('.ex-item.project[data-name="files-check"] [data-act="use"]')) === "in use");

  // examples
  await page.click('.ex-sec[data-sec=examples] > summary');
  await page.waitForSelector(".ex-item.example");
  await page.click(".ex-item.example");
  await settle();
  const ex = await ide(() => window.qtlessIDE.notebook.cells.map(c => c.el.dataset.kind).join(","));
  check("an example opens as markdown, circuit and run cells", ex === "markdown,circuit,run", ex);

  // a .qasm file: one cell, saved back as QASM
  fs.writeFileSync(onDisk("bell.qasm"), 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\n');
  await page.click('.ex-sec[data-sec=files] [data-act="refresh-files"]');
  await page.click(row("bell.qasm"));
  await page.waitForFunction(() => { const s = window.qtlessIDE.shell; return s.tabs.title(s.tabs.active()) === "bell.qasm"; });
  await page.click(".nb:not([hidden]) .nb-cell[data-kind=circuit] .cm-content");
  await page.keyboard.press("Control+End");
  await page.keyboard.type("cx q[0], q[1];\n");
  await page.keyboard.press("Control+s");
  await page.waitForFunction(() => !document.querySelector(".tab[aria-selected=true]").classList.contains("dirty"));
  const qasm = fs.readFileSync(onDisk("bell.qasm"), "utf8");
  check("a .qasm file opens as one circuit cell and saves back as QASM", (await nCells()) === 1 && qasm.startsWith("OPENQASM") &&
    qasm.includes("cx q[0], q[1];"), JSON.stringify(qasm.slice(-30)));
  await page.screenshot({ path: path.join(OUT, "ide-files.png") });

  // text files beside the notebooks: a .md opens in an editor tab, edits save back, New file makes one
  fs.writeFileSync(onDisk("notes.md"), "# Notes\nbell state\n");
  await page.click('.ex-sec[data-sec=files] [data-act="refresh-files"]');
  await page.waitForSelector(row("notes.md"));
  await page.click(row("notes.md"));
  await page.waitForSelector(".doc:not([hidden]) .cm-editor");
  const mdTab = await title();
  const subBarHidden = await page.$eval("#toolbar", el => el.hidden);
  const leftStatus = await page.$eval('.statusbar [data-slot="left"]', el => el.textContent);
  check("a .md file opens in a text editor tab, no notebook sub-bar, the status bar names it",
    mdTab === "notes.md" && subBarHidden && !(await dirty()) && /notes\.md/.test(leftStatus), `${mdTab} | subbar hidden=${subBarHidden} | ${leftStatus}`);
  await page.click(".doc:not([hidden]) .cm-content");
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText("- measured 1000 shots\n");
  check("typing in the text editor makes the tab dirty", await dirty());
  await page.keyboard.press("Control+s");
  await page.waitForFunction(() => !document.querySelector(".tab[aria-selected=true]").classList.contains("dirty"));
  check("Ctrl+S writes the text back to disk", fs.readFileSync(onDisk("notes.md"), "utf8").endsWith("- measured 1000 shots\n"));
  await ide(() => { const s = window.qtlessIDE.shell; s.tabs.close(s.tabs.active()); });
  await settle();
  await page.click(row("notes.md"));
  await page.waitForSelector(".doc:not([hidden]) .cm-editor");
  const reopened = await page.$eval(".doc:not([hidden]) .cm-content", el => el.textContent);
  check("closing and reopening the file shows the saved text", reopened.includes("measured 1000 shots"), reopened.slice(0, 60));
  await page.click('.ex-sec[data-sec=files] [data-act="newfile"]');
  await answer("todo.txt", null);
  await page.waitForSelector(row("todo.txt"));
  await page.waitForSelector(".doc:not([hidden]) .cm-editor");
  check("New file creates an empty text file in the workspace and opens it", (await title()) === "todo.txt" && fs.existsSync(onDisk("todo.txt")));
  await page.keyboard.press("Alt+w");
  await settle();

  // upload: the Files panel's Upload button takes several files into the selected folder (workspace text types only;
  // the rest are refused with a message), and a drop from the desktop does the same
  await page.click(row("nbs"));
  const [picker] = await Promise.all([page.waitForEvent("filechooser", { timeout: 3000 }).catch(() => null),
    page.click('.ex-sec[data-sec=files] [data-act="upload"]', { timeout: 2000 }).catch(() => {})]);
  check("Upload opens a multi-file picker", !!picker && picker.isMultiple());
  for (const [n, t] of [["up1.md", "# up one\n"], ["up2.qasm", 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nh q[0];\n'], ["up.png", "\x89PNG"]]) fs.writeFileSync(path.join(OUT, n), t);
  if (picker) await picker.setFiles(["up1.md", "up2.qasm", "up.png"].map(n => path.join(OUT, n)));
  await page.waitForSelector(row("nbs/up2.qasm"), { timeout: 3000 }).catch(() => {});
  const upStatus = await page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  const upSel = await ide(() => window.qtlessIDE.explorer.selected());
  check("Upload writes the text files into the selected folder, selects the last one, refuses the .png with a message",
    fs.existsSync(onDisk("nbs/up1.md")) && fs.readFileSync(onDisk("nbs/up2.qasm"), "utf8").includes("h q[0]") && !fs.existsSync(onDisk("nbs/up.png")) &&
    /up\.png/.test(upStatus) && upSel.path === "nbs/up2.qasm", `${upStatus}; selected ${JSON.stringify(upSel)}`);
  const dropped = await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(["dropped text\n"], "dropped.txt", { type: "text/plain" }));
    const ex = document.querySelector("#explorer");
    const over = new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dt });
    ex.dispatchEvent(over);
    ex.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
    return over.defaultPrevented;
  });
  await page.waitForSelector(row("nbs/dropped.txt"), { timeout: 3000 }).catch(() => {});
  check("a file dropped on the Files panel is uploaded into the selected folder", dropped && fs.existsSync(onDisk("nbs/dropped.txt")) &&
    fs.readFileSync(onDisk("nbs/dropped.txt"), "utf8") === "dropped text\n", `dragover handled: ${dropped}`);

  // move by drag and drop: a row dragged onto a folder row moves there; onto the panel's empty space, to the root;
  // a folder dropped into its own subtree is refused
  const dragRow = (from, onto) => page.evaluate(([from, onto]) => {
    const dt = new DataTransfer();
    const src = document.querySelector(`.ex-row[data-path="${from}"]`);
    const dst = onto ? document.querySelector(`.ex-row[data-path="${onto}"]`) : document.querySelector(".ex-tree");
    src.dispatchEvent(new DragEvent("dragstart", { bubbles: true, cancelable: true, dataTransfer: dt }));
    const over = new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dt });
    dst.dispatchEvent(over);
    dst.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
    src.dispatchEvent(new DragEvent("dragend", { bubbles: true, cancelable: true, dataTransfer: dt }));
    return over.defaultPrevented;
  }, [from, onto]);
  const rowDraggable = await page.$eval(row("todo.txt"), el => el.draggable);
  await page.dragAndDrop(row("todo.txt"), row("nbs"));
  await page.waitForSelector(row("nbs/todo.txt"), { timeout: 3000 }).catch(() => {});
  const movedIn = fs.existsSync(onDisk("nbs/todo.txt")) && !fs.existsSync(onDisk("todo.txt"));
  check("dragging a file onto a folder row moves it there", rowDraggable && movedIn, `draggable=${rowDraggable} moved=${movedIn}`);
  const rootHandled = movedIn ? await dragRow("nbs/todo.txt", null) : false;
  await page.waitForSelector(row("todo.txt"), { timeout: 3000 }).catch(() => {});
  check("dropping it on the panel's empty space moves it back to the root", rootHandled && fs.existsSync(onDisk("todo.txt")) && !fs.existsSync(onDisk("nbs/todo.txt")));
  await ide(() => window.qtlessIDE.shell.status.set("middle", ""));
  await dragRow("nbs", "nbs/up1.md");
  await settle();
  const refusedMove = await page.$eval('.statusbar [data-slot="middle"]', el => el.textContent);
  check("a folder dropped into its own subtree is refused and stays", /nbs.*(itself|own|refused|cannot)/i.test(refusedMove) && fs.existsSync(onDisk("nbs/up1.md")), refusedMove);

  // explorer keys: Left collapses a folder (or goes to the parent), Right expands it; focus stays on the row
  const rowsShown = () => page.$$eval(".ex-tree .ex-row", els => els.map(e => e.dataset.path));
  const focused = () => page.evaluate(() => document.activeElement?.dataset.path || null);
  await page.focus(row("nbs"));
  await page.keyboard.press("ArrowLeft");
  await page.waitForSelector(row("nbs/up1.md"), { state: "detached", timeout: 2000 }).catch(() => {});
  const collapsed = { expanded: await page.getAttribute(row("nbs"), "aria-expanded"), rows: await rowsShown(), focus: await focused() };
  await page.keyboard.press("ArrowRight");
  await page.waitForSelector(row("nbs/up1.md"), { timeout: 2000 }).catch(() => {});
  const expanded = { expanded: await page.getAttribute(row("nbs"), "aria-expanded"), focus: await focused() };
  await page.focus(row("nbs/up1.md"));
  await page.keyboard.press("ArrowLeft");
  const toParent = await focused();
  check("ArrowLeft collapses a folder row and ArrowRight expands it, focus staying; ArrowLeft on a file goes to its folder",
    collapsed.expanded === "false" && !collapsed.rows.includes("nbs/up1.md") && collapsed.focus === "nbs" && expanded.expanded === "true" &&
    expanded.focus === "nbs" && toParent === "nbs", JSON.stringify({ collapsed, expanded, toParent }));

  // the filter box narrows the tree by name, keeping the parents of matches; clearing it brings everything back
  await page.fill("#explorer input[type=search]", "up").catch(() => {});
  await page.waitForFunction(() => !document.querySelector('.ex-row[data-path="todo.txt"]'), null, { timeout: 2000 }).catch(() => {});
  const narrowed = await rowsShown();
  await page.fill("#explorer input[type=search]", "").catch(() => {});
  await page.waitForSelector(row("todo.txt"), { timeout: 2000 }).catch(() => {});
  const widened = await rowsShown();
  check("a filter box narrows the tree by name (parents of matches stay) and clearing it restores the tree",
    narrowed.join() === "nbs,nbs/up1.md,nbs/up2.qasm" && widened.includes("todo.txt") && widened.includes("nbs/dropped.txt"), `${narrowed.join()} | ${widened.join()}`);

  // activating a tab selects its file in the tree (expanding its folder); view.reveal does the same on demand
  await ide(() => { const s = window.qtlessIDE.shell, ids = s.tabs.list(), t = ids.find(i => s.tabs.title(i) === "renamed.ipynb");
    s.tabs.activate(ids.find(i => i !== t)); s.tabs.activate(t); });
  await page.waitForSelector('.ex-row.selected[data-path="nbs/renamed.ipynb"]', { timeout: 2000 }).catch(() => {});
  const followed = await page.$eval(".ex-row.selected", el => el.dataset.path).catch(() => null);
  const hasReveal = await ide(() => window.qtlessIDE.commands.list().some(c => c.id === "view.reveal"));
  check("activating a tab selects its file's row in the explorer; view.reveal is a command", followed === "nbs/renamed.ipynb" && hasReveal, `selected ${followed}; reveal ${hasReveal}`);

  // File > Open recent: the files opened or saved in this workspace, newest first, at most ten; a
  // missing one is listed greyed and cannot be opened; picking one opens it
  await ide(() => window.qtlessIDE.commands.run("file.openRecent")).catch(() => {});
  await page.waitForSelector(".ide-modal.recent-list", { timeout: 3000 }).catch(() => {});
  const recentRows = async () => page.$$eval(".ide-modal.recent-list .pal-item", els => els.map(e => ({ path: e.dataset.path, off: e.getAttribute("aria-disabled") === "true" })));
  const recent = await recentRows();
  check("Open recent lists the workspace files touched here, newest first, missing ones greyed",
    recent.length > 0 && recent.length <= 10 && recent[0].path === "todo.txt" && recent.some(r => r.path === "notes.md" && !r.off)
      && recent.some(r => r.path === "nbs/dup.ipynb" && r.off) && !recent.some(r => r.path === "nbs/first.ipynb" && !r.off),
    JSON.stringify(recent));
  const target = recent.findIndex((r, i) => i > 0 && !r.off);
  for (let i = 0; i < target; i++) await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await page.waitForSelector(".ide-modal.recent-list", { state: "detached" });
  await page.waitForSelector(".doc:not([hidden]) .cm-editor");
  check("Enter on an entry opens it", target > 0 && (await title()) === recent[target].path.split("/").pop(), await title());
  await page.keyboard.press("Alt+w");
  await settle();
  await ide(() => window.qtlessIDE.commands.run("file.openRecent"));
  await page.waitForSelector(".ide-modal.recent-list");
  const recent2 = await recentRows();
  check("the reopened file moves to the top of the list", recent2[0].path === recent[target].path, JSON.stringify(recent2.slice(0, 2)));
  await page.keyboard.press("Escape");
  await page.waitForSelector(".ide-modal.recent-list", { state: "detached" });

  // an unsaved notebook survives a reload as a draft
  await page.keyboard.press("Escape");
  await page.keyboard.press("Alt+n");
  await settle();
  await ide(() => { const nb = window.qtlessIDE.notebook; nb.insert("markdown", "below"); });
  const draftTitle = await title();
  await page.waitForTimeout(2500);
  await page.reload();
  await page.waitForSelector(".ide-ask");
  const listed = await page.textContent(".ide-ask .draft-list");
  await page.screenshot({ path: path.join(OUT, "ide-files-recover.png") });
  await answer(null, "Restore");
  await settle();
  const tabs = await ide(() => window.qtlessIDE.shell.tabs.list().map(id => window.qtlessIDE.shell.tabs.title(id)));
  const restored = await ide(t => { const s = window.qtlessIDE.shell; const id = s.tabs.list().find(i => s.tabs.title(i) === t); s.tabs.activate(id); return window.qtlessIDE.notebook.cells.length; }, draftTitle);
  check("an unsaved notebook is offered back after a reload, still unsaved", listed.includes(draftTitle) && tabs.includes(draftTitle) &&
    restored === 2 && (await dirty()), `${listed} | ${tabs.join(", ")}`);
  await page.waitForTimeout(2500);
  await page.reload();
  await page.waitForSelector(".ide-ask, .tab");
  await settle();
  const again = await page.$(".ide-ask");
  if (again) await answer(null, "Discard");
  check("the restored draft is offered again until it is saved or discarded", !!again);
  await page.reload();
  await page.waitForSelector(".ide-ask, .tab");
  await settle();
  check("Discard forgets the drafts", !(await page.$(".ide-ask")));

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const passed = results.filter(Boolean).length;
  console.log(`${passed}/${results.length} checks passed`);
  process.exit(passed === results.length ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
