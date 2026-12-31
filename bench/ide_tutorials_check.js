// The Tutorials side view: the rail's book button switches the left pane between Explorer and
// Tutorials (the pane title follows, Ctrl+B still hides and shows the pane); the view lists the
// chapters and tutorials from /api/tutorials with their summaries; a click or Enter opens an untitled
// copy titled after the tutorial and ticks it as opened (kept across reloads); the diagrams in its
// markdown cells load; its run cell runs; View → Tutorials and Help → Tutorials show the view.
//   QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8018 &
//   BASE=http://127.0.0.1:8018 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_tutorials_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  const run = id => page.evaluate(i => window.qtlessIDE.commands.run(i), id);
  const pane = () => page.evaluate(() => {
    const ex = document.getElementById("explorer"), vis = e => !!e && e.offsetParent !== null;
    return { open: window.qtlessIDE.shell.panes.isOpen("explorer") && vis(ex), title: ex.querySelector(".pane-head span")?.textContent,
             files: !document.getElementById("explorer-body").hidden, tutorials: !document.getElementById("tutorials-body").hidden,
             on: [...document.querySelectorAll(".rail-btn.on")].map(b => b.dataset.view).join() };
  });
  const index = await (await page.request.get(`${BASE}/api/tutorials`)).json();
  const first = index.chapters[0].tutorials[0];

  check("the rail has a Tutorials button", !!(await page.$('.rail-btn[data-view="tutorials"][aria-label="Tutorials"]')));
  let p = await pane();
  check("the pane starts on Explorer", p.open && p.files && !p.tutorials && p.title === "Explorer" && p.on === "files", JSON.stringify(p));

  await page.click('.rail-btn[data-view="tutorials"]');
  await page.waitForSelector("#tutorials-body .tut-item");
  p = await pane();
  check("the book button switches the pane to Tutorials", p.open && !p.files && p.tutorials && p.title === "Tutorials" && p.on === "tutorials", JSON.stringify(p));
  const list = await page.$$eval("#tutorials-body .tut-chapter", cs => cs.map(c => ({
    title: c.querySelector(".tut-chapter-title")?.textContent,
    items: [...c.querySelectorAll(".tut-item")].map(i => ({ id: i.dataset.id, title: i.querySelector(".tut-title")?.textContent, summary: i.querySelector(".tut-summary")?.textContent })) })));
  check("it lists the chapters and tutorials with their summaries",
    list.length === index.chapters.length && list[0].title === index.chapters[0].title &&
    list[0].items[0].title === first.title && list[0].items[0].summary === first.summary, JSON.stringify(list[0]));
  await page.screenshot({ path: `${OUT}/ide-tutorials-view.png` });

  await run("view.explorer");  // Ctrl+B
  p = await pane();
  check("Ctrl+B hides the pane", !p.open, JSON.stringify(p));
  await run("view.explorer");
  p = await pane();
  check("and shows it again on the same view", p.open && p.tutorials && p.title === "Tutorials", JSON.stringify(p));

  await page.click('.rail-btn[data-view="files"]');
  p = await pane();
  check("the folder button switches back to Explorer", p.open && p.files && !p.tutorials && p.title === "Explorer" && p.on === "files", JSON.stringify(p));
  await page.click('.rail-btn[data-view="files"]');
  p = await pane();
  check("the active view's button still hides the pane", !p.open, JSON.stringify(p));

  await run("help.tutorials");
  p = await pane();
  check("Help → Tutorials opens the pane on Tutorials", p.open && p.tutorials, JSON.stringify(p));
  await page.click('.rail-btn[data-view="files"]');
  await run("view.tutorials");
  p = await pane();
  check("View → Tutorials does too", p.open && p.tutorials, JSON.stringify(p));

  const tabsBefore = await page.evaluate(() => window.qtlessIDE.shell.tabs.list().length);
  await page.click(`#tutorials-body .tut-item[data-id="${first.id}"]`);
  await page.waitForFunction(n => window.qtlessIDE.shell.tabs.list().length === n + 1, tabsBefore);
  const nb = await (await page.request.get(`${BASE}/tutorials/${first.file}`)).json();
  const opened = await page.evaluate(() => { const s = window.qtlessIDE.shell, id = s.tabs.active();
    return { title: s.tabs.title(id), path: window.qtlessIDE.files.doc(id)?.path || null, cells: window.qtlessIDE.notebook.cells.length }; });
  check("a click opens an untitled copy titled after the tutorial",
    opened.title === `${first.title}.ipynb` && !opened.path && opened.cells === nb.cells.length, JSON.stringify(opened));
  check("and ticks it as opened", await page.$eval(`#tutorials-body .tut-item[data-id="${first.id}"]`, e => e.classList.contains("opened")));

  // the diagrams: every picture in the markdown cells loads
  await page.waitForFunction(() => [...document.querySelectorAll(".nb:not([hidden]) img.md-img")].every(i => i.complete), null, { timeout: 15000 });
  for (const img of await page.$$(".nb:not([hidden]) img.md-img")) await img.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => [...document.querySelectorAll(".nb:not([hidden]) img.md-img")].every(i => i.complete && i.naturalWidth > 0), null, { timeout: 15000 })
    .catch(() => null);
  const imgs = await page.$$eval(".nb:not([hidden]) img.md-img", is => is.map(i => ({ src: i.getAttribute("src"), w: i.naturalWidth })));
  const want = nb.cells.filter(c => c.cell_type === "markdown").map(c => (Array.isArray(c.source) ? c.source.join("") : c.source).match(/!\[/g)?.length || 0).reduce((a, b) => a + b, 0);
  check("its diagrams show as pictures that load", imgs.length === want && want > 0 && imgs.every(i => i.w > 0), JSON.stringify(imgs));
  await page.screenshot({ path: `${OUT}/ide-tutorials-open.png` });

  // a picture opens full size: a click shows it over the page, larger than in the cell; Esc closes it
  const first_img = await page.$(".nb:not([hidden]) img.md-img");
  const inline = await first_img.evaluate(i => i.getBoundingClientRect().width);
  check("a picture shows a zoom cursor", (await first_img.evaluate(i => getComputedStyle(i).cursor)) === "zoom-in");
  await first_img.click();
  const zoom = await page.waitForSelector(".img-zoom img", { timeout: 3000 }).catch(() => null);
  const big = zoom ? await zoom.evaluate(i => ({ w: i.getBoundingClientRect().width, src: i.getAttribute("src") })) : null;
  check("clicking it opens it larger over the page", !!big && big.w > inline * 1.2 && big.src === (await first_img.getAttribute("src")),
    JSON.stringify({ inline, big }));
  await page.screenshot({ path: `${OUT}/ide-tutorials-zoom.png` });
  await page.keyboard.press("Escape");
  check("Esc closes it", await page.waitForSelector(".img-zoom", { state: "detached", timeout: 3000 }).then(() => true, () => false));
  await first_img.click();
  await page.waitForSelector(".img-zoom");
  await page.mouse.click(5, 5);
  check("a click closes it too", await page.waitForSelector(".img-zoom", { state: "detached", timeout: 3000 }).then(() => true, () => false));
  check("and the cell stays a rendered picture (not in edit mode)", !!(await page.$(".nb:not([hidden]) img.md-img")));

  // its first run cell runs
  const runId = nb.cells.find(c => c.metadata?.qtless?.kind === "run").id;
  await page.evaluate(id => window.qtlessIDE.notebook.selectId(id), runId);
  await run("run.cell");
  await page.waitForFunction(() => !window.qtlessIDE.notebook.running, null, { timeout: 120000 });
  const out = await page.$eval(`.nb:not([hidden]) .nb-cell[data-id="${runId}"]`, e => ({
    value: e.querySelector(".rc-value")?.textContent || null, pill: e.querySelector(".ex-pill")?.textContent || null, error: e.querySelector(".rc-error")?.textContent || null }));
  check("its run cell runs", out.value !== null && !out.error && !!out.pill, JSON.stringify(out));

  // the tick survives a reload; Enter on a focused tutorial opens it too
  await page.reload();
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  await page.waitForSelector("#tutorials-body .tut-item", { state: "attached" });
  p = await pane();
  check("the pane comes back on Tutorials after a reload", p.open && p.tutorials, JSON.stringify(p));
  check("the opened tick is kept", await page.$eval(`#tutorials-body .tut-item[data-id="${first.id}"]`, e => e.classList.contains("opened")));
  const n = await page.evaluate(() => window.qtlessIDE.shell.tabs.list().length);
  await page.focus(`#tutorials-body .tut-item[data-id="${first.id}"]`);
  await page.keyboard.press("Enter");
  await page.waitForFunction(k => window.qtlessIDE.shell.tabs.list().length === k + 1, n).catch(() => null);
  check("Enter on a tutorial opens it", (await page.evaluate(() => window.qtlessIDE.shell.tabs.list().length)) === n + 1);

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const passed = results.filter(Boolean).length;
  console.log(`${passed}/${results.length} passed`);
  process.exit(passed === results.length ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
