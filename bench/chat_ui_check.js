// Browser check of the chat page against a running server with a real model (an Anthropic API key):
// a GHZ/CHSH turn, then a long MPS run whose progress is watched for 12 s and stopped.
//   QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_ui_check.js
// Prints the cards, progress readings and summary panel; screenshots go to $OUT.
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
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(base + "/");
  await page.fill("#project", "ghz-chsh");
  const send = async (text) => { await page.fill("#message", text); await page.press("#message", "Enter"); };
  const notes = () => page.locator(".msg.note").count();
  await send("Build a 3-qubit GHZ state and check it with 1000 shots. Then give the exact CHSH value S = <Z0 Z1> - <Z0 X1> + <X0 Z1> + <X0 X1> for a Bell pair with ry(pi/4) on qubit 1, as one Pauli sum. Brief answer.");
  await page.waitForFunction(() => document.querySelectorAll(".msg.note").length >= 1, null, { timeout: 300000 });
  await page.screenshot({ path: out + "/turn1.png", fullPage: false });
  const t1 = await page.evaluate(() => ({
    cards: [...document.querySelectorAll(".card")].map((c) => c.querySelector(".tool").textContent + ":" + c.querySelector(".kind").textContent + " | " + (c.querySelector(".facts")?.textContent || "")),
    texts: document.querySelectorAll(".msg.ai").length,
    summary: document.querySelector("#chat-summary").innerText.slice(0, 400),
  }));
  console.log("TURN1", JSON.stringify(t1, null, 1));
  await send("Run the kicked Ising family on the 127-qubit heavy-hex lattice, 3 steps, theta_h 0.8, observable Z62, method mps, max_bond 64. Just start it.");
  await page.waitForSelector(".progress .bar:not(.indeterminate)", { timeout: 120000 });
  const seen = [];
  const tStart = Date.now();
  while (Date.now() - tStart < 12000) {
    seen.push(await page.locator(".progress span").textContent());
    await page.waitForTimeout(2000);
  }
  await page.screenshot({ path: out + "/progress.png" });
  console.log("PROGRESS", JSON.stringify(seen), "stop label:", await page.locator("#send").getAttribute("title"));
  await page.click("#send");  // Stop while a turn runs
  await page.waitForFunction(() => document.querySelectorAll(".msg.note").length >= 2, null, { timeout: 120000 });
  await page.screenshot({ path: out + "/cancelled.png" });
  const t2 = await page.evaluate(() => ({
    last_card: (() => { const c = [...document.querySelectorAll(".card")].pop(); return c.querySelector(".kind").textContent + " | " + (c.querySelector(".facts")?.textContent || ""); })(),
    last_text: [...document.querySelectorAll(".msg.ai")].pop()?.innerText.slice(0, 300),
    summary: document.querySelector("#chat-summary").innerText.slice(0, 600),
  }));
  console.log("TURN2", JSON.stringify(t2, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
