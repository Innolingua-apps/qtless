// Menus, toolbar, palette and keys all come from one command registry. Every menu
// item is in the palette and the reverse; every key in the shortcuts list fires its command;
// menus and the palette work from the keyboard; disabled commands show their reason.
//   BASE=http://127.0.0.1:8014 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots \
//   node bench/ide_commands_check.js
const { launch, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();

// "Mod+Shift+P" -> Playwright's "Control+Shift+P" (Linux)
const pwKey = k => k.split("+").map(p => ({ Mod: "Control", Ctrl: "Control" }[p] || p)).join("+");

// A stand-in notebook: every method records its call, so a key can be traced to its command.
const STUB = `(() => {
  const calls = [];
  const nb = { calls, cell: { runnable: true }, running: true, canUndo: true, canRedo: true, multi: true, sel: 0 };
  for (const m of ["insert", "move", "remove", "cut", "copy", "paste", "duplicate", "setKind", "clearOutput", "merge", "split", "select", "extend", "selectAll",
                   "selectAt", "edit", "leaveEditor", "run", "runAll", "runAbove", "stop", "plan", "save", "saveAs", "revert", "undo", "redo", "toggleLines", "toggleLinesAll", "foldOutput", "foldAll", "clearAllOutputs"])
    nb[m] = (...a) => calls.push([m, ...a]);
  window.stub = nb;
  window.qtlessIDE.notebook = nb;
  window.qtlessIDE.commands.changed();
})()`;

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.commands);

  // 1. menus <-> palette <-> registry: walk the tree, submenus included
  const MENUS = ["File", "Edit", "View", "Cell", "Run", "AI", "Help"];
  const menuIds = [], rows = {}, noIcon = [];
  const tree = await page.evaluate(async MENUS => {
    const { menuItems } = await import(new URL("ide/menus.js", location.href));
    const reg = window.qtlessIDE.commands;
    const walk = items => items.filter(Boolean).map(n => n.items ? { sub: n.sub, icon: n.icon, kids: walk(n.items) } : { id: n.id, icon: n.icon, radio: !!n.checked });
    return Object.fromEntries(MENUS.map(m => [m, walk(menuItems(reg, m))]));
  }, MENUS);
  const ICONS = await page.evaluate(async () => Object.keys((await import(new URL("ide/icons.js", location.href))).ICONS));
  const flat = (ns, path) => ns.flatMap(n => n.kids ? [{ ...n, path: `${path}/${n.sub}` }, ...flat(n.kids, `${path}/${n.sub}`)] : [{ ...n, path: `${path}/${n.id}` }]);
  for (const m of MENUS) {
    rows[m] = tree[m].length;
    for (const n of flat(tree[m], m)) { if (n.id) menuIds.push(n.id); if (!n.radio && !ICONS.includes(n.icon)) noIcon.push(n.path); }
  }
  // a radio row (a theme) draws a check when it is the current one and an empty slot otherwise
  check("every menu row at every level names a vendored icon", !noIcon.length, noIcon.join(","));
  const LIMIT = { File: 10, Edit: 7, View: 6, Cell: 10, Run: 8, AI: 7, Help: 3 };
  check("each top-level menu has its planned row count (at most 10)", MENUS.every(m => rows[m] === LIMIT[m]), JSON.stringify(rows));
  // the DOM: every rendered row has a drawn icon; an enabled submenu opens on hover and its rows do too
  const domNoIcon = [];
  for (const m of MENUS) {
    await page.click(`.menu-title[data-menu="${m}"]`);
    domNoIcon.push(...await page.$$eval(`.menu-pop[data-menu="${m}"] .menu-item`, els => els.filter(e => e.getAttribute("aria-checked") !== "false" && !e.querySelector(".mi-icon svg > *")).map(e => e.dataset.command || e.dataset.sub)));
    for (const s of await page.$$eval(`.menu-pop[data-menu="${m}"] .mi-sub:not([aria-disabled])`, els => els.map(e => e.dataset.sub))) {
      await page.hover(`.menu-pop[data-menu="${m}"] .mi-sub[data-sub="${s}"]`);
      await page.waitForSelector(`.menu-pop[data-sub="${s}"]`, { timeout: 2000 });
      domNoIcon.push(...await page.$$eval(`.menu-pop[data-sub="${s}"] .menu-item`, els => els.filter(e => e.getAttribute("aria-checked") !== "false" && !e.querySelector(".mi-icon svg > *")).map(e => e.dataset.command)));
    }
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
  }
  check("every rendered menu row, submenus included, draws an icon", !domNoIcon.length, domNoIcon.join(","));
  await page.keyboard.press("Control+Shift+P");
  await page.waitForSelector(".cmd-palette .pal-item");
  const palIds = await page.$$eval(".pal-item", els => els.map(e => e.dataset.command));
  await page.keyboard.press("Escape");
  const regIds = await page.evaluate(() => window.qtlessIDE.commands.list().map(c => c.id));
  const diff = (a, b) => a.filter(x => !b.includes(x));
  check("every menu item is in the palette", !diff(menuIds, palIds).length, diff(menuIds, palIds).join(","));
  check("every palette command is in a menu", !diff(palIds, menuIds).length, diff(palIds, menuIds).join(","));
  check("palette lists the whole registry", palIds.length === regIds.length && !diff(regIds, palIds).length, `${palIds.length}/${regIds.length}`);
  const tbIds = await page.$$eval("#toolbar [data-command]", els => els.map(e => e.dataset.command));
  check("toolbar buttons are registry commands", tbIds.length >= 4 && !diff(tbIds, regIds).length, tbIds.join(","));

  // 2. disabled commands show why (Stop, while nothing runs)
  const run = await page.$eval('#toolbar [data-command="run.stop"]', b => ({ disabled: b.disabled, title: b.title }));
  check("Stop is disabled with a reason while nothing runs", run.disabled && /^Stop: \S/.test(run.title), run.title);
  await page.click('.menu-title[data-menu="Run"]');
  const before = await page.$eval(".menu-pop", p => p.offsetHeight);
  await page.hover('.menu-pop .menu-item[data-command="run.stop"]');
  const why = await page.$eval('.menu-pop .menu-item[data-command="run.stop"]', el => ({ dis: el.getAttribute("aria-disabled"), title: el.title,
    desc: el.getAttribute("aria-description"), lines: el.children.length, h: el.closest(".menu-pop").offsetHeight }));
  await page.screenshot({ path: `${OUT}/ide-menu-run.png` });
  await page.keyboard.press("Escape");
  check("a disabled menu item gives its reason in its tooltip", why.dis === "true" && /\S/.test(why.title) && why.desc === why.title, JSON.stringify(why));
  check("hovering a disabled item keeps the menu's height", why.h === before && why.lines === 3, `${before} -> ${JSON.stringify(why)}`);

  // 3. menu bar from the keyboard
  await page.focus('.menu-title[data-menu="File"]');
  await page.keyboard.press("ArrowDown");
  const first = await page.evaluate(() => document.activeElement.dataset.command);
  await page.keyboard.press("ArrowRight");
  const editOpen = await page.$('.menu-pop[data-menu="Edit"]');
  await page.keyboard.press("Escape");
  const back = await page.evaluate(() => ({ focus: document.activeElement.dataset.menu, open: !!document.querySelector(".menu-pop") }));
  check("ArrowDown opens File on its first item", first === "file.new", first);
  check("ArrowRight moves to Edit; Esc closes and refocuses the title", !!editOpen && back.focus === "Edit" && !back.open, JSON.stringify(back));
  // hover switches menus while one is open; clicking outside closes
  await page.click('.menu-title[data-menu="File"]');
  await page.hover('.menu-title[data-menu="View"]');
  const switched = await page.$('.menu-pop[data-menu="View"]');
  await page.mouse.click(700, 500);
  check("hover switches the open menu; a click outside closes it", !!switched && !(await page.$(".menu-pop")));

  // 3b. submenus: keyboard, mouse, Esc, disabled, window edge, row height, screenshots
  const st = () => page.evaluate(() => ({ focus: document.activeElement.dataset.command || document.activeElement.dataset.sub || document.activeElement.dataset.menu,
    subs: [...document.querySelectorAll(".menu-pop[data-sub]")].map(p => p.dataset.sub), open: document.querySelectorAll(".menu-pop").length }));
  await page.focus('.menu-title[data-menu="File"]');
  await page.keyboard.press("ArrowDown");   // file.new
  await page.keyboard.press("ArrowDown");   // New ▸
  await page.keyboard.press("ArrowRight");
  const kIn = await st();
  await page.keyboard.press("ArrowLeft");
  const kLeft = await st();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Escape");
  const kEsc = await st();
  await page.keyboard.press("Escape");
  const kEsc2 = await st();
  check("→ opens a submenu on its first item; ← closes it back to its row",
    kIn.subs.join() === "New" && kIn.focus === "file.newInWorkspace" && !kLeft.subs.length && kLeft.focus === "New", JSON.stringify([kIn, kLeft]));
  check("Esc closes only the submenu, a second Esc the menu", !kEsc.subs.length && kEsc.focus === "New" && kEsc.open === 1 && kEsc2.open === 0,
    JSON.stringify([kEsc, kEsc2]));
  // Enter on a child runs it and closes the chain; then the mouse: hover opens, click runs
  const exA = await page.evaluate(() => window.qtlessIDE.shell.panes.isOpen("explorer"));
  await page.focus('.menu-title[data-menu="View"]');
  await page.keyboard.press("ArrowDown");   // Command palette…
  await page.keyboard.press("ArrowDown");   // Panes ▸
  await page.keyboard.press("ArrowRight");  // Explorer
  await page.keyboard.press("Enter");
  const exB = await page.evaluate(() => ({ ex: window.qtlessIDE.shell.panes.isOpen("explorer"), open: document.querySelectorAll(".menu-pop").length }));
  check("Enter in a submenu runs the command and closes the whole chain", exB.ex !== exA && exB.open === 0, JSON.stringify(exB));
  await page.click('.menu-title[data-menu="View"]');
  await page.hover('.menu-pop[data-menu="View"] .mi-sub[data-sub="Panes"]');
  const hovered = await page.waitForSelector('.menu-pop[data-sub="Panes"]', { timeout: 1000 }).then(() => true, () => false);
  await page.click('.menu-pop[data-sub="Panes"] [data-command="view.explorer"]');
  const exC = await page.evaluate(() => ({ ex: window.qtlessIDE.shell.panes.isOpen("explorer"), open: document.querySelectorAll(".menu-pop").length }));
  check("hovering a submenu row opens it; a click on a child runs it and closes the chain", hovered && exC.ex === exA && exC.open === 0, JSON.stringify(exC));
  // the pointer crosses a sibling submenu row into the open child, then comes back to that row: it opens there
  await page.click('.menu-title[data-menu="View"]');
  await page.hover('.menu-pop[data-menu="View"] .mi-sub[data-sub="Panes"]');
  await page.waitForSelector('.menu-pop[data-sub="Panes"]');
  // a diagonal pointer path from Panes across the sibling rows, out through Line numbers into the child,
  // then straight back onto Line numbers
  const box = sel => page.locator(sel).first().boundingBox();
  const ln = await box('.menu-pop[data-menu="View"] .mi-sub[data-sub="Line numbers"]');
  const kid = await box('.menu-pop[data-sub="Panes"]');
  const ly = ln.y + ln.height / 2, rim = ln.x + ln.width - 6;
  await page.mouse.move(rim, ly, { steps: 10 });
  await page.mouse.move(kid.x + 40, ly, { steps: 6 });
  await page.mouse.move(rim - 30, ly, { steps: 6 });
  const backOpen = await page.waitForSelector('.menu-pop[data-sub="Line numbers"]', { timeout: 1000 }).then(() => true, () => false);
  const backFocus = await page.evaluate(() => document.activeElement.dataset.sub);
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  check("coming back to a row crossed on the way into a child focuses it and opens its submenu", backOpen && backFocus === "Line numbers", `${backOpen} ${backFocus}`);
  // a child menu is labelled by its row and the row controls it; → on a plain row in a child moves to the next menu
  await page.click('.menu-title[data-menu="View"]');
  await page.click('.menu-pop[data-menu="View"] .mi-sub[data-sub="Panes"]');
  await page.waitForSelector('.menu-pop[data-sub="Panes"]');
  const aria = await page.evaluate(() => {
    const row = document.querySelector('.mi-sub[data-sub="Panes"]'), c = document.querySelector('.menu-pop[data-sub="Panes"]');
    return { labelled: !!row.id && c.getAttribute("aria-labelledby") === row.id, controls: !!c.id && row.getAttribute("aria-controls") === c.id };
  });
  check("a child menu is labelled by its row, which controls it", aria.labelled && aria.controls, JSON.stringify(aria));
  await page.keyboard.press("ArrowRight");  // focus into the child
  await page.waitForFunction(() => document.activeElement?.closest('.menu-pop[data-sub="Panes"]'));
  await page.keyboard.press("ArrowRight");  // a plain row: the next menu
  const next = await page.waitForSelector('.menu-pop[data-menu="Cell"]', { timeout: 1000 }).then(() => true, () => false);
  const leftOver = await page.$('.menu-pop[data-sub="Panes"]');
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  check("→ on a plain row in a child opens the next menu", next && !leftOver, `${next} ${!!leftOver}`);
  // Refresh needs no selection: it sits with the explorer's pane commands
  const refresh = await page.evaluate(() => { const c = window.qtlessIDE.commands.get("explorer.refresh"); return { menu: c.menu, sub: c.sub, label: c.label }; });
  check("Refresh explorer sits under View › Panes", refresh.menu === "View" && refresh.sub === "Panes" && refresh.label === "Refresh explorer", JSON.stringify(refresh));
  // the sub-bar's Ask keeps its text-only look (the menu icon is not drawn there)
  const askIcon = await page.$('#toolbar [data-command="ai.ask"] svg');
  check("the toolbar's Ask button draws no icon beside its ✦", !askIcon);
  // a submenu with nothing enabled is disabled with a reason and does not open (whichever one applies now)
  let dsub = null;
  for (const m of ["File", "Edit", "View", "Cell"]) {
    await page.click(`.menu-title[data-menu="${m}"]`);
    const row = await page.$(`.menu-pop[data-menu="${m}"] .mi-sub[aria-disabled="true"]`);
    if (row) {
      const sub = await row.evaluate(e => e.dataset.sub);
      dsub = { menu: m, sub, title: await row.evaluate(e => e.title) };
      await row.click({ force: true });
      await page.waitForTimeout(250);
      dsub.opened = !!(await page.$(`.menu-pop[data-sub="${sub}"]`));
    }
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
    if (dsub) break;
  }
  check("an all-disabled submenu shows disabled with 'Nothing here applies now' and does not open",
    !!dsub && dsub.title === "Nothing here applies now" && !dsub.opened, JSON.stringify(dsub));
  // the window's right edge: a child that would cross it stays inside
  const vp = page.viewportSize();
  await page.setViewportSize({ width: 560, height: vp.height });
  await page.click('.menu-title[data-menu="View"]');
  await page.hover('.menu-pop[data-menu="View"] .mi-sub[data-sub="Panes"]');
  await page.waitForSelector('.menu-pop[data-sub="Panes"]');
  const edge = await page.evaluate(() => {
    const row = document.querySelector('.mi-sub[data-sub="Panes"]').getBoundingClientRect();
    const c = document.querySelector('.menu-pop[data-sub="Panes"]').getBoundingClientRect();
    return { wouldCross: row.right + c.width > innerWidth, left: c.left, right: c.right, w: innerWidth };
  });
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  await page.setViewportSize(vp);
  check("a submenu near the right edge flips or clamps inside the window", edge.wouldCross && edge.left >= 0 && edge.right <= edge.w, JSON.stringify(edge));
  // neither side fits: the child pins to the window's right edge rather than over the parent's start
  await page.setViewportSize({ width: 420, height: vp.height });
  await page.click('.menu-title[data-menu="View"]');
  await page.hover('.menu-pop[data-menu="View"] .mi-sub[data-sub="Panes"]');
  await page.waitForSelector('.menu-pop[data-sub="Panes"]');
  const pin = await page.evaluate(() => {
    const row = document.querySelector('.mi-sub[data-sub="Panes"]').getBoundingClientRect();
    const c = document.querySelector('.menu-pop[data-sub="Panes"]').getBoundingClientRect();
    return { right: row.right + c.width > innerWidth - 4, left: row.left - c.width < 4, cRight: c.right, w: innerWidth };
  });
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  await page.setViewportSize(vp);
  check("when neither side fits, a child pins to the right edge", pin.right && pin.left && Math.abs(pin.cRight - (pin.w - 4)) < 1, JSON.stringify(pin));
  // fixed row height: rows with and without keys, and submenu rows, are the same height
  await page.click('.menu-title[data-menu="File"]');
  const hs = await page.$$eval('.menu-pop[data-menu="File"] .menu-item', els => [...new Set(els.map(e => e.offsetHeight))]);
  await page.keyboard.press("Escape");
  check("every menu row has one fixed height", hs.length === 1, hs.join(","));
  // screenshots: File, a Cell submenu, each theme
  const theme0 = await page.evaluate(() => document.documentElement.dataset.theme);
  for (const theme of ["midnight", "dark", "light"]) {
    await page.evaluate(t => { if (document.documentElement.dataset.theme !== t) window.qtlessTheme.set(t); }, theme);
    await page.click('.menu-title[data-menu="File"]');
    await page.screenshot({ path: `${OUT}/ide-menu-file-${theme}.png` });
    await page.hover('.menu-title[data-menu="Cell"]');
    await page.hover('.menu-pop[data-menu="Cell"] .mi-sub[data-sub="Insert below"]');
    await page.waitForSelector('.menu-pop[data-sub="Insert below"]');
    await page.screenshot({ path: `${OUT}/ide-menu-cell-sub-${theme}.png` });
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  }
  await page.evaluate(t => { if (document.documentElement.dataset.theme !== t) window.qtlessTheme.set(t); }, theme0);

  // 4. palette: fuzzy filter, Enter runs, disabled cannot run
  const ex0 = await page.evaluate(() => window.qtlessIDE.shell.panes.isOpen("explorer"));
  await page.keyboard.press("Control+Shift+P");
  await page.keyboard.type("panes expl");
  const top = await page.$eval(".pal-item[aria-selected=true]", el => el.dataset.command);
  await page.screenshot({ path: `${OUT}/ide-palette.png` });
  await page.keyboard.press("Enter");
  const ex1 = await page.evaluate(() => window.qtlessIDE.shell.panes.isOpen("explorer"));
  check("palette fuzzy-matches 'panes expl' to View › Panes › Explorer and runs it", top === "view.explorer" && ex0 !== ex1, top);
  await page.keyboard.press("Control+Shift+P");
  await page.keyboard.type("export html");
  const xh = await page.$eval(".pal-item[aria-selected=true]", el => ({ id: el.dataset.command,
    text: el.querySelector(".pal-label").textContent, icon: !!el.querySelector(".pal-icon svg > *") }));
  await page.keyboard.press("Escape");
  check("palette shows the path and an icon; 'export html' finds File › Export › HTML",
    xh.id === "file.exportHtml" && xh.text === "File › Export › HTML" && xh.icon, JSON.stringify(xh));
  await page.keyboard.press("Control+Shift+P");
  await page.keyboard.type("explain output");
  const dis = await page.$eval(".pal-item", el => ({ id: el.dataset.command, dis: el.getAttribute("aria-disabled"), why: el.querySelector(".pal-why")?.textContent }));
  await page.keyboard.press("Enter");
  const stillOpen = !!(await page.$(".cmd-palette"));
  await page.keyboard.press("Escape");
  check("disabled palette entries show a reason and do not run", dis.id === "ai.explain" && dis.dis === "true" && !!dis.why && stillOpen, JSON.stringify(dis));
  await page.evaluate(() => window.qtlessIDE.shell.panes.setOpen("explorer", true));

  // 5. every key in the shortcuts list fires its command (with a stand-in notebook)
  await page.click('.menu-title[data-menu="Help"]');
  await page.click('.menu-item[data-command="help.shortcuts"]');
  await page.waitForSelector(".ide-shortcuts");
  const listed = await page.$$eval(".ide-shortcuts tr", rows => rows.flatMap(r => [...r.querySelectorAll("kbd")].map(k => [r.dataset.command, k.dataset.key])));
  await page.screenshot({ path: `${OUT}/ide-shortcuts.png` });
  await page.keyboard.press("Escape");
  await page.evaluate(STUB);
  await page.evaluate(() => { window.fired = []; window.qtlessIDE.commands.onDispatch(d => window.fired.push(d)); });
  const modes = await page.evaluate(() => Object.fromEntries(window.qtlessIDE.commands.list().map(c => [c.id, c.mode])));
  const bad = [];
  let tested = 0;
  for (const [id, key] of listed) {
    if (modes[id] === "native") continue;
    // start from a clean state: no modal, focus on the page or in an editor for editor keys
    await page.evaluate(m => {
      document.querySelectorAll(".ide-modal-back, .menu-pop").forEach(e => e.remove());
      document.getElementById("scratch")?.remove();
      if (m === "editor") {
        const t = document.createElement("textarea"); t.id = "scratch"; document.body.append(t); t.focus();
      } else document.activeElement?.blur();
      window.fired.length = 0;
      window.qtlessIDE.notebook = window.stub;  // New notebook and Close tab swap the active notebook
      window.qtlessIDE.commands.changed();
    }, modes[id]);
    for (const part of key.split(" ")) await page.keyboard.press(pwKey(part));
    // a command that is disabled on purpose (no workspace, no AI yet) must still be the one hit
    const fired = await page.evaluate(i => window.fired.map(f => ({ ...f, enabled: window.qtlessIDE.commands.state(i).enabled })), id);
    tested++;
    if (!(fired.length === 1 && fired[0].id === id && (fired[0].ran || !fired[0].enabled))) bad.push(`${key}->${id} got ${JSON.stringify(fired)}`);
  }
  await page.evaluate(() => document.querySelectorAll(".ide-modal-back").forEach(e => e.remove()));
  check(`every listed key fires its command (${tested} keys)`, tested >= 20 && !bad.length, bad.join(" | "));
  const calls = await page.evaluate(() => window.stub.calls.map(c => c[0]));
  check("notebook keys reached the notebook", ["insert", "remove", "run", "runAll", "stop", "select", "setKind", "edit", "leaveEditor"].every(m => calls.includes(m)), [...new Set(calls)].join(","));

  // command-mode keys stay out of editors; global keys still work there
  const inEditor = await page.evaluate(() => {
    const t = document.createElement("textarea"); t.id = "scratch2"; document.body.append(t); t.focus();
    window.fired.length = 0; return true;
  });
  await page.keyboard.press("b");
  await page.keyboard.press("Control+Enter");
  const typed = await page.evaluate(() => ({ value: document.getElementById("scratch2").value, fired: window.fired.map(f => f.id) }));
  check("command-mode keys type into editors; Mod+Enter still runs", inEditor && typed.value.startsWith("b") && typed.fired.join() === "run.cell", JSON.stringify(typed));
  await page.evaluate(() => document.getElementById("scratch2").remove());

  // no key bound twice in the same mode
  const dupes = await page.evaluate(() => {
    const seen = {}, out = [];
    for (const c of window.qtlessIDE.commands.list()) for (const k of c.keys) {
      const slot = `${c.mode}:${k}`;
      if (seen[slot]) out.push(`${k} ${seen[slot]}/${c.id}`); else seen[slot] = c.id;
    }
    return out;
  });
  check("no key is bound twice in one mode", !dupes.length, dupes.join(", "));
  check("no console errors", !errors.length, errors.join(" | "));
  await page.close();

  // 6. readable menus and palette in each theme
  for (const scheme of ["light", "dark", "midnight"]) {
    const p = await browser.newPage({ viewport: { width: 1280, height: 800 }, colorScheme: scheme === "light" ? "light" : "dark" });
    await p.addInitScript(t => { try { localStorage.setItem("qtless.theme", t); } catch {} }, scheme);  // the stored theme, not the OS scheme
    await p.goto(`${BASE}/ide`);
    await p.waitForFunction(() => window.qtlessIDE?.commands);
    await p.click('.menu-title[data-menu="View"]');
    const m = await p.evaluate(() => {
      const pop = document.querySelector(".menu-pop"), bg = getComputedStyle(pop).backgroundColor;
      const en = document.querySelector('.menu-item:not([aria-disabled]) .mi-label');
      return { bg, fg: getComputedStyle(en).color, keys: getComputedStyle(document.querySelector(".mi-keys")).color };
    });
    await p.keyboard.press("Escape");
    await p.keyboard.press("Control+Shift+P");
    const q = await p.evaluate(() => {
      const box = document.querySelector(".cmd-palette"), bg = getComputedStyle(box).backgroundColor;
      const dis = document.querySelector('.pal-item[aria-disabled="true"]');
      return { bg, fg: getComputedStyle(document.querySelector(".pal-item")).color, dis: getComputedStyle(dis).color };
    });
    await p.screenshot({ path: `${OUT}/ide-palette-${scheme}.png` });
    const low = [["menu item", m.fg, m.bg, 4.5], ["menu keys", m.keys, m.bg, 4.5], ["palette item", q.fg, q.bg, 4.5], ["disabled entry", q.dis, q.bg, 3]]
      .filter(([, f, b, min]) => contrast(f, b) < min).map(([n, f, b]) => `${n} ${contrast(f, b).toFixed(2)}`);
    check(`${scheme}: menu and palette contrast`, !low.length, low.join(", "));
    await p.close();
  }

  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
})();
