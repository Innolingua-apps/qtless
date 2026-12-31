// The status bar shows today's and this month's AI spend and updates after a turn;
// AI → Spend… lists it by day, model and chat. The status bar polls only the totals; a turn
// whose model has no price says "price unknown" in its footer; a 403 shows "AI: unavailable". Run against a server on the scripted provider
// whose ai.toml prices claude-sonnet-5-5 input at $10,000 per million tokens (the fake's 100
// input tokens cost $1.00):
//   printf '[prices]\n"claude-sonnet-5-5" = {input = 10000, output = 0}\n' > /tmp/ai.toml
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_AI_CONFIG=/tmp/ai.toml QTLESS_HOME=$(mktemp -d) python -m qtless.server --port 8015 &
//   BASE=http://127.0.0.1:8015 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_spend_check.js
const { launch, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();
const SLOT = '.statusbar [data-slot="right"]';

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  const asked = [];
  page.on("request", r => { if (r.url().includes("/api/ai/spend")) asked.push(new URL(r.url()).search); });
  await page.goto(`${BASE}/ide.html`);
  await page.waitForFunction(s => /today/.test(document.querySelector(s)?.textContent || ""), SLOT, { timeout: 10000 });
  check("status bar starts at nothing spent", (await page.textContent(SLOT)).includes("$0.00 today"), await page.textContent(SLOT));

  // a turn from elsewhere (the chat page; or the IDE's AI pane), then the window regains focus
  const r = await page.request.post(`${BASE}/api/chat/send`, { data: { message: "hi", project: "spend-check" } });
  check("turn ran", (await r.text()).includes('"done"'));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForFunction(s => /\$1\.00 today/.test(document.querySelector(s)?.textContent || ""), SLOT, { timeout: 5000 })
    .then(() => check("status bar updates after a turn", true), async () => check("status bar updates after a turn", false, await page.textContent(SLOT)));
  check("this month too", (await page.textContent(SLOT)).includes("$1.00 this month"));

  // AI → Spend… from the status bar
  await page.click(`${SLOT} button`);
  const note = page.locator(".ide-modal.ide-note");
  await note.waitFor({ timeout: 3000 });
  const text = await note.textContent();
  check("Spend… lists the chat, the model and the day", text.includes("hi") && text.includes("claude-sonnet-5-5")
        && /\d{4}-\d\d-\d\d/.test(text), text.slice(0, 160));
  check("Spend… says there is no cap", /no daily cap/i.test(text));
  await page.screenshot({ path: `${OUT}/ide_spend.png` });
  await page.keyboard.press("Escape");
  check("Spend… closes on Esc", (await note.count()) === 0);
  check("the status bar asks for totals only, Spend… for the tables", asked[0] === "?totals=1" && asked.includes(""),
    JSON.stringify(asked));

  // a turn's footer: its price, or "price unknown" when its model has none
  const footer = async () => {
    const n = await page.$$eval("#ai-body .msg.note", m => m.length);
    await page.fill("#ai-body #message", "hello");
    await page.press("#ai-body #message", "Enter");
    await page.waitForFunction(n => document.querySelectorAll("#ai-body .msg.note").length > n &&
      !document.querySelector("#ai-body #send").classList.contains("stop"), n, { timeout: 15000 });
    return page.$$eval("#ai-body .msg.note", m => m[m.length - 1].textContent);
  };
  await page.waitForSelector("#ai-body #message", { timeout: 10000 });
  const priced = await footer();
  check("a priced turn's footer shows its cost", /\$1\.000/.test(priced), priced);
  await page.route("**/api/chat/send", async route => {
    const resp = await route.fetch();
    route.fulfill({ response: resp, body: (await resp.text()).replace(/"cost_usd":\s*[0-9.e+-]+/, '"cost_usd": null') });
  });
  const unpriced = await footer();
  check("a turn with no price says so", /price unknown/.test(unpriced) && !/\$/.test(unpriced), unpriced);
  await page.unroute("**/api/chat/send");

  const scroll = await page.evaluate(() => [document.documentElement.scrollWidth <= innerWidth,
                                            document.documentElement.scrollHeight <= innerHeight]);
  check("no page scroll at 1280x800", scroll[0] && scroll[1]);
  for (const theme of ["light", "dark", "midnight"]) {
    await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
    const [fg, bg] = await page.evaluate(s => {
      const el = document.querySelector(`${s} button`);
      return [getComputedStyle(el).color, getComputedStyle(document.querySelector(".statusbar")).backgroundColor];
    }, SLOT);
    const c = contrast(fg, bg);
    check(`status contrast ${theme}`, c >= 4.5, c.toFixed(2));
  }
  check("no console errors", errors.length === 0, errors.join(" | "));

  // a server that refuses AI to this machine (a tailnet peer): no "AI: …" forever (after the
  // console check, since the browser logs the 403 itself)
  await page.route("**/api/ai/spend*", route => route.fulfill({ status: 403, contentType: "application/json",
    body: JSON.stringify({ error: "this is for this machine only" }) }));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForFunction(s => /AI: unavailable/.test(document.querySelector(s)?.textContent || ""), SLOT, { timeout: 5000 })
    .then(() => check("a 403 shows AI: unavailable", true), async () => check("a 403 shows AI: unavailable", false, await page.textContent(SLOT)));
  check("its title says why", (await page.getAttribute(`${SLOT} .status-spend`, "title")) === "this is for this machine only");
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();
