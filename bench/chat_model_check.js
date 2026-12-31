// Browser check of the chat model picker: filled from ai.toml's providers, the default
// selected, enabled in an open chat, and a switch mid-chat changes the chat's model. A model
// ai.toml no longer lists shows in its own chat but not in a new one, and a pick made in a new chat
// before the list arrives is kept. AI_TOML names the server's ai.toml: it is rewritten, which
// un-verifies the provider (its fingerprint covers the models), so the check re-verifies it with
// bench/seed_verified.py (PY, and the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED, set).
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_AI_CONFIG=/tmp/h/ai.toml \
//     QTLESS_HOME=/tmp/h .venv/bin/python -m qtless.server --port 8765 &
//   PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<chromium binary> OUT=/tmp/shots node bench/chat_model_check.js
// needs: toml=models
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
  const picker = () => page.evaluate(() => { const s = document.getElementById("model");
    return { value: s.value, disabled: s.disabled, options: [...s.options].map((o) => `${o.value}=${o.textContent}`) }; });
  // New and the chat list sit in the dropdown under the chat title
  const newChat = async () => { if (!(await page.isVisible("#new-chat"))) await page.click("#sidebar-toggle"); await page.click("#new-chat"); };
  const models = () => page.evaluate(async () => (await (await fetch("/api/chat/list")).json()).chats.map((c) => c.model));
  await page.waitForFunction(() => document.getElementById("model").options[0]?.textContent.includes("·"));
  const r = { start: await picker() };
  await turn("one");
  r.afterTurn = await picker();
  r.stored1 = await models();
  await page.selectOption("#model", "anthropic:claude-opus-5-5");
  await page.screenshot({ path: `${out}/model-picker.png` });
  await turn("two");
  r.stored2 = await models();
  await page.reload();
  await page.click("#sidebar-toggle");
  await page.click("#chat-list .chat-open >> nth=0");
  await page.waitForSelector(".msg.ai");
  r.reopened = await picker();
  await newChat();
  r.newChat = await picker();

  // Opus leaves ai.toml; its chat shows it, a new chat does not keep that option. Each rewrite
  // changes the provider's fingerprint, so the provider is verified again (as Test would).
  const fs = require("fs");
  const reverify = () => require("child_process").execFileSync(process.env.PY || "python3", [`${__dirname}/seed_verified.py`], { stdio: "ignore" });
  const toml = fs.readFileSync(process.env.AI_TOML, "utf8");
  fs.writeFileSync(process.env.AI_TOML, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\n' +
    'models = ["claude-sonnet-5-5", "claude-haiku-5-5"]\n');
  reverify();
  await page.reload();
  // the pane reopens the last chat, so the list is [sonnet, haiku] plus that chat's unlisted Opus
  await page.waitForFunction(() => document.getElementById("model").options[1]?.value === "anthropic:claude-haiku-5-5");
  await page.click("#sidebar-toggle");
  await page.click("#chat-list .chat-open >> nth=0");
  await page.waitForSelector(".msg.ai");
  r.unlistedOpen = await picker();
  await newChat();
  r.unlistedGone = await picker();
  fs.writeFileSync(process.env.AI_TOML, toml);
  reverify();
  // a pick before the list arrives
  await page.route("**/api/ai/providers", async (route) => { await new Promise((res) => setTimeout(res, 1500)); route.continue(); });
  await page.reload();
  await page.selectOption("#model", "anthropic:claude-haiku-5-5");
  await page.waitForFunction(() => document.getElementById("model").options[0]?.textContent.includes("·"));
  r.earlyPick = await picker();
  const ok = r.start.value === "anthropic:claude-sonnet-5-5" && r.start.options.length === 3 && r.start.options[1] === "anthropic:claude-opus-5-5=Opus 5.5 · anthropic"
    && !r.afterTurn.disabled && r.stored1[0] === "anthropic:claude-sonnet-5-5" && r.stored2[0] === "anthropic:claude-opus-5-5"
    && r.reopened.value === "anthropic:claude-opus-5-5" && r.newChat.value === "anthropic:claude-sonnet-5-5"
    && r.unlistedOpen.value === "anthropic:claude-opus-5-5" && r.unlistedOpen.options.length === 3
    && r.unlistedGone.value === "anthropic:claude-sonnet-5-5" && r.unlistedGone.options.length === 2
    && r.earlyPick.value === "anthropic:claude-haiku-5-5" && errors.length === 0;
  console.log(JSON.stringify({ ...r, errors }, null, 1));
  console.log(ok ? "PASS" : "FAIL");
  await browser.close();
  process.exit(ok ? 0 : 1);
})();
