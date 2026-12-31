// Screenshots of every chat surface in light and dark, from the chat seeded by
// bench/chat_demo_seed.py: steps and cards opened, data views shown, the project panel, a menu.
// Reports console errors and any colour that is too close to
// its background (text against the nearest opaque background, contrast below 3).
//   QTLESS_HOME=/tmp/demo .venv/bin/python bench/chat_demo_seed.py   # -> CHAT id
//   QTLESS_HOME=/tmp/demo .venv/bin/python -m qtless.server --port 8790 &
//   CHAT=<id> PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/chat_dark_check.js
// needs: seed=chat_demo_seed
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8790";
const chat = process.env.CHAT;

// the lowest-contrast text on the page, against the first ancestor with an opaque background
const contrast = () => {
  const rgb = (s) => (s.match(/[\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => {
    const f = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const bg = (e) => {
    for (; e; e = e.parentElement) {
      const c = rgb(getComputedStyle(e).backgroundColor);
      if (c.length === 3 || c[3] === 1) return c.slice(0, 3);
    }
    return rgb(getComputedStyle(document.body).backgroundColor).slice(0, 3);
  };
  const bad = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode());) {
    const e = n.parentElement;
    if (!n.textContent.trim() || !e.offsetParent || e.closest("svg, .katex-mathml")) continue;
    const st = getComputedStyle(e);
    if (st.visibility === "hidden" || +st.opacity === 0) continue;
    const a = lum(rgb(st.color)), b = lum(bg(e));
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 3) bad.push(`${ratio.toFixed(2)} ${e.tagName.toLowerCase()}.${e.className} "${n.textContent.trim().slice(0, 30)}"`);
  }
  return [...new Set(bad)].slice(0, 25);
};

(async () => {
  const browser = await launch();
  const errors = [];
  for (const scheme of ["light", "dark", "midnight"]) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1000 }, colorScheme: scheme === "light" ? "light" : "dark" });
    await page.addInitScript(t => { try { localStorage.setItem("qtless.theme", t); } catch {} }, scheme);  // the stored theme, not the OS scheme
    page.setDefaultTimeout(IDE_TIMEOUT);  // a loaded run (all checks at once) can take over 30 s to render
    watchErrors(page, errors);
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    await page.goto(`${base}/#chat=${chat}`);
    await page.waitForSelector(".msg.ai .code");
    await page.click(".steps-head");
    for (const h of await page.$$(".card-head")) await h.click();
    for (const b of await page.$$(".card .linkish")) { await b.click(); }
    await page.waitForSelector(".views canvas");
    await page.waitForSelector(".views .plot");
    await page.click("#side summary");
    await page.waitForSelector("#chat-summary h3");
    await page.click("#sidebar-toggle");
    await page.hover(".chat-item");
    await page.click(".chat-item .chat-more");
    await page.waitForTimeout(300);
    console.log(scheme, "AI pane low contrast:", JSON.stringify(await page.evaluate(contrast)));
    await page.screenshot({ path: `${out}/dark-${scheme}-page.png`, fullPage: false });
    await page.addStyleTag({ content: ".ide-shell, .main, .pane.ai, .ai-chat, .log-wrap { height: auto !important; max-height: none !important; overflow: visible !important } .log { overflow: visible !important }" });
    await page.locator(".thread").screenshot({ path: `${out}/dark-${scheme}-thread.png` });
    await page.close();

  }
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
