// Browser check of the saved-chats sidebar against a running server with a real model (an
// Anthropic API key): two chats (one with a tool card), switching between them, rename, search, delete, a
// reload that reopens the chat in the URL, and the slide-over sidebar at 390 px.
//   QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_sidebar_check.js
// needs: live
const { launch, watchErrors, IDE_TIMEOUT } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8765";
(async () => {
  const browser = await launch();
  const errors = [];
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  watchErrors(page, errors);
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("dialog", (d) => d.accept());
  await page.goto(base + "/");
  const turn = async (text) => {
    await page.fill("#message", text);
    await page.press("#message", "Enter");
    await page.waitForSelector("#send.stop");
    await page.waitForSelector("#send:not(.stop)", { timeout: 300000 });
  };
  const view = () => page.evaluate(() => ({
    title: document.getElementById("chat-title").textContent,
    users: [...document.querySelectorAll(".msg.user")].map((m) => m.firstChild.textContent.slice(0, 40)),
    ai: document.querySelectorAll(".msg.ai").length, cards: document.querySelectorAll(".card").length,
    hash: location.hash.slice(0, 12),
    list: [...document.querySelectorAll("#chat-list h3, #chat-list .chat-open")].map((x) => (x.tagName === "H3" ? "# " : "") + x.textContent.slice(0, 30)),
    current: document.querySelector(".chat-item[aria-current] .chat-open")?.textContent.slice(0, 30) }));
  await page.selectOption("#model", "anthropic:claude-haiku-5-5");
  await turn("Remember the word alpha. Reply with one word, no tools.");
  const a = await view();
  await page.click("#new-chat");
  const blank = await view();
  await page.selectOption("#model", "anthropic:claude-haiku-5-5");
  await turn("Run a 3-qubit GHZ state (the ghz family) with observable Z0 Z1 and give the value in one sentence.");
  const b = await view();
  console.log("CREATED", JSON.stringify({ a, blank, b }));
  const shows = (t) => page.waitForFunction((t) => document.getElementById("chat-title").textContent.startsWith(t) &&
    document.querySelector(".chat-item[aria-current]"), t);
  await page.click(".chat-open >> text=Remember the word alpha");
  await shows("Remember the word alpha");
  const a2 = await view();
  await page.click(".chat-open >> text=Run a 3-qubit GHZ");
  await shows("Run a 3-qubit GHZ");
  const b2 = await view();
  console.log("SWITCHED", JSON.stringify({ a2, b2 }));
  await page.click("#side summary");
  const proj = await page.evaluate(() => ({ shown: document.getElementById("side").open,
    text: document.getElementById("chat-summary").innerText.slice(0, 80) }));
  await page.screenshot({ path: `${out}/sidebar-1280.png` });
  await page.click("#side summary");
  // rename the first chat from its menu
  const item = page.locator(".chat-item", { hasText: "Remember the word alpha" });
  await item.hover();
  await item.locator(".chat-more").click();
  await page.click(".chat-menu >> text=Rename");
  await page.fill(".chat-rename", "Alpha memory");
  await page.press(".chat-rename", "Enter");
  await page.waitForSelector(".chat-open >> text=Alpha memory");
  await page.fill("#chat-search", "alpha");
  const searched = (await view()).list;
  await page.fill("#chat-search", "zzz");
  const none = await page.textContent("#chat-list");
  await page.fill("#chat-search", "");
  // delete the open chat (B): the page returns to a new chat
  const cur = page.locator(".chat-item[aria-current]");
  await cur.locator(".chat-more").click();
  await page.click(".chat-menu >> text=Delete");
  await page.waitForFunction(() => document.querySelectorAll(".chat-open").length === 1);
  const afterDelete = await view();
  console.log("EDITED", JSON.stringify({ proj, searched, none, afterDelete }));
  // reload with the remaining chat in the URL
  await page.click(".chat-open >> text=Alpha memory");
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll(".msg.user").length > 0);
  console.log("RELOADED", JSON.stringify(await view()));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.click("#sidebar-toggle");
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/sidebar-390-open.png` });
  const mobile = await page.evaluate(() => ({ left: Math.round(document.getElementById("sidebar").getBoundingClientRect().left),
    scrollX: document.documentElement.scrollWidth - innerWidth }));
  await page.click(".chat-open >> text=Alpha memory");
  await page.waitForTimeout(400);
  mobile.closedLeft = Math.round(await page.evaluate(() => document.getElementById("sidebar").getBoundingClientRect().left));
  await page.screenshot({ path: `${out}/sidebar-390-chat.png` });
  console.log("MOBILE", JSON.stringify(mobile));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
