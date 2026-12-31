// Browser check that a running turn survives a reload of the IDE (the AI pane attaches to it again),
// against a server whose scripted model makes slow tool calls (QTLESS_AI_FAKE=steps: one a second).
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=steps QTLESS_HOME=/tmp/h \
//     .venv/bin/python -m qtless.server --port 8793 &
//   PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/chat_reload_check.js
// needs: fake=steps
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8793";

(async () => {
  const browser = await launch();
  const errors = [];
  const r = {};
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  watchErrors(page, errors);
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(`${base}/`);
  await page.fill("#message", "check four things");
  await page.press("#message", "Enter");
  await page.waitForFunction(() => document.querySelectorAll(".card").length >= 2);
  r.cardsBeforeReload = await page.$$eval(".card", (c) => c.length);
  r.hash = await page.evaluate(() => location.hash);

  // a reload mid-turn: the turn goes on and the page follows it again
  await page.reload();
  await page.waitForSelector("#send.stop");
  r.afterReload = { busy: true, users: await page.$$eval(".msg.user", (m) => m.length) };
  await page.waitForSelector("#send:not(.stop)", { timeout: 15000 });
  r.reloaded = await page.evaluate(() => ({
      users: document.querySelectorAll(".msg.user").length,
      cards: document.querySelectorAll(".card").length,
      done: [...document.querySelectorAll(".card .kind")].map((k) => k.textContent),
      replies: [...document.querySelectorAll(".msg.ai")].map((m) => m.textContent.replace(/(Copy|Retry)/g, "").trim()),
      note: document.querySelector(".msg.note:last-of-type")?.textContent,
      retry: !!document.querySelector('.turn-action'),
    }));
  await page.screenshot({ path: `${out}/reload-done.png` });

  // Stop still works on a reattached turn
  await page.fill("#message", "again");
  await page.press("#message", "Enter");
  await page.waitForSelector(".msg.user:nth-of-type(2), #send.stop");
  await page.waitForFunction(() => document.querySelectorAll(".card").length >= 5);
  await page.reload();
  await page.waitForSelector("#send.stop");
  await page.click("#send");
  await page.waitForSelector("#send:not(.stop)", { timeout: 10000 });
  r.stoppedAfterReload = await page.$$eval(".msg.note", (n) => n.at(-1).textContent);

  console.log(JSON.stringify(r, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
