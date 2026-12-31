// Scenario: the AI builds a study in a new IDE notebook, the way a person would drive it:
// a new notebook, the AI pane, a model from the picker, Auto-apply on, the brief sent, and one
// follow-up per turn that applied proposals (their reports go with it) until the model stops
// proposing or TURNS is reached. Writes <OUT>/<NAME>.ipynb (the notebook), <NAME>.chat.json (the
// chat's history) and <NAME>.png. It spends real money with a paid model.
//   QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws QTLESS_AI_CONFIG=/tmp/ai.toml python -m qtless.server --port 8021 &
//   BASE=http://127.0.0.1:8021 MODEL=anthropic:claude-sonnet-5-5 NAME=maxcut_sonnet PLAYWRIGHT_CORE=<path>
//     CHROME=<chromium> OUT=docs/scenarios node bench/ide_ai_scenario.js "<brief>"
// EXPECT_ERROR=1: one turn only; the error notes it shows are printed (the cap refusal).
const fs = require("fs");
const { launch, watchErrors } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";
const NAME = process.env.NAME || "scenario";
const MODEL = process.env.MODEL || "anthropic:claude-sonnet-5-5";
const TURNS = +(process.env.TURNS || 4);
const TURN_MS = +(process.env.TURN_MS || 20 * 60_000);
const FOLLOW = "The proposals above were applied and the run and sweep cells ran; their results are in the " +
  "reports. Go on with the study: fix anything that failed, and when the cells give what you need, " +
  "write the conclusion (with exactness) into a markdown cell.";

(async () => {
  const brief = process.argv[2];
  if (!brief) throw new Error("give the brief as the first argument");
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1600, height: 1000 } })).newPage();
  const errors = [];
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.ai && window.qtlessIDE.files);
  await page.evaluate(() => { const ide = window.qtlessIDE; ide.commands.run("file.new");
    if (!ide.shell.panes.isOpen("ai")) ide.shell.panes.setOpen("ai", true); });
  await page.waitForFunction(() => window.qtlessIDE.notebook?.cells);
  await page.evaluate(() => window.qtlessIDE.commands.run("ai.newChat"));
  await page.waitForFunction(m => [...document.querySelectorAll("#ai-body #model option")].some(o => o.value === m), MODEL);
  await page.selectOption("#ai-body #model", MODEL);
  await page.check("#auto-apply");

  const send = async text => {
    await page.fill("#ai-body #message", text);
    await page.click("#ai-body #send");
    await page.waitForSelector("#ai-body #send.stop", { timeout: 30_000 }).catch(() => {});  // may end at once
    await page.waitForSelector("#ai-body #send:not(.stop)", { timeout: TURN_MS });
    await page.waitForTimeout(1500);  // auto-applied runs start
    await page.waitForFunction(() => !window.qtlessIDE.notebook.running, null, { timeout: TURN_MS });
  };
  const applied = () => page.evaluate(() => document.querySelectorAll("#ai-body .proposal").length);
  const t0 = Date.now();
  let turns = 0, seen = 0;
  await send(brief);
  turns++;
  if (process.env.EXPECT_ERROR) {
    const err = await page.$$eval("#ai-body .error", els => els.map(e => e.textContent.trim()).join("\n"));
    console.log("error shown:", JSON.stringify(err));
  } else {
    while (turns < TURNS && (await applied()) > seen) {
      seen = await applied();
      await send(FOLLOW);
      turns++;
    }
  }
  const nb = await page.evaluate(() => window.qtlessIDE.notebook.export());
  fs.writeFileSync(`${OUT}/${NAME}.ipynb`, typeof nb === "string" ? nb : JSON.stringify(nb, null, 1));
  // the chat this ran in: the newest one (each pass gets a fresh store)
  const chatId = await page.evaluate(async () => (await (await fetch("/api/chat/list")).json()).chats[0]?.id || null);
  if (chatId) {
    const h = await page.evaluate(async id => (await fetch("/api/chat/history", { method: "POST",
      headers: { "content-type": "application/json" }, body: JSON.stringify({ id }) })).json(), chatId);
    fs.writeFileSync(`${OUT}/${NAME}.chat.json`, JSON.stringify(h, null, 1));
  }
  await page.screenshot({ path: `${OUT}/${NAME}.png` });
  console.log(JSON.stringify({ name: NAME, model: MODEL, turns, proposals: await applied(), chat: chatId,
    seconds: Math.round((Date.now() - t0) / 1000), page_errors: errors }));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
