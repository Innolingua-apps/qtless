// Browser check of the chat's keyboard shortcuts and card details in the IDE's AI pane. Two servers on the store
// seeded by bench/chat_demo_seed.py: BASE as usual, HANG with QTLESS_AI_FAKE=hang so a turn runs
// until stopped.
//   QTLESS_HOME=/tmp/demo .venv/bin/python bench/chat_demo_seed.py   # -> CHAT id
//   QTLESS_HOME=/tmp/demo .venv/bin/python -m qtless.server --port 8790 &
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=hang \
//     QTLESS_HOME=/tmp/demo .venv/bin/python -m qtless.server --port 8791 &
//   CHAT=<id> PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/chat_keys_check.js
// needs: seed=chat_demo_seed hang
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8790";
const hang = process.env.HANG || "http://127.0.0.1:8791";
const chat = process.env.CHAT;
const mod = process.platform === "darwin" ? "Meta" : "Control";

(async () => {
  const browser = await launch();
  const errors = [];
  const open = async (url, width = 1280) => {
    const page = await browser.newPage({ viewport: { width, height: 1000 } });
    page.setDefaultTimeout(IDE_TIMEOUT);
    watchErrors(page, errors);
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    await page.goto(url);
    return page;
  };
  const r = {};

  // Hover details on the seeded chat's cards
  let page = await open(`${base}/#chat=${chat}`);
  await page.waitForSelector(".card", { state: "attached" });
  await page.click(".steps-head");
  r.headTitle = await page.getAttribute(".card .card-head", "title");
  await page.hover(".card .card-head");
  r.pillTitle = await page.getAttribute(".card .kind", "title");
  await page.click(".card .card-head");
  r.details = await page.textContent(".card.open .card-details");
  await page.click(".card.open .copy-run");
  r.copyRun = await page.textContent(".card.open .copy-run");
  r.sampledPill = await page.getAttribute(".card:nth-child(2) .kind", "title");
  await page.locator(".card.open").screenshot({ path: `${out}/keys-card.png` });

  // Shift+Esc focuses the composer from anywhere in the chat
  await page.click("#log");
  await page.keyboard.press("Shift+Escape");
  r.shiftEscFocus = await page.evaluate(() => document.activeElement.id);
  await page.close();

  // Esc stops a running turn
  page = await open(`${hang}/`);
  await page.fill("#message", "hang please");
  await page.press("#message", "Enter");
  await page.waitForSelector("#send.stop");
  await page.waitForTimeout(800);
  const t0 = Date.now();
  await page.keyboard.press("Escape");
  await page.waitForSelector("#send:not(.stop)", { timeout: 10000 });
  r.escStop = { ms: Date.now() - t0, note: await page.textContent(".msg.note:last-child") };
  await page.close();


  console.log(JSON.stringify(r, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
