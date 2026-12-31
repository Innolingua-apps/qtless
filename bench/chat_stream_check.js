// Browser check of word-by-word streaming against a running server with a real model (an
// Anthropic API key): how soon the first words of a long reply show, compared with the whole reply.
//   QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_stream_check.js
// needs: live
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8765";
(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  watchErrors(page, errors);
  await page.goto(base + "/");
  await page.fill("#project", "stream-check");
  await page.selectOption("#model", "anthropic:claude-sonnet-5-5");
  await page.fill("#message", "Without tools, explain in about 300 words what a GHZ state is and why it matters.");
  const t0 = Date.now();
  await page.click("#send");
  await page.waitForSelector(".msg.ai.streaming", { timeout: 60000 });
  const first = Date.now() - t0;
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${out}/stream-mid.png` });
  const mid = await page.evaluate(() => ({ chars: document.querySelector(".msg.ai.streaming")?.textContent.length,
    caret: !!document.querySelector(".msg.ai.streaming .caret") }));
  await page.waitForFunction(() => [...document.querySelectorAll(".msg.note")].some((n) => / s/.test(n.textContent)),
    null, { timeout: 120000 });
  const whole = Date.now() - t0;
  const end = await page.evaluate(() => ({ streaming: document.querySelectorAll(".msg.ai.streaming").length,
    carets: document.querySelectorAll(".caret").length, replies: document.querySelectorAll(".msg.ai").length,
    chars: document.querySelector(".msg.ai")?.textContent.length }));
  console.log("TIMING", JSON.stringify({ first_ms: first, whole_ms: whole, mid, end, errors }));
  await browser.close();
})();
