// Lucide everywhere: each IDE control draws its vendored Lucide icon (svg.lc, 2px stroke) and no button draws
// its own; icon-only buttons keep their name (aria-label) and tooltip (title); the sub-bar's Run / Run all /
// Stop show no text; a dirty tab's close shows the dot, not the icon; screenshots in Midnight and light.
//   BASE=http://127.0.0.1:8012 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_icons_check.js
const { launch, waitServer, waitIDE, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";
const { check, results } = checker();

// the svg to look at → the Lucide icon it must be
const AREAS = {
  '.rail-btn[data-view="files"] svg': "files",
  '.rail-btn[data-view="runs"] svg': "flask-conical",
  '.rail-btn[data-view="tutorials"] svg': "book-open",
  ".pane-head .pane-toggle svg": "panel-left-close",
  ".show-explorer svg": "panel-left-open",
  ".show-ai svg": "panel-right-open",
  ".ai-hide svg": "panel-right-close",
  ".theme-toggle svg": "sun-moon",
  '.ex-row[data-path="icon-dir"] > svg': "folder-open",
  '.ex-row[data-path="icon-dir"] .ex-caret svg': "chevron-down",
  '.ex-row[data-path="icon-nb.ipynb"] > svg': "notebook",
  '.ex-row[data-path="icon-notes.txt"] > svg': "file",
  '.ex-row[data-path="icon-notes.txt"] [data-act="rename"] svg': "pencil",
  '.ex-row[data-path="icon-notes.txt"] [data-act="delete"] svg': "trash-2",
  '[data-act="refresh-files"] svg': "refresh-cw",
  '[data-act="newnb"] svg': "notebook-pen",
  '[data-act="newdir"] svg': "folder-plus",
  '[data-act="newfile"] svg': "file-text",
  '[data-act="upload"] svg': "upload",
  ".tab .tab-x svg": "x",
  '#tb-main [data-command="run.cell"] svg': "play",
  '#tb-main [data-command="run.all"] svg': "fast-forward",
  '#tb-main [data-command="run.stop"] svg': "square",
  '#tb-main [data-dropdown="Cell"] svg.lc:first-child': "plus",
  '#tb-main [data-dropdown="Cell"] .tb-caret svg': "chevron-down",
  '#findbar [data-act="prev"] svg': "chevron-up",
  '#findbar [data-act="next"] svg': "chevron-down",
  '#findbar [data-act="close"] svg': "x",
  '#findbar [data-act="replace"] svg': "replace",
  '#findbar [data-act="replaceAll"] svg': "replace-all",
  "#findbar .find-opt:has(.find-case) svg": "case-sensitive",
  "#findbar .find-opt:has(.find-re) svg": "regex",
  "#new-chat svg": "plus",
  "#attach svg": "paperclip",
  "#send svg.i-send": "arrow-up",
  "#send svg.i-stop": "square",
  "#latest svg": "arrow-down",
};

// which areas draw the wrong icon (or none): compare each svg with icon(name) parsed the same way
const wrongIcons = (page, areas) => page.evaluate(async areas => {
  const { icon } = await import("/ide/icons.js");
  const ref = name => { const t = document.createElement("template"); t.innerHTML = icon(name); return t.content.firstElementChild.innerHTML; };
  const bad = [];
  for (const [sel, name] of Object.entries(areas)) {
    const svg = document.querySelector(sel);
    if (!svg) bad.push(`${sel}: missing`);
    else if (!svg.classList.contains("lc") || !svg.innerHTML || svg.innerHTML !== ref(name)) bad.push(`${sel}: not ${name}`);
  }
  return bad;
}, areas);

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await waitServer(BASE);
  // a folder, a notebook and a text file for the explorer's icons
  await page.goto(`${BASE}/ide`);
  await waitIDE(page);
  await page.evaluate(async () => {
    const post = (p, b) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
    await post("/api/fs/mkdir", { path: "icon-dir" });
    await post("/api/fs/write", { path: "icon-nb.ipynb", text: '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}' });
    await post("/api/fs/write", { path: "icon-notes.txt", text: "notes" });
  });
  await page.reload();
  await waitIDE(page);
  if (await page.isHidden("#toolbar")) await page.keyboard.press("Alt+N");  // a notebook, for the sub-bar
  await page.click('[data-act="refresh-files"]');
  await page.click('.ex-row[data-path="icon-dir"]');
  await page.waitForSelector('.ex-row[data-path="icon-dir"][aria-expanded="true"]');
  await page.click(".nb-cell");
  await page.keyboard.press("Control+f");
  await page.waitForSelector("#findbar:not([hidden])");

  const bad = await wrongIcons(page, AREAS);
  check("every control draws its Lucide icon", !bad.length, bad.join(" | "));

  const own = await page.$$eval("button svg:not(.lc)", s => s.map(x => x.closest("button").outerHTML.slice(0, 80)));
  check("no button draws its own svg", !own.length, own.join(" | "));
  // a 24-unit icon drawn small thins its stroke: at 8-10px a 2-unit stroke is under a pixel, so small ones stroke wider
  const strokes = await page.$$eval("svg.lc:not(.i-stop)", s => s.filter(x => x.getClientRects().length).map(x => {
    const w = x.getBoundingClientRect().width;
    return { at: `${x.closest("button, label, span, div").className} ${w.toFixed(0)}px`, w, px: parseFloat(getComputedStyle(x).strokeWidth) * w / 24 };
  }));
  const faint = strokes.filter(x => x.px < 0.99 || x.px > 1.5).map(x => `${x.at} ${x.px.toFixed(2)}`);
  check("every shown icon's stroke renders 1-1.5px", !faint.length, faint.join(" | "));
  check("small icons (10px or less) are among them", strokes.some(x => x.w <= 10.5), strokes.map(x => x.at).join(", "));

  const squashed = await page.$$eval("button svg.lc, .find-opt svg.lc", s => s.filter(x => x.getClientRects().length)
    .map(x => [x, x.getBoundingClientRect()]).filter(([, r]) => Math.abs(r.width - r.height) > 0.5)
    .map(([x, r]) => `${x.closest("button, label").className} ${r.width.toFixed(1)}x${r.height.toFixed(1)}`));
  check("every shown icon is square, not squeezed", !squashed.length, squashed.join(" | "));

  const nameless = await page.$$eval("button", bs => bs.filter(b => b.offsetParent && !b.innerText.trim())
    .filter(b => !b.getAttribute("aria-label") || !b.title).map(b => b.outerHTML.slice(0, 100)));
  check("every icon-only button has aria-label and title", !nameless.length, nameless.join(" | "));

  const runs = await page.$$eval('#tb-main [data-command^="run."]', bs => bs.map(b => ({ id: b.dataset.command, text: b.innerText.trim(), title: b.title, label: b.getAttribute("aria-label"), disabled: b.disabled })));
  check("Run, Run all and Stop are icon-only", runs.length === 3 && runs.every(r => !r.text), JSON.stringify(runs));
  check("they keep their tooltip, with the key when enabled",
    runs.every(r => r.title.startsWith(r.label) && (r.disabled || /\(.+\)$/.test(r.title))), JSON.stringify(runs));
  const plus = await page.$eval('#tb-main [data-dropdown="Cell"]', b => ({ text: b.innerText.trim(), label: b.getAttribute("aria-label") }));
  check("+ Cell is compact and named", !plus.text && !!plus.label, JSON.stringify(plus));

  const send = await page.$$eval("#send svg", s => s.map(x => x.getAttribute("class")));
  check("Send keeps its send and stop classes", send.includes("lc i-send") && send.includes("lc i-stop"), send.join(", "));

  // a dirty tab shows the dot, not the icon, until hover (the dirty class is what the CSS keys on)
  const dirty = await page.$eval('.tab[aria-selected="true"]', t => {
    t.classList.add("dirty");
    const shown = getComputedStyle(t.querySelector(".tab-x span")).display;
    t.classList.remove("dirty");
    return { shown, svgInSpan: !!t.querySelector(".tab-x span > svg.lc") };
  });
  check("a dirty tab's close hides the icon behind the dot", dirty.shown === "none" && dirty.svgInSpan, JSON.stringify(dirty));

  // a submenu row's arrow, and a dialog's close
  await page.click('.menubar button:has-text("Edit")');
  const arrow = await wrongIcons(page, { ".menu-pop .mi-arrow svg": "chevron-right" });
  check("a submenu row shows a chevron", !arrow.length, arrow.join(" | "));
  await page.keyboard.press("Escape");
  await page.click('.menubar button:has-text("Help")');
  await page.click('.menu-pop [data-command="help.shortcuts"]');
  const close = await wrongIcons(page, { ".pane-x svg": "x" });
  check("a dialog's close is the x icon", !close.length, close.join(" | "));
  await page.keyboard.press("Escape");

  await page.screenshot({ path: `${OUT}/ide-icons-midnight.png` });
  await page.evaluate(() => window.qtlessTheme.set("light"));
  const moon = await wrongIcons(page, { ".theme-toggle svg": "sun-moon" });
  check("the theme button keeps its icon in light", !moon.length, moon.join(" | "));
  await page.screenshot({ path: `${OUT}/ide-icons-light.png` });

  const caret = await page.evaluate(() => {
    const sum = document.querySelector(".ex-sec > summary");
    const st = getComputedStyle(sum, "::before");
    return { content: st.content, mask: st.webkitMaskImage || st.maskImage, w: st.width };
  });
  check("an explorer section's caret is a masked chevron", caret.content === '""' && /svg/.test(caret.mask) && parseFloat(caret.w) > 0, JSON.stringify(caret));
  const maskPx = caret.mask.match(/stroke-width='([\d.]+)'/)?.[1] * parseFloat(caret.w) / 24;
  check("the 10px masked caret's stroke renders 1-1.5px", maskPx >= 0.99 && maskPx <= 1.5, String(maskPx));

  check("no console errors", !errors.length, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();
