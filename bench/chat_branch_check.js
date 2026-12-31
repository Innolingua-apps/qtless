// Browser check of Retry and Edit against a server whose scripted model has a
// memory (QTLESS_AI_FAKE=memory: it answers with every message
// its session has seen), so the reply shows which branch the turn continued.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=memory \
//     QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_branch_check.js
// needs: fake=memory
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
  const idle = () => page.waitForSelector("#send:not(.stop)", { timeout: 30000 });
  const turn = async (t) => { await page.fill("#message", t); await page.press("#message", "Enter"); await page.waitForSelector("#send.stop"); await idle(); };
  const view = () => page.evaluate(() => ({
    users: [...document.querySelectorAll(".msg.user")].map((m) => m.raw),
    replies: [...document.querySelectorAll(".msg.ai")].map((m) => m.raw),
    edit: [...document.querySelectorAll(".turn-action")].map((b) => b.textContent) }));
  await turn("one");
  await turn("two");
  const before = await view();
  await page.hover(".msg.ai >> nth=-1");
  await page.click(".msg.ai >> nth=-1 >> text=Retry");
  await page.waitForSelector("#send.stop"); await idle();
  const retried = await view();
  await page.hover(".msg.user >> nth=-1");
  await page.click(".msg.user >> nth=-1 >> text=Edit");
  await page.fill(".msg.user.editing textarea", "three");
  await page.screenshot({ path: `${out}/branch-editing.png` });
  await page.press(".msg.user.editing textarea", "Enter");
  await page.waitForSelector("#send.stop"); await idle();
  const edited = await view();
  await page.reload();
  await page.waitForSelector(".msg.ai");
  const reopened = await view();
  await turn("four");
  const continued = await view();
  await page.screenshot({ path: `${out}/branch-done.png` });
  console.log("BRANCH", JSON.stringify({ before, retried, edited, reopened, continued }, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();
