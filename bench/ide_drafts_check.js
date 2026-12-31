// Recovery drafts with two IDE pages open. Each page keeps an unsaved notebook;
// reloading one offers only its own draft (the other page is still beating), Restore claims it,
// a page that crashed (its heartbeat stale) has its draft offered, and once the other page is
// closed its draft is offered too.
//   QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8018 &
//   BASE=http://127.0.0.1:8018 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_drafts_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });  // one localStorage
  const errors = [];
  const open = async () => {
    const page = await ctx.newPage();
    page.setDefaultTimeout(IDE_TIMEOUT);
    page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    watchErrors(page, errors);
    page.on("dialog", d => d.accept());
    await page.goto(`${BASE}/ide`);
    await page.waitForFunction(() => window.qtlessIDE?.notebook);
    return page;
  };
  const drafts = page => page.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("qtless.draft."))
    .map(k => ({ key: k, ...JSON.parse(localStorage.getItem(k)) })));
  const edit = (page, n) => page.evaluate(n => { for (let i = 0; i < n; i++) window.qtlessIDE.notebook.insert("markdown", "below"); }, n);
  const offered = async page => {  // the recovery question's list after a reload, or null
    await page.waitForSelector(".ide-ask, .tab");
    await page.waitForTimeout(300);
    if (!(await page.$(".ide-ask"))) return null;
    return page.$$eval(".ide-ask .draft-list li", els => els.length);
  };
  const answer = async (page, label) => {
    await page.click(`.ide-ask .modal-foot button:text-is("${label}")`);
    await page.waitForSelector(".ide-ask", { state: "detached" });
  };
  const cells = page => page.evaluate(() => window.qtlessIDE.notebook.cells.length);

  const a = await open(), b = await open();
  await edit(a, 1);  // A: 2 cells
  await edit(b, 2);  // B: 3 cells
  await a.waitForTimeout(2500);
  let d = await drafts(a);
  const bDraft = d.find(x => JSON.parse(x.text).cells.length === 3);
  check("both pages keep a draft, each marked with its page", d.length === 2 && new Set(d.map(x => x.page)).size === 2 && !!bDraft,
    d.map(x => x.page).join());

  await a.reload();
  const n1 = await offered(a);
  await a.screenshot({ path: `${OUT}/ide-drafts-two-pages.png` });
  check("reloading A offers only A's draft", n1 === 1, `offered ${n1}`);
  await answer(a, "Restore");
  await a.waitForTimeout(300);
  const tabs = await a.evaluate(() => window.qtlessIDE.shell.tabs.list().length);
  const restored = await a.evaluate(() => { const s = window.qtlessIDE.shell; s.tabs.activate(s.tabs.list().at(-1)); return window.qtlessIDE.notebook.cells.length; });
  d = await drafts(a);
  const bNow = d.find(x => x.key === bDraft.key);
  const aNow = d.find(x => x.key !== bDraft.key);
  check("Restore brings back A's notebook (2 cells)", restored === 2, `tabs ${tabs}, cells ${restored}`);
  check("the restored draft is claimed by the new page; B's draft is untouched",
    aNow && bNow && aNow.page !== bNow.page && bNow.page === bDraft.page && bNow.text === bDraft.text,
    `${aNow?.page} ${bNow?.page} ${bDraft.page}`);
  check("B still has its unsaved notebook", (await cells(b)) === 3);

  // a page that crashed: its draft stays, its heartbeat stops (here: 20 s ago)
  await a.evaluate(() => {
    localStorage.setItem("qtless.page.crashed", String(Date.now() - 20000));
    localStorage.setItem("qtless.draft.crashed1", JSON.stringify({ path: null, title: "Crashed", type: "ipynb", mtime: null,
      text: JSON.stringify({ cells: [], metadata: {}, nbformat: 4, nbformat_minor: 5 }) + "\n", at: new Date().toISOString(), page: "crashed" }));
  });
  await a.reload();
  const n2 = await offered(a);
  const listed = n2 ? await a.textContent(".ide-ask .draft-list") : "";
  check("a crashed page's draft is offered, B's still is not", n2 === 2 && listed.includes("Crashed"), `offered ${n2}: ${listed}`);
  await answer(a, "Discard");
  d = await drafts(a);
  check("Discard drops only what was offered", d.length === 1 && d[0].key === bDraft.key, d.map(x => x.key).join());
  const beats = await a.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("qtless.page.")).length);
  check("the stale heartbeat is cleaned up (A and B beat)", beats === 2, `${beats}`);

  await b.close({ runBeforeUnload: true });
  await a.waitForTimeout(300);
  await a.reload();
  const n3 = await offered(a);
  check("once B is closed, its draft is offered", n3 === 1, `offered ${n3}`);
  if (n3) await answer(a, "Restore");
  await a.waitForTimeout(300);
  const bBack = await a.evaluate(() => { const s = window.qtlessIDE.shell; s.tabs.activate(s.tabs.list().at(-1)); return window.qtlessIDE.notebook.cells.length; });
  check("B's notebook restores in A", bBack === 3, `cells ${bBack}`);

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
