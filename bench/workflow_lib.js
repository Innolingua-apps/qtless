// Shared bits of the workflow probes (bench/workflow_*_check.js): a JupyterLab user's habits
// tried one by one against the IDE. A probe prints `ok`, `GAP` (the habit has no equivalent)
// or `ERR` (the probe itself broke); gaps are findings, not failures, so only ERR and page
// errors make the exit code non-zero.
//   BASE=http://127.0.0.1:8015 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/workflow_notebook_check.js
const { launch: launchBrowser, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const results = [];
let settle = null;  // runs after every probe: dismisses a dialog a probe left open, so the next one starts clean
const setSettle = fn => { settle = fn; };
// fn returns true (ok), false (gap), a string (gap with detail) or { ok, detail }
async function probe(name, fn) {
  let line;
  try {
    const r = await fn();
    const ok = r === true || (r && typeof r === "object" && r.ok === true);
    const detail = typeof r === "string" ? r : (r && typeof r === "object" && r.detail) || "";
    results.push({ name, ok, err: false });
    line = `${ok ? "ok  " : "GAP "} ${name}${detail ? "  — " + detail : ""}`;
  } catch (e) {
    results.push({ name, ok: false, err: true });
    line = `ERR  ${name}  — ${String(e.message || e).split("\n")[0].slice(0, 160)}`;
  }
  console.log(line);
  if (settle) { const left = await settle(); if (left) console.log(`     (left open and dismissed: ${left})`); }
}

// the dialog settle hook for a page: dismisses an open modal and names it
const settleDialogs = page => async () => {
  const title = await page.$eval(".modal-head h2", el => el.textContent).catch(() => null);
  if (title) await page.keyboard.press("Escape");
  return title;
};

async function launch(opts = {}) {
  const browser = await launchBrowser();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true, ...opts });
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of (400|404|409)/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.notebook);
  return { browser, context, page, errors };
}

async function finish(browser, errors, label) {
  const gaps = results.filter(r => !r.ok && !r.err), errs = results.filter(r => r.err);
  console.log(`\n${label}: ${results.length} probes, ${results.length - gaps.length - errs.length} ok, ${gaps.length} gaps, ${errs.length} errors`);
  if (gaps.length) console.log("gaps:\n" + gaps.map(g => `  - ${g.name}`).join("\n"));
  if (errors.length) console.log("page errors:\n" + errors.map(e => "  " + e.slice(0, 200)).join("\n"));
  await browser.close();
  process.exit(errs.length || errors.length ? 1 : 0);
}

// IDE helpers
const run = (page, id) => page.evaluate(i => window.qtlessIDE.commands.run(i), id);
const cmd = (page, id) => page.evaluate(i => { const c = window.qtlessIDE.commands.get(i); return c ? { id: c.id, keys: c.keys || [], mode: c.mode || "global", label: c.label } : null; }, id);
const cmdIds = page => page.evaluate(() => window.qtlessIDE.commands.list().map(c => c.id));
// any registered command whose id or label matches the pattern
const cmdLike = async (page, re) => (await page.evaluate(() => window.qtlessIDE.commands.list().map(c => `${c.id} (${c.label})`))).filter(s => re.test(s));
const kinds = page => page.$$eval(".nb:not([hidden]) .nb-cell", els => els.map(e => e.dataset.kind));
const cellIds = page => page.$$eval(".nb:not([hidden]) .nb-cell", els => els.map(e => e.dataset.id));
const selectedCount = page => page.$$eval(".nb:not([hidden]) .nb-cell.selected", els => els.length);
const selIndex = page => page.evaluate(() => window.qtlessIDE.notebook.sel);
const idle = page => page.waitForFunction(() => !window.qtlessIDE.notebook.running, null, { timeout: 120000 });
const tabs = page => page.evaluate(() => window.qtlessIDE.shell.tabs.list().map(id => ({ id, title: window.qtlessIDE.shell.tabs.title(id), active: window.qtlessIDE.shell.tabs.active() === id })));
const api = (page, path, body) => page.evaluate(([p, b]) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then(r => r.json()), [path, body]);

// Visible popup menus beyond what was there before (context menus, dropdowns); checkVisibility, not offsetParent (null for position: fixed)
const popups = page => page.evaluate(() => [...document.querySelectorAll('[role="menu"], [role="listbox"], .menu, .ctx-menu, .context-menu, .popup, .dropdown')]
  .filter(el => el.checkVisibility() && !el.hidden).map(el => `${el.tagName.toLowerCase()}.${[...el.classList].join(".")}`));
async function opensPopup(page, action) {
  const before = (await popups(page)).length;
  await action();
  await page.waitForTimeout(150);
  const after = await popups(page);
  const opened = after.length > before;
  await page.keyboard.press("Escape");
  return { ok: opened, detail: opened ? after.join(", ") : "no menu appeared" };
}

// The text dialog (askText): type a value and confirm
async function fillDialog(page, value) {
  await page.waitForSelector(".modal-body input[type=text]");
  await page.fill(".modal-body input[type=text]", value);
  await page.click(".modal-foot .primary, .modal-body .primary");
  await page.waitForSelector(".modal-body", { state: "detached" });
}
async function confirmDialog(page, label) {
  const sel = ".modal-foot button";
  await page.waitForSelector(sel);
  for (const b of await page.$$(sel)) if ((await b.textContent()).trim() === label) { await b.click(); break; }
  await page.waitForSelector(".modal-body", { state: "detached" });
}
const dialogOpen = page => page.evaluate(() => !!document.querySelector(".modal-body"));

module.exports = { BASE, OUT, probe, setSettle, settleDialogs, launch, finish, run, cmd, cmdIds, cmdLike, kinds, cellIds, selectedCount, selIndex,
  idle, tabs, api, popups, opensPopup, fillDialog, confirmDialog, dialogOpen };
