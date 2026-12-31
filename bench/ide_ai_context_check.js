// A message from the IDE's AI pane carries the notebook, and the model gets its outline.
// With the scripted provider in "echo" mode the reply is the user message the model saw: the first
// one starts with the <notebook> block (the selected circuit cell in full), an unchanged notebook is
// not sent again, and a changed one is.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8021 &
//   BASE=http://127.0.0.1:8021 PLAYWRIGHT_CORE=<path> CHROME=<chromium> node bench/ide_ai_context_check.js
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  const sent = [];
  page.on("request", r => { if (r.url().endsWith("/api/chat/send")) sent.push(JSON.parse(r.postData())); });
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.ai && window.qtlessIDE.notebook?.cells.length);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  const P = "#ai-body";
  const say = async text => {
    const n = await page.$$eval(`${P} .msg.ai`, m => m.length);
    await page.fill(`${P} #message`, text);
    await page.press(`${P} #message`, "Enter");
    await page.waitForFunction(n => document.querySelectorAll("#ai-body .msg.ai:not(.streaming)").length > n &&
      !document.querySelector("#ai-body #send").classList.contains("stop"), n);
    const last = await page.$$eval(`${P} .msg.ai`, m => m[m.length - 1].textContent);
    const note = await page.$$eval(`${P} .msg.user`, m => m[m.length - 1].textContent);
    return { last, note };
  };

  const a = await say("what is this?");
  check("the request carries the notebook, not the editor circuit", sent[0]?.notebook?.cells?.length === 1 &&
    sent[0].notebook.sel === 0 && sent[0].editor === undefined, JSON.stringify(sent[0]?.notebook)?.slice(0, 80));
  check("the model sees the outline in front of the message", /<notebook path="[^"]+" cells="1" selected="\[1\]">/.test(a.last) &&
    /\[1\] circuit/.test(a.last) && /Selected cell \[1\] \(circuit\) in full/.test(a.last) && /<\/notebook>\s*what is this\?/.test(a.last),
    a.last.slice(0, 120));
  check("the message says the notebook went with it", /\+ the notebook \(1 cells\)/.test(a.note), a.note);

  const b = await say("and again?");
  check("an unchanged notebook is not sent again", b.last.startsWith("and again?") && !/<notebook/.test(b.last) && !/notebook/.test(b.note), b.last.slice(0, 80));

  await page.evaluate(() => { const c = window.qtlessIDE.commands; c.run("cell.copy"); c.run("cell.paste"); });
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.length === 2);
  const c = await say("and now?");
  check("a changed notebook is sent again", /cells="2" selected="\[2\]"/.test(c.last) && /\[2\] circuit/.test(c.last) &&
    /\+ the notebook \(2 cells\)/.test(c.note), c.last.slice(0, 80));

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
