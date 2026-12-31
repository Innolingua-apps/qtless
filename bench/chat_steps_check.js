// Browser check of grouped tool steps and Copy against a server whose scripted model makes three tool calls (QTLESS_AI_FAKE=steps):
// one open, running step while the tools run, one collapsed step after, Copy giving Markdown,
// and the same step when the saved chat is reopened.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=steps \
//     QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_steps_check.js
// needs: fake=steps
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8765";
(async () => {
  const browser = await launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const page = await ctx.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  watchErrors(page, errors);
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(base + "/");
  const steps = () => page.evaluate(() => [...document.querySelectorAll(".steps")].map((s) => ({
    open: s.classList.contains("open"), state: s.dataset.state, label: s.querySelector(".step-label").textContent,
    time: s.querySelector(".step-time").textContent, cards: s.querySelectorAll(".card").length,
    visible: [...s.querySelectorAll(".card")].filter((c) => c.offsetParent !== null).length })));
  await page.fill("#message", "Check a GHZ state three ways.");
  await page.press("#message", "Enter");
  await page.waitForSelector(".steps .card:nth-child(2)");
  const running = await steps();
  await page.screenshot({ path: `${out}/steps-running.png` });
  await page.waitForSelector("#send:not(.stop)", { timeout: 30000 });
  const after = await steps();
  await page.screenshot({ path: `${out}/steps-done.png` });
  await page.click(".steps-head");
  const expanded = await steps();
  await page.hover(".msg.ai >> nth=-1");
  await page.click(".msg.ai >> nth=-1 >> .copy-msg");
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  await page.hover(".msg.user");
  await page.click(".msg.user .copy-msg");
  const copiedUser = await page.evaluate(() => navigator.clipboard.readText());
  await page.screenshot({ path: `${out}/steps-open.png` });
  await page.reload();
  await page.waitForSelector(".steps");
  const replayed = await steps();
  console.log("STEPS", JSON.stringify({ running, after, expanded, copied, copiedUser, replayed }, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
