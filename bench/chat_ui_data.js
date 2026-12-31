// Browser check of the chat page's data views against a running server with a real
// model (an Anthropic API key): a 41x41 QAOA sweep and an optimize, then "Show data" on each card.
//   QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_ui_data.js
const { launch, watchErrors } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8765";
(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
  const errors = [];
  watchErrors(page, errors);
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(base + "/");
  await page.fill("#project", "qaoa-ring");
  await page.click("#start button[type=submit]");
  await page.waitForSelector("#composer:not([hidden])");
  await page.fill("#message", "QAOA p=1 MaxCut on a 6-node ring: circuit {\"family\": \"qaoa_maxcut\", \"graph\": \"ring\", \"n\": 6, \"layers\": 1}, cost observable Z0 Z1 + Z1 Z2 + Z2 Z3 + Z3 Z4 + Z4 Z5 + Z5 Z0. Sweep gamma 0..pi and beta 0..pi on a 41x41 grid (one sweep call), then run optimize from the sweep's minimum. Report the minimum briefly.");
  await page.press("#message", "Enter");
  await page.waitForFunction(() => document.querySelectorAll(".msg.note").length >= 1, null, { timeout: 600000 });
  const sizes = await page.evaluate(() => [...document.querySelectorAll(".card .card-body pre:last-child")].map((p) => p.textContent.length));
  const buttons = page.locator("button.linkish");
  const n = await buttons.count();
  for (let i = 0; i < n; i++) await buttons.nth(i).click();
  await page.waitForTimeout(1500);
  const info = await page.evaluate(() => ({
    cards: [...document.querySelectorAll(".card")].map((c) => c.querySelector(".tool").textContent + ":" + c.querySelector(".kind").textContent),
    views: [...document.querySelectorAll(".view h3")].map((h) => h.textContent),
    canvas: [...document.querySelectorAll(".heat canvas")].map((c) => `${c.width}x${c.height}`),
    legend: [...document.querySelectorAll(".heat .small")].map((d) => d.textContent),
    polylines: [...document.querySelectorAll(".plot .series")].map((p) => p.getAttribute("points").split(" ").length),
    reply: [...document.querySelectorAll(".msg.ai")].map((m) => m.innerText).join("\n---\n").slice(0, 800),
  }));
  console.log(JSON.stringify(info, null, 1));
  console.log("RESULT_JSON_CHARS (pretty-printed in card)", JSON.stringify(sizes));
  await page.locator(".views").first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: out + "/sweep.png" });
  await page.locator(".views").last().scrollIntoViewIfNeeded();
  await page.screenshot({ path: out + "/history.png" });
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
