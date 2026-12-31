// The AI pane in the IDE. With the scripted provider in "cells" mode a turn shows its
// thinking folded, a run card and a sweep card; "Insert as cell" puts the stored run back with its
// output, and the sweep as a circuit and a sweep cell; "Insert circuit cell" adds the sweep's
// circuit; New chat clears the pane and the history menu reopens the chat.
// Screenshots in Midnight (the default) and Solarized dark.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=cells QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8021 &
//   BASE=http://127.0.0.1:8021 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_ai_pane_check.js
// needs: fake=cells
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  page.on("dialog", d => d.accept());
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.ai && window.qtlessIDE.notebook);
  const P = "#ai-body";
  const kinds = () => page.evaluate(() => window.qtlessIDE.notebook.cells.map(c => c.data.metadata?.qtless?.kind || c.data.cell_type));
  check("the pane holds the chat: composer, model picker, history", await page.isVisible(`${P} #message`) &&
    await page.isVisible(`${P} #model`) && await page.isVisible(`${P} #sidebar-toggle`));

  // a turn in the pane
  await page.fill(`${P} #message`, "go");
  await page.press(`${P} #message`, "Enter");
  await page.waitForFunction(() => /cos/.test(document.querySelector("#ai-body #thread")?.textContent || ""), null, { timeout: 30000 });
  await page.waitForFunction(() => !document.querySelector("#ai-body #send").classList.contains("stop"));
  const thinking = await page.$eval(`${P} details.thinking`, d => ({ open: d.open, text: d.textContent })).catch(() => null);
  check("the thinking shows folded under Thinking", thinking && !thinking.open && /then a sweep of theta/.test(thinking.text), JSON.stringify(thinking));
  const cards = await page.$$eval(`${P} .card`, cs => cs.map(c => ({ tool: c.querySelector(".tool").textContent,
    status: c.querySelector(".kind").textContent, insert: !!c.querySelector(".insert") })));
  check("run and sweep cards, done, each with Insert as cell", cards.length === 2 && cards.every(c => c.insert) &&
    cards[0].tool === "run" && cards[0].status === "exact" && cards[1].tool === "sweep", JSON.stringify(cards));
  await page.screenshot({ path: `${OUT}/ide-ai-pane-midnight.png` });

  // Insert as cell: the stored run with its output
  await page.click(`${P} .steps-head`);  // the steps fold when the reply arrives
  const before = (await kinds()).length;
  await page.click(`${P} .card:nth-of-type(1) .insert`);
  await page.waitForFunction(n => window.qtlessIDE.notebook.cells.length === n + 2, before);
  const run = await page.evaluate(() => { const nb = window.qtlessIDE.notebook; const m = nb.cells[nb.sel].data.metadata.qtless;
    return { kind: m.kind, obs: m.observable, value: m.output?.value, exactness: m.output?.exactness?.kind || m.output?.exactness }; });
  check("the run card inserts a circuit and a run cell with its stored output", run.kind === "run" && run.obs === "Z0 Z1" &&
    Math.abs(run.value - 1) < 1e-9, JSON.stringify(run));

  // Insert as cell: the sweep, ready to run
  await page.click(`${P} .card:nth-of-type(2) .insert`);
  await page.waitForFunction(n => window.qtlessIDE.notebook.cells.length === n + 4, before);
  const sweep = await page.evaluate(() => { const nb = window.qtlessIDE.notebook; const m = nb.cells[nb.sel].data.metadata.qtless;
    const circ = nb.cells.find(c => c.data.id === m.circuit); return { kind: m.kind, param: m.param, points: m.points, stop: m.stop,
      src: circ?.view.source() }; });
  check("the sweep card inserts a circuit and a sweep cell over theta", sweep.kind === "sweep" && sweep.param === "theta" &&
    sweep.points === 9 && /rx\(theta\)/.test(sweep.src), JSON.stringify(sweep));
  await page.click(`${P} .card:nth-of-type(2) .card-head .load`);
  await page.waitForFunction(n => window.qtlessIDE.notebook.cells.length === n + 5, before);
  check("Insert circuit cell adds the call's circuit", (await page.evaluate(() => { const nb = window.qtlessIDE.notebook; return nb.cells[nb.sel].view.source(); })).includes("rx(theta)"));
  const label = await page.$eval(`${P} .card:nth-of-type(2) .insert`, b => b.textContent);
  check("the button says Inserted", label === "Inserted", label);

  // the notebook, with the selected cell, goes with the next message
  const sent = [];
  page.on("request", r => { if (r.url().endsWith("/api/chat/send")) sent.push(JSON.parse(r.postData())); });
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  await page.fill(`${P} #message`, "and now?");
  await page.press(`${P} #message`, "Enter");
  await page.waitForFunction(() => !document.querySelector("#ai-body #send").classList.contains("stop") &&
    document.querySelectorAll("#ai-body .msg.user").length === 2);
  check("a message carries the notebook with its selection", sent.length === 1 && sent[0].notebook?.sel === 0 &&
    /OPENQASM/.test(sent[0].notebook.cells[0].source), JSON.stringify(sent[0]?.notebook)?.slice(0, 60));

  // New chat, then reopen it from the history menu
  await page.evaluate(() => window.qtlessIDE.commands.run("ai.newChat"));
  const cleared = await page.$$eval(`${P} #thread > *`, n => n.length);
  await page.click(`${P} #sidebar-toggle`);
  await page.waitForSelector(`${P} .chat-open`);
  await page.click(`${P} .chat-open`);
  await page.waitForFunction(() => document.querySelectorAll("#ai-body .msg.user").length === 2 &&
    document.querySelectorAll("#ai-body .card").length === 4);  // each "cells" turn runs and sweeps
  check("New chat clears the pane; the history menu reopens the chat", cleared === 0 &&
    (await page.$$eval(`${P} .msg.user`, n => n.length)) === 2);

  // dark
  await page.evaluate(() => window.qtlessTheme.set("dark"));
  await page.screenshot({ path: `${OUT}/ide-ai-pane-dark.png` });

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
