// The IDE shell fills the window without page scroll, splitters resize and the
// layout survives a reload, panes collapse, narrow windows switch to overlays, and the chrome
// stays readable in light and dark. The panes split right under the menu bar: the explorer header, the
// tab row and the AI pane's top row line up there; the notebook's sub-bar (run buttons, method,
// budget, Ask) sits under the tabs and only on notebook tabs; a hidden pane's toggle is in the tab row.
//   BASE=http://127.0.0.1:8012 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots \
//   node bench/ide_shell_check.js
const { launch, waitServer, waitIDE, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();

async function open(browser, { width, height, scheme = "light", ctx }) {
  const context = ctx || await browser.newContext({ viewport: { width, height }, colorScheme: scheme === "light" ? "light" : "dark" });
  if (!ctx) await context.addInitScript(t => { try { localStorage.setItem("qtless.theme", t); } catch {} }, scheme);  // the stored theme
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await waitServer(BASE);
  await page.goto(`${BASE}/ide`);
  await waitIDE(page);
  return { context, page, errors };
}

const box = (page, sel) => page.locator(sel).boundingBox();
const noScroll = page => page.evaluate(() => {
  const d = document.scrollingElement;
  return d.scrollHeight <= innerHeight && d.scrollWidth <= innerWidth;
});

(async () => {
  const browser = await launch();

  // 1. Fixed window at two sizes, with far more notebook content than fits.
  for (const [w, h] of [[1280, 800], [1920, 1080]]) {
    const { context, page, errors } = await open(browser, { width: w, height: h });
    await page.evaluate(() => {
      const nb = document.getElementById("notebook");
      for (let i = 0; i < 200; i++) { const p = document.createElement("p"); p.textContent = `filler line ${i}`; nb.append(p); }
      const ai = document.getElementById("ai-body");
      for (let i = 0; i < 100; i++) { const p = document.createElement("p"); p.textContent = `chat ${i}`; ai.append(p); }
    });
    const status = await box(page, "#statusbar");
    const nb = await page.evaluate(() => { const n = document.getElementById("notebook"); return n.scrollHeight > n.clientHeight; });
    check(`${w}x${h}: no page scroll`, await noScroll(page));
    check(`${w}x${h}: status bar pinned to the bottom`, Math.abs(status.y + status.height - h) < 1, `bottom=${status.y + status.height}`);
    check(`${w}x${h}: notebook scrolls inside its pane`, nb);
    check(`${w}x${h}: no console errors`, !errors.length, errors.join(" | "));
    await page.screenshot({ path: `${OUT}/ide-shell-${w}x${h}.png` });
    await context.close();
  }

  // 2. Splitters, collapse and the layout across a reload (same context keeps localStorage).
  {
    const { context, page } = await open(browser, { width: 1440, height: 900 });
    const ex0 = (await box(page, "#explorer")).width;
    const s = await box(page, "#split-explorer");
    await page.mouse.move(s.x + 2, s.y + 200);
    await page.mouse.down();
    await page.mouse.move(s.x + 82, s.y + 200, { steps: 5 });
    await page.mouse.up();
    const ex1 = (await box(page, "#explorer")).width;
    check("drag widens the explorer by 80px", Math.abs(ex1 - ex0 - 80) <= 2, `${ex0} -> ${ex1}`);

    const a = await box(page, "#split-ai");
    await page.mouse.move(a.x + 2, a.y + 200);
    await page.mouse.down();
    await page.mouse.move(a.x - 2000, a.y + 200, { steps: 5 });
    await page.mouse.up();
    const ai = (await box(page, "#ai")).width;
    const nbw = (await box(page, "#notebook")).width;
    check("AI drag is clamped (≤640, notebook ≥360)", ai <= 640 && nbw >= 360, `ai=${ai} notebook=${nbw}`);

    await page.focus("#split-ai");
    await page.keyboard.press("ArrowRight");
    const ai2 = (await box(page, "#ai")).width;
    check("ArrowRight on the AI splitter narrows it by 16px", Math.abs(ai - ai2 - 16) <= 1, `${ai} -> ${ai2}`);

    await page.keyboard.press("Control+b");
    check("Ctrl+B hides the explorer", !(await page.locator("#explorer").isVisible()));
    await page.click('#ai .ai-hide');
    check("the AI pane's ◫ hides it", !(await page.locator("#ai").isVisible()));
    check("notebook takes the room", (await box(page, "#notebook")).width > 1300);

    await page.reload();
    await waitIDE(page);
    check("collapsed panes stay collapsed after reload",
      !(await page.locator("#explorer").isVisible()) && !(await page.locator("#ai").isVisible()));
    await page.keyboard.press("Control+b");
    await page.keyboard.press("Control+Alt+b");
    const ex2 = (await box(page, "#explorer")).width, ai3 = (await box(page, "#ai")).width;
    check("widths survive reload and collapse", Math.abs(ex2 - ex1) <= 1 && Math.abs(ai3 - ai2) <= 1, `explorer=${ex2} ai=${ai3}`);

    // tabs: add, dirty, close with confirm
    const r = await page.evaluate(() => {
      const t = window.qtlessIDE.shell.tabs;
      const first = t.list()[0];
      t.add({ id: "b", title: "bell.ipynb" });
      t.setDirty("b", true);
      const dirty = document.querySelector('.tab[data-id="b"]').classList.contains("dirty");
      window.confirm = () => false;
      const kept = !t.close("b");
      window.confirm = () => true;
      const closed = t.close("b");
      return { dirty, kept, closed, back: t.active() === first, n: t.list().length };
    });
    check("dirty tab asks before closing", r.dirty && r.kept && r.closed && r.back && r.n === 1, JSON.stringify(r));

    // tab commands: next/previous cycle (Ctrl+Shift+] / [), close others / saved / all; the tooltip is the path given
    // commands run on a microtask: yield after each
    const tc = await page.evaluate(async () => {
      const t = window.qtlessIDE.shell.tabs, run = async id => { window.qtlessIDE.commands.run(id); await new Promise(r => setTimeout(r)); };
      const first = t.list()[0];
      t.add({ id: "b", title: "bell.ipynb", tip: "study/bell.ipynb" });
      t.add({ id: "c", title: "c.ipynb" });
      const tip = document.querySelector('.tab[data-id="b"]').title;
      await run("tab.next"); const wrapped = t.active() === first;
      await run("tab.prev"); const back = t.active() === "c";
      return { tip, wrapped, back };
    });
    await page.keyboard.press("Control+Shift+BracketLeft");
    const byKey = await page.evaluate(() => window.qtlessIDE.shell.tabs.active() === "b");
    const tc2 = await page.evaluate(async () => {
      const t = window.qtlessIDE.shell.tabs, run = async id => { window.qtlessIDE.commands.run(id); await new Promise(r => setTimeout(r)); };
      t.activate("c");
      t.setDirty("b", true);
      window.confirm = () => false;
      await run("file.closeOthers"); const others = t.list().join();   // b is dirty and kept
      await run("file.closeSaved"); const saved = t.list().join();     // c is saved and goes
      window.confirm = () => true;
      await run("file.closeAll"); const all = t.list().length;
      return { others, saved, all };
    });
    check("tab.next wraps, tab.prev returns, Ctrl+Shift+[ goes to the previous tab", tc.wrapped && tc.back && byKey, JSON.stringify({ ...tc, byKey }));
    check("a tab's tooltip is the path it was given", tc.tip === "study/bell.ipynb", tc.tip);
    check("close others keeps a dirty tab that is not confirmed; close saved closes the clean ones; close all empties the row",
      tc2.others === "b,c" && tc2.saved === "b" && tc2.all === 0, JSON.stringify(tc2));

    // drag a tab onto another: it takes that tab's place; right-click: the tab's menu
    await page.evaluate(() => { const t = window.qtlessIDE.shell.tabs; for (const id of ["a", "b", "c"]) t.add({ id, title: `${id}.ipynb` }); });
    await page.dragAndDrop('.tab[data-id="c"]', '.tab[data-id="a"]');
    const order1 = await page.evaluate(() => window.qtlessIDE.shell.tabs.list().join());
    await page.dragAndDrop('.tab[data-id="c"]', '.tab[data-id="b"]');
    const order2 = await page.evaluate(() => window.qtlessIDE.shell.tabs.list().join());
    check("dragging a tab onto another puts it in that tab's place (either direction)", order1 === "c,a,b" && order2 === "a,b,c", `${order1} / ${order2}`);
    await page.click('.tab[data-id="b"]', { button: "right" });
    const tm = await page.evaluate(() => {
      const m = document.querySelector(".menu-pop[role=menu]");
      return { active: window.qtlessIDE.shell.tabs.active(), ids: m ? [...m.querySelectorAll(".menu-item")].map(e => e.dataset.command) : null,
        copyDisabled: m?.querySelector('[data-command="file.copyPath"]')?.getAttribute("aria-disabled") };
    });
    const TAB = ["file.close", "file.closeOthers", "file.closeRight", "file.closeSaved", "file.closeAll", "file.copyPath"];
    check("right-click activates the tab and opens its menu; Copy path is greyed for a tab without a file",
      tm.active === "b" && !!tm.ids && TAB.every(id => tm.ids.includes(id)) && tm.copyDisabled === "true", JSON.stringify(tm));
    await page.click('.menu-pop [data-command="file.closeRight"]');
    await page.waitForFunction(() => window.qtlessIDE.shell.tabs.list().length === 2);
    check("Close tabs to the right closes c and keeps b active", await page.evaluate(() => { const t = window.qtlessIDE.shell.tabs; return t.list().join() === "a,b" && t.active() === "b"; }));
    await context.close();
  }

  // 3. Narrow windows: rail-only explorer at 1000px, AI overlay at 800px; saved layout untouched.
  {
    const { context, page, errors } = await open(browser, { width: 1000, height: 700 });
    check("1000px: explorer hidden behind the rail", !(await page.locator("#explorer").isVisible()));
    await page.click('.rail-btn[data-view="files"]');
    const ex = await box(page, "#explorer"), nb = await box(page, "#notebook");
    check("1000px: rail opens the explorer over the notebook", await page.locator("#explorer").isVisible() && ex.x < nb.x + 10 && nb.x < 60 && nb.width > 500, `notebook=${nb.width}`);
    check("1000px: no page scroll", await noScroll(page));
    await page.screenshot({ path: `${OUT}/ide-shell-1000.png` });
    await page.setViewportSize({ width: 800, height: 700 });
    check("800px: AI pane hidden", !(await page.locator("#ai").isVisible()));
    await page.click('.tabrow .show-ai');
    const ai = await box(page, "#ai");
    check("800px: AI opens as an overlay", await page.locator("#ai").isVisible() && ai.x + ai.width <= 800.5 && (await box(page, "#notebook")).width > 700);
    check("800px: no page scroll", await noScroll(page));
    await page.screenshot({ path: `${OUT}/ide-shell-800.png` });
    const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("qtless.layout.v1") || "{}"));
    check("overlays leave the saved layout alone", saved.explorer !== false && saved.ai !== false, JSON.stringify(saved));
    check("narrow: no console errors", !errors.length, errors.join(" | "));
    await context.close();
  }

  // 4. Contrast of the chrome text in each theme.
  for (const scheme of ["light", "dark", "midnight"]) {
    const { context, page, errors } = await open(browser, { width: 1280, height: 800, scheme });
    const c = await page.evaluate(() => {
      const fg = s => getComputedStyle(document.querySelector(s)).color;
      const bg = s => getComputedStyle(document.querySelector(s)).backgroundColor;
      return [["menu", fg("#menus button"), bg("#menubar")], ["sub-bar", fg('.tb[data-dropdown]'), bg("#toolbar")],
              ["tab", fg(".tab[aria-selected=true]"), bg(".tab[aria-selected=true]")], ["pane head", fg(".pane-head"), bg("#explorer")],
              ["status", fg(".statusbar"), bg("#statusbar")], ["notebook", fg("#notebook"), bg(".center")]];
    });
    const low = c.filter(([, f, b]) => contrast(f, b) < 4.5).map(([n, f, b]) => `${n} ${contrast(f, b).toFixed(2)}`);
    check(`${scheme}: chrome text contrast ≥ 4.5`, !low.length, low.join(", "));
    check(`${scheme}: no console errors`, !errors.length, errors.join(" | "));
    await page.screenshot({ path: `${OUT}/ide-shell-${scheme}.png` });
    await context.close();
  }

  // 5. Three panes from right under the menu bar; the notebook's sub-bar under its tabs.
  {
    const { context, page, errors } = await open(browser, { width: 1440, height: 900 });
    const mb = await box(page, "#menubar"), ex = await box(page, "#explorer .pane-head"),
      row = await box(page, ".tabrow"), sub = await box(page, "#toolbar"), aiTop = await box(page, "#ai .chat-head");
    check("no toolbar row between the menu bar and the panes", Math.abs((await box(page, "#main")).y - (mb.y + mb.height)) < 1);
    check("explorer header, tab row and AI top row start together",
      [ex.y, row.y, aiTop.y].every(y => Math.abs(y - ex.y) < 1.5), `${ex.y} ${row.y} ${aiTop.y}`);
    check("explorer header and tab row are the same height", Math.abs(ex.height - row.height) < 1, `${ex.height} ${row.height}`);
    check("the explorer header has its ≡ toggle", await page.locator('#explorer .pane-head [data-run="view.explorer"]').isVisible());
    check("the notebook sub-bar is under the tabs, inside the notebook column",
      Math.abs(sub.y - (row.y + row.height)) < 1.5 && await page.$("section.center #toolbar") !== null, `${sub.y}`);
    const subIds = await page.$$eval("#toolbar [data-command]", els => els.map(e => e.dataset.command));
    check("the sub-bar holds Run, Run all, Stop and Ask, not the pane toggles",
      ["run.cell", "run.all", "run.stop", "ai.ask"].every(i => subIds.includes(i)) && !subIds.some(i => i.startsWith("view.")), subIds.join());
    check("method and budget are in the sub-bar", await page.$("#toolbar #method") !== null && await page.$("#toolbar #budget") !== null);
    const askX = (await box(page, '#toolbar [data-command="ai.ask"]')).x, budX = (await box(page, "#budget")).x;
    check("Ask is at the sub-bar's right end", askX > budX);
    check("no ✦ AI title bar", await page.$("#ai .pane-head") === null);
    check("the AI pane's ◫ is in its top row", await page.locator("#ai .ai-hide").isVisible() &&
      Math.abs((await box(page, "#ai .ai-hide")).y - aiTop.y) < 8);
    check("with both panes shown, the tab row has no pane toggles",
      !(await page.locator(".tabrow .show-explorer").isVisible()) && !(await page.locator(".tabrow .show-ai").isVisible()));
    await page.screenshot({ path: `${OUT}/ide-shell-rows.png` });

    // the sub-bar belongs to notebooks: not on the Search runs tab
    await page.locator("#menus [role=menuitem]", { hasText: /^AI$/ }).click();
    await page.locator("[role=menuitem]", { hasText: "Search runs…" }).click();
    await page.waitForSelector(".search-view:not([hidden])");
    check("no sub-bar on the Search runs tab", !(await page.locator("#toolbar").isVisible()));
    await page.click('.tab:not([data-id="search"])');
    check("the sub-bar is back on a notebook tab", await page.locator("#toolbar").isVisible());

    // hidden panes: their toggles move to the ends of the tab row
    await page.click('#explorer .pane-head [data-run="view.explorer"]');
    check("≡ in the explorer header hides it", !(await page.locator("#explorer").isVisible()));
    await page.click("#ai .ai-hide");
    check("◫ in the AI pane hides it", !(await page.locator("#ai").isVisible()));
    const se = await box(page, ".tabrow .show-explorer"), sa = await box(page, ".tabrow .show-ai"), tabs = await box(page, "#tabs");
    check("the tab row shows ≡ at its left end and ◫ at its right end", se && sa && se.x < tabs.x && sa.x >= tabs.x + tabs.width - 1,
      JSON.stringify([se?.x, tabs.x, sa?.x]));
    await page.click(".tabrow .show-explorer");
    await page.click(".tabrow .show-ai");
    check("they bring both panes back", await page.locator("#explorer").isVisible() && await page.locator("#ai").isVisible());
    check("rows: no console errors", !errors.length, errors.join(" | "));
    await context.close();
  }

  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
