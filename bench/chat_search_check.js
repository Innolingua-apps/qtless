// Browser check of the search views, light and dark: the evaluate card's facts and its
// ratio-against-size plot, and the leaderboard table; fails on console errors.
//   QTLESS_HOME=/tmp/s .venv/bin/python bench/chat_search_seed.py   # -> CHAT id
//   QTLESS_HOME=/tmp/s .venv/bin/python -m qtless.server --port 8791 &
//   CHAT=<id> PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/chat_search_check.js
// needs: seed=chat_search_seed
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8791";
(async () => {
  const browser = await launch();
  const errors = [];
  let bad = false;
  for (const scheme of ["light", "dark"]) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1100 }, colorScheme: scheme });
    page.setDefaultTimeout(IDE_TIMEOUT);
    await page.addInitScript(t => { try { localStorage.setItem("qtless.theme", t); } catch {} }, scheme);  // the stored theme, not the OS scheme
    watchErrors(page, errors);
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    await page.goto(`${base}/#chat=${process.env.CHAT}`);
    await page.waitForSelector(".msg.ai");
    await page.click(".steps-head");
    const facts = await page.$$eval(".card .facts span", (xs) => xs.map((x) => x.textContent));
    await page.click(".card .facts .linkish");
    await page.waitForSelector(".views .plot circle");
    await page.waitForSelector("table.leaderboard tr.tied, table.leaderboard tr");
    const r = await page.evaluate(() => ({
      points: document.querySelectorAll(".views .plot circle").length,
      lines: document.querySelectorAll(".views .plot polyline").length,
      legend: [...document.querySelectorAll(".views .legend .key")].map((k) => k.textContent),
      rows: document.querySelectorAll("table.leaderboard tr").length,
      cells: [...document.querySelectorAll("table.leaderboard tr:nth-child(2) td")].map((c) => c.textContent),
    }));
    console.log(scheme, JSON.stringify({ facts, ...r }));
    if (r.points < 6 || r.lines !== 2 || r.rows < 3 || !facts.some((f) => f.startsWith("W/T/L"))) bad = true;
    await page.addStyleTag({ content: ".ide-shell, .main, .pane.ai, .ai-chat, .log-wrap { height: auto !important; max-height: none !important; overflow: visible !important } .log { overflow: visible !important }" });
    await page.locator(".thread").screenshot({ path: `${out}/search-${scheme}.png` });
    await page.close();
  }
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
  if (bad || errors.length) process.exit(1);
})();
